"""Unit tests for cross-engine IR transpilation (Ren'Py 6.99 / Py2 <-> Ren'Py 8 / Py3)
and the mas-mobile-0.13.0 target profile.
"""

from __future__ import annotations

import base64
import json
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from puremem.cleaner import PersistentPurifier
from puremem.engine_compat import (
    ENGINE_RENPY6_PY2,
    ENGINE_RENPY8_PY3,
    decode_affection_v1_value,
    decode_affection_v2_value,
    detect_ir_engine,
    downgrade_affection_v2_to_v1,
    needs_affection_v1_to_v2_sync,
    needs_affection_v2_to_v1_downgrade,
    sync_affection_v1_to_v2,
    transpile_ir,
)
from puremem.extractor import extract_profile_dict, scan_mas_apk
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


def _make_codec_bytes(raw: bytes) -> PickleObject:
    return PickleObject(
        kind="reduce",
        callable_ref=GlobalRef("_codecs", "encode"),
        args=(Py2Unicode(raw.decode("latin1")), Py2Unicode("latin1")),
    )


def _make_synthetic_mobile_ir() -> PickleObject:
    """Build a minimal synthetic Ren'Py 8.2.3 / MAS Mobile 0.13.0 Persistent IR."""
    dt_obj = PickleObject(
        kind="reduce",
        callable_ref=GlobalRef("datetime", "datetime"),
        args=(_make_codec_bytes(b"\x07\xea\x0c\x08\x14\x31\x1c\x01\x26\x25"),),
    )
    date_obj = PickleObject(
        kind="reduce",
        callable_ref=GlobalRef("datetime", "date"),
        args=(_make_codec_bytes(b"\x07\xea\x0c\x08"),),
    )
    aff_raw = base64.b64encode(b"40770fe9bac8f2e0" + b"0" * 96)
    deque_obj = PickleObject(
        kind="reduce",
        callable_ref=GlobalRef("collections", "deque"),
        args=((), 50),
        list_items=[(date_obj, _make_codec_bytes(aff_raw))],
    )
    ev_db = PickleObject(
        kind="newobj",
        callable_ref=GlobalRef("renpy.revertable", "RevertableDict"),
        args=(),
        dict_items={
            Py2Unicode("monika_players_control"): (Py2Unicode("monika_players_control"), dt_obj),
            Py2Unicode("dev_android_notifications"): (Py2Unicode("dev_android_notifications"), None),
        },
    )
    sessions = PickleObject(
        kind="newobj",
        callable_ref=GlobalRef("renpy.revertable", "RevertableDict"),
        args=(),
        dict_items={Py2Unicode("first_session"): dt_obj},
    )
    prefs = PickleObject(
        kind="newobj",
        callable_ref=GlobalRef("renpy.preferences", "Preferences"),
        args=(),
        state={
            Py2Unicode("__version__"): 48,
            Py2Unicode("renderer"): Py2Unicode("auto"),
            Py2Unicode("language"): None,
            Py2Unicode("gl_npot"): True,
            Py2Unicode("high_contrast"): False,
            Py2Unicode("web_cache_preload"): False,
        },
    )
    root = PickleObject(
        kind="newobj",
        callable_ref=GlobalRef("renpy.persistent", "Persistent"),
        args=(),
        state={
            Py2Unicode("version_number"): Py2Unicode("0.13.0"),
            Py2Unicode("playername"): Py2Unicode("Player"),
            Py2Unicode("mcname"): Py2Unicode("Player"),
            Py2Unicode("_mas_affection_version"): 2,
            Py2Unicode("_mas_affection_data"): _make_codec_bytes(aff_raw),
            Py2Unicode("_mas_affection_backups"): deque_obj,
            Py2Unicode("event_database"): ev_db,
            Py2Unicode("sessions"): sessions,
            Py2Unicode("_preferences"): prefs,
            Py2Unicode("mas_android_notif_enabled"): True,
            Py2Unicode("_gl2"): True,
            Py2Unicode("_changed"): {
                Py2Unicode("version_number"): 1,
                Py2Unicode("mas_android_notif_enabled"): 1,
            },
        },
    )
    return root


