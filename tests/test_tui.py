"""Automated headless tests for the Textual TUI frontend."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from textual.widgets import Checkbox, DataTable, Input, Select

from puremem.cleaner import PersistentPurifier
from puremem.profiles import ProfileRegistry
from puremem.tui import PurememTUI

from tests.fixtures import get_sample_files

SAMPLE_PERSISTENT, SAMPLE_MCAL = get_sample_files()


class TestPurememTUI(unittest.TestCase):
    def test_tui_scan_dryrun_and_clean_flow(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                out_p = Path(tmp) / "persistent_clean"
                out_m = Path(tmp) / "db.mcal"
                app = PurememTUI(
                    initial_persistent=str(SAMPLE_PERSISTENT),
                    initial_mcal=str(SAMPLE_MCAL),
                    initial_output=str(out_p),
                    initial_mcal_out=str(out_m),
                )
                async with app.run_test(size=(120, 44)) as pilot:
                    app.query_one("#input-overlays", Input).value = "mas-official-spritepacks"
                    await pilot.pause()

                    await pilot.click("#btn-scan")
                    await pilot.pause()

                    self.assertIsNotNone(app.last_report)
                    self.assertEqual(len(app.last_report.findings), 5)
                    table = app.query_one("#findings-table", DataTable)
                    self.assertEqual(table.row_count, 5)

                    app.query_one("#chk-dry-run", Checkbox).value = True
                    await pilot.pause()
                    await pilot.click("#btn-clean")
                    await pilot.pause()
                    self.assertFalse(out_p.exists())
                    self.assertFalse(out_m.exists())

                    app.query_one("#chk-dry-run", Checkbox).value = False
                    await pilot.pause()
                    await pilot.press("f6")
                    await pilot.pause()
                    self.assertTrue(out_p.exists())
                    self.assertTrue(out_m.exists())

                    prof = ProfileRegistry().resolve("mas-0.12.20", overlay_ids=["mas-official-spritepacks"])
                    _, report2 = PersistentPurifier(prof).scan(out_p, mcal_path=out_m)
                    self.assertTrue(report2.is_clean, f"Unexpected findings: {report2.findings}")

        asyncio.run(_run())

    def test_tui_overlay_and_target_switching(self):
        async def _run():
            app = PurememTUI(
                initial_persistent=str(SAMPLE_PERSISTENT),
                initial_mcal=str(SAMPLE_MCAL),
                initial_target="mas-0.12.20",
            )
            async with app.run_test(size=(120, 44)) as pilot:
                app.query_one("#input-overlays", Input).value = "mas-official-spritepacks,mas-chinese-patch"
                await pilot.pause()
                await pilot.click("#btn-scan")
                await pilot.pause()
                self.assertIsNotNone(app.last_report)
                self.assertTrue(app.last_report.is_clean)

                app.query_one("#select-mode", Select).value = "conservative"
                app.query_one("#input-overlays", Input).value = "mas-official-spritepacks"
                await pilot.pause()
                await pilot.press("f5")
                await pilot.pause()
                self.assertEqual(app.last_report.mode, "conservative")

        asyncio.run(_run())

    def test_tui_selective_group_keep_and_export_overlay(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                out_p = root / "persistent_kept"
                app = PurememTUI(
                    initial_persistent=str(SAMPLE_PERSISTENT),
                    initial_mcal=str(SAMPLE_MCAL),
                    initial_output=str(out_p),
                    initial_target="mas-0.12.20",
                    profiles_dir=str(root),
                )
                async with app.run_test(size=(120, 44)) as pilot:
                    app.query_one("#input-overlays", Input).value = "mas-official-spritepacks"
                    await pilot.pause()
                    await pilot.press("f5")
                    await pilot.pause()
                    self.assertEqual(len(app.last_report.findings), 5)

                    table = app.query_one("#findings-table", DataTable)
                    table.focus()
                    await pilot.pause()
                    await pilot.press("g")
                    await pilot.pause()
                    self.assertEqual(len(app.keep_finding_ids), 5)

                    await pilot.press("e")
                    await pilot.pause()
                    exported = list((root / "overlays").glob("*.json"))
                    self.assertEqual(len(exported), 1)

                    await pilot.press("f6")
                    await pilot.pause()
                    self.assertTrue(out_p.exists())
                    prof = ProfileRegistry().resolve("mas-0.12.20", overlay_ids=["mas-official-spritepacks"])
                    _, recheck = PersistentPurifier(prof).scan(out_p)
                    self.assertEqual(len(recheck.findings), 5)

        asyncio.run(_run())

    def test_tui_blocks_overwrite_same_path(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                src_p = Path(tmp) / "persistent"
                orig_bytes = SAMPLE_PERSISTENT.read_bytes()
                src_p.write_bytes(orig_bytes)

                app = PurememTUI(
                    initial_persistent=str(src_p),
                    initial_output=str(src_p),
                )
                async with app.run_test(size=(120, 44)) as pilot:
                    app.query_one("#input-out-p", Input).value = str(src_p)
                    await pilot.click("#btn-clean")
                    await pilot.pause()
                    self.assertEqual(src_p.read_bytes(), orig_bytes)

        asyncio.run(_run())

    def test_tui_extract_profile_tab_target_and_overlay(self):
        import zipfile

        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                apk_path = root / "sample_fork.apk"
                with zipfile.ZipFile(apk_path, "w") as zf:
                    zf.writestr("assets/x-game/x-fork_feat.rpy", "default persistent.tui_fork_flag = True\n")

                submod_dir = root / "my_submod"
                submod_dir.mkdir()
                (submod_dir / "demo.rpy").write_text("default persistent.tui_submod_var = 1\n", encoding="utf-8")

                app = PurememTUI(profiles_dir=str(root / "profiles"))
                async with app.run_test(size=(140, 46)) as pilot:
                    # 1. Extract Target from APK
                    app.query_one("#select-extract-kind", Select).value = "target"
                    app.query_one("#input-extract-id", Input).value = "mas-tui-apk"
                    app.query_one("#input-extract-apk", Input).value = str(apk_path)
                    app._action_extract_profile()
                    await pilot.pause()

                    target_json = root / "profiles" / "targets" / "mas-tui-apk.json"
                    self.assertTrue(target_json.is_file())
                    self.assertEqual(app.query_one("#select-target", Select).value, "mas-tui-apk")

                    # 2. Extract Overlay from Submod directory
                    app.query_one("#select-extract-kind", Select).value = "overlay"
                    app.query_one("#input-extract-id", Input).value = "tui-demo-submod"
                    app.query_one("#input-extract-apk", Input).value = ""
                    app.query_one("#input-extract-dir", Input).value = str(submod_dir)
                    app._action_extract_profile()
                    await pilot.pause()

                    overlay_json = root / "profiles" / "overlays" / "tui-demo-submod.json"
                    self.assertTrue(overlay_json.is_file())
                    self.assertIn("tui-demo-submod", app.query_one("#input-overlays", Input).value)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
