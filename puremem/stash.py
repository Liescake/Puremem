"""Reversible detached memory archive (`.pmpatch`) and selective re-attachment.

A `.pmpatch` file is a standard ZIP archive containing:
- `manifest.json`: human-readable metadata, source/target profile info, and
  three-tier (`recommended` / `optional_state` / `ephemeral`) item catalog.
- `payload.ir.zlib`: zlib-compressed Pickle Protocol 2 IR dictionary holding
  all detached IR objects in a single root graph (preserving shared references,
  `Py2Bytes`/`Py2Unicode`/`GlobalRef` precision, and original `_changed` stamps).
- `mcal_detached.json` (optional): detached `db.mcal` custom calendar entries.
"""

from __future__ import annotations

import copy
import datetime
import io
import json
import time
import zipfile
import zlib
from pathlib import Path
from typing import Any

from .engine_compat import detect_ir_engine, transpile_ir
from .models import (
    Finding,
    RestoreOptions,
    RestoreResult,
    ScanReport,
    StashItemMeta,
    StashManifest,
)
from .pickle_ir import (
    InvalidPersistentError,
    PickleObject,
    Py2Bytes,
    Py2Unicode,
    as_str,
    atomic_write_bytes,
    decode_pickle,
    encode_pickle,
    load_persistent_ir,
    save_persistent_ir,
)

TIER_RECOMMENDED = "recommended"
TIER_OPTIONAL_STATE = "optional_state"
TIER_EPHEMERAL = "ephemeral"

# Hard-protected vanilla progress keys that restore MUST NEVER overwrite.
HARD_PROTECTED_KEYS = frozenset(
    {
        "_mas_affection",
        "_mas_affection_data",
        "_mas_affection_backups",
        "_mas_affection_version",
        "_mas_aff_backup",
        "sessions",
        "playername",
        "mcname",
        "_mas_player_bday",
        "version_number",
        "_changed",
        "_preferences",
    }
)


def _get_state_entry(state: dict[Any, Any], name: str) -> tuple[Any, Any] | None:
    for k, v in state.items():
        if as_str(k) == name:
            return k, v
    return None


def _touch_changed(changed_dict: dict[Any, Any] | None, attr_name: str, prefer_bytes: bool) -> None:
    if changed_dict is None:
        return
    now = time.time()
    for ck in list(changed_dict.keys()):
        if as_str(ck) == attr_name:
            changed_dict[ck] = now
            return
    key: Any = Py2Bytes(attr_name.encode("ascii")) if prefer_bytes else Py2Unicode(attr_name)
    changed_dict[key] = now


def classify_restore_tier(finding: Finding) -> str:
    """Assign a safe three-tier restore classification to a Finding."""
    meta = finding.meta or {}
    cat = finding.category
    db_name = str(meta.get("db", ""))

    # Tier 3: Ephemeral runtime queues (disabled by default on restore)
    if (
        cat in ("dangling_event_queue", "current_topic", "sprite_gift_queue")
        or db_name == "_mas_filereacts_sprite_gifts"
        or meta.get("list_key") == "event_list"
        or meta.get("key") in ("event_list", "current_monikatopic")
    ):
        return TIER_EPHEMERAL

    # Tier 2: Visual/cosmetic state, language, and old submod version stamps
    if finding.layer == "L4" or cat in ("submod_registry", "translation_state"):
        return TIER_OPTIONAL_STATE

    # Tier 1: Core progress variables, DB entries, L5 conditionals, MCAL events
    return TIER_RECOMMENDED


