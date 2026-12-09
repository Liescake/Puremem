"""Core MAS persistent memory scanner, transformer, and purifier engine."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from .diagnostics import diagnose_affection_state
from .engine_compat import (
    clear_stale_affection_v1_for_v2_target,
    detect_ir_engine,
    downgrade_affection_v2_to_v1,
    needs_affection_v1_to_v2_sync,
    needs_affection_v2_to_v1_downgrade,
    normalize_version_number_for_target,
    sync_affection_v1_to_v2,
    transpile_ir,
)
from .models import CleanOptions, CleanResult, Finding, ScanReport
from .pickle_ir import (
    GlobalRef,
    InvalidPersistentError,
    PickleObject,
    Py2Bytes,
    Py2Unicode,
    as_str,
    atomic_write_bytes,
    load_persistent_ir,
    save_persistent_ir,
)
from .profiles import EffectiveProfile, ProfileRegistry, parse_version_tuple
from .stash import StashCollector, save_stash_package

_RE_PERSISTENT_REF = re.compile(r"\bpersistent\.([A-Za-z_][A-Za-z0-9_]*)")

_EVENT_DATABASES = (
    "event_database",
    "greeting_database",
    "farewell_database",
    "_mas_game_database",
    "_mas_compliments_database",
    "_mas_apology_database",
    "_mas_story_database",
    "_mas_songs_database",
    "_mas_windowreacts_database",
)

_GIFT_QUEUE_EVENTS = {
    "mas_reaction_gift_generic_sprite_json",
    "mas_reaction_gift_generic",
    "mas_reaction_gift_connector1",
    "mas_reaction_gift_connector2",
    "mas_reaction_gift_connector3",
    "mas_reaction_end",
}


OUTFIT_PRESET_SUBMOD_KEYWORDS: tuple[str, ...] = (
    "selector city",
    "selectorcity",
    "auto outfit",
    "auto hair",
    "outfit selector",
    "fast outfit",
    "clothing saver",
    "ultimate random",
    "hair selector",
    "sprite selector",
    "cosplay",
    "outfit",
    "wardrobe",
    "closet",
    "dressup",
    "clothes preset",
    "换装",
    "衣橱",
)

_SPRITEPACK_DB_NAMES: frozenset[str] = frozenset(
    {
        "_mas_selspr_clothes_db",
        "_mas_selspr_hair_db",
        "_mas_selspr_acs_db",
        "_mas_filereacts_sprite_gifts",
        "_mas_filereacts_reacted_map",
        "_mas_sprites_json_gifted_sprites",
    }
)

OUTFIT_PRESET_CROSS_WARN_TAG = "[outfit-preset-cross]"


def _is_outfit_preset_submod_name(name: str) -> bool:
    low = name.strip().lower()
    if not low:
        return False
    return any(kw in low for kw in OUTFIT_PRESET_SUBMOD_KEYWORDS)


def _is_spritepack_finding(f: Finding) -> bool:
    if (f.submod_hint or "").lower() == "spritepacks":
        return True
    if str(f.meta.get("db", "")) in _SPRITEPACK_DB_NAMES:
        return True
    if f.id.startswith(("L4:acs:", "L4:state:_mas_monika_clothes", "L4:state:_mas_monika_hair")):
        return True
    return False


def detect_outfit_preset_cross_warning(
    report: ScanReport,
    keep_finding_ids: set[str] | None = None,
    keep_submods: set[str] | None = None,
) -> tuple[int, list[str]] | None:
    """Detect cleaning/removing Spritepacks while keeping an outfit/preset submod.

    Returns ``(cleaned_spritepack_count, matched_outfit_submod_names)`` if both
    conditions hold, otherwise ``None``.
    """
    keep_ids = keep_finding_ids or set()
    keep_mods = keep_submods or set()

    cleaned_spritepack_count = 0
    kept_outfit_submods: set[str] = set()
    cleaned_submods: set[str] = set()

    for f in report.findings:
        is_kept = (
            f.action == "review"
            or f.id in keep_ids
            or (bool(f.submod_hint) and f.submod_hint in keep_mods)
        )
        if not is_kept:
            if _is_spritepack_finding(f):
                cleaned_spritepack_count += 1
            if f.submod_hint:
                cleaned_submods.add(f.submod_hint)
        else:
            if f.submod_hint and _is_outfit_preset_submod_name(f.submod_hint):
                kept_outfit_submods.add(f.submod_hint)

    if cleaned_spritepack_count == 0:
        return None

    for name in keep_mods:
        if _is_outfit_preset_submod_name(name):
            kept_outfit_submods.add(name)

    # Also catch outfit/preset submods already allowed by the target profile / overlays
    # (present in registered_submods with zero unkept findings to clean)
    for reg_name in report.registered_submods:
        if _is_outfit_preset_submod_name(reg_name) and reg_name not in cleaned_submods:
            kept_outfit_submods.add(reg_name)

    for ov in report.applied_overlays:
        if _is_outfit_preset_submod_name(ov):
            kept_outfit_submods.add(ov)

    if not kept_outfit_submods:
        return None

    return cleaned_spritepack_count, sorted(kept_outfit_submods)


def format_outfit_preset_cross_warning(cleaned_count: int, submods: list[str]) -> str:
    """Plain-language warning message for CLI/report logs."""
    mods_str = ", ".join(submods)
    return (
        f"检测到你清理了 {cleaned_count} 项服装/发型/配饰（Spritepacks），但保留了换装相关模组（{mods_str}）。"
        "如果之前保存的装扮预设里用到了这些已清理的服饰，在目标版本点击一键换装可能会报错；"
        "建议同步补装对应精灵包，或进游戏后删除旧预设。"
    )


def _find_foreign_globals(
    node: Any,
    profile_or_allowed: EffectiveProfile | set[str],
) -> list[str]:
    """Iteratively collect any GlobalRef qualnames not allowed by `profile_or_allowed` (F-7)."""
    if isinstance(profile_or_allowed, EffectiveProfile):
        is_allowed = profile_or_allowed.is_allowed_global
    else:
        allowed_set = profile_or_allowed
        is_allowed = lambda q: q in allowed_set  # noqa: E731

    found: list[str] = []
    visited: set[int] = set()
    stack: list[Any] = [node]

    while stack:
        cur = stack.pop()
        if isinstance(cur, GlobalRef):
            if not is_allowed(cur.qualname):
                found.append(cur.qualname)
            continue
        if cur is None or isinstance(cur, (int, float, bool, Py2Bytes, Py2Unicode, str, bytes)):
            continue
        nid = id(cur)
        if nid in visited:
            continue
        visited.add(nid)

        if isinstance(cur, (list, tuple)):
            stack.extend(cur)
        elif isinstance(cur, dict):
            for k, v in cur.items():
                stack.append(k)
                stack.append(v)
        elif isinstance(cur, PickleObject):
            stack.append(cur.callable_ref)
            stack.append(cur.args)
            if cur.has_state:
                stack.append(cur.state)
            stack.extend(cur.list_items)
            for k, v in cur.dict_items.items():
                stack.append(k)
                stack.append(v)
    return found


def _get_state_entry(state: dict[Any, Any], key_name: str) -> tuple[Any, Any] | None:
    """Find (raw_key, value) in persistent state dict by string key name."""
    for k, v in state.items():
        if as_str(k) == key_name:
            return k, v
    return None


def _touch_changed(changed_dict: dict[Any, Any] | None, attr_name: str) -> None:
    """Synchronize Ren'Py `persistent._changed[attr_name]` timestamp on any mutation (F-5)."""
    if changed_dict is None or not attr_name:
        return
    ts = time.time()
    existing = _get_state_entry(changed_dict, attr_name)
    if existing:
        changed_dict[existing[0]] = ts
    else:
        changed_dict[Py2Bytes(attr_name.encode("utf-8"))] = ts