def _make_synthetic_pc_ir() -> PickleObject:
    """Build a minimal synthetic Ren'Py 6.99 / PC MAS 0.12.20 Persistent IR."""
    dt_obj = PickleObject(
        kind="reduce",
        callable_ref=GlobalRef("datetime", "datetime"),
        args=(Py2Bytes(b"\x07\xea\x0c\x08\x14\x31\x1c\x01\x26\x25"),),
    )
    date_obj = PickleObject(
        kind="reduce",
        callable_ref=GlobalRef("datetime", "date"),
        args=(Py2Bytes(b"\x07\xea\x0c\x08"),),
    )
    aff_raw = base64.b64encode(b"40771109a9e4f4c6" + b"0" * 96)
    deque_obj = PickleObject(
        kind="reduce",
        callable_ref=GlobalRef("collections", "deque"),
        args=([(date_obj, Py2Bytes(aff_raw))], 50),
    )
    dock_log = PickleObject(
        kind="newobj",
        callable_ref=GlobalRef("renpy.python", "RevertableList"),
        args=(),
        state={},
        list_items=[(dt_obj, Py2Bytes(b"7878964a7057c99f933e90c90bb2d450"))],
        build_before_items=False,
    )
    prefs = PickleObject(
        kind="newobj",
        callable_ref=GlobalRef("renpy.preferences", "Preferences"),
        args=(),
        state={
            Py2Bytes(b"__version__"): 18,
            Py2Bytes(b"renderer"): Py2Bytes(b"auto"),
            Py2Bytes(b"desktop_rollback_side"): Py2Bytes(b"disable"),
            Py2Bytes(b"language"): None,
        },
    )
    root = PickleObject(
        kind="newobj",
        callable_ref=GlobalRef("renpy.persistent", "Persistent"),
        args=(),
        state={
            Py2Bytes(b"version_number"): Py2Unicode("0.12.20"),
            Py2Bytes(b"playername"): Py2Unicode("Player"),
            Py2Bytes(b"mcname"): Py2Bytes(b"Player"),
            Py2Bytes(b"_mas_affection_version"): 2,
            Py2Bytes(b"_mas_affection_data"): Py2Bytes(aff_raw),
            Py2Bytes(b"_mas_affection_backups"): deque_obj,
            Py2Bytes(b"_mas_dockstat_checkin_log"): dock_log,
            Py2Bytes(b"_preferences"): prefs,
            Py2Bytes(b"_changed"): {Py2Bytes(b"version_number"): 1},
        },
    )
    return root