class StashCollector:
    """Accumulates detached IR entries and MCAL events before cleaner mutations."""

    def __init__(self, report: ScanReport, source_engine: str) -> None:
        self.report = report
        self.source_engine = source_engine
        self.items: list[StashItemMeta] = []
        self.payload_entries: dict[str, dict[str, Any]] = {}
        self.mcal_detached: dict[str, dict[str, dict[str, Any]]] = {}

    def capture_before_apply(
        self,
        state: dict[Any, Any],
        changed_dict: dict[Any, Any] | None,
        finding: Finding,
    ) -> bool:
        """Snapshot the exact pre-mutation IR value for `finding`. Returns True if captured."""
        meta = finding.meta or {}
        if meta.get("engine_transpile") or meta.get("affection_v2_to_v1"):
            return False

        tier = classify_restore_tier(finding)

        # 1. Top-level attribute delete (L1 / L2) or field_rename
        if finding.action in ("delete", "rename") and ("key" in meta or "src_key" in meta) and "db" not in meta:
            key_name = str(meta.get("key") or meta.get("src_key"))
            entry = _get_state_entry(state, key_name)
            if entry is None:
                return False
            raw_k, raw_v = entry
            changed_ts = None
            if changed_dict is not None:
                ce = _get_state_entry(changed_dict, key_name)
                if ce is not None:
                    changed_ts = ce[1]
            self.payload_entries[finding.id] = {
                "raw_key": raw_k,
                "value": copy.deepcopy(raw_v),
                "changed_ts": changed_ts,
            }
            self.items.append(
                StashItemMeta(
                    id=finding.id,
                    layer=finding.layer,
                    category=finding.category,
                    location=finding.location,
                    restore_tier=tier,
                    kind="top_key",
                    detail=finding.detail,
                    submod_hint=finding.submod_hint,
                    meta={"key": key_name},
                )
            )
            return True

        # 2. Dict database entry delete (L1 submod_reg / L3 DB entries)
        if finding.action == "delete" and "db" in meta and "entry_key" in meta:
            db_name = str(meta["db"])
            ek_name = str(meta["entry_key"])
            db_entry = _get_state_entry(state, db_name)
            if not db_entry or not isinstance(db_entry[1], PickleObject):
                return False
            found_k = None
            found_v = None
            for dk, dv in db_entry[1].dict_items.items():
                if as_str(dk) == ek_name:
                    found_k, found_v = dk, dv
                    break
            if found_k is None:
                return False
            self.payload_entries[finding.id] = {
                "raw_key": found_k,
                "value": copy.deepcopy(found_v),
            }
            self.items.append(
                StashItemMeta(
                    id=finding.id,
                    layer=finding.layer,
                    category=finding.category,
                    location=finding.location,
                    restore_tier=tier,
                    kind="db_entry",
                    detail=finding.detail,
                    submod_hint=finding.submod_hint,
                    meta={"db": db_name, "entry_key": ek_name},
                )
            )
            return True

        # 3. L5 native event `conditional` reset
        if finding.action == "reset" and "db" in meta and "entry_key" in meta and "tuple_index" in meta:
            db_name = str(meta["db"])
            ek_name = str(meta["entry_key"])
            tidx = int(meta["tuple_index"])
            db_entry = _get_state_entry(state, db_name)
            if not db_entry or not isinstance(db_entry[1], PickleObject):
                return False
            for dk, dv in db_entry[1].dict_items.items():
                if as_str(dk) == ek_name and isinstance(dv, tuple) and 0 <= tidx < len(dv):
                    self.payload_entries[finding.id] = {
                        "raw_key": dk,
                        "value": copy.deepcopy(dv[tidx]),
                    }
                    self.items.append(
                        StashItemMeta(
                            id=finding.id,
                            layer=finding.layer,
                            category=finding.category,
                            location=finding.location,
                            restore_tier=tier,
                            kind="event_conditional",
                            detail=finding.detail,
                            submod_hint=finding.submod_hint,
                            meta={"db": db_name, "entry_key": ek_name, "tuple_index": tidx},
                        )
                    )
                    return True
            return False

        # 4. L4 simple state reset or value_map (`key` + `reset_to`/`mapped_to`)
        if finding.action in ("reset", "map") and "key" in meta and "db" not in meta:
            key_name = str(meta["key"])
            entry = _get_state_entry(state, key_name)
            if entry is None:
                return False
            self.payload_entries[finding.id] = {
                "raw_key": entry[0],
                "value": copy.deepcopy(entry[1]),
            }
            self.items.append(
                StashItemMeta(
                    id=finding.id,
                    layer=finding.layer,
                    category=finding.category,
                    location=finding.location,
                    restore_tier=tier,
                    kind="state_value",
                    detail=finding.detail,
                    submod_hint=finding.submod_hint,
                    meta={"key": key_name},
                )
            )
            return True

        # 5. L4 `_mas_previous_moni_state[idx]` reset
        if finding.action == "reset" and "moni_state_index" in meta:
            idx = int(meta["moni_state_index"])
            entry = _get_state_entry(state, "_mas_previous_moni_state")
            if entry and isinstance(entry[1], tuple) and 0 <= idx < len(entry[1]):
                self.payload_entries[finding.id] = {"value": copy.deepcopy(entry[1][idx])}
                self.items.append(
                    StashItemMeta(
                        id=finding.id,
                        layer=finding.layer,
                        category=finding.category,
                        location=finding.location,
                        restore_tier=tier,
                        kind="moni_state_item",
                        detail=finding.detail,
                        submod_hint=finding.submod_hint,
                        meta={"moni_state_index": idx},
                    )
                )
                return True
            return False

        # 6. L4 `_preferences.<key>` reset (e.g. language)
        if finding.action == "reset" and "prefs_key" in meta:
            pk = str(meta["prefs_key"])
            pe = _get_state_entry(state, "_preferences")
            if pe and isinstance(pe[1], PickleObject) and isinstance(pe[1].state, dict):
                p_entry = _get_state_entry(pe[1].state, pk)
                if p_entry is not None:
                    self.payload_entries[finding.id] = {
                        "raw_key": p_entry[0],
                        "value": copy.deepcopy(p_entry[1]),
                    }
                    self.items.append(
                        StashItemMeta(
                            id=finding.id,
                            layer=finding.layer,
                            category=finding.category,
                            location=finding.location,
                            restore_tier=tier,
                            kind="prefs_value",
                            detail=finding.detail,
                            submod_hint=finding.submod_hint,
                            meta={"prefs_key": pk},
                        )
                    )
                    return True
            return False

        # 7. L4 `_seen_translates` set clear
        if finding.action == "clear" and "clear_set_key" in meta:
            skey = str(meta["clear_set_key"])
            entry = _get_state_entry(state, skey)
            if entry is not None:
                self.payload_entries[finding.id] = {
                    "raw_key": entry[0],
                    "value": copy.deepcopy(entry[1]),
                }
                self.items.append(
                    StashItemMeta(
                        id=finding.id,
                        layer=finding.layer,
                        category=finding.category,
                        location=finding.location,
                        restore_tier=tier,
                        kind="clear_set",
                        detail=finding.detail,
                        submod_hint=finding.submod_hint,
                        meta={"clear_set_key": skey},
                    )
                )
                return True
            return False

        # 8. List item removal (event_list by index, or _mas_acs_*_list by value)
        if finding.action == "delete" and "list_key" in meta:
            lkey = str(meta["list_key"])
            entry = _get_state_entry(state, lkey)
            if entry and isinstance(entry[1], PickleObject):
                captured_val = None
                if "index" in meta or "list_index" in meta:
                    lidx = int(meta["index"] if "index" in meta else meta["list_index"])
                    if 0 <= lidx < len(entry[1].list_items):
                        captured_val = copy.deepcopy(entry[1].list_items[lidx])
                elif "value" in meta:
                    target_val = str(meta["value"])
                    for elem in entry[1].list_items:
                        if as_str(elem) == target_val:
                            captured_val = copy.deepcopy(elem)
                            break
                if captured_val is not None:
                    self.payload_entries[finding.id] = {"value": captured_val}
                    self.items.append(
                        StashItemMeta(
                            id=finding.id,
                            layer=finding.layer,
                            category=finding.category,
                            location=finding.location,
                            restore_tier=tier,
                            kind="list_item",
                            detail=finding.detail,
                            submod_hint=finding.submod_hint,
                            meta={"list_key": lkey},
                        )
                    )
                    return True
            return False

        return False

    def capture_mcal_event(
        self,
        mcal_data: dict[str, Any],
        finding: Finding,
    ) -> bool:
        """Snapshot a detached `db.mcal` custom calendar event."""
        meta = finding.meta or {}
        month = str(meta.get("month", ""))
        day = str(meta.get("day", ""))
        ename = str(meta.get("event_name", ""))
        if not (month and day and ename):
            return False
        ev_val = mcal_data.get(month, {}).get(day, {}).get(ename)
        if ev_val is None:
            return False
        self.mcal_detached.setdefault(month, {}).setdefault(day, {})[ename] = copy.deepcopy(ev_val)
        self.items.append(
            StashItemMeta(
                id=finding.id,
                layer="MCAL",
                category=finding.category,
                location=finding.location,
                restore_tier=TIER_RECOMMENDED,
                kind="mcal_event",
                detail=finding.detail,
                submod_hint=finding.submod_hint,
                meta={"month": month, "day": day, "event_name": ename},
            )
        )
        return True

    def build_manifest(self) -> StashManifest:
        return StashManifest(
            schema_version=1,
            created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            source_path=self.report.source_path,
            source_mas_version=self.report.mas_version,
            source_engine=self.source_engine,
            target_profile_id=self.report.target_profile_id,
            target_mas_version=self.report.target_mas_version,
            applied_overlays=list(self.report.applied_overlays),
            items=list(self.items),
            has_mcal=bool(self.mcal_detached),
        )


