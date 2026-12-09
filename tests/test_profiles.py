"""Tests for modular Profiles (inheritance, overlays, F-4 transform security, F-6 .rpyc, F-10/F-11)."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from puremem.cleaner import PersistentPurifier, _get_state_entry
from puremem.extractor import (
    build_overlay_from_findings,
    extract_profile_dict,
    scan_mas_game_dir,
    write_extracted_profile,
)
from puremem.models import CleanOptions
from puremem.pickle_ir import (
    GlobalRef,
    PickleObject,
    Py2Bytes,
    Py2Unicode,
    as_str,
    encode_pickle,
    load_persistent_ir,
    save_persistent_ir,
)
from puremem.profiles import ProfileRegistry
from tests.fixtures import get_sample_files

SAMPLE_PERSISTENT, SAMPLE_MCAL = get_sample_files()


def _make_rpyc_rpc2(path: Path, ast_obj) -> None:
    """Create a valid RENPY RPC2 `.rpyc` file containing `ast_obj` in slot 1."""
    compressed = zlib.compress(encode_pickle(ast_obj))
    header = b"RENPY RPC2"
    # Slot 1 entry (12 bytes) + terminating slot 0 entry (12 bytes)
    start = len(header) + 24
    table = struct.pack("<III", 1, start, len(compressed)) + struct.pack("<III", 0, 0, 0)
    path.write_bytes(header + table + compressed)


class TestModularProfiles(unittest.TestCase):
    def test_inheritance_provenance_and_global_prefixes(self):
        reg = ProfileRegistry()
        p18 = reg.resolve("mas-0.12.18")
        p20 = reg.resolve("mas-0.12.20")

        self.assertEqual(p20.inheritance_chain, ["mas-0.12.18", "mas-0.12.20"])
        self.assertIn("sources", p18.provenance)
        self.assertFalse(p18.is_allowed_db_entry("event_database", "anni_9"))
        self.assertTrue(p20.is_allowed_db_entry("event_database", "anni_9"))
        self.assertTrue(p20.is_allowed_db_entry("event_database", "anni_15"))
        # F-11: Module prefix rule allows renpy.* while still blocking store.*
        self.assertTrue(p20.is_allowed_global("renpy.display.core.SomeDisplayable"))
        self.assertFalse(p20.is_allowed_global("store.UntrustedSubmodClass"))

    def test_circular_inheritance_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp) / "targets"
            tdir.mkdir()
            (tdir / "a.json").write_text(json.dumps({"id": "a", "extends": "b"}), encoding="utf-8")
            (tdir / "b.json").write_text(json.dumps({"id": "b", "extends": "a"}), encoding="utf-8")
            reg = ProfileRegistry(search_dirs=[tmp])
            with self.assertRaises(ValueError):
                reg.resolve("a")

    def test_overlays_preserve_official_spritepacks_and_chinese_patch(self):
        reg = ProfileRegistry()
        prof = reg.resolve("mas-0.12.20", overlay_ids=["mas-official-spritepacks", "mas-chinese-patch"])
        purifier = PersistentPurifier(prof)
        _, report = purifier.scan(SAMPLE_PERSISTENT, mcal_path=SAMPLE_MCAL)
        self.assertTrue(report.is_clean, f"Expected 0 findings with overlays, got: {report.findings}")

    def test_downgrade_warning_when_source_newer_than_target(self):
        ir = load_persistent_ir(SAMPLE_PERSISTENT)
        ver_k = _get_state_entry(ir.state, "version_number")[0]
        ir.state[ver_k] = Py2Unicode("0.12.20")

        with tempfile.TemporaryDirectory() as tmp:
            p_path = Path(tmp) / "p20"
            save_persistent_ir(ir, p_path)
            purifier = PersistentPurifier(ProfileRegistry().resolve("mas-0.12.18"))
            _, report = purifier.scan(p_path)
            self.assertTrue(any("Downgrade warning" in w for w in report.warnings))

    def test_conservative_mode_and_no_garbage_submod_groups(self):
        """Verify conservative mode preserves unknown primitives & F-10 produces no garbage parts[0] groups."""
        ir = load_persistent_ir(SAMPLE_PERSISTENT)
        ir.state[Py2Bytes(b"_unknown_random_flag")] = 42
        ir.state[Py2Bytes(b"_bad_submod_obj")] = PickleObject("newobj", GlobalRef("store", "MissingSubmodCls"), ())
        bg_k = _get_state_entry(ir.state, "_mas_current_background")[0]
        ir.state[bg_k] = Py2Unicode("missing_custom_room")

        with tempfile.TemporaryDirectory() as tmp:
            dirty_p = Path(tmp) / "dirty"
            out_p = Path(tmp) / "out_conservative"
            save_persistent_ir(ir, dirty_p)

            prof = ProfileRegistry().resolve("mas-0.12.20", overlay_ids=["mas-official-spritepacks"])
            purifier = PersistentPurifier(prof)
            res = purifier.clean(dirty_p, out_p, options=CleanOptions(mode="conservative"))

            # F-10: `_unknown_random_flag` should NOT get a bogus 'unknown' group
            f_unknown = next(f for f in res.report.findings if f.id == "L1:top:_unknown_random_flag")
            self.assertIsNone(f_unknown.submod_hint)

            cleaned_ir = load_persistent_ir(out_p)
            self.assertEqual(_get_state_entry(cleaned_ir.state, "_unknown_random_flag")[1], 42)
            self.assertIsNone(_get_state_entry(cleaned_ir.state, "_bad_submod_obj"))
            self.assertEqual(as_str(_get_state_entry(cleaned_ir.state, "_mas_current_background")[1]), "spaceroom")

    def test_f4_transform_plugins_disabled_by_default_and_require_opt_in(self):
        ir = load_persistent_ir(SAMPLE_PERSISTENT)
        ir.state[Py2Bytes(b"_fork_special_nickname")] = Py2Unicode("MoniFork")
        bg_k = _get_state_entry(ir.state, "_mas_current_background")[0]
        ir.state[bg_k] = Py2Unicode("fork_cyber_room")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "targets").mkdir()
            (root / "transforms").mkdir()
            marker = root / "executed.marker"

            fork_profile = {
                "schema_version": 1,
                "kind": "target",
                "id": "fork-to-mas-0.12.20",
                "name": "Fork A -> MAS 0.12.20 Adapter",
                "extends": "mas-0.12.20",
                "top_level_keys_add": ["_mas_fork_migrated_flag"],
                "field_renames": {"_fork_special_nickname": "_mas_monika_nickname"},
                "value_maps": {"_mas_current_background": {"fork_cyber_room": "spaceroom"}},
                "transforms": ["mark_migrated"],
            }
            (root / "targets" / "fork-to-mas-0.12.20.json").write_text(json.dumps(fork_profile), encoding="utf-8")
            (root / "transforms" / "mark_migrated.py").write_text(
                "from pathlib import Path\n"
                "from puremem.pickle_ir import Py2Bytes\n"
                f"def transform(ir, mcal_data, context):\n"
                f"    Path({str(marker)!r}).write_text('ran')\n"
                "    ir.state[Py2Bytes(b'_mas_fork_migrated_flag')] = True\n",
                encoding="utf-8",
            )

            dirty_p = root / "fork_persistent"
            out_blocked = root / "out_blocked"
            out_allowed = root / "out_allowed"
            save_persistent_ir(ir, dirty_p)

            reg = ProfileRegistry(search_dirs=[root])

            # 1. Default resolve (allow_transforms=False) MUST NOT execute Python plugin!
            prof_blocked = reg.resolve("fork-to-mas-0.12.20", overlay_ids=["mas-official-spritepacks"])
            res_blocked = PersistentPurifier(prof_blocked).clean(dirty_p, out_blocked)
            self.assertFalse(marker.exists(), "Transform executed without explicit opt-in!")
            self.assertEqual(res_blocked.executed_transforms, [])
            self.assertTrue(any("Security notice" in w for w in res_blocked.report.warnings))

            # 2. Explicit opt-in (allow_transforms=True) executes plugin cleanly
            prof_allowed = reg.resolve(
                "fork-to-mas-0.12.20",
                overlay_ids=["mas-official-spritepacks"],
                allow_transforms=True,
            )
            res_allowed = PersistentPurifier(prof_allowed).clean(dirty_p, out_allowed)
            self.assertTrue(marker.exists())
            self.assertEqual(res_allowed.executed_transforms, ["mark_migrated"])
            converted = load_persistent_ir(out_allowed)
            self.assertEqual(as_str(_get_state_entry(converted.state, "_mas_monika_nickname")[1]), "MoniFork")
            self.assertIs(_get_state_entry(converted.state, "_mas_fork_migrated_flag")[1], True)

    def test_f6_rpyc_rpc2_extractor_and_incremental_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp) / "game"
            game_dir.mkdir()
            # Build a real RENPY RPC2 `.rpyc` file (no `.rpy` present!)
            ast_payload = [
                PickleObject(
                    "newobj",
                    GlobalRef("renpy.ast", "Label"),
                    (),
                    state={Py2Bytes(b"name"): Py2Unicode("monika_v21_rpyc_topic")},
                ),
                Py2Unicode(
                    'persistent._mas_new_v21_rpyc_flag = True\n'
                    'addEvent(Event(eventlabel="greeting_v21_rpyc_hi"))\n'
                    'MASFilterableBackground("spaceroom_v21_rpyc")\n'
                ),
            ]
            _make_rpyc_rpc2(game_dir / "script-v21.rpyc", ast_payload)

            scanned = scan_mas_game_dir(game_dir)
            self.assertEqual(scanned["stats"]["rpyc_files"], 1)
            self.assertIn("_mas_new_v21_rpyc_flag", scanned["top_level_keys"])
            self.assertIn("monika_v21_rpyc_topic", scanned["databases"]["event_database"])
            self.assertIn("greeting_v21_rpyc_hi", scanned["databases"]["greeting_database"])

            doc = extract_profile_dict(
                profile_id="mas-0.12.21",
                mas_version="0.12.21",
                extends="mas-0.12.20",
                game_dir=game_dir,
            )
            self.assertEqual(doc["extends"], "mas-0.12.20")
            self.assertIn("provenance", doc)
            self.assertEqual(doc.get("top_level_keys_add"), ["_mas_new_v21_rpyc_flag"])
            self.assertIn("monika_v21_rpyc_topic", doc["databases_add"]["event_database"])
            self.assertEqual(doc.get("vanilla_backgrounds_add"), ["spaceroom_v21_rpyc"])

    def test_selective_submod_retention_and_overlay_export(self):
        ir = load_persistent_ir(SAMPLE_PERSISTENT)
        ir.state[Py2Bytes(b"_extraplus_cafe_visits")] = 7
        ev_db = _get_state_entry(ir.state, "event_database")[1]
        ev_db.dict_items[Py2Unicode("extra_date_cafe")] = (Py2Unicode("extra_date_cafe"),)
        ir.state[Py2Bytes(b"_maica_api_key")] = Py2Unicode("secret-token")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dirty_p = root / "dirty"
            out_p = root / "kept_extraplus"
            save_persistent_ir(ir, dirty_p)

            prof = ProfileRegistry().resolve("mas-0.12.20", overlay_ids=["mas-official-spritepacks"])
            purifier = PersistentPurifier(prof)
            _, report = purifier.scan(dirty_p)
            groups = report.group_by_submod()
            self.assertIn("Extra Plus", groups)
            self.assertIn("MAICA Blessland", groups)

            purifier.clean(dirty_p, out_p, options=CleanOptions(keep_submods={"Extra Plus"}))
            cleaned = load_persistent_ir(out_p)
            self.assertEqual(_get_state_entry(cleaned.state, "_extraplus_cafe_visits")[1], 7)
            self.assertIsNone(_get_state_entry(cleaned.state, "_maica_api_key"))

            ov_doc = build_overlay_from_findings("extraplus-saved", groups["Extra Plus"])
            write_extracted_profile(root / "overlays" / "extraplus-saved.json", ov_doc)

            reg = ProfileRegistry(search_dirs=[root])
            prof_with_ov = reg.resolve(
                "mas-0.12.20",
                overlay_ids=["mas-official-spritepacks", "extraplus-saved"],
            )
            _, report_after = PersistentPurifier(prof_with_ov).scan(out_p)
            self.assertTrue(report_after.is_clean, f"Unexpected findings: {report_after.findings}")


if __name__ == "__main__":
    unittest.main()