class TestEngineCompat(unittest.TestCase):
    def test_detect_engine_and_mobile_profile_resolution(self) -> None:
        self.assertEqual(detect_ir_engine(_make_synthetic_mobile_ir()), ENGINE_RENPY8_PY3)
        self.assertEqual(detect_ir_engine(_make_synthetic_pc_ir()), ENGINE_RENPY6_PY2)

        reg = ProfileRegistry()
        pc_p = reg.resolve("mas-0.12.20")
        mob_p = reg.resolve("mas-mobile-0.13.0")
        self.assertEqual(pc_p.target_engine, ENGINE_RENPY6_PY2)
        self.assertEqual(mob_p.target_engine, ENGINE_RENPY8_PY3)
        self.assertGreater(len(mob_p.top_level_keys), len(pc_p.top_level_keys))
        self.assertIn("mas_android_notif_enabled", mob_p.top_level_keys)
        self.assertIn("dev_android_notifications", mob_p.databases["event_database"])

    def test_transpile_mobile_py3_to_pc_py2(self) -> None:
        mob_ir = _make_synthetic_mobile_ir()
        pc_ir, actions = transpile_ir(mob_ir, ENGINE_RENPY6_PY2, target_mas_version="0.12.20")
        self.assertEqual(detect_ir_engine(pc_ir), ENGINE_RENPY6_PY2)
        self.assertTrue(actions)

        # Attribute dict keys are Py2Bytes
        self.assertTrue(all(isinstance(k, Py2Bytes) for k in pc_ir.state.keys()))
        # Version downgraded to 0.12.20
        self.assertEqual(as_str(pc_ir.state[Py2Bytes(b"version_number")]), "0.12.20")
        # _mas_affection_data unwrapped to raw Py2Bytes
        self.assertIsInstance(pc_ir.state[Py2Bytes(b"_mas_affection_data")], Py2Bytes)
        # RevertableDict remapped to renpy.python and given empty state dict for Ren'Py 6.99
        ev_db = pc_ir.state[Py2Bytes(b"event_database")]
        self.assertEqual(ev_db.callable_ref, GlobalRef("renpy.python", "RevertableDict"))
        self.assertTrue(ev_db.has_state)
        self.assertEqual(ev_db.state, {})
        # Preferences trimmed to Ren'Py 6 keys and __version__ downgraded to 18
        prefs = pc_ir.state[Py2Bytes(b"_preferences")]
        self.assertEqual(prefs.state[Py2Bytes(b"__version__")], 18)
        self.assertNotIn(Py2Bytes(b"gl_npot"), prefs.state)
        self.assertNotIn(Py2Bytes(b"high_contrast"), prefs.state)
        # Deque backup unwrapped
        baks = pc_ir.state[Py2Bytes(b"_mas_affection_backups")]
        self.assertIsInstance(baks.list_items[0][0].args[0], Py2Bytes)
        self.assertIsInstance(baks.list_items[0][1], Py2Bytes)

    def test_transpile_pc_py2_to_mobile_py3_preserves_strings_vs_binary(self) -> None:
        pc_ir = _make_synthetic_pc_ir()
        mob_ir, actions = transpile_ir(pc_ir, ENGINE_RENPY8_PY3, target_mas_version="0.13.0")
        self.assertEqual(detect_ir_engine(mob_ir), ENGINE_RENPY8_PY3)
        self.assertTrue(actions)

        # Attribute dict keys are Py2Unicode
        self.assertTrue(all(isinstance(k, Py2Unicode) for k in mob_ir.state.keys()))
        # Forward upgrade keeps version_number='0.12.20' so mobile runs its own upgrade hooks
        self.assertEqual(as_str(mob_ir.state[Py2Unicode("version_number")]), "0.12.20")
        # Text Py2Bytes (mcname, preferences.renderer, dockstat hex digest) decode to Py2Unicode, NOT _codecs.encode
        self.assertEqual(mob_ir.state[Py2Unicode("mcname")], Py2Unicode("Player"))
        prefs = mob_ir.state[Py2Unicode("_preferences")]
        self.assertEqual(prefs.state[Py2Unicode("renderer")], Py2Unicode("auto"))
        self.assertEqual(prefs.state[Py2Unicode("desktop_rollback_side")], Py2Unicode("disable"))
        dock = mob_ir.state[Py2Unicode("_mas_dockstat_checkin_log")]
        self.assertEqual(dock.callable_ref, GlobalRef("renpy.revertable", "RevertableList"))
        self.assertIsInstance(dock.list_items[0][0].args[0], PickleObject)
        self.assertEqual(dock.list_items[0][0].args[0].callable_ref, GlobalRef("_codecs", "encode"))
        self.assertEqual(dock.list_items[0][1], Py2Unicode("7878964a7057c99f933e90c90bb2d450"))
        # Binary payloads (_mas_affection_data and _mas_affection_backups) are wrapped with _codecs.encode
        aff = mob_ir.state[Py2Unicode("_mas_affection_data")]
        self.assertIsInstance(aff, PickleObject)
        self.assertEqual(aff.callable_ref, GlobalRef("_codecs", "encode"))
        baks = mob_ir.state[Py2Unicode("_mas_affection_backups")]
        self.assertEqual(baks.args[0][0][1].callable_ref, GlobalRef("_codecs", "encode"))

    def test_end_to_end_clean_bidirectional_cross_engine(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mob_in = Path(td) / "mobile_in"
            pc_out = Path(td) / "pc_out"
            mob_roundtrip = Path(td) / "mob_roundtrip"
            save_persistent_ir(_make_synthetic_mobile_ir(), mob_in)

            # Mobile 0.13.0 -> PC 0.12.20
            reg = ProfileRegistry()
            pc_purifier = PersistentPurifier(reg.resolve("mas-0.12.20"))
            mob_purifier = PersistentPurifier(reg.resolve("mas-mobile-0.13.0"))

            res_down = pc_purifier.clean(mob_in, pc_out, options=CleanOptions())
            self.assertEqual(len(res_down.applied_findings), 4)  # engine + mas_android_notif_enabled + _gl2 + dev_android_notifications
            self.assertTrue(any("renpy6_py2" in t for t in res_down.executed_transforms))
            _, post_pc = pc_purifier.scan(pc_out)
            self.assertEqual(len(post_pc.findings), 0)
            self.assertEqual(detect_ir_engine(load_persistent_ir(pc_out)), ENGINE_RENPY6_PY2)

            # PC 0.12.20 -> Mobile 0.13.0
            res_up = mob_purifier.clean(pc_out, mob_roundtrip, options=CleanOptions())
            self.assertEqual(len(res_up.applied_findings), 1)  # engine transform
            self.assertTrue(any("renpy8_py3" in t for t in res_up.executed_transforms))
            _, post_mob = mob_purifier.scan(mob_roundtrip)
            self.assertEqual(len(post_mob.findings), 0)
            self.assertEqual(detect_ir_engine(load_persistent_ir(mob_roundtrip)), ENGINE_RENPY8_PY3)

    def test_affection_v2_to_v1_downgrade_for_legacy_mas(self) -> None:
        mob_ir = _make_synthetic_mobile_ir()
        val = decode_affection_v2_value(mob_ir.state)
        self.assertIsNotNone(val)
        self.assertAlmostEqual(val, 368.9945628976402, places=6)
        self.assertTrue(needs_affection_v2_to_v1_downgrade(mob_ir.state, "0.12.5"))
        self.assertFalse(needs_affection_v2_to_v1_downgrade(mob_ir.state, "0.12.20"))

        note = downgrade_affection_v2_to_v1(mob_ir.state)
        self.assertIsNotNone(note)
        self.assertIn("368.99", note)
        self.assertFalse(needs_affection_v2_to_v1_downgrade(mob_ir.state, "0.12.5"))
        aff_v1 = mob_ir.state[Py2Bytes(b"_mas_affection")]
        self.assertEqual(aff_v1.callable_ref, GlobalRef("renpy.python", "RevertableDict"))
        self.assertAlmostEqual(aff_v1.dict_items[Py2Unicode("affection")], 368.9945628976402, places=6)
        self.assertAlmostEqual(mob_ir.state[Py2Bytes(b"_mas_aff_backup")], 368.9945628976402, places=6)

    def test_automated_apk_and_reference_profile_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            apk_path = Path(td) / "mock_mobile.apk"
            ref_path = Path(td) / "ref_persistent"
            save_persistent_ir(_make_synthetic_mobile_ir(), ref_path)

            # Build a minimal synthetic APK with x-prefixed .rpyc, spritepack JSON, and false-positive tokens
            rpyc_ast = [
                Py2Unicode("persistent.mas_custom_mobile_flag = True"),
                Py2Unicode("persistent.save(); persistent.bak; persistent.Persistent"),
                Py2Unicode('eventlabel="monika_mobile_exclusive_ev"'),
            ]
            compressed = zlib.compress(encode_pickle(rpyc_ast))
            header = b"RENPY RPC2"
            table = struct.pack("<III", 1, len(header) + 24, len(compressed)) + struct.pack("<III", 0, 0, 0)
            rpyc_bytes = header + table + compressed

            with zipfile.ZipFile(apk_path, "w") as zf:
                zf.writestr("assets/x-game/x-mobile_feat.rpyc", rpyc_bytes)
                zf.writestr(
                    "assets/x-game/x-mod_assets/x-monika/x-j/x-mobile_hat.json",
                    json.dumps({"name": "mobile_hat_acs", "type": 0, "giftname": "mobilehat"}),
                )

            scan_res = scan_mas_apk(apk_path)
            self.assertIn("mas_custom_mobile_flag", scan_res["top_level_keys"])
            # False positives must be filtered automatically
            self.assertNotIn("save", scan_res["top_level_keys"])
            self.assertNotIn("bak", scan_res["top_level_keys"])
            self.assertNotIn("Persistent", scan_res["top_level_keys"])
            self.assertIn("mobile_hat_acs", scan_res["databases"]["_mas_selspr_acs_db"])

            doc = extract_profile_dict(
                "mock-mobile-0.13",
                extends="mas-0.12.20",
                exclude_overlays=["mas-chinese-patch"],
                apk_path=apk_path,
                reference_persistent=ref_path,
            )
            self.assertEqual(doc["target_engine"], ENGINE_RENPY8_PY3)
            self.assertEqual(doc["mas_version"], "0.13.0")
            self.assertIn("mas_custom_mobile_flag", doc["top_level_keys_add"])
            self.assertIn("mas_android_notif_enabled", doc["top_level_keys_add"])
            self.assertIn("monika_mobile_exclusive_ev", doc["databases_add"]["event_database"])

    def test_builtin_android_profiles_resolve(self) -> None:
        reg = ProfileRegistry()
        cn = reg.resolve("mas-mobile-cn801250")
        self.assertEqual(cn.mas_version, "0.12.5")
        self.assertEqual(cn.target_engine, ENGINE_RENPY6_PY2)
        self.assertTrue(cn.is_allowed_top_key("edge_mobilequit"))

        p225 = reg.resolve("mas-mobile-p2.2.5a3")
        self.assertEqual(p225.mas_version, "0.12.15")
        self.assertEqual(p225.target_engine, ENGINE_RENPY6_PY2)
        self.assertTrue(p225.is_allowed_top_key("submods_dp_CloudBackup"))

    def test_affection_v1_to_v2_stale_blob_sync_on_upgrade(self) -> None:
        pc_ir = _make_synthetic_pc_ir()
        # Simulate a save downgraded to 0.12.5 and then played there (v1 becomes 420.5, v2 stays stale 368.99)
        pc_ir.state[Py2Bytes(b"version_number")] = Py2Unicode("0.12.5")
        downgrade_affection_v2_to_v1(pc_ir.state)
        self.assertFalse(needs_affection_v1_to_v2_sync(pc_ir.state, "0.12.5", "0.12.20"))

        pc_ir.state[Py2Bytes(b"_mas_affection")].dict_items[Py2Unicode("affection")] = 420.5
        pc_ir.state[Py2Bytes(b"_mas_aff_backup")] = 420.5
        self.assertAlmostEqual(decode_affection_v1_value(pc_ir.state), 420.5, places=6)
        self.assertTrue(needs_affection_v1_to_v2_sync(pc_ir.state, "0.12.5", "0.12.20"))
        self.assertTrue(needs_affection_v1_to_v2_sync(pc_ir.state, "0.12.5", "0.13.0"))
        self.assertFalse(needs_affection_v1_to_v2_sync(pc_ir.state, "0.12.5", "0.12.5"))

        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "legacy_played"
            dst = Path(td) / "upgraded_pc"
            save_persistent_ir(pc_ir, src)

            purifier = PersistentPurifier(ProfileRegistry().resolve("mas-0.12.20"))
            res = purifier.clean(src, dst, options=CleanOptions())
            self.assertTrue(any("420.50" in note for note in res.executed_transforms))

            out_ir = load_persistent_ir(dst)
            self.assertNotIn(Py2Bytes(b"_mas_affection_data"), out_ir.state)
            self.assertNotIn(Py2Bytes(b"_mas_affection_backups"), out_ir.state)
            self.assertEqual(out_ir.state.get(Py2Bytes(b"_mas_affection_version")), 1)
            self.assertAlmostEqual(decode_affection_v1_value(out_ir.state), 420.5, places=6)

    def test_p_edition_225_preserves_newer_v2_affection_over_stale_v1(self) -> None:
        pc_ir = _make_synthetic_pc_ir()
        downgrade_affection_v2_to_v1(pc_ir.state)
        # P-Edition 2.2.5a3 keeps "0.12.5-P2.2.5a3-Sion" version string while running MAS 0.12.15 (v2 affection)
        pc_ir.state[Py2Bytes(b"version_number")] = Py2Unicode("0.12.5-P2.2.5a3-Sion")
        pc_ir.state[Py2Bytes(b"_mas_affection")].dict_items[Py2Unicode("affection")] = 300.0
        pc_ir.state[Py2Bytes(b"_changed")][Py2Bytes(b"_mas_affection")] = 1000.0
        pc_ir.state[Py2Bytes(b"_changed")][Py2Bytes(b"_mas_affection_data")] = 2000.0
        self.assertFalse(needs_affection_v1_to_v2_sync(pc_ir.state, "0.12.5-P2.2.5a3-Sion", "0.13.0"))
        self.assertFalse(needs_affection_v1_to_v2_sync(pc_ir.state, "0.12.5", "0.13.0"))

    def test_protocol_4_5_decode_and_downgrade_profiles_resolve(self) -> None:
        import pickle
        from puremem.engine_compat import clear_stale_affection_v1_for_v2_target
        from puremem.pickle_ir import decode_pickle, encode_pickle

        sample = {
            "name": "Player",
            "raw": b"\x00\xffbinary",
            "tags": {"r8_alpha", "r8_beta"},
            "frozen": frozenset(["x", "y"]),
            "nums": [1, 2, (3, 4)],
        }
        for proto in (3, 4, 5):
            ir = decode_pickle(pickle.dumps(sample, protocol=proto))
            p2_bytes = encode_pickle(ir)
            self.assertEqual(p2_bytes[:2], b"\x80\x02")
            roundtripped = pickle.loads(p2_bytes, encoding="latin1")
            self.assertEqual(roundtripped["name"], "Player")
            self.assertEqual(roundtripped["tags"], {"r8_alpha", "r8_beta"})
            self.assertEqual(roundtripped["frozen"], frozenset(["x", "y"]))

        reg = ProfileRegistry()
        p15 = reg.resolve("mas-0.12.15")
        p10 = reg.resolve("mas-0.12.10")
        self.assertEqual(p15.mas_version, "0.12.15")
        self.assertEqual(p10.mas_version, "0.12.10")
        self.assertFalse(p10.is_allowed_top_key("_mas_pm_snitched_on_chibika"))

        pc_ir = _make_synthetic_pc_ir()
        downgrade_affection_v2_to_v1(pc_ir.state)
        pc_ir.state[Py2Bytes(b"_mas_affection")].dict_items[Py2Unicode("affection")] = 300.0
        note = clear_stale_affection_v1_for_v2_target(pc_ir.state, "0.12.5-P2.2.5a3-Sion", "0.13.0")
        self.assertIsNotNone(note)
        self.assertIsNone(pc_ir.state[Py2Bytes(b"_mas_affection")])


if __name__ == "__main__":
    unittest.main()