def save_stash_package(
    collector: StashCollector,
    output_path: Path | str,
) -> tuple[Path, StashManifest]:
    """Serialize a `StashCollector` atomically into a `.pmpatch` ZIP archive."""
    manifest = collector.build_manifest()
    # Encode payload dict with Py2Unicode string keys so Protocol 2 round-trips cleanly
    ir_root: dict[Any, Any] = {
        Py2Unicode(item_id): {
            Py2Unicode(k): v for k, v in entry.items()
        }
        for item_id, entry in collector.payload_entries.items()
    }
    payload_bytes = zlib.compress(encode_pickle(ir_root))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "manifest.json",
            json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False).encode("utf-8"),
        )
        zf.writestr("payload.ir.zlib", payload_bytes)
        if collector.mcal_detached:
            zf.writestr(
                "mcal_detached.json",
                json.dumps(collector.mcal_detached, indent=2, ensure_ascii=False).encode("utf-8"),
            )

    out = Path(output_path)
    atomic_write_bytes(out, buf.getvalue())
    return out, manifest


def inspect_stash_package(stash_path: Path | str) -> StashManifest:
    """Read-only fast inspection of a `.pmpatch` archive (parses only `manifest.json`)."""
    p = Path(stash_path)
    try:
        with zipfile.ZipFile(p, "r") as zf:
            raw = zf.read("manifest.json")
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        raise InvalidPersistentError(f"Invalid .pmpatch archive {p}: {exc}") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidPersistentError(f"Corrupted manifest.json in {p}: {exc}") from exc
    return StashManifest.from_dict(data)


