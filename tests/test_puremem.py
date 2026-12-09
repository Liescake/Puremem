"""Tests for puremem Protocol 2 IR codec, error handling, atomic write, and MAS purification engine."""

from __future__ import annotations

import json
import pickletools
import tempfile
import unittest
import zlib
from pathlib import Path

from puremem.cleaner import PersistentPurifier, _find_foreign_globals, _get_state_entry
from puremem.models import CleanOptions
from puremem.pickle_ir import (
    GlobalRef,
    InvalidPersistentError,
    PickleObject,
    Py2Bytes,
    Py2Unicode,
    as_str,
    decode_pickle,
    encode_pickle,
    load_persistent_ir,
    save_persistent_ir,
)
from puremem.profiles import ProfileRegistry
from tests.fixtures import get_sample_files

SAMPLE_PERSISTENT, SAMPLE_MCAL = get_sample_files()


def _ir_diff(a, b, path="root", seen=None):
    if seen is None:
        seen = set()
    if type(a) is not type(b):
        return f"{path}: type {type(a)} != {type(b)}"
    if isinstance(a, (int, float, bool, type(None), Py2Bytes, Py2Unicode, GlobalRef)):
        return None if a == b else f"{path}: {a!r} != {b!r}"
    pair = (id(a), id(b))
    if pair in seen:
        return None
    seen.add(pair)
    if isinstance(a, (list, tuple)):
        if len(a) != len(b):
            return f"{path}: len {len(a)} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            d = _ir_diff(x, y, f"{path}[{i}]", seen)
            if d:
                return d
        return None
    if isinstance(a, dict):
        if len(a) != len(b):
            return f"{path}: dict len {len(a)} != {len(b)}"
        for i, ((k1, v1), (k2, v2)) in enumerate(zip(a.items(), b.items())):
            dk = _ir_diff(k1, k2, f"{path}.key[{i}]", seen)
            if dk:
                return dk
            dv = _ir_diff(v1, v2, f"{path}[{k1!r}]", seen)
            if dv:
                return dv
        return None
    if isinstance(a, PickleObject):
        if a.kind != b.kind:
            return f"{path}.kind"
        for attr in ("callable_ref", "args", "list_items", "dict_items"):
            d = _ir_diff(getattr(a, attr), getattr(b, attr), f"{path}.{attr}", seen)
            if d:
                return d
        if a.has_state != b.has_state:
            return f"{path}.has_state"
        if a.has_state:
            return _ir_diff(a.state, b.state, f"{path}.state", seen)
        return None
    return None