def _is_allowed_any_event(profile: EffectiveProfile, event_id: str) -> bool:
    return any(profile.is_allowed_db_entry(db, event_id) for db in _EVENT_DATABASES)


def _to_ir_value(val: Any, template_val: Any = None) -> Any:
    """Convert plain JSON value into IR-compatible Py2Bytes/Py2Unicode when needed."""
    if isinstance(val, str):
        if isinstance(template_val, Py2Bytes):
            return Py2Bytes(val.encode("utf-8"))
        return Py2Unicode(val)
    return val


def _pick_translation_submod_hint(reg_submods: dict[str, str], fallback: str) -> str:
    """Pick the actual translation patch submod name (ignoring helper mods like Ignore Translation Conflicts)."""
    for sn in reg_submods:
        low = sn.lower()
        if any(bad in low for bad in ("ignore", "conflict", "fixer")):
            continue
        if any(w in low for w in ("chinese", "patch", "trans", "lang", "汉化")):
            return sn
    return fallback


class PersistentPurifier:
    """Scans, transforms, and purifies MAS persistent (and optional db.mcal) files
    according to a pluggable `EffectiveProfile`."""

    def __init__(self, profile: EffectiveProfile | None = None) -> None:
        self.profile: EffectiveProfile = profile or ProfileRegistry().resolve()
        self.wl = self.profile

    def _hint(self, name: str, db_name: str | None = None, default: str | None = None) -> str | None:
        return self.profile.infer_submod_hint(name, db_name=db_name) or default

    def scan(
        self,
        persistent_path: Path | str,
        mcal_path: Path | str | None = None,
        options: CleanOptions | None = None,
    ) -> tuple[Any, ScanReport]:
        """Load persistent IR and produce a structured ScanReport without mutating disk."""
        opts = options or CleanOptions()
        if opts.mode not in ("strict", "conservative"):
            raise ValueError(f"Unsupported mode {opts.mode!r}; expected 'strict' or 'conservative'")

        p_path = Path(persistent_path)
        ir = load_persistent_ir(str(p_path))
        if not isinstance(ir, PickleObject) or not isinstance(ir.state, dict):
            raise InvalidPersistentError(
                "Invalid Ren'Py persistent file: root object is not renpy.persistent.Persistent."
            )

        state: dict[Any, Any] = ir.state
        ver_entry = _get_state_entry(state, "version_number")
        mas_ver = as_str(ver_entry[1]) if ver_entry else None

        warnings: list[str] = []
        src_v = parse_version_tuple(mas_ver)
        dst_v = parse_version_tuple(self.profile.mas_version)
        if src_v and dst_v and src_v > dst_v:
            eol_note = (
                " Legacy 0.12.x/2.x mobile forks are end-of-life; one-way upgrade to modern MAS "
                "(0.12.20 / 0.13.0) is strongly recommended over backporting."
                if (dst_v < (0, 12, 18) or self.profile.affection_version == 1)
                else ""
            )
            warnings.append(
                f"Downgrade warning: source version ({mas_ver}) is newer than target profile "
                f"({self.profile.id} / {self.profile.mas_version}).{eol_note}"
            )
        aff_diag = diagnose_affection_state(state)
        if aff_diag.status in ("warning", "corrupted"):
            for issue in aff_diag.issues:
                warnings.append(f"Affection diagnostic ({aff_diag.status}): {issue}")
        if self.profile.blocked_transforms:
            warnings.append(
                f"Security notice: profile declares Python transform plugin(s) {self.profile.blocked_transforms}, "
                "which are disabled by default (pass --allow-transforms to opt in)."
            )

        # Extract registered submods
        reg_submods: dict[str, str] = {}
        submod_entry = _get_state_entry(state, "_mas_submod_version_data")
        if submod_entry and isinstance(submod_entry[1], PickleObject):
            for sk, sv in submod_entry[1].dict_items.items():
                sks = as_str(sk)
                svs = as_str(sv)
                if sks is not None:
                    reg_submods[sks] = svs or repr(sv)

        findings: list[Finding] = []
        renamed_sources: set[str] = set()
        mapped_fields: set[str] = set()

        # --- TRANSFORM: Cross-engine IR transpilation (Ren'Py 8 <-> Ren'Py 6.99) ---
        src_engine = detect_ir_engine(ir)
        dst_engine = self.profile.target_engine
        if opts.apply_transforms and dst_engine and src_engine != dst_engine:
            findings.append(
                Finding(
                    id=f"TRANSFORM:engine:{src_engine}_to_{dst_engine}",
                    layer="TRANSFORM",
                    category="engine_transpile",
                    severity="info",
                    location=f"engine ({src_engine} -> {dst_engine})",
                    action="map",
                    detail=(
                        f"Cross-engine IR transpilation ({src_engine} -> {dst_engine}): "
                        "map Revertable namespaces, bytes/datetime codecs, attribute key types, and _preferences."
                    ),
                    submod_hint=self.profile.id,
                    meta={"engine_transpile": True, "src_engine": src_engine, "dst_engine": dst_engine},
                )
            )

        # --- TRANSFORM: Legacy MAS affection v2 -> v1 downgrade (only for v1 targets) ---
        if opts.apply_transforms and needs_affection_v2_to_v1_downgrade(
            state,
            self.profile.mas_version,
            target_affection_version=self.profile.affection_version,
        ):
            findings.append(
                Finding(
                    id="TRANSFORM:affection:v2_to_v1",
                    layer="TRANSFORM",
                    category="affection_downgrade",
                    severity="info",
                    location="persistent._mas_affection (v2 -> v1)",
                    action="map",
                    detail=(
                        f"Convert MAS v2 encrypted _mas_affection_data to legacy v1 _mas_affection dict "
                        f"for target MAS {self.profile.mas_version}"
                    ),
                    submod_hint=self.profile.id,
                    meta={"affection_v2_to_v1": True},
                )
            )

        # --- TRANSFORM: Legacy MAS affection v1 -> v2 stale-blob sync (v1 -> v2 targets) ---
        if opts.apply_transforms and needs_affection_v1_to_v2_sync(
            state,
            mas_ver,
            self.profile.mas_version,
            target_affection_version=self.profile.affection_version,
        ):
            findings.append(
                Finding(
                    id="TRANSFORM:affection:v1_to_v2_sync",
                    layer="TRANSFORM",
                    category="affection_upgrade",
                    severity="info",
                    location="persistent._mas_affection_data (v1 -> v2 sync)",
                    action="map",
                    detail=(
                        f"Clear stale v2 _mas_affection_data so target MAS {self.profile.mas_version} "
                        f"natively migrates newer legacy v1 _mas_affection"
                    ),
                    submod_hint=self.profile.id,
                    meta={"affection_v1_to_v2_sync": True},
                )
            )

        # --- TRANSFORM: Declarative field renames & value maps ---
        if opts.apply_transforms:
            for src_key, dst_key in self.profile.field_renames.items():
                entry = _get_state_entry(state, src_key)
                if entry is not None:
                    renamed_sources.add(src_key)
                    findings.append(
                        Finding(
                            id=f"TRANSFORM:rename:{src_key}",
                            layer="TRANSFORM",
                            category="field_rename",
                            severity="info",
                            location=f"persistent.{src_key} -> persistent.{dst_key}",
                            action="rename",
                            detail=f"Rename field {src_key!r} -> {dst_key!r} per target profile",
                            submod_hint=self.profile.id,
                            meta={"src_key": src_key, "dst_key": dst_key},
                        )
                    )

            for field_name, vmap in self.profile.value_maps.items():
                entry = _get_state_entry(state, field_name)
                if entry is None:
                    continue
                cur_str = as_str(entry[1])
                if cur_str is not None and cur_str in vmap:
                    mapped_val = vmap[cur_str]
                    mapped_fields.add(field_name)
                    findings.append(
                        Finding(
                            id=f"TRANSFORM:map:{field_name}",
                            layer="TRANSFORM",
                            category="value_map",
                            severity="info",
                            location=f"persistent.{field_name}",
                            action="map",
                            detail=f"Map value {cur_str!r} -> {mapped_val!r} per target profile",
                            submod_hint=self.profile.id,
                            meta={
                                "key": field_name,
                                "mapped_to": _to_ir_value(mapped_val, template_val=entry[1]),
                            },
                        )
                    )

        # --- L1 & L2: Top-level keys & foreign GLOBAL references ---
        for raw_k, val in state.items():
            ks = as_str(raw_k)
            if ks is None:
                continue
            if ks in self.profile.protected_keys or ks in renamed_sources:
                continue

            foreign_globals = sorted(set(_find_foreign_globals(val, self.profile)))
            is_allowed_key = self.profile.is_allowed_top_key(ks)

            if not is_allowed_key:
                if foreign_globals:
                    findings.append(
                        Finding(
                            id=f"L2:top:{ks}",
                            layer="L2",
                            category="foreign_global",
                            severity="critical",
                            location=f"persistent.{ks}",
                            action="delete",
                            detail=f"Non-target attribute referencing external class/func: {', '.join(foreign_globals)}",
                            submod_hint=self._hint(ks),
                            meta={"key": ks, "globals": foreign_globals},
                        )
                    )
                else:
                    action = "review" if opts.mode == "conservative" else "delete"
                    detail = (
                        "Non-target primitive attribute (conservative mode: kept for review)"
                        if action == "review"
                        else "Non-target top-level persistent attribute (will also remove from _changed)"
                    )
                    findings.append(
                        Finding(
                            id=f"L1:top:{ks}",
                            layer="L1",
                            category="top_level_key",
                            severity="warning",
                            location=f"persistent.{ks}",
                            action=action,
                            detail=detail,
                            submod_hint=self._hint(ks),
                            meta={"key": ks},
                        )
                    )
            elif foreign_globals:
                # Target-allowed key/container holding unknown GLOBAL reference
                l2_action_del = "review" if opts.mode == "conservative" else "delete"
                l2_action_rst = "review" if opts.mode == "conservative" else "reset"
                if isinstance(val, PickleObject) and val.dict_items:
                    for dk, dv in val.dict_items.items():
                        fg = sorted(
                            set(_find_foreign_globals(dv, self.profile))
                            | set(_find_foreign_globals(dk, self.profile))
                        )
                        if fg:
                            dks = as_str(dk) or repr(dk)
                            findings.append(
                                Finding(
                                    id=f"L2:dict:{ks}:{dks}",
                                    layer="L2",
                                    category="foreign_global_entry",
                                    severity="critical",
                                    location=f"persistent.{ks}[{dks!r}]",
                                    action=l2_action_del,
                                    detail=f"Native dict entry embeds external class/func reference: {', '.join(fg)}",
                                    submod_hint=self._hint(dks, db_name=ks),
                                    meta={"db": ks, "entry_key": dks, "globals": fg},
                                )
                            )
                elif isinstance(val, PickleObject) and val.list_items:
                    for idx, item in enumerate(val.list_items):
                        fg = sorted(set(_find_foreign_globals(item, self.profile)))
                        if fg:
                            findings.append(
                                Finding(
                                    id=f"L2:list:{ks}:{idx}",
                                    layer="L2",
                                    category="foreign_global_item",
                                    severity="critical",
                                    location=f"persistent.{ks}[{idx}]",
                                    action=l2_action_del,
                                    detail=f"Native list item embeds external class/func reference: {', '.join(fg)}",
                                    submod_hint=self._hint(ks),
                                    meta={"list_key": ks, "index": idx, "globals": fg},
                                )
                            )
                else:
                    findings.append(
                        Finding(
                            id=f"L2:reset:{ks}",
                            layer="L2",
                            category="foreign_global_value",
                            severity="critical",
                            location=f"persistent.{ks}",
                            action=l2_action_rst,
                            detail=f"Native attribute holds external class/func reference: {', '.join(fg := foreign_globals)}",
                            submod_hint=self._hint(ks),
                            meta={"key": ks, "globals": fg, "reset_to": None},
                        )
                    )

        # --- L1: _mas_submod_version_data ---
        if opts.clear_submod_registry and reg_submods:
            for sname, sver in sorted(reg_submods.items()):
                if sname in self.profile.preserve_submod_registry_keys:
                    continue
                action = "review" if opts.mode == "conservative" else "delete"
                findings.append(
                    Finding(
                        id=f"L1:submod_reg:{sname}",
                        layer="L1",
                        category="submod_registry",
                        severity="info",
                        location=f"persistent._mas_submod_version_data[{sname!r}]",
                        action=action,
                        detail=f"Registered submod version entry ({sname} v{sver})",
                        submod_hint=sname,
                        meta={"db": "_mas_submod_version_data", "entry_key": sname},
                    )
                )

        # --- L3: Non-target entries in MAS native databases ---
        already_flagged_db_entries = {
            (f.meta.get("db"), f.meta.get("entry_key"))
            for f in findings
            if f.layer == "L2" and "db" in f.meta
        }
        for db_name in self.profile.databases.keys():
            entry = _get_state_entry(state, db_name)
            if not entry or not isinstance(entry[1], PickleObject):
                continue
            db_obj: PickleObject = entry[1]
            for dk in db_obj.dict_items:
                dks = as_str(dk)
                if dks is None:
                    continue
                if not self.profile.is_allowed_db_entry(db_name, dks) and (db_name, dks) not in already_flagged_db_entries:
                    sev = (
                        "critical"
                        if db_name
                        in (
                            "event_database",
                            "greeting_database",
                            "farewell_database",
                            "_mas_game_database",
                            "_mas_background_MBGdata",
                            "_mas_undo_action_rules",
                            "_mas_filereacts_sprite_gifts",
                        )
                        else "warning"
                    )
                    action = "review" if opts.mode == "conservative" else "delete"
                    detail = (
                        "Non-target database entry (conservative mode: kept for review)"
                        if action == "review"
                        else "Non-target database entry; target environment may lack its definition/assets"
                    )
                    findings.append(
                        Finding(
                            id=f"L3:{db_name}:{dks}",
                            layer="L3",
                            category="database_entry",
                            severity=sev,
                            location=f"persistent.{db_name}[{dks!r}]",
                            action=action,
                            detail=detail,
                            submod_hint=self._hint(dks, db_name=db_name),
                            meta={"db": db_name, "entry_key": dks},
                        )
                    )

        # --- L4: Active state pointing to non-target resources ---
        # 4.1 Background
        bg_entry = _get_state_entry(state, "_mas_current_background")
        if bg_entry and "_mas_current_background" not in mapped_fields:
            bg_val = as_str(bg_entry[1])
            if bg_val and bg_val not in self.profile.vanilla_backgrounds:
                fallback_bg = (
                    "spaceroom"
                    if "spaceroom" in self.profile.vanilla_backgrounds
                    else next(iter(sorted(self.profile.vanilla_backgrounds)), "spaceroom")
                )
                findings.append(
                    Finding(
                        id="L4:state:_mas_current_background",
                        layer="L4",
                        category="active_state",
                        severity="critical",
                        location="persistent._mas_current_background",
                        action="reset",
                        detail=f"Active background {bg_val!r} is not in target profile; reset to {fallback_bg!r}",
                        submod_hint=self._hint(bg_val, default="Custom Room"),
                        meta={"key": "_mas_current_background", "reset_to": Py2Unicode(fallback_bg)},
                    )
                )

        # 4.2 Active topic pointers & event_list
        for topic_key in ("current_monikatopic", "flagged_monikatopic", "monika_topic"):
            te = _get_state_entry(state, topic_key)
            if te and topic_key not in mapped_fields:
                tv = as_str(te[1])
                if tv and not _is_allowed_any_event(self.profile, tv):
                    findings.append(
                        Finding(
                            id=f"L4:state:{topic_key}",
                            layer="L4",
                            category="active_state",
                            severity="critical",
                            location=f"persistent.{topic_key}",
                            action="reset",
                            detail=f"Active topic points to non-target event {tv!r}; reset to None",
                            submod_hint=self._hint(tv),
                            meta={"key": topic_key, "reset_to": None},
                        )
                    )

        has_third_party_sprite_gifts = any(
            f.meta.get("db") == "_mas_filereacts_sprite_gifts" for f in findings
        )
        ev_list_entry = _get_state_entry(state, "event_list")
        if ev_list_entry and isinstance(ev_list_entry[1], PickleObject):
            for idx, item in enumerate(ev_list_entry[1].list_items):
                ev_id = as_str(item[0]) if isinstance(item, tuple) and item else as_str(item)
                if not ev_id or ev_id == "continue_event":
                    continue
                if has_third_party_sprite_gifts and ev_id in _GIFT_QUEUE_EVENTS:
                    findings.append(
                        Finding(
                            id=f"L4:event_list:{idx}:{ev_id}",
                            layer="L4",
                            category="active_state",
                            severity="critical",
                            location=f"persistent.event_list[{idx}] ({ev_id})",
                            action="delete",
                            detail=f"Queued gift reaction {ev_id!r} references removed third-party spritepack gift",
                            submod_hint=self._hint(ev_id, db_name="_mas_filereacts_sprite_gifts", default="Spritepacks"),
                            meta={"list_key": "event_list", "index": idx},
                        )
                    )
                elif ev_id not in _GIFT_QUEUE_EVENTS and not _is_allowed_any_event(self.profile, ev_id):
                    findings.append(
                        Finding(
                            id=f"L4:event_list:{idx}:{ev_id}",
                            layer="L4",
                            category="active_state",
                            severity="critical",
                            location=f"persistent.event_list[{idx}] ({ev_id})",
                            action="delete",
                            detail=f"Queued event {ev_id!r} is not in target profile",
                            submod_hint=self._hint(ev_id),
                            meta={"list_key": "event_list", "index": idx},
                        )
                    )

        # 4.3 Equipped accessories (_mas_acs_*_list)
        if self.profile.databases.get("_mas_selspr_acs_db"):
            for raw_k, val in state.items():
                ks = as_str(raw_k)
                if ks and ks.startswith("_mas_acs_") and ks.endswith("_list") and isinstance(val, PickleObject):
                    for item in val.list_items:
                        acs_id = as_str(item)
                        if acs_id and not self.profile.is_allowed_db_entry("_mas_selspr_acs_db", acs_id):
                            findings.append(
                                Finding(
                                    id=f"L4:acs:{ks}:{acs_id}",
                                    layer="L4",
                                    category="active_state",
                                    severity="critical",
                                    location=f"persistent.{ks}",
                                    action="delete",
                                    detail=f"Equipped non-target accessory {acs_id!r} will be unequipped",
                                    submod_hint=self._hint(acs_id, db_name="_mas_selspr_acs_db", default="Spritepacks"),
                                    meta={"list_key": ks, "value": acs_id},
                                )
                            )

        # 4.3b Active clothes & hair (_mas_monika_clothes / _mas_monika_hair)
        for state_key, db_name in (
            ("_mas_monika_clothes", "_mas_selspr_clothes_db"),
            ("_mas_monika_hair", "_mas_selspr_hair_db"),
        ):
            if self.profile.databases.get(db_name) and state_key not in mapped_fields:
                se = _get_state_entry(state, state_key)
                if se:
                    sv = as_str(se[1])
                    if sv and sv != "def" and not self.profile.is_allowed_db_entry(db_name, sv):
                        findings.append(
                            Finding(
                                id=f"L4:state:{state_key}",
                                layer="L4",
                                category="active_state",
                                severity="critical",
                                location=f"persistent.{state_key}",
                                action="reset",
                                detail=f"Equipped non-target {state_key} {sv!r} is not in target profile; reset to 'def'",
                                submod_hint=self._hint(sv, db_name=db_name, default="Spritepacks"),
                                meta={"key": state_key, "reset_to": Py2Unicode("def")},
                            )
                        )

        # 4.4 _mas_previous_moni_state
        moni_state_entry = _get_state_entry(state, "_mas_previous_moni_state")
        if moni_state_entry and isinstance(moni_state_entry[1], tuple) and len(moni_state_entry[1]) >= 2:
            ms = moni_state_entry[1]
            c_val = as_str(ms[0])
            h_val = as_str(ms[1])
            if (
                c_val
                and self.profile.databases.get("_mas_selspr_clothes_db")
                and not self.profile.is_allowed_db_entry("_mas_selspr_clothes_db", c_val)
            ):
                findings.append(
                    Finding(
                        id="L4:moni_state:clothes",
                        layer="L4",
                        category="active_state",
                        severity="critical",
                        location="persistent._mas_previous_moni_state[0]",
                        action="reset",
                        detail=f"Equipped non-target clothes {c_val!r}; reset to {self.profile.vanilla_clothes_default!r}",
                        submod_hint=self._hint(c_val, db_name="_mas_selspr_clothes_db", default="Spritepacks"),
                        meta={"moni_state_index": 0, "reset_to": Py2Unicode(self.profile.vanilla_clothes_default)},
                    )
                )
            if (
                h_val
                and self.profile.databases.get("_mas_selspr_hair_db")
                and not self.profile.is_allowed_db_entry("_mas_selspr_hair_db", h_val)
            ):
                findings.append(
                    Finding(
                        id="L4:moni_state:hair",
                        layer="L4",
                        category="active_state",
                        severity="critical",
                        location="persistent._mas_previous_moni_state[1]",
                        action="reset",
                        detail=f"Equipped non-target hair {h_val!r}; reset to {self.profile.vanilla_hair_default!r}",
                        submod_hint=self._hint(h_val, db_name="_mas_selspr_hair_db", default="Spritepacks"),
                        meta={"moni_state_index": 1, "reset_to": Py2Unicode(self.profile.vanilla_hair_default)},
                    )
                )

        # 4.5 Language preference & _seen_translates
        prefs_entry = _get_state_entry(state, "_preferences")
        if (
            opts.reset_language
            and prefs_entry
            and isinstance(prefs_entry[1], PickleObject)
            and isinstance(prefs_entry[1].state, dict)
        ):
            lang_entry = _get_state_entry(prefs_entry[1].state, "language")
            if lang_entry and lang_entry[1] is not None:
                lang_str = as_str(lang_entry[1]) or repr(lang_entry[1])
                if lang_str.lower() not in self.profile.preserve_languages:
                    lang_hint = _pick_translation_submod_hint(
                        reg_submods,
                        "MAS Chinese Patch" if "chin" in lang_str.lower() else f"Translation ({lang_str})",
                    )
                    findings.append(
                        Finding(
                            id="L4:prefs:language",
                            layer="L4",
                            category="translation_state",
                            severity="warning",
                            location="persistent._preferences.language",
                            action="reset",
                            detail=f"UI language is {lang_str!r}; reset to None for vanilla target",
                            submod_hint=lang_hint,
                            meta={"prefs_key": "language", "reset_to": None, "language": lang_str},
                        )
                    )

        if opts.clear_seen_translates and not self.profile.preserve_seen_translates:
            tr_entry = _get_state_entry(state, "_seen_translates")
            if tr_entry and isinstance(tr_entry[1], PickleObject) and tr_entry[1].args:
                inner = tr_entry[1].args[0] if isinstance(tr_entry[1].args, tuple) and tr_entry[1].args else None
                if isinstance(inner, list) and len(inner) > 0:
                    action = "review" if opts.mode == "conservative" else "clear"
                    trans_hint = _pick_translation_submod_hint(reg_submods, "Translation")
                    findings.append(
                        Finding(
                            id="L4:state:_seen_translates",
                            layer="L4",
                            category="translation_state",
                            severity="info",
                            location="persistent._seen_translates",
                            action=action,
                            detail=f"Contains {len(inner)} seen translation entries",
                            submod_hint=trans_hint,
                            meta={"clear_set_key": "_seen_translates", "count": len(inner)},
                        )
                    )

        # --- L5: Inspect `conditional` expressions inside allowed event entries (F-2: reset to 'False') ---
        for db_name in ("event_database", "greeting_database", "farewell_database"):
            entry = _get_state_entry(state, db_name)
            if not entry or not isinstance(entry[1], PickleObject):
                continue
            for dk, dv in entry[1].dict_items.items():
                dks = as_str(dk)
                if dks is None or not self.profile.is_allowed_db_entry(db_name, dks):
                    continue
                if isinstance(dv, tuple) and len(dv) > 7:
                    cond = as_str(dv[7])
                    if cond:
                        refs = _RE_PERSISTENT_REF.findall(cond)
                        bad_refs = [r for r in refs if not self.profile.is_allowed_top_key(r)]
                        if bad_refs:
                            findings.append(
                                Finding(
                                    id=f"L5:cond:{db_name}:{dks}",
                                    layer="L5",
                                    category="event_conditional",
                                    severity="critical",
                                    location=f"persistent.{db_name}[{dks!r}].conditional",
                                    action="reset",
                                    detail=(
                                        f"Native event conditional references non-target variable(s) {bad_refs} "
                                        f"({cond!r}); disable trigger safely by setting conditional='False' while keeping progress"
                                    ),
                                    submod_hint=self._hint(bad_refs[0]),
                                    meta={
                                        "db": db_name,
                                        "entry_key": dks,
                                        "tuple_index": 7,
                                        "reset_to": Py2Unicode("False"),
                                    },
                                )
                            )

        # --- MCAL: db.mcal JSON calendar inspection ---
        mcal_str: str | None = None
        if opts.clean_mcal and mcal_path is not None and Path(mcal_path).exists():
            mcal_str = str(mcal_path)
            try:
                mcal_data = json.loads(Path(mcal_path).read_text(encoding="utf-8"))
                if isinstance(mcal_data, dict):
                    for month, days in mcal_data.items():
                        if not isinstance(days, dict):
                            continue
                        for day, events in days.items():
                            if not isinstance(events, dict):
                                continue
                            for ename in list(events.keys()):
                                if not self.profile.is_allowed_mcal_event(ename):
                                    action = "review" if opts.mode == "conservative" else "delete"
                                    findings.append(
                                        Finding(
                                            id=f"MCAL:{month}:{day}:{ename}",
                                            layer="MCAL",
                                            category="calendar_entry",
                                            severity="warning",
                                            location=f"db.mcal[{month}/{day}][{ename!r}]",
                                            action=action,
                                            detail=f"Non-target custom calendar event {ename!r}",
                                            submod_hint=self._hint(ename),
                                            meta={"month": month, "day": day, "event_name": ename},
                                        )
                                    )
            except (OSError, json.JSONDecodeError):
                pass

        report = ScanReport(
            source_path=str(p_path),
            mas_version=mas_ver,
            top_level_key_count=len(state),
            registered_submods=reg_submods,
            findings=findings,
            mcal_path=mcal_str,
            target_profile_id=self.profile.id,
            target_mas_version=self.profile.mas_version,
            applied_overlays=list(self.profile.applied_overlays),
            mode=opts.mode,
            warnings=warnings,
            affection_diagnostics=aff_diag,
        )
        cross_warn = detect_outfit_preset_cross_warning(
            report,
            keep_finding_ids=opts.keep_finding_ids,
            keep_submods=opts.keep_submods,
        )
        if cross_warn is not None:
            report.warnings.append(format_outfit_preset_cross_warning(*cross_warn))
        return ir, report

    def clean(
        self,
        persistent_path: Path | str,
        output_persistent_path: Path | str,
        mcal_path: Path | str | None = None,
        output_mcal_path: Path | str | None = None,
        options: CleanOptions | None = None,
    ) -> CleanResult:
        """Scan, optionally run authorized Python transform hooks, and apply purification rules."""
        opts = options or CleanOptions()
        p_path = Path(persistent_path)
        orig_size = p_path.stat().st_size

        ir, report = self.scan(p_path, mcal_path=mcal_path, options=opts)
        state: dict[Any, Any] = ir.state
        changed_entry = _get_state_entry(state, "_changed")
        changed_dict: dict[Any, Any] | None = (
            changed_entry[1] if changed_entry and isinstance(changed_entry[1], dict) else None
        )

        mcal_data: dict[str, Any] | None = None
        if mcal_path and Path(mcal_path).exists():
            try:
                mcal_data = json.loads(Path(mcal_path).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                mcal_data = None

        # Execute explicitly authorized Python transform hooks before applying findings
        executed_transforms: list[str] = []
        if opts.apply_transforms and not opts.dry_run and self.profile.transform_hooks:
            context = {
                "profile": self.profile,
                "options": opts,
                "report": report,
            }
            for tname, hook in zip(self.profile.transform_names, self.profile.transform_hooks):
                hook(ir, mcal_data, context)
                executed_transforms.append(tname)

        applied: list[Finding] = []
        skipped: list[Finding] = []
        mcal_removals: list[tuple[str, str, str]] = []
        list_index_removals: dict[str, list[int]] = {}
        touched_attrs: set[str] = set()
        need_engine_transpile = False
        need_aff_v2_to_v1 = False
        need_aff_v1_to_v2_sync = False

        stash_collector: StashCollector | None = None
        if opts.stash_output_path and not opts.dry_run:
            stash_collector = StashCollector(report=report, source_engine=detect_ir_engine(ir))

        for f in report.findings:
            if (
                f.action == "review"
                or f.id in opts.keep_finding_ids
                or (f.submod_hint and f.submod_hint in opts.keep_submods)
            ):
                skipped.append(f)
                continue

            if f.meta.get("engine_transpile"):
                need_engine_transpile = True
                applied.append(f)
                continue

            if f.meta.get("affection_v2_to_v1"):
                need_aff_v2_to_v1 = True
                applied.append(f)
                continue

            if f.meta.get("affection_v1_to_v2_sync"):
                need_aff_v1_to_v2_sync = True
                applied.append(f)
                continue

            if f.layer == "MCAL":
                if stash_collector is not None and mcal_data is not None:
                    stash_collector.capture_mcal_event(mcal_data, f)
                mcal_removals.append((f.meta["month"], f.meta["day"], f.meta["event_name"]))
                applied.append(f)
                continue

            if not opts.dry_run:
                if stash_collector is not None:
                    stash_collector.capture_before_apply(state, changed_dict, f)
                touched = self._apply_finding(state, changed_dict, f, list_index_removals)
                if touched:
                    touched_attrs.add(touched)
            applied.append(f)

        if not opts.dry_run:
            for list_key, indices in list_index_removals.items():
                le = _get_state_entry(state, list_key)
                if le and isinstance(le[1], PickleObject):
                    for idx in sorted(set(indices), reverse=True):
                        if 0 <= idx < len(le[1].list_items):
                            del le[1].list_items[idx]
                    touched_attrs.add(list_key)

            # F-5: Unified _changed synchronization for all mutated attributes
            for attr_name in touched_attrs:
                _touch_changed(changed_dict, attr_name)

            # Cross-engine IR transpilation (Ren'Py 8 <-> Ren'Py 6.99)
            if need_engine_transpile and self.profile.target_engine:
                ir, transpile_notes = transpile_ir(
                    ir,
                    self.profile.target_engine,
                    target_mas_version=self.profile.mas_version,
                )
                executed_transforms.extend(transpile_notes)

            # Legacy MAS affection v2 -> v1 downgrade (for MAS < 0.12.8 targets like CN801250 / P1.9)
            if need_aff_v2_to_v1 and isinstance(ir, PickleObject) and isinstance(ir.state, dict):
                aff_note = downgrade_affection_v2_to_v1(ir.state)
                if aff_note:
                    executed_transforms.append(aff_note)
                    c_entry = _get_state_entry(ir.state, "_changed")
                    if c_entry and isinstance(c_entry[1], dict):
                        _touch_changed(c_entry[1], "_mas_affection")
                        _touch_changed(c_entry[1], "_mas_aff_backup")

            # Legacy MAS affection v1 -> v2 stale-blob sync (MAS < 0.12.8 -> >= 0.12.8)
            if need_aff_v1_to_v2_sync and isinstance(ir, PickleObject) and isinstance(ir.state, dict):
                sync_note = sync_affection_v1_to_v2(ir.state)
                if sync_note:
                    executed_transforms.append(sync_note)
                    c_entry = _get_state_entry(ir.state, "_changed")
                    if c_entry and isinstance(c_entry[1], dict):
                        for ck in list(c_entry[1].keys()):
                            if as_str(ck) in ("_mas_affection_data", "_mas_affection_backups"):
                                del c_entry[1][ck]
                        _touch_changed(c_entry[1], "_mas_affection_version")
            elif isinstance(ir, PickleObject) and isinstance(ir.state, dict):
                v1_clear_note = clear_stale_affection_v1_for_v2_target(
                    ir.state,
                    report.mas_version,
                    self.profile.mas_version,
                )
                if v1_clear_note:
                    executed_transforms.append(v1_clear_note)
                    c_entry = _get_state_entry(ir.state, "_changed")
                    if c_entry and isinstance(c_entry[1], dict):
                        _touch_changed(c_entry[1], "_mas_affection")
                        _touch_changed(c_entry[1], "_mas_aff_backup")

            if isinstance(ir, PickleObject) and isinstance(ir.state, dict):
                ver_note = normalize_version_number_for_target(ir.state, self.profile.mas_version)
                if ver_note:
                    executed_transforms.append(ver_note)
                    c_entry = _get_state_entry(ir.state, "_changed")
                    if c_entry and isinstance(c_entry[1], dict):
                        _touch_changed(c_entry[1], "version_number")

        new_size = orig_size
        out_p_str: str | None = None
        out_m_str: str | None = None
        stash_p_str: str | None = None
        stashed_count = 0

        if not opts.dry_run:
            out_p = Path(output_persistent_path)
            compressed = save_persistent_ir(ir, out_p, verify_roundtrip=True)
            new_size = len(compressed)
            out_p_str = str(out_p)

            if mcal_data is not None and output_mcal_path:
                for month, day, ename in mcal_removals:
                    if month in mcal_data and day in mcal_data[month]:
                        mcal_data[month][day].pop(ename, None)
                out_m = Path(output_mcal_path)
                atomic_write_bytes(out_m, json.dumps(mcal_data, ensure_ascii=False).encode("utf-8"))
                out_m_str = str(out_m)

            if stash_collector is not None and opts.stash_output_path and stash_collector.items:
                stash_out, stash_manifest = save_stash_package(stash_collector, opts.stash_output_path)
                stash_p_str = str(stash_out)
                stashed_count = len(stash_manifest.items)

        return CleanResult(
            report=report,
            applied_findings=applied,
            skipped_findings=skipped,
            executed_transforms=executed_transforms,
            output_persistent_path=out_p_str,
            output_mcal_path=out_m_str,
            stash_output_path=stash_p_str,
            stashed_count=stashed_count,
            orig_size_bytes=orig_size,
            new_size_bytes=new_size,
        )

    def _apply_finding(
        self,
        state: dict[Any, Any],
        changed_dict: dict[Any, Any] | None,
        f: Finding,
        list_index_removals: dict[str, list[int]],
    ) -> str | None:
        """Apply a single Finding mutation; returns mutated top-level attr name for `_changed` sync."""
        meta = f.meta

        # Declarative field rename (+ sync _changed)
        if f.action == "rename" and "src_key" in meta and "dst_key" in meta:
            src_k = meta["src_key"]
            dst_k = meta["dst_key"]
            src_entry = _get_state_entry(state, src_k)
            if src_entry:
                raw_src_k, val = src_entry
                new_key = Py2Bytes(dst_k.encode("utf-8")) if isinstance(raw_src_k, Py2Bytes) else Py2Unicode(dst_k)
                del state[raw_src_k]
                existing_dst = _get_state_entry(state, dst_k)
                if existing_dst:
                    state[existing_dst[0]] = val
                else:
                    state[new_key] = val
            if changed_dict is not None:
                ce = _get_state_entry(changed_dict, src_k)
                if ce:
                    del changed_dict[ce[0]]
            return dst_k

        # Declarative value map
        if f.action == "map" and "key" in meta and "mapped_to" in meta:
            entry = _get_state_entry(state, meta["key"])
            if entry:
                state[entry[0]] = meta["mapped_to"]
                return meta["key"]
            return None

        # Delete top-level key (+ sync _changed)
        if f.action == "delete" and "key" in meta and "db" not in meta:
            target_k = meta["key"]
            entry = _get_state_entry(state, target_k)
            if entry:
                del state[entry[0]]
            if changed_dict is not None:
                ce = _get_state_entry(changed_dict, target_k)
                if ce:
                    del changed_dict[ce[0]]
            return None

        # Delete entry inside a RevertableDict / dict attribute (F-5: touch parent db key)
        if f.action == "delete" and "db" in meta and "entry_key" in meta:
            db_entry = _get_state_entry(state, meta["db"])
            if db_entry and isinstance(db_entry[1], PickleObject):
                target_ek = meta["entry_key"]
                removed = False
                for dk in list(db_entry[1].dict_items.keys()):
                    if as_str(dk) == target_ek or repr(dk) == target_ek:
                        del db_entry[1].dict_items[dk]
                        removed = True
                if removed:
                    return meta["db"]
            return None

        # Delete list item by index (touched in caller loop)
        if f.action == "delete" and "list_key" in meta and "index" in meta:
            list_index_removals.setdefault(meta["list_key"], []).append(meta["index"])
            return None

        # Delete list item by string value
        if f.action == "delete" and "list_key" in meta and "value" in meta:
            le = _get_state_entry(state, meta["list_key"])
            if le and isinstance(le[1], PickleObject):
                target_val = meta["value"]
                le[1].list_items = [x for x in le[1].list_items if as_str(x) != target_val]
                return meta["list_key"]
            return None

        # Reset top-level key to safe value
        if f.action == "reset" and "key" in meta:
            entry = _get_state_entry(state, meta["key"])
            if entry:
                state[entry[0]] = meta["reset_to"]
                return meta["key"]
            return None

        # Reset _preferences field
        if f.action == "reset" and "prefs_key" in meta:
            pe = _get_state_entry(state, "_preferences")
            if pe and isinstance(pe[1], PickleObject) and isinstance(pe[1].state, dict):
                pk = _get_state_entry(pe[1].state, meta["prefs_key"])
                if pk:
                    pe[1].state[pk[0]] = meta["reset_to"]
                    return "_preferences"
            return None

        # Reset element in _mas_previous_moni_state tuple
        if f.action == "reset" and "moni_state_index" in meta:
            me = _get_state_entry(state, "_mas_previous_moni_state")
            if me and isinstance(me[1], tuple):
                lst = list(me[1])
                idx = meta["moni_state_index"]
                if 0 <= idx < len(lst):
                    lst[idx] = meta["reset_to"]
                    state[me[0]] = tuple(lst)
                    return "_mas_previous_moni_state"
            return None

        # Reset tuple field inside a database entry (e.g., L5 event_database conditional)
        if f.action == "reset" and "db" in meta and "tuple_index" in meta:
            db_entry = _get_state_entry(state, meta["db"])
            if db_entry and isinstance(db_entry[1], PickleObject):
                target_ek = meta["entry_key"]
                for dk, dv in list(db_entry[1].dict_items.items()):
                    if as_str(dk) == target_ek and isinstance(dv, tuple):
                        lst = list(dv)
                        lst[meta["tuple_index"]] = meta["reset_to"]
                        db_entry[1].dict_items[dk] = tuple(lst)
                        return meta["db"]
            return None

        # Clear a __builtin__.set PickleObject (e.g., _seen_translates)
        if f.action == "clear" and "clear_set_key" in meta:
            se = _get_state_entry(state, meta["clear_set_key"])
            if se and isinstance(se[1], PickleObject) and isinstance(se[1].args, tuple) and se[1].args:
                if isinstance(se[1].args[0], list):
                    se[1].args[0].clear()
                    return meta["clear_set_key"]
            return None

        return None