def _load_stash_payload(
    stash_path: Path | str,
) -> tuple[StashManifest, dict[str, dict[str, Any]], dict[str, Any]]:
    p = Path(stash_path)
    try:
        with zipfile.ZipFile(p, "r") as zf:
            manifest = StashManifest.from_dict(json.loads(zf.read("manifest.json").decode("utf-8")))
            raw_payload = decode_pickle(zlib.decompress(zf.read("payload.ir.zlib")))
            mcal_detached: dict[str, Any] = {}
            if "mcal_detached.json" in zf.namelist():
                mcal_detached = json.loads(zf.read("mcal_detached.json").decode("utf-8"))
    except (OSError, KeyError, zipfile.BadZipFile, zlib.error, json.JSONDecodeError) as exc:
        raise InvalidPersistentError(f"Failed to read .pmpatch archive {p}: {exc}") from exc

    if not isinstance(raw_payload, dict):
        raise InvalidPersistentError("Invalid payload.ir.zlib root object")

    payload: dict[str, dict[str, Any]] = {}
    for k, v in raw_payload.items():
        ks = as_str(k)
        if ks is not None and isinstance(v, dict):
            inner: dict[str, Any] = {}
            for ik, iv in v.items():
                iks = as_str(ik)
                if iks is not None:
                    inner[iks] = iv
            payload[ks] = inner
    return manifest, payload, mcal_detached


