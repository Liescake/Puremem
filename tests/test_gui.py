"""Automated offscreen tests for the localized PySide6 GUI frontend."""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from puremem.cleaner import PersistentPurifier
from puremem.gui import PurememMainWindow
from puremem.profiles import ProfileRegistry

from tests.fixtures import get_sample_files

SAMPLE_PERSISTENT, SAMPLE_MCAL = get_sample_files()
GUI_SOURCE = Path(__file__).resolve().parent.parent / "puremem" / "gui.py"


class TestPurememGUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_gui_source_contains_zero_hardcoded_chinese(self):
        """Verify gui.py has zero hardcoded CJK characters (all localized via locales/*.json)."""
        src = GUI_SOURCE.read_text(encoding="utf-8")
        cjk = re.findall(r"[\u4e00-\u9fff]+", src)
        self.assertEqual(cjk, [], f"Found hardcoded Chinese text in gui.py: {cjk}")

    def test_gui_live_locale_switching(self):
        win = PurememMainWindow(
            initial_persistent=str(SAMPLE_PERSISTENT),
            initial_mcal=str(SAMPLE_MCAL),
            locale_code="en_US",
        )
        try:
            self.assertEqual(win.current_locale, "en_US")
            self.assertEqual(win.btn_scan.text(), "Inspect")
            self.assertEqual(win.btn_clean.text(), "Export Clean Memory")

            win.set_locale("zh_CN")
            self.app.processEvents()
            self.assertEqual(win.current_locale, "zh_CN")
            self.assertEqual(win.btn_scan.text(), "开始检查")
            self.assertEqual(win.btn_clean.text(), "导出纯净记忆")
        finally:
            win.close()

    def test_gui_scan_dryrun_and_clean_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_p = Path(tmp) / "persistent_clean"
            out_m = Path(tmp) / "db.mcal"

            win = PurememMainWindow(
                initial_persistent=str(SAMPLE_PERSISTENT),
                initial_mcal=str(SAMPLE_MCAL),
                initial_output=str(out_p),
                initial_mcal_out=str(out_m),
                locale_code="en_US",
            )
            try:
                win._overlay_checks["mas-official-spritepacks"].setChecked(True)
                win.btn_scan.click()
                self.app.processEvents()

                self.assertIsNotNone(win.last_report)
                self.assertEqual(len(win.last_report.findings), 5)
                self.assertEqual(win.table.rowCount(), 5)
                self.assertIn("0.12.18", win.lbl_summary.text())

                win.chk_dry_run.setChecked(True)
                win.btn_clean.click()
                self.app.processEvents()
                self.assertFalse(out_p.exists())
                self.assertFalse(out_m.exists())

                win.chk_dry_run.setChecked(False)
                win.btn_clean.click()
                self.app.processEvents()
                self.assertTrue(out_p.exists())
                self.assertTrue(out_m.exists())

                prof = ProfileRegistry().resolve("mas-0.12.20", overlay_ids=["mas-official-spritepacks"])
                _, report2 = PersistentPurifier(prof).scan(out_p, mcal_path=out_m)
                self.assertTrue(report2.is_clean, f"Unexpected findings: {report2.findings}")
            finally:
                win.close()

    def test_gui_profile_and_overlay_controls(self):
        win = PurememMainWindow(
            initial_persistent=str(SAMPLE_PERSISTENT),
            initial_mcal=str(SAMPLE_MCAL),
            initial_target="mas-0.12.20",
            locale_code="en_US",
        )
        try:
            self.assertIn("mas-chinese-patch", win._overlay_checks)
            self.assertIn("mas-official-spritepacks", win._overlay_checks)
            win._overlay_checks["mas-official-spritepacks"].setChecked(True)
            win._overlay_checks["mas-chinese-patch"].setChecked(True)
            win.btn_scan.click()
            self.app.processEvents()
            self.assertIsNotNone(win.last_report)
            self.assertTrue(win.last_report.is_clean)

            win._overlay_checks["mas-chinese-patch"].setChecked(False)
            idx = win.combo_mode.findData("conservative")
            self.assertGreaterEqual(idx, 0)
            win.combo_mode.setCurrentIndex(idx)
            win.btn_scan.click()
            self.app.processEvents()
            self.assertEqual(win.last_report.mode, "conservative")
        finally:
            win.close()

    def test_gui_selective_submod_group_and_row_retention(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_p = Path(tmp) / "persistent_partial"
            win = PurememMainWindow(
                initial_persistent=str(SAMPLE_PERSISTENT),
                initial_mcal=str(SAMPLE_MCAL),
                initial_output=str(out_p),
                initial_target="mas-0.12.20",
                locale_code="en_US",
            )
            try:
                win._overlay_checks["mas-official-spritepacks"].setChecked(True)
                win.btn_scan.click()
                self.app.processEvents()

                self.assertIn("MAS Chinese Patch", win._submod_keep_checks)
                self.assertEqual(win.table.item(0, 0).text(), "Clean")

                win._submod_keep_checks["MAS Chinese Patch"].setChecked(True)
                self.app.processEvents()
                self.assertEqual(len(win.keep_finding_ids), 5)
                self.assertEqual(win.table.item(0, 0).text(), "Keep")

                win.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
                self.app.processEvents()
                self.assertEqual(len(win.keep_finding_ids), 4)
                self.assertFalse(win._submod_keep_checks["MAS Chinese Patch"].isChecked())

                res = win.run_clean()
                self.assertIsNotNone(res)
                self.assertEqual(len(res.applied_findings), 1)
                self.assertEqual(len(res.skipped_findings), 4)
                self.assertTrue(out_p.exists())
            finally:
                win.close()

    def test_gui_blocks_overwrite_same_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_p = Path(tmp) / "persistent"
            orig_bytes = SAMPLE_PERSISTENT.read_bytes()
            src_p.write_bytes(orig_bytes)

            win = PurememMainWindow(
                initial_persistent=str(src_p),
                initial_output=str(src_p),
                locale_code="en_US",
            )
            try:
                win.edit_out_p.setText(str(src_p))
                res = win.run_clean()
                self.assertIsNone(res)
                self.assertEqual(src_p.read_bytes(), orig_bytes)
            finally:
                win.close()

    def test_gui_extract_target_profile_from_apk_wizard(self) -> None:
        import zipfile

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            apk_path = td_path / "custom_mobile.apk"
            profiles_dir = td_path / "user_profiles"
            with zipfile.ZipFile(apk_path, "w") as zf:
                zf.writestr("assets/x-game/x-custom_feat.rpy", "default persistent.custom_mobile_opt = True\n")

            win = PurememMainWindow(profiles_dir=str(profiles_dir), locale_code="en_US")
            try:
                saved = win.extract_target_profile(
                    profile_id="mas-custom-apk",
                    name="Custom Mobile Test",
                    mas_version="0.12.5",
                    extends="mas-0.12.18",
                    target_engine="renpy6_py2",
                    apk_path=str(apk_path),
                )
                self.assertIsNotNone(saved)
                assert saved is not None
                self.assertTrue(saved.is_file())
                self.assertEqual(win.combo_target.currentData(), "mas-custom-apk")
                self.assertIn("mas-custom-apk", [win.combo_target.itemData(i) for i in range(win.combo_target.count())])

                # Also extract an Overlay from a submod directory and verify it auto-checks
                submod_dir = td_path / "demo_submod"
                submod_dir.mkdir()
                (submod_dir / "mod.rpy").write_text("default persistent.gui_overlay_flag = 1\n", encoding="utf-8")
                saved_ov = win.extract_target_profile(
                    profile_id="gui-demo-overlay",
                    kind="overlay",
                    name="Demo Submod Overlay",
                    extends="mas-0.12.20",
                    game_dir=str(submod_dir),
                )
                self.assertIsNotNone(saved_ov)
                assert saved_ov is not None
                self.assertTrue(saved_ov.is_file())
                self.assertIn("gui-demo-overlay", win._overlay_checks)
                self.assertTrue(win._overlay_checks["gui-demo-overlay"].isChecked())
            finally:
                win.close()

    def test_gui_outfit_preset_vs_spritepacks_cross_warning(self) -> None:
        """Yellow cross-warning triggers live when cleaning Spritepacks while keeping an outfit/preset submod."""
        from puremem.pickle_ir import Py2Bytes, Py2Unicode, load_persistent_ir, save_persistent_ir

        with tempfile.TemporaryDirectory() as td:
            src_p = Path(td) / "persistent_sc_sp"
            ir = load_persistent_ir(SAMPLE_PERSISTENT)
            # Inject Selector City (outfit preset submod) + third-party spritepack clothes
            ir.state[Py2Bytes(b"_mj_sc_saved_outfits")] = {"casual": "custom_dress_xyz"}
            ir.state[Py2Bytes(b"_mas_monika_clothes")] = Py2Unicode("custom_dress_xyz")
            save_persistent_ir(ir, src_p)

            win = PurememMainWindow(
                initial_persistent=str(src_p),
                initial_target="mas-0.12.20",
                locale_code="zh_CN",
            )
            try:
                win._overlay_checks["mas-official-spritepacks"].setChecked(True)
                win._overlay_checks["mas-chinese-patch"].setChecked(True)
                win.btn_scan.click()
                self.app.processEvents()

                self.assertIn("Selector City", win._submod_keep_checks)
                self.assertIn("Spritepacks", win._submod_keep_checks)
                # Both cleaned -> no cross-warning
                self.assertNotIn("装扮预设", win.lbl_warning.text())

                # Keep Selector City while still cleaning Spritepacks -> yellow cross-warning appears!
                win._submod_keep_checks["Selector City"].setChecked(True)
                self.app.processEvents()
                self.assertIn("Selector City", win.lbl_warning.text())
                self.assertIn("装扮预设", win.lbl_warning.text())

                # Live switch to en_US -> English warning renders
                win.set_locale("en_US")
                self.app.processEvents()
                self.assertIn("preset", win.lbl_warning.text().lower())
                self.assertIn("Selector City", win.lbl_warning.text())

                # Also keep Spritepacks -> cross-warning disappears
                win._submod_keep_checks["Spritepacks"].setChecked(True)
                self.app.processEvents()
                self.assertNotIn("preset", win.lbl_warning.text().lower())
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
