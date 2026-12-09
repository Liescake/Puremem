"""Automated Profile Extractor for MAS releases, forks, and submods.

Supports both source `.rpy` scripts and compiled Ren'Py `.rpyc` (RENPY RPC2 /
legacy zlib) archives, as well as vanilla spritepack `.json` descriptors under
`mod_assets/monika/j/` and optional reference `persistent` files. Emits
provenance-tracked Target/Overlay Profile JSONs (standalone or incremental
`extends` diffs).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import struct
import zipfile
import zlib
from pathlib import Path
from typing import Any

from . import __version__
from .engine_compat import detect_ir_engine
from .pickle_ir import InvalidPersistentError, PickleObject, Py2Bytes, Py2Unicode, as_str, decode_pickle, load_persistent_ir
from .profiles import ProfileRegistry

_RE_PERSISTENT = re.compile(r"\bpersistent\.([A-Za-z_][A-Za-z0-9_]*)")
_RE_EVENTLABEL = re.compile(r'eventlabel\s*=\s*["\']([A-Za-z0-9_]+)["\']')
_RE_BG_DEF = re.compile(r'MASFilterableBackground\s*\(\s*["\']([A-Za-z0-9_]+)["\']')
_RE_SUBMOD_DEF = re.compile(r'Submod\s*\([^)]*name\s*=\s*["\']([^"\']+)["\']', re.DOTALL)
_RE_GIFTNAME = re.compile(r'giftname\s*=\s*["\']([A-Za-z0-9_ -]+)["\']')
_RE_REACT_KEY = re.compile(r'mas_register_gift_reaction\s*\(\s*["\']([A-Za-z0-9_ -]+)["\']')

# Common Python / Ren'Py method names, file extensions, or class identifiers that match
# `persistent.<token>` in docstrings/comments/code without being real persistent attributes.
_PERSISTENT_FALSE_POSITIVES = {
    "Persistent",
    "__dict__",
    "__class__",
    "__module__",
    "__init__",
    "bak",
    "clear",
    "copy",
    "get",
    "items",
    "json",
    "keys",
    "load",
    "merge",
    "new",
    "old",
    "py",
    "rpy",
    "rpyc",
    "save",
    "set",
    "txt",
    "update",
    "values",
}

_RPC2_HEADER = b"RENPY RPC2"

_TRACKED_DBS = (
    "event_database",
    "greeting_database",
    "farewell_database",
    "_mas_game_database",
    "_mas_event_init_lockdb",
    "_mas_compliments_database",
    "_mas_apology_database",
    "_mas_story_database",
    "_mas_songs_database",
    "_mas_windowreacts_database",
    "_mas_selspr_acs_db",
    "_mas_selspr_clothes_db",
    "_mas_selspr_hair_db",
    "_mas_background_MBGdata",
    "_mas_consumable_map",
    "_mas_undo_action_rules",
    "_mas_filereacts_sprite_gifts",
    "_mas_filereacts_reacted_map",
    "_mas_sprites_json_gifted_sprites",
)


def read_rpyc_slot1_bytes(raw: bytes) -> bytes | None:
    """Extract decompressed slot-1 pickle bytes from raw Ren'Py `.rpyc` (RPC2 or legacy) bytes."""
    if raw.startswith(_RPC2_HEADER):
        pos = len(_RPC2_HEADER)
        while pos + 12 <= len(raw):
            slot, start, length = struct.unpack_from("<III", raw, pos)
            pos += 12
            if slot == 0:
                break
            if slot == 1 and start + length <= len(raw):
                try:
                    return zlib.decompress(raw[start : start + length])
                except zlib.error:
                    return None
        return None
    # Legacy RPC1: raw zlib stream
    try:
        return zlib.decompress(raw)
    except zlib.error:
        return None


def read_rpyc_slot1(rpyc_path: Path | str) -> bytes | None:
    """Extract decompressed slot-1 pickle bytes from a Ren'Py `.rpyc` (RPC2 or legacy) file."""
    return read_rpyc_slot1_bytes(Path(rpyc_path).read_bytes())