def _adapt_top_key(raw_key: Any, key_name: str, prefer_bytes: bool) -> Any:
    if prefer_bytes:
        try:
            return Py2Bytes(key_name.encode("ascii"))
        except UnicodeEncodeError:
            return raw_key
    return Py2Unicode(key_name)


def restore_from_stash(
    persistent_path: Path | str,
    stash_path: Path | str,
    output_persistent_path: Path | str,
    *,
    mcal_path: Path | str | None = None,
    output_mcal_path: Path | str | None = None,
    options: RestoreOptions | None = None,
) -> RestoreResult:
    """Selectively re-attach detached items from a `.pmpatch` archive into a `persistent` file."""
    opts = options or RestoreOptions()
    if opts.conflict_policy not in ("keep-target", "overwrite"):
        raise ValueError(f"Unsupported conflict_policy: {opts.conflict_policy!r}")

    manifest, payload, mcal_detached = _load_stash_payload(stash_path)

    p_in = Path(persistent_path)
    orig_size = p_in.stat().st_size
    ir = load_persistent_ir(p_in)
    if not isinstance(ir, PickleObject) or not isinstance(ir.state, dict):
        raise InvalidPersistentError("Target persistent root is not a valid Ren'Py Persistent object")

    state = ir.state
    target_engine = detect_ir_engine(ir)
    prefer_bytes = target_engine == "renpy6_py2"
    changed_entry = _get_state_entry(state, "_changed")
    changed_dict = changed_entry[1] if changed_entry and isinstance(changed_entry[1], dict) else None

    mcal_data: dict[str, Any] | None = None
    if mcal_path and Path(mcal_path).exists():
        mcal_data = json.loads(Path(mcal_path).read_text(encoding="utf-8"))

    protected = set(HARD_PROTECTED_KEYS) | set(opts.protected_keys)
    has_explicit_filter = bool(opts.groups or opts.item_ids)

    restored: list[StashItemMeta] = []
    skipped: list[tuple[StashItemMeta, str]] = []
    touched_attrs: set[str] = set()
    mcal_changed = False

    def _adapt_val(val: Any) -> Any:
        if manifest.source_engine != target_engine:
            transpiled, _ = transpile_ir(val, target_engine, target_mas_version=None)
            return transpiled
        return val

    for item in manifest.items:
        # Filter by explicit group/id selection
        if has_explicit_filter:
            group_label = item.submod_hint or "Other / 未归类"
            in_group = group_label in opts.groups or (item.submod_hint is not None and item.submod_hint in opts.groups)
            in_ids = item.id in opts.item_ids
            if not (in_group or in_ids):
                skipped.append((item, "not selected"))
                continue

        # Enforce three-tier safety unless explicitly picked by item ID
        explicitly_picked = item.id in opts.item_ids
        if item.restore_tier == TIER_OPTIONAL_STATE and not (opts.include_state or explicitly_picked):
            skipped.append((item, "optional_state tier disabled (pass --include-state to restore)"))
            continue
        if item.restore_tier == TIER_EPHEMERAL and not (opts.include_ephemeral or explicitly_picked):
            skipped.append((item, "ephemeral tier disabled by default"))
            continue

        # MCAL calendar event restore
        if item.kind == "mcal_event":
            if mcal_data is None or not output_mcal_path:
                skipped.append((item, "no --mcal / --mcal-out provided"))
                continue
            month = str(item.meta.get("month", ""))
            day = str(item.meta.get("day", ""))
            ename = str(item.meta.get("event_name", ""))
            ev_val = mcal_detached.get(month, {}).get(day, {}).get(ename)
            if ev_val is None:
                skipped.append((item, "missing mcal payload"))
                continue
            day_dict = mcal_data.setdefault(month, {}).setdefault(day, {})
            if ename in day_dict and opts.conflict_policy == "keep-target":
                skipped.append((item, "exists in target db.mcal (keep-target)"))
                continue
            if not opts.dry_run:
                day_dict[ename] = copy.deepcopy(ev_val)
                mcal_changed = True
            restored.append(item)
            continue

        entry = payload.get(item.id)
        if entry is None:
            skipped.append((item, "no IR payload in archive"))
            continue

        # Top-level key restore
        if item.kind == "top_key":
            key_name = str(item.meta.get("key", ""))
            if key_name in protected:
                skipped.append((item, "protected vanilla key"))
                continue
            existing = _get_state_entry(state, key_name)
            if existing is not None and opts.conflict_policy == "keep-target":
                skipped.append((item, "exists in target (keep-target)"))
                continue
            if not opts.dry_run:
                rk = existing[0] if existing is not None else _adapt_top_key(entry.get("raw_key"), key_name, prefer_bytes)
                state[rk] = _adapt_val(copy.deepcopy(entry["value"]))
                touched_attrs.add(key_name)
            restored.append(item)
            continue

        # Dict database entry restore
        if item.kind == "db_entry":
            db_name = str(item.meta.get("db", ""))
            ek_name = str(item.meta.get("entry_key", ""))
            if db_name in protected:
                skipped.append((item, "protected vanilla key"))
                continue
            db_entry = _get_state_entry(state, db_name)
            if not db_entry or not isinstance(db_entry[1], PickleObject):
                skipped.append((item, f"target database {db_name!r} not found"))
                continue
            db_obj = db_entry[1]
            existing_dk = next((dk for dk in db_obj.dict_items if as_str(dk) == ek_name), None)
            if existing_dk is not None and opts.conflict_policy == "keep-target":
                skipped.append((item, "exists in target DB (keep-target)"))
                continue
            if not opts.dry_run:
                dk = existing_dk if existing_dk is not None else _adapt_val(copy.deepcopy(entry["raw_key"]))
                db_obj.dict_items[dk] = _adapt_val(copy.deepcopy(entry["value"]))
                touched_attrs.add(db_name)
            restored.append(item)
            continue

        # L5 native event conditional restore (never overwrite other 18 progress fields!)
        if item.kind == "event_conditional":
            db_name = str(item.meta.get("db", ""))
            ek_name = str(item.meta.get("entry_key", ""))
            tidx = int(item.meta.get("tuple_index", 7))
            db_entry = _get_state_entry(state, db_name)
            if not db_entry or not isinstance(db_entry[1], PickleObject):
                skipped.append((item, f"target database {db_name!r} not found"))
                continue
            db_obj = db_entry[1]
            target_dk = next((dk for dk in db_obj.dict_items if as_str(dk) == ek_name), None)
            if target_dk is None or not isinstance(db_obj.dict_items[target_dk], tuple):
                skipped.append((item, f"target event {ek_name!r} missing"))
                continue
            cur_tup = db_obj.dict_items[target_dk]
            if not (0 <= tidx < len(cur_tup)):
                skipped.append((item, "tuple index out of range"))
                continue
            cur_cond = as_str(cur_tup[tidx])
            if cur_cond not in (None, "False") and opts.conflict_policy == "keep-target":
                skipped.append((item, "event conditional already set in target (keep-target)"))
                continue
            if not opts.dry_run:
                new_tup = list(cur_tup)
                new_tup[tidx] = _adapt_val(copy.deepcopy(entry["value"]))
                db_obj.dict_items[target_dk] = tuple(new_tup)
                touched_attrs.add(db_name)
            restored.append(item)
            continue

        # L4 state value restore (optional_state)
        if item.kind == "state_value":
            key_name = str(item.meta.get("key", ""))
            if key_name in protected:
                skipped.append((item, "protected vanilla key"))
                continue
            existing = _get_state_entry(state, key_name)
            if not opts.dry_run:
                rk = existing[0] if existing is not None else _adapt_top_key(entry.get("raw_key"), key_name, prefer_bytes)
                state[rk] = _adapt_val(copy.deepcopy(entry["value"]))
                touched_attrs.add(key_name)
            restored.append(item)
            continue

        # L4 _mas_previous_moni_state[idx] restore
        if item.kind == "moni_state_item":
            idx = int(item.meta.get("moni_state_index", -1))
            me = _get_state_entry(state, "_mas_previous_moni_state")
            if not me or not isinstance(me[1], tuple) or not (0 <= idx < len(me[1])):
                skipped.append((item, "target _mas_previous_moni_state incompatible"))
                continue
            if not opts.dry_run:
                lst = list(me[1])
                lst[idx] = _adapt_val(copy.deepcopy(entry["value"]))
                state[me[0]] = tuple(lst)
                touched_attrs.add("_mas_previous_moni_state")
            restored.append(item)
            continue

        # L4 _preferences.<key> restore (e.g. language)
        if item.kind == "prefs_value":
            pk = str(item.meta.get("prefs_key", ""))
            pe = _get_state_entry(state, "_preferences")
            if not pe or not isinstance(pe[1], PickleObject) or not isinstance(pe[1].state, dict):
                skipped.append((item, "target _preferences missing"))
                continue
            p_existing = _get_state_entry(pe[1].state, pk)
            if not opts.dry_run:
                prk = p_existing[0] if p_existing is not None else _adapt_top_key(entry.get("raw_key"), pk, prefer_bytes)
                pe[1].state[prk] = _adapt_val(copy.deepcopy(entry["value"]))
                touched_attrs.add("_preferences")
            restored.append(item)
            continue

        # L4 _seen_translates set restore
        if item.kind == "clear_set":
            skey = str(item.meta.get("clear_set_key", ""))
            existing = _get_state_entry(state, skey)
            if not opts.dry_run:
                rk = existing[0] if existing is not None else _adapt_top_key(entry.get("raw_key"), skey, prefer_bytes)
                state[rk] = _adapt_val(copy.deepcopy(entry["value"]))
                touched_attrs.add(skey)
            restored.append(item)
            continue

        # List item restore (optional_state _mas_acs_*_list or ephemeral event_list)
        if item.kind == "list_item":
            lkey = str(item.meta.get("list_key", ""))
            le = _get_state_entry(state, lkey)
            if not le or not isinstance(le[1], PickleObject):
                skipped.append((item, f"target list {lkey!r} missing"))
                continue
            val = _adapt_val(copy.deepcopy(entry["value"]))
            val_s = as_str(val)
            if val_s is not None and any(as_str(x) == val_s for x in le[1].list_items):
                skipped.append((item, f"value {val_s!r} already present in {lkey!r}"))
                continue
            if not opts.dry_run:
                le[1].list_items.append(val)
                touched_attrs.add(lkey)
            restored.append(item)
            continue

        skipped.append((item, f"unsupported item kind {item.kind!r}"))

    new_size = orig_size
    out_p_str: str | None = None
    out_m_str: str | None = None

    if not opts.dry_run:
        for attr_name in touched_attrs:
            _touch_changed(changed_dict, attr_name, prefer_bytes=prefer_bytes)
        out_p = Path(output_persistent_path)
        compressed = save_persistent_ir(ir, out_p, verify_roundtrip=True)
        new_size = len(compressed)
        out_p_str = str(out_p)
        if mcal_data is not None and output_mcal_path and mcal_changed:
            out_m = Path(output_mcal_path)
            atomic_write_bytes(out_m, json.dumps(mcal_data, ensure_ascii=False).encode("utf-8"))
            out_m_str = str(out_m)

    return RestoreResult(
        manifest=manifest,
        restored_items=restored,
        skipped_items=skipped,
        output_persistent_path=out_p_str,
        output_mcal_path=out_m_str,
        orig_size_bytes=orig_size,
        new_size_bytes=new_size,
    )