class TestPurememCore(unittest.TestCase):
    def test_lossless_roundtrip_and_lean_memo_on_real_sample(self):
        orig_z = SAMPLE_PERSISTENT.read_bytes()
        raw = zlib.decompress(orig_z)
        ir1 = decode_pickle(raw)
        enc = encode_pickle(ir1)
        ops = list(pickletools.genops(enc))
        self.assertGreater(len(ops), 1000)
        # F-9: Lean memo prevents output bloat
        self.assertLessEqual(len(zlib.compress(enc, 9)), len(orig_z))
        # Idempotent encoding
        ir2 = decode_pickle(enc)
        self.assertIsNone(_ir_diff(ir1, ir2))
        self.assertEqual(encode_pickle(ir2), enc)

    def test_domain_errors_on_corrupted_and_deep_payloads(self):
        # F-8: Non-pickle bytes (even if valid zlib) raise InvalidPersistentError
        with self.assertRaises(InvalidPersistentError):
            decode_pickle(b"not a pickle payload")
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad_persistent"
            bad.write_bytes(zlib.compress(b"hello world"))
            with self.assertRaises(InvalidPersistentError):
                load_persistent_ir(bad)

        # F-7: Deep nesting raises InvalidPersistentError instead of raw RecursionError
        deep: list = []
        cur = deep
        for _ in range(360):
            nxt: list = []
            cur.append(nxt)
            cur = nxt
        with self.assertRaises(InvalidPersistentError):
            encode_pickle(deep)

    def test_independent_pristine_save_passes_with_zero_findings(self):
        """F-1: Independent synthetic pristine 0.12.20 save (including lazy-init vanilla vars) yields 0 findings."""
        ev_db = PickleObject(
            "newobj",
            GlobalRef("renpy.python", "RevertableDict"),
            (),
            state={},
            dict_items={
                Py2Unicode("monika_foundation"): (Py2Unicode("monika_foundation"),),
                Py2Unicode("anni_9"): (Py2Unicode("anni_9"),),
                Py2Unicode("mas_fun_fact_chess"): (Py2Unicode("mas_fun_fact_chess"),),
            },
            build_before_items=False,
        )
        root = PickleObject(
            "newobj",
            GlobalRef("renpy.persistent", "Persistent"),
            (),
            state={
                Py2Bytes(b"version_number"): Py2Unicode("0.12.20"),
                Py2Bytes(b"playername"): Py2Unicode("IndependentTester"),
                Py2Bytes(b"_mas_coffee_cups_drank"): 5,  # lazy vanilla key discovered from .rpyc
                Py2Bytes(b"_mas_current_background"): Py2Unicode("spaceroom"),
                Py2Bytes(b"event_database"): ev_db,
                Py2Bytes(b"_changed"): {},
            },
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "pristine_0_12_20"
            save_persistent_ir(root, p)
            purifier = PersistentPurifier(ProfileRegistry().resolve("mas-0.12.20"))
            _, report = purifier.scan(p)
            self.assertTrue(report.is_clean, f"False positives on independent pristine save: {report.findings}")

    def test_clean_real_sample_with_official_spritepacks_overlay(self):
        prof = ProfileRegistry().resolve("mas-0.12.20", overlay_ids=["mas-official-spritepacks"])
        purifier = PersistentPurifier(prof)
        orig_ir = load_persistent_ir(SAMPLE_PERSISTENT)
        orig_aff = _get_state_entry(orig_ir.state, "_mas_affection_data")[1]
        orig_player = _get_state_entry(orig_ir.state, "playername")[1]

        with tempfile.TemporaryDirectory() as tmp:
            out_p = Path(tmp) / "persistent_clean"
            out_m = Path(tmp) / "db.mcal"
            res = purifier.clean(SAMPLE_PERSISTENT, out_p, mcal_path=SAMPLE_MCAL, output_mcal_path=out_m)

            self.assertEqual(len(res.applied_findings), 5)
            cleaned_ir, report2 = purifier.scan(out_p, mcal_path=out_m)
            self.assertTrue(report2.is_clean, f"Unexpected remaining findings: {report2.findings}")
            self.assertEqual(_get_state_entry(cleaned_ir.state, "_mas_affection_data")[1], orig_aff)
            self.assertEqual(_get_state_entry(cleaned_ir.state, "playername")[1], orig_player)

    def test_heavy_synthetic_pollution_and_f2_f5_fixes(self):
        """Verify L1-L5 + MCAL purification, F-2 conditional='False', and F-5 unified _changed sync."""
        ir = load_persistent_ir(SAMPLE_PERSISTENT)
        state = ir.state
        orig_aff = _get_state_entry(state, "_mas_affection_data")[1]
        changed = _get_state_entry(state, "_changed")[1]

        # L1: Submod top-level key + _changed entry
        state[Py2Bytes(b"_extraplus_cafe_visits")] = 12
        changed[Py2Bytes(b"_extraplus_cafe_visits")] = 1700000000.0

        # L2: Custom submod class object in top-level key & foreign function inside vanilla dict
        foreign_obj = PickleObject(
            "newobj",
            GlobalRef("store", "ExtraPlusCafeSession"),
            (),
            state={Py2Bytes(b"drinks"): 2},
        )
        state[Py2Bytes(b"_extraplus_session_obj")] = foreign_obj
        changed[Py2Bytes(b"_extraplus_session_obj")] = 1700000001.0

        ev_db = _get_state_entry(state, "event_database")[1]
        ev_db.dict_items[Py2Unicode("maica_custom_hook")] = GlobalRef("store", "maica_callback_fn")

        # L3: Non-vanilla entries
        ev_db.dict_items[Py2Unicode("extra_date_cafe")] = (Py2Unicode("extra_date_cafe"), Py2Unicode("Go to cafe"))
        bg_db = _get_state_entry(state, "_mas_background_MBGdata")[1]
        bg_db.dict_items[Py2Unicode("custom_cafe_room")] = [True]

        # L4: Active state pointing to submod assets
        bg_k = _get_state_entry(state, "_mas_current_background")[0]
        state[bg_k] = Py2Unicode("custom_cafe_room")
        topic_k = _get_state_entry(state, "current_monikatopic")[0]
        state[topic_k] = Py2Unicode("extra_date_cafe")
        ev_list = _get_state_entry(state, "event_list")[1]
        ev_list.list_items.append((Py2Unicode("extra_date_cafe"), False, None))
        acs_list = _get_state_entry(state, "_mas_acs_bbh_list")[1]
        acs_list.list_items.append(Py2Unicode("submod_cat_ears"))

        ms_k, ms_val = _get_state_entry(state, "_mas_previous_moni_state")
        ms_mut = list(ms_val)
        ms_mut[0] = Py2Unicode("submod_maid_dress")
        ms_mut[1] = Py2Unicode("submod_twintails_glow")
        state[ms_k] = tuple(ms_mut)

        # L5: Poisoned conditional inside a vanilla event
        found_k = next(k for k in ev_db.dict_items if as_str(k) == "monika_foundation")
        found_tup = list(ev_db.dict_items[found_k])
        found_tup[7] = Py2Unicode("persistent._extraplus_cafe_visits > 0")
        ev_db.dict_items[found_k] = tuple(found_tup)

        # Remove timestamps from _changed for L3/L4/L5 targets to assert F-5 touches them
        for kname in ("_mas_current_background", "_mas_previous_moni_state", "event_database", "_preferences"):
            ce = _get_state_entry(changed, kname)
            if ce:
                del changed[ce[0]]

        with tempfile.TemporaryDirectory() as tmp:
            dirty_p = Path(tmp) / "dirty_persistent"
            clean_p = Path(tmp) / "clean_persistent"
            dirty_m = Path(tmp) / "dirty_db.mcal"
            clean_m = Path(tmp) / "clean_db.mcal"

            save_persistent_ir(ir, dirty_p)
            mcal_data = json.loads(SAMPLE_MCAL.read_text(encoding="utf-8"))
            mcal_data["1"]["1"]["extraplus_cafe_anniversary"] = [1, 1]
            dirty_m.write_text(json.dumps(mcal_data), encoding="utf-8")

            prof = ProfileRegistry().resolve("mas-0.12.20", overlay_ids=["mas-official-spritepacks"])
            purifier = PersistentPurifier(prof)
            res = purifier.clean(dirty_p, clean_p, mcal_path=dirty_m, output_mcal_path=clean_m)

            layers_hit = {f.layer for f in res.applied_findings}
            self.assertEqual(layers_hit, {"L1", "L2", "L3", "L4", "L5", "MCAL"})

            cleaned_ir, report2 = purifier.scan(clean_p, mcal_path=clean_m)
            self.assertTrue(report2.is_clean, f"Remaining findings: {report2.findings}")

            foreign = _find_foreign_globals(cleaned_ir, prof)
            self.assertEqual(foreign, [])

            c_state = cleaned_ir.state
            c_changed = _get_state_entry(c_state, "_changed")[1]
            self.assertIsNone(_get_state_entry(c_state, "_extraplus_cafe_visits"))
            self.assertIsNone(_get_state_entry(c_changed, "_extraplus_cafe_visits"))
            self.assertEqual(as_str(_get_state_entry(c_state, "_mas_current_background")[1]), "spaceroom")

            # F-2: L5 conditional reset to 'False' (NOT None)
            c_ev_db = _get_state_entry(c_state, "event_database")[1].dict_items
            c_found = next(v for k, v in c_ev_db.items() if as_str(k) == "monika_foundation")
            self.assertEqual(as_str(c_found[7]), "False")

            # F-5: Mutated L3/L4/L5 keys have updated _changed timestamps
            for kname in ("_mas_current_background", "_mas_previous_moni_state", "event_database", "_preferences"):
                self.assertIsNotNone(_get_state_entry(c_changed, kname), f"_changed missing for {kname}")

            self.assertEqual(_get_state_entry(c_state, "_mas_affection_data")[1], orig_aff)
            c_mcal = json.loads(clean_m.read_text(encoding="utf-8"))
            self.assertNotIn("extraplus_cafe_anniversary", c_mcal["1"]["1"])
            self.assertIn("New years day", c_mcal["1"]["1"])


if __name__ == "__main__":
    unittest.main()