def extract_strings_and_labels_from_rpyc_bytes(raw: bytes) -> tuple[list[str], set[str]]:
    """Decode raw `.rpyc` bytes without executing code and collect code strings + Ren'Py label names."""
    payload = read_rpyc_slot1_bytes(raw)
    if not payload:
        return [], set()
    try:
        ir = decode_pickle(payload)
    except InvalidPersistentError:
        return [], set()

    texts: list[str] = []
    labels: set[str] = set()
    seen: set[int] = set()
    stack: list[Any] = [ir]

    while stack:
        node = stack.pop()
        if isinstance(node, (Py2Bytes, Py2Unicode, str)):
            s = as_str(node)
            if s:
                texts.append(s)
            continue
        if node is None or isinstance(node, (bool, int, float)):
            continue
        nid = id(node)
        if nid in seen:
            continue
        seen.add(nid)

        if isinstance(node, (list, tuple)):
            stack.extend(node)
        elif isinstance(node, dict):
            for k, v in node.items():
                stack.append(k)
                stack.append(v)
        elif isinstance(node, PickleObject):
            # Capture Ren'Py AST Label nodes directly (renpy.ast.Label -> state['name'])
            if node.qualname == "renpy.ast.Label" and isinstance(node.state, dict):
                for sk, sv in node.state.items():
                    if as_str(sk) == "name":
                        lname = as_str(sv)
                        if lname and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", lname):
                            labels.add(lname)
            stack.append(node.args)
            if node.has_state:
                stack.append(node.state)
            stack.extend(node.list_items)
            for k, v in node.dict_items.items():
                stack.append(k)
                stack.append(v)

    return texts, labels


def extract_strings_and_labels_from_rpyc(rpyc_path: Path | str) -> tuple[list[str], set[str]]:
    """Decode a `.rpyc` AST without executing code and collect code strings + Ren'Py label names."""
    return extract_strings_and_labels_from_rpyc_bytes(Path(rpyc_path).read_bytes())


def _scan_text_block(
    text: str,
    top_keys: set[str],
    event_labels: set[str],
    backgrounds: set[str],
    submod_names: set[str],
    gift_names: set[str],
) -> None:
    for m in _RE_PERSISTENT.finditer(text):
        key = m.group(1)
        if key not in _PERSISTENT_FALSE_POSITIVES:
            top_keys.add(key)
    for m in _RE_EVENTLABEL.finditer(text):
        event_labels.add(m.group(1))
    for m in _RE_BG_DEF.finditer(text):
        backgrounds.add(m.group(1))
    for m in _RE_SUBMOD_DEF.finditer(text):
        submod_names.add(m.group(1))
    for m in _RE_GIFTNAME.finditer(text):
        gift_names.add(m.group(1))
    for m in _RE_REACT_KEY.finditer(text):
        gift_names.add(m.group(1))


