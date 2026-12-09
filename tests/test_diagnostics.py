"""Unit tests for read-only Save & Affection Health Diagnostics (`puremem/diagnostics.py`)
and explicit Profile `affection_version` handling (v1 vs v2).
"""

from __future__ import annotations

import base64
import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from puremem.cleaner import PersistentPurifier
from puremem.cli import main as cli_main
from puremem.diagnostics import diagnose_affection_state, diagnose_save_file
from puremem.engine_compat import needs_affection_v2_to_v1_downgrade
from puremem.pickle_ir import (
    GlobalRef,
    PickleObject,
    Py2Bytes,
    Py2Unicode,
    load_persistent_ir,
    save_persistent_ir,
)
from puremem.profiles import ProfileRegistry

SAMPLE_PERSISTENT = Path(__file__).resolve().parent.parent / "samples" / "persistent"


def _encode_v2_blob(aff: float) -> Py2Bytes:
    packed = struct.pack(">7d", aff, 0.0, 1.0, 0.0, 1796700000.0, 0.0, 7.0)
    return Py2Bytes(base64.b64encode(packed.hex().encode("ascii")))


def _make_v2_save(aff_cur: float, aff_bak: float, *, corrupt_cur: bool = False) -> PickleObject:
    cur_blob = Py2Bytes(b"not-valid-base64!!!") if corrupt_cur else _encode_v2_blob(aff_cur)
    bak_blob = _encode_v2_blob(aff_bak)
    dt = PickleObject(kind="reduce", callable_ref=GlobalRef("datetime", "date"), args=(Py2Bytes(b"\x07\xea\x0c\x08"),))
    backups = PickleObject(
        kind="reduce",
        callable_ref=GlobalRef("collections", "deque"),
        args=([(dt, bak_blob)], 50),
    )
    return PickleObject(
        kind="newobj",
        callable_ref=GlobalRef("renpy.persistent", "Persistent"),
        args=(),
        state={
            Py2Bytes(b"version_number"): Py2Unicode("0.12.20"),
            Py2Bytes(b"_mas_affection_version"): 2,
            Py2Bytes(b"_mas_aff_mismatches"): 0,
            Py2Bytes(b"_mas_affection_data"): cur_blob,
            Py2Bytes(b"_mas_affection_backups"): backups,
            Py2Bytes(b"_changed"): {},
        },
    )


class TestSaveAndAffectionDiagnostics(unittest.TestCase):
    def test_healthy_v2_save_zero_mismatch(self) -> None:
        if not SAMPLE_PERSISTENT.is_file():
            self.skipTest("samples/persistent not present")
        diag = diagnose_save_file(SAMPLE_PERSISTENT)
        self.assertTrue(diag.pickle_ok)
        self.assertIsNotNone(diag.affection)
        assert diag.affection is not None
        self.assertEqual(diag.affection.affection_version, 2)
        self.assertEqual(diag.affection.status, "healthy")
        self.assertFalse(diag.affection.has_backup_mismatch)
        self.assertTrue(diag.affection.data_valid)
        self.assertEqual(diag.affection.backups_corrupted, 0)
        self.assertGreater(diag.affection.backups_valid, 0)

    def test_detects_exact_backup_mismatch_rollback_risk(self) -> None:
        ir = _make_v2_save(420.5, 368.99)
        ad = diagnose_affection_state(ir.state)
        self.assertEqual(ad.status, "warning")
        self.assertTrue(ad.has_backup_mismatch)
        self.assertAlmostEqual(ad.current_affection or 0.0, 420.5, places=4)
        self.assertAlmostEqual(ad.last_backup_affection or 0.0, 368.99, places=4)
        self.assertTrue(any("MISMATCHES" in msg for msg in ad.issues))

    def test_detects_corrupted_affection_and_recommends_healthy_sibling_bak(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cur_p = root / "persistent"
            bak0 = root / "persistent00.bak"
            bak1 = root / "persistent01.bak"
            bak2 = root / "persistent02.bak"

            save_persistent_ir(_make_v2_save(368.99, 368.99, corrupt_cur=True), cur_p)
            bak0.write_bytes(b"corrupted-not-zlib-data")
            save_persistent_ir(_make_v2_save(400.0, 360.0), bak1)  # mismatch warning
            save_persistent_ir(_make_v2_save(395.5, 395.5), bak2)  # healthy zero-mismatch

            diag = diagnose_save_file(cur_p)
            self.assertTrue(diag.pickle_ok)
            self.assertIsNotNone(diag.affection)
            assert diag.affection is not None
            self.assertEqual(diag.affection.status, "corrupted")
            self.assertFalse(diag.affection.data_valid)
            self.assertEqual(len(diag.sibling_backups), 3)
            self.assertEqual(diag.recommended_backup, str(bak2))
            by_name = {c.name: c for c in diag.sibling_backups}
            self.assertFalse(by_name["persistent00.bak"].pickle_ok)
            self.assertTrue(by_name["persistent01.bak"].affection.has_backup_mismatch)
            self.assertTrue(by_name["persistent02.bak"].recommended)

    def test_p225a3_profile_affection_version_2_not_downgraded(self) -> None:
        reg = ProfileRegistry()
        p225 = reg.resolve("mas-mobile-p2.2.5a3")
        cn = reg.resolve("mas-mobile-cn801250")
        self.assertEqual(p225.affection_version, 2)
        self.assertEqual(cn.affection_version, 1)

        ir = _make_v2_save(368.99, 368.99)
        self.assertFalse(
            needs_affection_v2_to_v1_downgrade(
                ir.state,
                p225.mas_version,
                target_affection_version=p225.affection_version,
            )
        )
        self.assertTrue(
            needs_affection_v2_to_v1_downgrade(
                ir.state,
                cn.mas_version,
                target_affection_version=cn.affection_version,
            )
        )

    def test_cli_diagnose_json_and_scan_report_integration(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "persistent"
            save_persistent_ir(_make_v2_save(380.25, 370.0), p)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["diagnose", str(p), "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["pickle_ok"])
            self.assertTrue(payload["affection"]["has_backup_mismatch"])

            purifier = PersistentPurifier(ProfileRegistry().resolve("mas-0.12.20"))
            _, report = purifier.scan(p)
            self.assertIsNotNone(report.affection_diagnostics)
            self.assertTrue(report.affection_diagnostics.has_backup_mismatch)
            self.assertTrue(any("Affection diagnostic" in w for w in report.warnings))


if __name__ == "__main__":
    unittest.main()
