"""Comprehensive unit tests for Stage 4 `.pmpatch` reversible stash & selective restore."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from puremem.cleaner import PersistentPurifier, _get_state_entry
from puremem.gui import PurememMainWindow
from puremem.models import CleanOptions, RestoreOptions
from puremem.pickle_ir import (
    GlobalRef,
    PickleObject,
    Py2Bytes,
    Py2Unicode,
    as_str,
    load_persistent_ir,
    save_persistent_ir,
)
from puremem.profiles import ProfileRegistry
from puremem.stash import (
    TIER_EPHEMERAL,
    TIER_OPTIONAL_STATE,
    TIER_RECOMMENDED,
    inspect_stash_package,
    restore_from_stash,
)

from tests.fixtures import get_sample_files

SAMPLE_PERSISTENT, SAMPLE_MCAL = get_sample_files()


class TestPmpatchStashAndRestore(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def _build_multi_mod_polluted_save(self, tmp: Path) -> tuple[Path, Path]:
        """Inject Extra Plus + MAICA + custom background + ephemeral queue + MCAL event."""
        ir = load_persistent_ir(SAMPLE_PERSISTENT)
        state = ir.state

        # L1 & L2 Extra Plus
        state[Py2Bytes(b"_extraplus_cafe_visits")] = 17
        state[Py2Bytes(b"_extraplus_session_obj")] = PickleObject(
            "newobj", GlobalRef("store", "ExtraPlusCafeSession"), ()
        )
        ev_db = _get_state_entry(state, "event_database")[1]
        ev_db.dict_items[Py2Unicode("extraplus_cafe_date")] = (Py2Unicode("extraplus_cafe_date"), 3)

        # L1 MAICA
        state[Py2Bytes(b"maica_setting_dict")] = {Py2Unicode("model"): Py2Unicode("maica-pro")}

        # L4 optional_state: custom background
        bg_k = _get_state_entry(state, "_mas_current_background")[0]
        state[bg_k] = Py2Unicode("extraplus_cafe_room")

        # L4 ephemeral: dangling event_list item
        ev_list = _get_state_entry(state, "event_list")[1]
        ev_list.list_items.append((Py2Unicode("extraplus_cafe_date"), True, None))

        # L5 native event conditional referencing Extra Plus
        sample_native_k = next(
            k for k, v in ev_db.dict_items.items() if isinstance(v, tuple) and len(v) > 8 and as_str(k) == "monika_players_control"
        )
        orig_tup = list(ev_db.dict_items[sample_native_k])
        orig_tup[7] = Py2Unicode("persistent._extraplus_cafe_visits > 0")
        ev_db.dict_items[sample_native_k] = tuple(orig_tup)

        dirty_p = tmp / "dirty_persistent"
        save_persistent_ir(ir, dirty_p)

        mcal = json.loads(SAMPLE_MCAL.read_text(encoding="utf-8"))
        mcal.setdefault("10", {}).setdefault("31", {})["extraplus_cafe_anniversary"] = {"custom": True}
        dirty_m = tmp / "dirty.mcal"
        dirty_m.write_text(json.dumps(mcal), encoding="utf-8")
        return dirty_p, dirty_m

    def test_clean_stash_progress_and_selective_restore_closure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            dirty_p, dirty_m = self._build_multi_mod_polluted_save(tmp)
            clean_p = tmp / "clean_persistent"
            clean_m = tmp / "clean.mcal"
            stash_p = tmp / "detached.pmpatch"

            prof = ProfileRegistry().resolve(
                "mas-0.12.20", overlay_ids=["mas-chinese-patch", "mas-official-spritepacks"]
            )
            purifier = PersistentPurifier(prof)
            res = purifier.clean(
                dirty_p,
                clean_p,
                mcal_path=dirty_m,
                output_mcal_path=clean_m,
                options=CleanOptions(stash_output_path=str(stash_p)),
            )
            self.assertTrue(stash_p.exists())
            self.assertGreater(res.stashed_count, 0)

            # Fast read-only inspect
            manifest = inspect_stash_package(stash_p)
            self.assertTrue(manifest.has_mcal)
            tiers = manifest.count_by_tier()
            self.assertGreater(tiers[TIER_RECOMMENDED], 0)
            self.assertGreater(tiers[TIER_OPTIONAL_STATE], 0)
            self.assertGreater(tiers[TIER_EPHEMERAL], 0)

            # Simulate vanilla gameplay progression on clean_p:
            # modify playername & _mas_affection_data (latest progress must NOT be overwritten!)
            progressed_ir = load_persistent_ir(clean_p)
            pn_k = _get_state_entry(progressed_ir.state, "playername")[0]
            progressed_ir.state[pn_k] = Py2Unicode("LatestVanillaPlayer")
            aff_k = _get_state_entry(progressed_ir.state, "_mas_affection_data")[0]
            latest_aff_marker = Py2Bytes(b"LATEST_AFFECTION_MARKER_999")
            progressed_ir.state[aff_k] = latest_aff_marker
            progressed_p = tmp / "progressed_persistent"
            save_persistent_ir(progressed_ir, progressed_p)

            # Selectively restore ONLY Extra Plus (default: recommended tier only, keep-target)
            restored_p = tmp / "restored_persistent"
            restored_m = tmp / "restored.mcal"
            rres = restore_from_stash(
                progressed_p,
                stash_p,
                restored_p,
                mcal_path=clean_m,
                output_mcal_path=restored_m,
                options=RestoreOptions(groups={"Extra Plus"}),
            )
            self.assertTrue(restored_p.exists())
            self.assertTrue(restored_m.exists())
            self.assertGreaterEqual(len(rres.restored_items), 4)

            final_ir = load_persistent_ir(restored_p)
            # 1. Latest vanilla progress untouched!
            self.assertEqual(as_str(_get_state_entry(final_ir.state, "playername")[1]), "LatestVanillaPlayer")
            self.assertEqual(_get_state_entry(final_ir.state, "_mas_affection_data")[1], latest_aff_marker)
            # 2. Extra Plus progress & L2 object & DB entry & L5 conditional restored 100%!
            self.assertEqual(_get_state_entry(final_ir.state, "_extraplus_cafe_visits")[1], 17)
            self.assertIsNotNone(_get_state_entry(final_ir.state, "_extraplus_session_obj"))
            ev_db = _get_state_entry(final_ir.state, "event_database")[1]
            self.assertIn(Py2Unicode("extraplus_cafe_date"), ev_db.dict_items)
            ctrl_tup = ev_db.dict_items[Py2Unicode("monika_players_control")]
            self.assertEqual(as_str(ctrl_tup[7]), "persistent._extraplus_cafe_visits > 0")
            # 3. Unselected MAICA stays absent!
            self.assertIsNone(_get_state_entry(final_ir.state, "maica_setting_dict"))
            # 4. optional_state (custom room) and ephemeral (event_list) NOT restored by default!
            self.assertEqual(as_str(_get_state_entry(final_ir.state, "_mas_current_background")[1]), "spaceroom")
            ev_list = _get_state_entry(final_ir.state, "event_list")[1]
            self.assertFalse(any("extraplus_cafe_date" in repr(x) for x in ev_list.list_items))
            # 5. MCAL event restored!
            final_mcal = json.loads(restored_m.read_text(encoding="utf-8"))
            self.assertIn("extraplus_cafe_anniversary", final_mcal["10"]["31"])

    def test_conflict_policy_keep_target_vs_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            dirty_p, _ = self._build_multi_mod_polluted_save(tmp)
            clean_p = tmp / "clean_p"
            stash_p = tmp / "detached.pmpatch"

            prof = ProfileRegistry().resolve(
                "mas-0.12.20", overlay_ids=["mas-chinese-patch", "mas-official-spritepacks"]
            )
            PersistentPurifier(prof).clean(
                dirty_p, clean_p, options=CleanOptions(stash_output_path=str(stash_p))
            )

            # Target already has _extraplus_cafe_visits = 99
            target_ir = load_persistent_ir(clean_p)
            target_ir.state[Py2Bytes(b"_extraplus_cafe_visits")] = 99
            target_p = tmp / "target_p"
            save_persistent_ir(target_ir, target_p)

            # keep-target keeps 99
            out_keep = tmp / "out_keep"
            restore_from_stash(
                target_p,
                stash_p,
                out_keep,
                options=RestoreOptions(groups={"Extra Plus"}, conflict_policy="keep-target"),
            )
            self.assertEqual(_get_state_entry(load_persistent_ir(out_keep).state, "_extraplus_cafe_visits")[1], 99)

            # overwrite replaces with 17
            out_over = tmp / "out_over"
            restore_from_stash(
                target_p,
                stash_p,
                out_over,
                options=RestoreOptions(groups={"Extra Plus"}, conflict_policy="overwrite"),
            )
            self.assertEqual(_get_state_entry(load_persistent_ir(out_over).state, "_extraplus_cafe_visits")[1], 17)

    def test_gui_auto_stash_and_restore_tab_flow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            dirty_p, _ = self._build_multi_mod_polluted_save(tmp)
            clean_p = tmp / "clean_p"
            restored_p = tmp / "restored_p"

            win = PurememMainWindow(
                initial_persistent=str(dirty_p),
                initial_output=str(clean_p),
                initial_target="mas-0.12.20",
                locale_code="en_US",
            )
            try:
                win._overlay_checks["mas-chinese-patch"].setChecked(True)
                win._overlay_checks["mas-official-spritepacks"].setChecked(True)
                self.assertTrue(win.chk_auto_stash.isChecked())
                res = win.run_clean()
                self.assertIsNotNone(res)
                self.assertIsNotNone(res.stash_output_path)
                self.assertTrue(Path(res.stash_output_path).exists())
                # Auto-filled on Restore tab!
                self.assertEqual(win.edit_restore_stash.text(), res.stash_output_path)

                win.edit_restore_p.setText(str(clean_p))
                win.edit_restore_out.setText(str(restored_p))
                manifest = win.run_load_stash()
                self.assertIsNotNone(manifest)
                self.assertGreater(win.restore_table.rowCount(), 0)

                rres = win.run_restore()
                self.assertIsNotNone(rres)
                self.assertTrue(restored_p.exists())
                self.assertEqual(
                    _get_state_entry(load_persistent_ir(restored_p).state, "_extraplus_cafe_visits")[1],
                    17,
                )
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