def _scan_spritepack_jsons(game_root: Path) -> dict[str, set[str]]:
    """Scan vanilla spritepack JSON definitions under `mod_assets/monika/j/`."""
    out: dict[str, set[str]] = {
        "_mas_selspr_acs_db": set(),
        "_mas_selspr_clothes_db": set(),
        "_mas_selspr_hair_db": set(),
        "gifts": set(),
    }
    j_dir = game_root / "mod_assets" / "monika" / "j"
    if not j_dir.is_dir():
        return out
    type_map = {
        0: "_mas_selspr_acs_db",
        1: "_mas_selspr_clothes_db",
        2: "_mas_selspr_hair_db",
    }
    for jf in j_dir.glob("*.json"):
        try:
            data = json.loads(jf.read_text(encoding="utf-8", errors="ignore"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        name = data.get("name")
        stype = data.get("type")
        if isinstance(name, str) and stype in type_map:
            out[type_map[stype]].add(name)
        gname = data.get("giftname")
        if isinstance(gname, str) and gname:
            out["gifts"].add(gname)
    return out


def _categorize_label(lbl: str, databases: dict[str, set[str]]) -> None:
    if lbl.startswith("greeting_"):
        databases.setdefault("greeting_database", set()).add(lbl)
    elif lbl.startswith("bye_"):
        databases.setdefault("farewell_database", set()).add(lbl)
    elif lbl.startswith("mas_compliment_"):
        databases.setdefault("_mas_compliments_database", set()).add(lbl)
    elif lbl.startswith("mas_apology_"):
        databases.setdefault("_mas_apology_database", set()).add(lbl)
    elif lbl.startswith("mas_story_"):
        databases.setdefault("_mas_story_database", set()).add(lbl)
    elif lbl.startswith("mas_song_"):
        databases.setdefault("_mas_songs_database", set()).add(lbl)
    elif lbl.startswith("mas_wrs_"):
        databases.setdefault("_mas_windowreacts_database", set()).add(lbl)
    else:
        databases.setdefault("event_database", set()).add(lbl)
    databases.setdefault("_mas_event_init_lockdb", set()).add(lbl)


def scan_mas_game_dir(
    game_dir: Path | str,
    include_submods: bool = False,
) -> dict[str, Any]:
    """Statically scan `.rpy` and `.rpyc` (RENPY RPC2) scripts + spritepack JSONs."""
    root = Path(game_dir)
    # If caller passed MAS root directory containing `game/`, descend into `game/`
    if (root / "game").is_dir() and not (root / "mod_assets").is_dir():
        root = root / "game"

    top_keys: set[str] = set()
    event_labels: set[str] = set()
    ast_labels: set[str] = set()
    backgrounds: set[str] = set()
    submod_names: set[str] = set()
    gift_names: set[str] = set()
    scanned_rpy = 0
    scanned_rpyc = 0

    if not root.exists():
        return {
            "top_level_keys": top_keys,
            "databases": {},
            "vanilla_backgrounds": backgrounds,
            "submod_names": submod_names,
            "stats": {"rpy_files": 0, "rpyc_files": 0},
        }

    def _skip(p: Path) -> bool:
        parts_low = [part.lower() for part in p.parts]
        if not include_submods and "submods" in parts_low:
            return True
        if "cache" in parts_low or "python-packages" in parts_low:
            return True
        return False

    for rpy in root.rglob("*.rpy"):
        if _skip(rpy):
            continue
        try:
            text = rpy.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        scanned_rpy += 1
        _scan_text_block(text, top_keys, event_labels, backgrounds, submod_names, gift_names)

    for rpyc in root.rglob("*.rpyc"):
        if _skip(rpyc):
            continue
        texts, labels = extract_strings_and_labels_from_rpyc(rpyc)
        scanned_rpyc += 1
        ast_labels.update(labels)
        for t in texts:
            _scan_text_block(t, top_keys, event_labels, backgrounds, submod_names, gift_names)

    databases: dict[str, set[str]] = {}
    for lbl in event_labels:
        _categorize_label(lbl, databases)

    # Known MAS event label prefixes discovered directly from AST Label nodes
    for lbl in ast_labels:
        if lbl.startswith(
            (
                "monika_",
                "greeting_",
                "bye_",
                "anni_",
                "mas_compliment_",
                "mas_apology_",
                "mas_story_",
                "mas_song_",
                "mas_wrs_",
                "mas_reaction_",
                "mas_bday_",
                "mas_d25_",
                "mas_f14_",
                "mas_o31_",
                "mas_nye_",
            )
        ):
            _categorize_label(lbl, databases)

    sp = _scan_spritepack_jsons(root)
    for db_name in ("_mas_selspr_acs_db", "_mas_selspr_clothes_db", "_mas_selspr_hair_db"):
        if sp[db_name]:
            databases.setdefault(db_name, set()).update(sp[db_name])
    all_gifts = gift_names | sp["gifts"]
    if all_gifts:
        for gdb in (
            "_mas_filereacts_sprite_gifts",
            "_mas_filereacts_reacted_map",
            "_mas_sprites_json_gifted_sprites",
        ):
            databases.setdefault(gdb, set()).update(all_gifts)

    if backgrounds:
        databases.setdefault("_mas_background_MBGdata", set()).update(backgrounds)

    return {
        "top_level_keys": top_keys,
        "databases": databases,
        "vanilla_backgrounds": backgrounds,
        "submod_names": submod_names,
        "stats": {"rpy_files": scanned_rpy, "rpyc_files": scanned_rpyc},
    }


def _strip_apk_x_prefix(member_name: str) -> str:
    """Normalize Ren'Py Android APK `assets/x-game/x-foo.rpyc` paths to `game/foo.rpyc`."""
    parts = member_name.split("/")
    if parts and parts[0] == "assets":
        parts = parts[1:]
    norm = [p[2:] if p.startswith("x-") else p for p in parts]
    return "/".join(norm)


def scan_mas_apk(
    apk_path: Path | str,
    include_submods: bool = False,
) -> dict[str, Any]:
    """Statically scan `.rpy`, `.rpyc`, and spritepack JSONs inside an Android `.apk` (or `.zip`)."""
    apk = Path(apk_path)
    top_keys: set[str] = set()
    event_labels: set[str] = set()
    ast_labels: set[str] = set()
    backgrounds: set[str] = set()
    submod_names: set[str] = set()
    gift_names: set[str] = set()
    sp: dict[str, set[str]] = {
        "_mas_selspr_acs_db": set(),
        "_mas_selspr_clothes_db": set(),
        "_mas_selspr_hair_db": set(),
        "gifts": set(),
    }
    type_map = {
        0: "_mas_selspr_acs_db",
        1: "_mas_selspr_clothes_db",
        2: "_mas_selspr_hair_db",
    }
    scanned_rpy = 0
    scanned_rpyc = 0
    scanned_json = 0

    with zipfile.ZipFile(apk, "r") as zf:
        for member in zf.namelist():
            if member.endswith("/"):
                continue
            norm = _strip_apk_x_prefix(member)
            low_parts = [p.lower() for p in norm.split("/")]
            if not (norm.startswith("game/") or norm.startswith("renpy/common/")):
                continue
            if "cache" in low_parts or "python-packages" in low_parts:
                continue
            if not include_submods and "submods" in low_parts:
                continue

            if norm.endswith(".rpy"):
                try:
                    text = zf.read(member).decode("utf-8", errors="ignore")
                except (KeyError, RuntimeError):
                    continue
                scanned_rpy += 1
                _scan_text_block(text, top_keys, event_labels, backgrounds, submod_names, gift_names)
            elif norm.endswith(".rpyc"):
                try:
                    raw = zf.read(member)
                except (KeyError, RuntimeError):
                    continue
                texts, labels = extract_strings_and_labels_from_rpyc_bytes(raw)
                scanned_rpyc += 1
                ast_labels.update(labels)
                for t in texts:
                    _scan_text_block(t, top_keys, event_labels, backgrounds, submod_names, gift_names)
            elif norm.startswith("game/mod_assets/monika/j/") and norm.endswith(".json"):
                try:
                    data = json.loads(zf.read(member).decode("utf-8", errors="ignore"))
                except (KeyError, RuntimeError, json.JSONDecodeError):
                    continue
                if isinstance(data, dict):
                    scanned_json += 1
                    name = data.get("name")
                    stype = data.get("type")
                    if isinstance(name, str) and stype in type_map:
                        sp[type_map[stype]].add(name)
                    gname = data.get("giftname")
                    if isinstance(gname, str) and gname:
                        sp["gifts"].add(gname)

    databases: dict[str, set[str]] = {}
    for lbl in event_labels:
        _categorize_label(lbl, databases)
    for lbl in ast_labels:
        if lbl.startswith(
            (
                "monika_",
                "greeting_",
                "bye_",
                "anni_",
                "mas_compliment_",
                "mas_apology_",
                "mas_story_",
                "mas_song_",
                "mas_wrs_",
                "mas_reaction_",
                "mas_bday_",
                "mas_d25_",
                "mas_f14_",
                "mas_o31_",
                "mas_nye_",
            )
        ):
            _categorize_label(lbl, databases)

    for db_name in ("_mas_selspr_acs_db", "_mas_selspr_clothes_db", "_mas_selspr_hair_db"):
        if sp[db_name]:
            databases.setdefault(db_name, set()).update(sp[db_name])
    all_gifts = gift_names | sp["gifts"]
    if all_gifts:
        for gdb in (
            "_mas_filereacts_sprite_gifts",
            "_mas_filereacts_reacted_map",
            "_mas_sprites_json_gifted_sprites",
        ):
            databases.setdefault(gdb, set()).update(all_gifts)
    if backgrounds:
        databases.setdefault("_mas_background_MBGdata", set()).update(backgrounds)

    return {
        "top_level_keys": top_keys,
        "databases": databases,
        "vanilla_backgrounds": backgrounds,
        "submod_names": submod_names,
        "stats": {"rpy_files": scanned_rpy, "rpyc_files": scanned_rpyc, "spritepack_jsons": scanned_json},
    }


def scan_reference_persistent(persistent_path: Path | str) -> dict[str, Any]:
    """Extract schema metadata (keys only, zero personal values) from a persistent file."""
    p = Path(persistent_path)
    sha256 = hashlib.sha256(p.read_bytes()).hexdigest()
    ir = load_persistent_ir(str(p))
    if not isinstance(ir, PickleObject) or not isinstance(ir.state, dict):
        raise InvalidPersistentError("Invalid Ren'Py persistent file")

    state = ir.state
    top_keys: set[str] = set()
    databases: dict[str, set[str]] = {}
    backgrounds: set[str] = set()
    mas_version: str | None = None

    for k, v in state.items():
        ks = as_str(k)
        if ks is None:
            continue
        top_keys.add(ks)
        if ks == "version_number":
            mas_version = as_str(v)
        elif ks in _TRACKED_DBS and isinstance(v, PickleObject):
            keys = {as_str(ek) for ek in v.dict_items if as_str(ek) is not None}
            if keys:
                databases[ks] = keys
                if ks == "_mas_background_MBGdata":
                    backgrounds.update(keys)

    detected_engine = detect_ir_engine(ir)
    return {
        "mas_version": mas_version,
        "target_engine": detected_engine,
        "sha256": sha256,
        "top_level_keys": top_keys,
        "databases": databases,
        "vanilla_backgrounds": backgrounds,
    }


def extract_profile_dict(
    profile_id: str,
    *,
    kind: str = "target",
    name: str | None = None,
    description: str = "",
    mas_version: str | None = None,
    target_engine: str | None = None,
    extends: str | None = None,
    exclude_overlays: list[str] | None = None,
    game_dir: Path | str | None = None,
    apk_path: Path | str | None = None,
    reference_persistent: Path | str | None = None,
    include_submods: bool = False,
    registry: ProfileRegistry | None = None,
) -> dict[str, Any]:
    """Build a provenance-tracked Target or Overlay Profile JSON dict."""
    if kind not in ("target", "overlay"):
        raise ValueError(f"Unsupported kind {kind!r}; expected 'target' or 'overlay'")
    if not game_dir and not apk_path and not reference_persistent:
        raise ValueError("At least one of `game_dir`, `apk_path`, or `reference_persistent` must be provided")

    top_keys: set[str] = set()
    databases: dict[str, set[str]] = {}
    backgrounds: set[str] = set()
    submod_names: set[str] = set()
    detected_ver: str | None = None
    detected_engine: str | None = None
    sources: list[str] = []

    if game_dir:
        res = scan_mas_game_dir(game_dir, include_submods=include_submods or kind == "overlay")
        top_keys.update(res["top_level_keys"])
        for db, ks in res["databases"].items():
            databases.setdefault(db, set()).update(ks)
        backgrounds.update(res["vanilla_backgrounds"])
        submod_names.update(res["submod_names"])
        st = res.get("stats", {})
        sources.append(f"game-dir:{Path(game_dir).name} (rpy={st.get('rpy_files', 0)}, rpyc={st.get('rpyc_files', 0)})")

    if apk_path:
        res = scan_mas_apk(apk_path, include_submods=include_submods or kind == "overlay")
        top_keys.update(res["top_level_keys"])
        for db, ks in res["databases"].items():
            databases.setdefault(db, set()).update(ks)
        backgrounds.update(res["vanilla_backgrounds"])
        submod_names.update(res["submod_names"])
        st = res.get("stats", {})
        sources.append(
            f"apk:{Path(apk_path).name} (rpy={st.get('rpy_files', 0)}, rpyc={st.get('rpyc_files', 0)}, spj={st.get('spritepack_jsons', 0)})"
        )

    if reference_persistent:
        res = scan_reference_persistent(reference_persistent)
        detected_ver = res["mas_version"]
        detected_engine = res["target_engine"]
        top_keys.update(res["top_level_keys"])
        for db, ks in res["databases"].items():
            databases.setdefault(db, set()).update(ks)
        backgrounds.update(res["vanilla_backgrounds"])
        sources.append(f"reference-persistent@sha256:{res['sha256'][:12]} (engine={detected_engine})")

    final_ver = mas_version or detected_ver
    final_engine = target_engine or detected_engine
    doc: dict[str, Any] = {
        "schema_version": 1,
        "kind": kind,
        "id": profile_id,
        "name": name or profile_id,
        "description": description or f"Extracted {kind} profile ({profile_id})",
        "provenance": {
            "sources": sources,
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "generator": f"puremem-extractor/{__version__}",
        },
    }
    if final_ver:
        doc["mas_version"] = final_ver
    if kind == "target" and final_engine:
        doc["target_engine"] = final_engine

    if extends:
        reg = registry or ProfileRegistry()
        base = reg.resolve(target_id=extends, overlay_ids=exclude_overlays or [])
        if kind == "target":
            doc["extends"] = extends

        added_top = sorted(k for k in top_keys if not base.is_allowed_top_key(k))
        if added_top:
            doc["top_level_keys_add"] = added_top

        added_dbs: dict[str, list[str]] = {}
        for db, ks in sorted(databases.items()):
            diff = sorted(ek for ek in ks if not base.is_allowed_db_entry(db, ek))
            if diff:
                added_dbs[db] = diff
        if added_dbs:
            doc["databases_add"] = added_dbs

        added_bgs = sorted(bg for bg in backgrounds if bg not in base.vanilla_backgrounds)
        if added_bgs:
            doc["vanilla_backgrounds_add"] = added_bgs

        if kind == "overlay" and submod_names:
            doc["preserve_submod_registry_keys"] = sorted(submod_names)
    else:
        if kind == "overlay":
            if top_keys:
                doc["top_level_keys_add"] = sorted(top_keys)
            if databases:
                doc["databases_add"] = {db: sorted(ks) for db, ks in sorted(databases.items())}
            if backgrounds:
                doc["vanilla_backgrounds_add"] = sorted(backgrounds)
            if submod_names:
                doc["preserve_submod_registry_keys"] = sorted(submod_names)
        else:
            doc["top_level_keys"] = sorted(top_keys)
            doc["databases"] = {db: sorted(ks) for db, ks in sorted(databases.items())}
            doc["vanilla_backgrounds"] = sorted(backgrounds) or ["spaceroom"]

    return doc


def write_extracted_profile(
    output_path: Path | str,
    profile_dict: dict[str, Any],
) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(profile_dict, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out


def build_overlay_from_findings(
    overlay_id: str,
    findings: list[Any],
    *,
    name: str | None = None,
    description: str = "",
) -> dict[str, Any]:
    """Convert a user-selected list of kept Findings into a reusable Overlay Profile JSON dict."""
    top_keys: set[str] = set()
    allowed_globals: set[str] = set()
    databases: dict[str, set[str]] = {}
    backgrounds: set[str] = set()
    mcal_events: set[str] = set()
    preserve_languages: set[str] = set()
    preserve_seen_translates = False
    preserve_submod_reg: set[str] = set()

    for f in findings:
        meta = getattr(f, "meta", {}) or {}
        cat = getattr(f, "category", "")
        layer = getattr(f, "layer", "")

        for g in meta.get("globals", []):
            allowed_globals.add(g)

        if cat == "submod_registry" and "entry_key" in meta:
            preserve_submod_reg.add(str(meta["entry_key"]))
        elif cat == "translation_state":
            if meta.get("prefs_key") == "language" and meta.get("language"):
                preserve_languages.add(str(meta["language"]))
            elif meta.get("clear_set_key") == "_seen_translates":
                preserve_seen_translates = True
        elif layer in ("L1", "L2") and "key" in meta and "db" not in meta:
            top_keys.add(str(meta["key"]))
        elif "db" in meta and "entry_key" in meta:
            db_name = str(meta["db"])
            ek = str(meta["entry_key"])
            databases.setdefault(db_name, set()).add(ek)
            if db_name == "_mas_background_MBGdata":
                backgrounds.add(ek)
        elif layer == "MCAL" and "event_name" in meta:
            mcal_events.add(str(meta["event_name"]))

    doc: dict[str, Any] = {
        "schema_version": 1,
        "kind": "overlay",
        "id": overlay_id,
        "name": name or overlay_id,
        "description": description or f"Overlay generated from kept findings ({overlay_id})",
        "provenance": {
            "sources": ["user-kept-findings"],
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "generator": f"puremem-extractor/{__version__}",
        },
    }
    if allowed_globals:
        doc["allowed_globals_add"] = sorted(allowed_globals)
    if top_keys:
        doc["top_level_keys_add"] = sorted(top_keys)
    if databases:
        doc["databases_add"] = {db: sorted(ks) for db, ks in sorted(databases.items())}
    if backgrounds:
        doc["vanilla_backgrounds_add"] = sorted(backgrounds)
    if mcal_events:
        doc["mcal_events_add"] = sorted(mcal_events)
    if preserve_languages:
        doc["preserve_languages"] = sorted(preserve_languages)
    if preserve_seen_translates:
        doc["preserve_seen_translates"] = True
    if preserve_submod_reg:
        doc["preserve_submod_registry_keys"] = sorted(preserve_submod_reg)
    return doc
