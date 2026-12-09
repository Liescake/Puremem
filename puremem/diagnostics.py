"""Read-only Affection & Save Integrity Diagnostics for MAS `persistent` files.

Strictly read-only — PureMem NEVER modifies or fabricates affection values.
Instead, this module pinpoints the exact root cause of common MAS save & affection
failures (the #1 real-world corrupt-save report in the MAS community):

1. Pickle stream integrity (truncation, invalid opcodes, recursion limits).
2. Affection v2 (`_mas_affection_data` 7-double big-endian struct) & v1 (`_mas_affection`)
   decoding health.
3. Exact replica of MAS `script-affection.rpyc`'s `_has_mismatch()` check:
   detecting when `_mas_affection_backups[-1][1] != _mas_affection_data`, which causes
   MAS to log `MISMATCHES` and silently roll affection back to an older backup on launch.
4. Auditing all entries inside `_mas_affection_backups` (valid vs corrupted count).
5. Scanning sibling official backup files (`persistent*.bak`) in the same folder to
   identify the newest healthy, zero-mismatch official backup.
"""

from __future__ import annotations

import base64
import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .engine_compat import (
    _is_codecs_encode_obj,
    decode_affection_v1_value,
    detect_ir_engine,
    detect_state_affection_version,
)
from .pickle_ir import (
    InvalidPersistentError,
    PickleObject,
    Py2Bytes,
    as_str,
    load_persistent_ir,
)


@dataclass
class AffectionDiagnostics:
    """Read-only health report for MAS affection data inside a `persistent` IR."""

    affection_version: int | None = None
    current_affection: float | None = None
    data_valid: bool = False
    backups_total: int = 0
    backups_valid: int = 0
    backups_corrupted: int = 0
    last_backup_affection: float | None = None
    has_backup_mismatch: bool = False
    mismatch_counter: int = 0
    status: str = "unknown"  # "healthy" | "warning" | "corrupted" | "unknown"
    issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "affection_version": self.affection_version,
            "current_affection": self.current_affection,
            "data_valid": self.data_valid,
            "backups_total": self.backups_total,
            "backups_valid": self.backups_valid,
            "backups_corrupted": self.backups_corrupted,
            "last_backup_affection": self.last_backup_affection,
            "has_backup_mismatch": self.has_backup_mismatch,
            "mismatch_counter": self.mismatch_counter,
            "status": self.status,
            "issues": list(self.issues),
        }


@dataclass
class BackupCandidate:
    """Read-only health summary of a sibling official `persistent*.bak` file."""

    path: str
    name: str
    size_bytes: int
    mtime: float
    mas_version: str | None = None
    engine: str | None = None
    pickle_ok: bool = False
    error: str | None = None
    affection: AffectionDiagnostics | None = None
    recommended: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "name": self.name,
            "size_bytes": self.size_bytes,
            "mtime": self.mtime,
            "mas_version": self.mas_version,
            "engine": self.engine,
            "pickle_ok": self.pickle_ok,
            "error": self.error,
            "affection": self.affection.to_dict() if self.affection else None,
            "recommended": self.recommended,
        }


@dataclass
class SaveDiagnosis:
    """Full root-cause diagnosis of a `persistent` file and its sibling backups."""

    path: str
    size_bytes: int
    pickle_ok: bool
    pickle_error: str | None = None
    engine: str | None = None
    mas_version: str | None = None
    affection: AffectionDiagnostics | None = None
    sibling_backups: list[BackupCandidate] = field(default_factory=list)
    recommended_backup: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "size_bytes": self.size_bytes,
            "pickle_ok": self.pickle_ok,
            "pickle_error": self.pickle_error,
            "engine": self.engine,
            "mas_version": self.mas_version,
            "affection": self.affection.to_dict() if self.affection else None,
            "sibling_backups": [b.to_dict() for b in self.sibling_backups],
            "recommended_backup": self.recommended_backup,
        }


def _extract_raw_bytes(node: Any) -> bytes | None:
    """Extract raw bytes from either Py2Bytes or Py3 `_codecs.encode(str, enc)`."""
    if isinstance(node, Py2Bytes):
        return node.data
    if isinstance(node, (bytes, bytearray)):
        return bytes(node)
    ce = _is_codecs_encode_obj(node)
    if ce is not None:
        text, enc = ce
        try:
            return text.encode(enc)
        except LookupError:
            return text.encode("latin1")
    return None


def decode_affection_v2_blob(node: Any) -> tuple[bytes | None, tuple[float, ...] | None]:
    """Decode a MAS v2 `_mas_affection_data` / backup entry into `(raw_bytes, 7_doubles)`."""
    raw = _extract_raw_bytes(node)
    if not raw:
        return None, None
    try:
        hx = base64.b64decode(raw, validate=True).decode("ascii")
        packed = bytes.fromhex(hx)
        if len(packed) != 56:  # 7 * 8 bytes (">ddddddd")
            return raw, None
        vals = struct.unpack(">7d", packed)
        if any(math.isnan(x) or math.isinf(x) for x in vals):
            return raw, None
        return raw, vals
    except Exception:  # noqa: BLE001
        return raw, None


def _extract_backup_entries(backups_node: Any) -> list[Any]:
    """Extract ordered items from a `collections.deque` IR (both Py2 args & Py3 list_items)."""
    if isinstance(backups_node, PickleObject):
        items: list[Any] = []
        if isinstance(backups_node.args, tuple) and backups_node.args:
            first = backups_node.args[0]
            if isinstance(first, (list, tuple)):
                items.extend(first)
        if backups_node.list_items:
            items.extend(backups_node.list_items)
        return items
    if isinstance(backups_node, (list, tuple)):
        return list(backups_node)
    return []


def diagnose_affection_state(state: dict[Any, Any]) -> AffectionDiagnostics:
    """Run read-only integrity & mismatch diagnostics on MAS affection fields."""
    st = {as_str(k): v for k, v in state.items() if as_str(k) is not None}
    aff_ver = detect_state_affection_version(state)
    mismatch_counter = st.get("_mas_aff_mismatches")
    if not isinstance(mismatch_counter, int):
        mismatch_counter = 0

    diag = AffectionDiagnostics(
        affection_version=aff_ver,
        mismatch_counter=mismatch_counter,
    )

    if aff_ver is None:
        diag.status = "unknown"
        diag.issues.append("No MAS affection fields found (fresh or non-MAS persistent file).")
        return diag

    if aff_ver == 1:
        v1_val = decode_affection_v1_value(state)
        v1_bak = st.get("_mas_aff_backup")
        if v1_val is None:
            diag.data_valid = False
            diag.status = "corrupted"
            diag.issues.append("Legacy v1 `_mas_affection` dict is missing a valid numeric `affection` value.")
            return diag
        diag.current_affection = v1_val
        diag.data_valid = True
        if isinstance(v1_bak, (int, float)):
            diag.last_backup_affection = float(v1_bak)
            diag.backups_total = 1
            diag.backups_valid = 1
            if abs(float(v1_bak) - v1_val) > 1e-6:
                diag.has_backup_mismatch = True
                diag.status = "warning"
                diag.issues.append(
                    f"Legacy v1 `_mas_affection` ({v1_val:.2f}) differs from `_mas_aff_backup` ({float(v1_bak):.2f})."
                )
                return diag
        diag.status = "healthy"
        return diag

    # Affection v2 (`_mas_affection_data` + `_mas_affection_backups`)
    raw_cur, vals_cur = decode_affection_v2_blob(st.get("_mas_affection_data"))
    if vals_cur is not None:
        diag.current_affection = float(vals_cur[0])
        diag.data_valid = True
    else:
        diag.data_valid = False
        diag.issues.append(
            "Affection v2 `_mas_affection_data` is missing or corrupted (cannot decode 7-double struct)."
        )

    entries = _extract_backup_entries(st.get("_mas_affection_backups"))
    diag.backups_total = len(entries)
    last_bak_raw: bytes | None = None
    last_bak_vals: tuple[float, ...] | None = None

    for entry in entries:
        blob_node = entry[1] if isinstance(entry, (tuple, list)) and len(entry) >= 2 else None
        b_raw, b_vals = decode_affection_v2_blob(blob_node)
        if b_vals is not None:
            diag.backups_valid += 1
        else:
            diag.backups_corrupted += 1
        last_bak_raw = b_raw
        last_bak_vals = b_vals

    if last_bak_vals is not None:
        diag.last_backup_affection = float(last_bak_vals[0])

    if diag.backups_corrupted > 0:
        diag.issues.append(
            f"{diag.backups_corrupted}/{diag.backups_total} entry(ies) in `_mas_affection_backups` are corrupted."
        )

    # Exact replica of MAS `script-affection.rpyc` `_has_mismatch()`:
    # `backups[-1][1] != _get_pers_data()`
    if entries and raw_cur is not None and last_bak_raw != raw_cur:
        diag.has_backup_mismatch = True
        cur_s = f"{diag.current_affection:.2f}" if diag.current_affection is not None else "invalid"
        bak_s = f"{diag.last_backup_affection:.2f}" if diag.last_backup_affection is not None else "invalid"
        diag.issues.append(
            f"Backup mismatch detected (`backups[-1] != _mas_affection_data`): "
            f"current={cur_s} vs last_backup={bak_s}. MAS will log MISMATCHES and roll back on next launch."
        )

    if not diag.data_valid:
        diag.status = "corrupted"
    elif diag.has_backup_mismatch or diag.backups_corrupted > 0:
        diag.status = "warning"
    else:
        diag.status = "healthy"
    return diag


def scan_sibling_backups(persistent_path: Path | str) -> list[BackupCandidate]:
    """Scan official `persistent*.bak` files in the same directory and rank healthy backups."""
    target = Path(persistent_path)
    parent = target.parent
    if not parent.is_dir():
        return []

    candidates: list[BackupCandidate] = []
    seen_paths: set[Path] = set()
    for p in sorted(parent.iterdir(), key=lambda x: x.name.lower()):
        if not p.is_file():
            continue
        low = p.name.lower()
        if not (low.startswith("persistent") and low.endswith(".bak")):
            continue
        rp = p.resolve()
        if rp in seen_paths or rp == target.resolve():
            continue
        seen_paths.add(rp)
        stat = p.stat()
        cand = BackupCandidate(
            path=str(p),
            name=p.name,
            size_bytes=stat.st_size,
            mtime=stat.st_mtime,
        )
        try:
            ir = load_persistent_ir(p)
            cand.pickle_ok = True
            cand.engine = detect_ir_engine(ir)
            if isinstance(ir, PickleObject) and isinstance(ir.state, dict):
                for k, v in ir.state.items():
                    if as_str(k) == "version_number":
                        cand.mas_version = as_str(v)
                        break
                cand.affection = diagnose_affection_state(ir.state)
        except (InvalidPersistentError, OSError, ValueError) as exc:
            cand.pickle_ok = False
            cand.error = str(exc)
        candidates.append(cand)

    # Pick the best healthy, zero-mismatch official backup (highest affection, then newest mtime)
    healthy = [
        c
        for c in candidates
        if c.pickle_ok
        and c.affection is not None
        and c.affection.status == "healthy"
        and not c.affection.has_backup_mismatch
    ]
    if healthy:
        best = max(
            healthy,
            key=lambda c: (
                c.affection.current_affection if c.affection and c.affection.current_affection is not None else -1e9,
                c.mtime,
            ),
        )
        best.recommended = True
    return candidates


def diagnose_save_file(persistent_path: Path | str) -> SaveDiagnosis:
    """Perform a full read-only root-cause diagnosis on a `persistent` file and sibling backups."""
    p = Path(persistent_path)
    size_bytes = p.stat().st_size if p.is_file() else 0
    siblings = scan_sibling_backups(p)
    rec = next((c.path for c in siblings if c.recommended), None)

    try:
        ir = load_persistent_ir(p)
    except (InvalidPersistentError, OSError, ValueError) as exc:
        return SaveDiagnosis(
            path=str(p),
            size_bytes=size_bytes,
            pickle_ok=False,
            pickle_error=str(exc),
            sibling_backups=siblings,
            recommended_backup=rec,
        )

    engine = detect_ir_engine(ir)
    mas_ver: str | None = None
    aff_diag: AffectionDiagnostics | None = None
    if isinstance(ir, PickleObject) and isinstance(ir.state, dict):
        for k, v in ir.state.items():
            if as_str(k) == "version_number":
                mas_ver = as_str(v)
                break
        aff_diag = diagnose_affection_state(ir.state)

    return SaveDiagnosis(
        path=str(p),
        size_bytes=size_bytes,
        pickle_ok=True,
        engine=engine,
        mas_version=mas_ver,
        affection=aff_diag,
        sibling_backups=siblings,
        recommended_backup=rec,
    )
