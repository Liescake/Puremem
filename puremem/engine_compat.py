"""Cross-engine IR transpilation between Ren'Py 6.99 (Python 2.7) and Ren'Py 8.x (Python 3).

Bridges the structural incompatibilities that make Ren'Py 8 / Mobile 0.13 saves
unreadable in Ren'Py 6.99 / PC 0.12.x (and ensures clean forward migration in
the opposite direction):

1. Revertable namespace mapping:
   `renpy.revertable.Revertable*` <-> `renpy.python.Revertable*`
2. Bytes / datetime payload encoding:
   - Py3 -> Py2: unwrap `_codecs.encode(Py2Unicode(s), 'latin1')` into raw `Py2Bytes`.
   - Py2 -> Py3: wrap raw `Py2Bytes` values (e.g. `datetime` payload, `_mas_affection_data`)
     with `_codecs.encode(Py2Unicode(latin1), 'latin1')` so Python 3 unpickles true `bytes`.
3. Object `__dict__` key types (`Persistent.state`, `Preferences.state`, `_changed`):
   - Py3 -> Py2: convert ASCII `Py2Unicode` attribute keys to `Py2Bytes`.
   - Py2 -> Py3: convert `Py2Bytes` attribute keys to `Py2Unicode`.
4. `RevertableDict` / `RevertableList` `BUILD` state compatibility for Ren'Py 6.99.
5. `_preferences` version & key normalization across Ren'Py 8 (v48) <-> Ren'Py 6.99 (v18).
6. `version_number` downgrade/alignment when crossing major engine versions.
"""

from __future__ import annotations

import base64
import struct
from typing import Any

from .pickle_ir import GlobalRef, PickleObject, Py2Bytes, Py2Unicode, as_str

ENGINE_RENPY6_PY2 = "renpy6_py2"
ENGINE_RENPY8_PY3 = "renpy8_py3"

_REVERTABLE_CLASSES = {
    "RevertableDict",
    "RevertableList",
    "RevertableSet",
    "RevertableObject",
}

_RENPY6_PREFERENCES_KEYS = {
    "__version__",
    "afm_after_click",
    "afm_enable",
    "afm_time",
    "desktop_rollback_side",
    "emphasize_audio",
    "fullscreen",
    "joymap",
    "language",
    "mobile_rollback_side",
    "mouse_move",
    "music_volume",
    "mute",
    "pad_enabled",
    "performance_test",
    "physical_size",
    "renderer",
    "self_voicing",
    "sfx_volume",
    "show_empty_window",
    "skip_after_choices",
    "skip_unseen",
    "text_cps",
    "transitions",
    "using_afm_enable",
    "video_image_fallback",
    "virtual_size",
    "voice_sustain",
    "volumes",
    "wait_voice",
}


def detect_ir_engine(ir: Any) -> str:
    """Heuristically detect whether an IR tree came from Ren'Py 8 (Py3) or Ren'Py 6.99 (Py2)."""
    seen: set[int] = set()
    stack: list[Any] = [ir]
    while stack:
        node = stack.pop()
        if isinstance(node, GlobalRef):
            if node.module == "renpy.revertable":
                return ENGINE_RENPY8_PY3
            if node.module == "renpy.python" and node.name in _REVERTABLE_CLASSES:
                return ENGINE_RENPY6_PY2
            if node.module == "_codecs" and node.name == "encode":
                return ENGINE_RENPY8_PY3
            continue
        if node is None or isinstance(node, (bool, int, float, Py2Bytes, Py2Unicode, str, bytes)):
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
            stack.append(node.callable_ref)
            stack.append(node.args)
            if node.has_state:
                stack.append(node.state)
            stack.extend(node.list_items)
            for k, v in node.dict_items.items():
                stack.append(k)
                stack.append(v)
    return ENGINE_RENPY6_PY2


def _is_codecs_encode_obj(node: Any) -> tuple[str, str] | None:
    """If node is `_codecs.encode(str, encoding)`, return `(text, encoding)`."""
    if (
        isinstance(node, PickleObject)
        and node.kind == "reduce"
        and isinstance(node.callable_ref, GlobalRef)
        and node.callable_ref.module == "_codecs"
        and node.callable_ref.name == "encode"
        and isinstance(node.args, tuple)
        and len(node.args) == 2
    ):
        s = as_str(node.args[0])
        enc = as_str(node.args[1])
        if s is not None and enc is not None:
            return s, enc
    return None


def _wrap_bytes_for_py3(raw: bytes) -> PickleObject:
    """Encode raw bytes as `_codecs.encode(unicode_latin1, 'latin1')` for Python 3 Protocol 2."""
    return PickleObject(
        kind="reduce",
        callable_ref=GlobalRef("_codecs", "encode"),
        args=(Py2Unicode(raw.decode("latin1")), Py2Unicode("latin1")),
    )


def _convert_attr_dict_keys(d: dict[Any, Any], to_py2_bytes: bool) -> dict[Any, Any]:
    """Convert `__dict__` / `_changed` attribute keys between Py2Bytes and Py2Unicode."""
    new_d: dict[Any, Any] = {}
    for k, v in d.items():
        if to_py2_bytes and isinstance(k, Py2Unicode):
            try:
                nk: Any = Py2Bytes(k.text.encode("ascii"))
            except UnicodeEncodeError:
                nk = k
            new_d[nk] = v
        elif not to_py2_bytes and isinstance(k, Py2Bytes):
            new_d[Py2Unicode(k.as_text())] = v
        else:
            new_d[k] = v
    return new_d


def transpile_ir(
    ir: Any,
    target_engine: str,
    *,
    target_mas_version: str | None = None,
) -> tuple[Any, list[str]]:
    """Transpile a decoded persistent IR tree in-place/reconstructed for `target_engine`.

    Returns `(new_ir, actions_summary)`.
    """
    if target_engine not in (ENGINE_RENPY6_PY2, ENGINE_RENPY8_PY3):
        raise ValueError(f"Unsupported target_engine: {target_engine!r}")

    to_py2 = target_engine == ENGINE_RENPY6_PY2
    actions: list[str] = []
    stats = {
        "namespaces_mapped": 0,
        "bytes_converted": 0,
        "strings_decoded": 0,
        "dict_keys_converted": 0,
        "prefs_trimmed": 0,
        "version_aligned": 0,
    }

    # Top-level persistent keys whose non-datetime Py2Bytes payloads are genuine binary bytes
    # in Python 3 (MAS base64 affection payloads). All other Py2Bytes (mcname, SHA256 hex
    # digests in dockstat logs, Preferences string fields, etc.) are Python 2 `str` text and
    # must decode to Py2Unicode (`str`) in Python 3.
    _PY3_BINARY_PAYLOAD_KEYS = {"_mas_affection_data", "_mas_affection_backups"}

    # Keyed by (id(node), preserve_bytes_context) so the same Py2Bytes object isn't mis-cached
    memo: dict[tuple[int, bool], Any] = {}

    def _transform(node: Any, preserve_bytes: bool = False) -> Any:
        if node is None or isinstance(node, (bool, int, float, str)):
            return node

        # Unwrap _codecs.encode -> Py2Bytes when targeting Py2
        if to_py2:
            ce = _is_codecs_encode_obj(node)
            if ce is not None:
                text, enc = ce
                stats["bytes_converted"] += 1
                try:
                    return Py2Bytes(text.encode(enc))
                except LookupError:
                    return Py2Bytes(text.encode("latin1"))

        # Convert Py2Bytes when targeting Py3:
        # - True binary contexts (datetime.* constructor args, _mas_affection_data/backups)
        #   must become `_codecs.encode(latin1_str, 'latin1')` so Py3 unpickles `bytes`.
        # - All other Py2Bytes were Python 2 `str` text and must become `Py2Unicode` (`str`).
        if not to_py2 and isinstance(node, Py2Bytes):
            if preserve_bytes:
                stats["bytes_converted"] += 1
                return _wrap_bytes_for_py3(node.data)
            stats["strings_decoded"] += 1
            return Py2Unicode(node.as_text())

        if isinstance(node, (Py2Bytes, Py2Unicode)):
            return node

        if isinstance(node, GlobalRef):
            if to_py2:
                if node.module == "renpy.revertable" and node.name in _REVERTABLE_CLASSES:
                    stats["namespaces_mapped"] += 1
                    return GlobalRef("renpy.python", node.name)
                if node.module == "builtins":
                    stats["namespaces_mapped"] += 1
                    return GlobalRef("__builtin__", node.name)
            else:
                if node.module == "renpy.python" and node.name in _REVERTABLE_CLASSES:
                    stats["namespaces_mapped"] += 1
                    return GlobalRef("renpy.revertable", node.name)
            return node

        memo_key = (id(node), preserve_bytes)
        if memo_key in memo:
            return memo[memo_key]

        if isinstance(node, tuple):
            res_t = tuple(_transform(x, preserve_bytes) for x in node)
            memo[memo_key] = res_t
            return res_t

        if isinstance(node, list):
            res_l: list[Any] = []
            memo[memo_key] = res_l
            for x in node:
                res_l.append(_transform(x, preserve_bytes))
            return res_l

        if isinstance(node, dict):
            res_d: dict[Any, Any] = {}
            memo[memo_key] = res_d
            for k, v in node.items():
                res_d[_transform(k, False)] = _transform(v, preserve_bytes)
            return res_d

        if isinstance(node, PickleObject):
            new_obj = PickleObject(
                kind=node.kind,
                callable_ref=_transform(node.callable_ref, False),
                args=(),
                build_before_items=node.build_before_items,
            )
            memo[memo_key] = new_obj
            is_datetime_obj = (
                isinstance(new_obj.callable_ref, GlobalRef)
                and new_obj.callable_ref.module == "datetime"
            )
            new_obj.args = _transform(node.args, preserve_bytes or is_datetime_obj)
            if node.has_state:
                is_root_persistent = (
                    isinstance(new_obj.callable_ref, GlobalRef)
                    and new_obj.callable_ref.module == "renpy.persistent"
                    and new_obj.callable_ref.name == "Persistent"
                    and isinstance(node.state, dict)
                )
                if is_root_persistent:
                    root_state: dict[Any, Any] = {}
                    for rk, rv in node.state.items():
                        rks = as_str(rk)
                        new_rk = _transform(rk, False)
                        root_state[new_rk] = _transform(
                            rv,
                            preserve_bytes=(rks in _PY3_BINARY_PAYLOAD_KEYS),
                        )
                    new_obj.state = root_state
                else:
                    new_obj.state = _transform(node.state, preserve_bytes)
            new_obj.list_items = [_transform(x, preserve_bytes) for x in node.list_items]
            new_obj.dict_items = {
                _transform(k, False): _transform(v, preserve_bytes)
                for k, v in node.dict_items.items()
            }

            # Ren'Py 6.99 RevertableDict/List expect empty __dict__ state if omitted by Ren'Py 8
            if (
                to_py2
                and isinstance(new_obj.callable_ref, GlobalRef)
                and new_obj.callable_ref.module == "renpy.python"
                and new_obj.callable_ref.name in ("RevertableDict", "RevertableList")
                and not new_obj.has_state
            ):
                new_obj.state = {}
                if new_obj.dict_items or new_obj.list_items:
                    new_obj.build_before_items = False

            return new_obj

        return node

    new_ir = _transform(ir, False)

    # Post-pass for Py2 target: convert Persistent/Preferences/_changed attr keys to Py2Bytes + normalize Preferences
    if to_py2 and isinstance(new_ir, PickleObject) and isinstance(new_ir.state, dict):
        new_ir.state = _convert_attr_dict_keys(new_ir.state, to_py2_bytes=True)
        stats["dict_keys_converted"] += len(new_ir.state)
        for k, v in list(new_ir.state.items()):
            ks = as_str(k)
            if ks == "_changed" and isinstance(v, dict):
                new_ir.state[k] = _convert_attr_dict_keys(v, to_py2_bytes=True)
            elif ks == "_preferences" and isinstance(v, PickleObject) and isinstance(v.state, dict):
                v.state = _convert_attr_dict_keys(v.state, to_py2_bytes=True)
                # Drop Ren'Py 8-only preference fields & downgrade __version__ to 18
                for pk in list(v.state.keys()):
                    pks = as_str(pk)
                    if pks and pks not in _RENPY6_PREFERENCES_KEYS:
                        del v.state[pk]
                        stats["prefs_trimmed"] += 1
                for pk in list(v.state.keys()):
                    if as_str(pk) == "__version__":
                        if isinstance(v.state[pk], int) and v.state[pk] > 18:
                            v.state[pk] = 18

    # Align version_number if targeting an older engine release (e.g. 0.13.0 -> 0.12.20)
    if target_mas_version and isinstance(new_ir, PickleObject) and isinstance(new_ir.state, dict):
        for k in list(new_ir.state.keys()):
            if as_str(k) == "version_number":
                cur_ver = as_str(new_ir.state[k])
                if cur_ver != target_mas_version and to_py2:
                    new_ir.state[k] = Py2Unicode(target_mas_version)
                    stats["version_aligned"] = 1
                break

    if stats["namespaces_mapped"]:
        actions.append(f"Mapped {stats['namespaces_mapped']} Revertable namespace ref(s) for {target_engine}")
    if stats["bytes_converted"]:
        actions.append(f"Converted {stats['bytes_converted']} binary/codec payload(s) for {target_engine}")
    if stats["strings_decoded"]:
        actions.append(f"Decoded {stats['strings_decoded']} Python 2 str field(s) to Unicode for {target_engine}")
    if stats["dict_keys_converted"]:
        actions.append(f"Normalized {stats['dict_keys_converted']} attribute dict key(s) for {target_engine}")
    if stats["prefs_trimmed"]:
        actions.append(f"Removed {stats['prefs_trimmed']} Ren'Py 8-only _preferences field(s) & set __version__=18")
    if stats["version_aligned"]:
        actions.append(f"Aligned persistent.version_number -> {target_mas_version!r}")

    return new_ir, actions


def _parse_ver_tuple(v: str | None) -> tuple[int, ...] | None:
    if not v:
        return None
    parts: list[int] = []
    for seg in v.strip().split("."):
        num = ""
        for ch in seg:
            if ch.isdigit():
                num += ch
            else:
                break
        if num:
            parts.append(int(num))
    return tuple(parts) if parts else None


def decode_affection_v2_fields(state: dict[Any, Any]) -> tuple[float, ...] | None:
    """Decode all 7 doubles of MAS v2 `_mas_affection_data` (`!d d d d d d d`)."""
    raw: bytes | None = None
    for k, v in state.items():
        if as_str(k) == "_mas_affection_data":
            if isinstance(v, Py2Bytes):
                raw = v.data
            else:
                ce = _is_codecs_encode_obj(v)
                if ce is not None:
                    text, enc = ce
                    try:
                        raw = text.encode(enc)
                    except LookupError:
                        raw = text.encode("latin1")
            break
    if not raw:
        return None
    try:
        hx = base64.b64decode(raw).decode("ascii")
        packed = bytes.fromhex(hx)
        if len(packed) == 56:
            return struct.unpack("!7d", packed)
        if len(hx) >= 16:
            return (struct.unpack(">d", bytes.fromhex(hx[:16]))[0],)
    except Exception:  # noqa: BLE001
        return None
    return None


def decode_affection_v2_value(state: dict[Any, Any]) -> float | None:
    """Decode the primary affection float from MAS v2 `_mas_affection_data`."""
    fields = decode_affection_v2_fields(state)
    return fields[0] if fields else None


def detect_state_affection_version(state: dict[Any, Any]) -> int | None:
    """Detect whether a persistent state uses MAS affection v2 or legacy v1.

    Authoritatively checks `persistent._mas_affection_version` first (so forks like
    P2.2.5a3 that backport v2 onto a 0.12.5 base are accurately identified as v2),
    falling back to structural presence of `_mas_affection_data` vs `_mas_affection`.
    """
    has_v2_blob = False
    has_v1_dict = False
    for k, v in state.items():
        ks = as_str(k)
        if ks == "_mas_affection_version" and isinstance(v, int) and v >= 1:
            return int(v)
        if ks == "_mas_affection_data" and v is not None:
            has_v2_blob = True
        elif ks == "_mas_affection" and isinstance(v, PickleObject):
            for dk in v.dict_items.keys():
                if as_str(dk) == "affection":
                    has_v1_dict = True
                    break
    if has_v2_blob:
        return 2
    if has_v1_dict:
        return 1
    return None


def needs_affection_v2_to_v1_downgrade(
    state: dict[Any, Any],
    target_mas_version: str | None,
    *,
    target_affection_version: int | None = None,
) -> bool:
    """Return True when downgrading a v2 affection save (`_mas_affection_data`) to a v1 target.

    Honors explicit `target_affection_version` (from Target Profile) first so forks that
    backport Affection v2 onto a < 0.12.8 base (e.g. P2.2.5a3) are NOT falsely downgraded.
    """
    if target_affection_version is not None:
        if target_affection_version >= 2:
            return False
    else:
        vt = _parse_ver_tuple(target_mas_version)
        if not vt or vt >= (0, 12, 8):
            return False
    val = decode_affection_v2_value(state)
    if val is None or val == 0.0:
        return False
    # Check if v1 _mas_affection already carries a matching non-zero value
    for k, v in state.items():
        if as_str(k) == "_mas_affection" and isinstance(v, PickleObject):
            if v.callable_ref == GlobalRef("renpy.python", "RevertableDict"):
                for dk, dv in v.dict_items.items():
                    if as_str(dk) == "affection" and isinstance(dv, (int, float)) and abs(dv - val) < 1e-6:
                        return False
    return True


def downgrade_affection_v2_to_v1(state: dict[Any, Any]) -> str | None:
    """Write v1 `_mas_affection` RevertableDict + `_mas_aff_backup` using the inverse of MAS `_transfer_aff_2nd_gen()`."""
    fields = decode_affection_v2_fields(state)
    if not fields:
        return None
    val = float(fields[0])
    today_exp = float(fields[2]) if len(fields) >= 3 else 0.0
    apologyflag = False
    for k, v in state.items():
        if as_str(k) == "_mas_affection_should_apologise":
            apologyflag = bool(v)
            break
    aff_dict = PickleObject(
        kind="newobj",
        callable_ref=GlobalRef("renpy.python", "RevertableDict"),
        args=(),
        state={},
        dict_items={
            Py2Unicode("affection"): val,
            Py2Unicode("goodexp"): 1,
            Py2Unicode("badexp"): 1,
            Py2Unicode("today_exp"): today_exp,
            Py2Unicode("apologyflag"): apologyflag,
            Py2Unicode("freeze_date"): None,
        },
        build_before_items=False,
    )
    # Use Py2Bytes keys (standard for MAS < 0.12.8 / Ren'Py 6-7)
    aff_key: Any = Py2Bytes(b"_mas_affection")
    bak_key: Any = Py2Bytes(b"_mas_aff_backup")
    for k in list(state.keys()):
        if as_str(k) == "_mas_affection":
            aff_key = k
        elif as_str(k) == "_mas_aff_backup":
            bak_key = k
    state[aff_key] = aff_dict
    state[bak_key] = val
    return f"Converted MAS affection v2 -> v1 ({val:.2f}, today_exp={today_exp:.2f}) for legacy target"


def decode_affection_v1_value(state: dict[Any, Any]) -> float | None:
    """Decode the primary affection float from legacy MAS v1 `_mas_affection` RevertableDict."""
    for k, v in state.items():
        if as_str(k) == "_mas_affection" and isinstance(v, PickleObject):
            for dk, dv in v.dict_items.items():
                if as_str(dk) == "affection" and isinstance(dv, (int, float)):
                    return float(dv)
    return None


def needs_affection_v1_to_v2_sync(
    state: dict[Any, Any],
    source_mas_version: str | None,
    target_mas_version: str | None,
    *,
    target_affection_version: int | None = None,
) -> bool:
    """Return True when upgrading a legacy MAS < 0.12.8 save to >= 0.12.8 that also has a stale v2 blob.

    If a save was previously downgraded to < 0.12.8 and then played there, v1 `_mas_affection`
    contains the newer affection while the leftover `_mas_affection_data` is stale. Clearing the
    stale v2 fields lets MAS >= 0.12.8 natively migrate the latest v1 affection without data loss.
    """
    # Also recognize P-Edition 2.2.x ("0.12.5-P2.2...") which runs MAS 0.12.10-0.12.15 (Affection v2)
    if source_mas_version and "-P2." in source_mas_version:
        return False
    if target_affection_version is not None:
        if target_affection_version < 2:
            return False
    else:
        tv = _parse_ver_tuple(target_mas_version)
        if not tv or tv < (0, 12, 8):
            return False
    sv = _parse_ver_tuple(source_mas_version)
    if not sv or sv >= (0, 12, 8):
        return False
    # Never overwrite v2 if _changed timestamps show _mas_affection_data was updated after _mas_affection
    for k, v in state.items():
        if as_str(k) == "_changed" and isinstance(v, dict):
            ts_v1 = None
            ts_v2 = None
            for ck, cv in v.items():
                cks = as_str(ck)
                if cks == "_mas_affection" and isinstance(cv, (int, float)):
                    ts_v1 = float(cv)
                elif cks == "_mas_affection_data" and isinstance(cv, (int, float)):
                    ts_v2 = float(cv)
            if ts_v1 is not None and ts_v2 is not None and ts_v2 > ts_v1:
                return False
            break
    v1 = decode_affection_v1_value(state)
    v2 = decode_affection_v2_value(state)
    if v1 is None or v2 is None:
        return False
    return abs(v1 - v2) > 1e-6


def sync_affection_v1_to_v2(state: dict[Any, Any]) -> str | None:
    """Clear stale v2 blobs and reset `_mas_affection_version = 1` so MAS's official `_transfer_aff_2nd_gen()` runs."""
    v1 = decode_affection_v1_value(state)
    v2 = decode_affection_v2_value(state)
    if v1 is None or v2 is None:
        return None
    removed = 0
    ver_key: Any = Py2Bytes(b"_mas_affection_version")
    for k in list(state.keys()):
        ks = as_str(k)
        if ks in ("_mas_affection_data", "_mas_affection_backups"):
            del state[k]
            removed += 1
        elif ks == "_mas_affection_version":
            ver_key = k
    if not removed:
        return None
    # Official MAS `_transfer_aff_2nd_gen()` returns early if `_mas_affection_version >= 2`;
    # resetting it to 1 ensures MAS natively runs its own v1 -> v2 transfer formula on launch.
    state[ver_key] = 1
    return (
        f"Cleared stale v2 affection ({v2:.2f}) & reset _mas_affection_version=1 "
        f"so MAS >= 0.12.8 natively migrates newer v1 affection ({v1:.2f})"
    )


def clear_stale_affection_v1_for_v2_target(
    state: dict[Any, Any],
    source_mas_version: str | None,
    target_mas_version: str | None,
) -> str | None:
    """When targeting MAS >= 0.12.8 and v2 affection is authoritative, clear leftover v1 `_mas_affection`.

    MAS >= 0.12.8 unconditionally runs `Transferring affection from v1 to v2` whenever
    `persistent._mas_affection` is non-None, which would overwrite newer v2 progress (e.g. from P2.2.5a3)
    with a stale v1 dict left over from an earlier downgrade.
    """
    tv = _parse_ver_tuple(target_mas_version)
    if not tv or tv < (0, 12, 8):
        return None
    if needs_affection_v1_to_v2_sync(state, source_mas_version, target_mas_version):
        return None
    v1 = decode_affection_v1_value(state)
    v2 = decode_affection_v2_value(state)
    if v1 is None or v1 == 0.0 or v2 is None or v2 == 0.0:
        return None
    cleared = False
    for k in list(state.keys()):
        ks = as_str(k)
        if ks == "_mas_affection" and state[k] is not None:
            state[k] = None
            cleared = True
        elif ks == "_mas_aff_backup" and state[k] is not None:
            state[k] = None
            cleared = True
    if not cleared:
        return None
    return f"Cleared stale v1 affection ({v1:.2f}) to preserve authoritative v2 affection ({v2:.2f})"


def normalize_version_number_for_target(
    state: dict[Any, Any],
    target_mas_version: str | None,
) -> str | None:
    """Normalize `persistent.version_number` for masked v2 forks (e.g. `0.12.5-P2.2.5a3-Sion`) and downgrades.

    1. P-Edition 2.2.x stores `0.12.5-P2.2.5a3-Sion` in `version_number` even though its core is MAS 0.12.15
       (`_mas_affection_version == 2`). Leaving `0.12.5...` intact causes PC MAS >= 0.12.8 to execute `u0128`
       in `updates.rpyc`, which resets `_mas_affection_version = 1` and wipes v2 affection & backups to `0.0`.
    2. On high-to-low downgrades (e.g. `0.12.20 -> 0.12.10`), align `version_number` down to `target_mas_version`.
    """
    tv = _parse_ver_tuple(target_mas_version)
    if not tv or not target_mas_version:
        return None

    ver_key: Any = None
    cur_ver: str | None = None
    aff_ver: int = 0
    for k, v in state.items():
        ks = as_str(k)
        if ks == "version_number":
            ver_key = k
            cur_ver = as_str(v)
        elif ks == "_mas_affection_version" and isinstance(v, int):
            aff_ver = v

    if ver_key is None or not cur_ver:
        return None

    sv = _parse_ver_tuple(cur_ver)
    # Case 1: Masked v2 fork version string (< 0.12.8 prefix with _mas_affection_version >= 2, e.g. 0.12.5-P2.2.5a3)
    if sv and sv < (0, 12, 8) and aff_ver >= 2 and tv >= (0, 12, 8):
        effective_ver = "0.12.15" if tv >= (0, 12, 15) else target_mas_version
        val_obj = Py2Bytes(effective_ver.encode("ascii")) if isinstance(state[ver_key], Py2Bytes) else Py2Unicode(effective_ver)
        state[ver_key] = val_obj
        return f"Normalized fork version_number {cur_ver!r} -> {effective_ver!r} to prevent u0128 v2 affection wipe"

    # Case 2: High-to-low MAS version downgrade (align future version_number down to target_mas_version)
    if sv and sv > tv:
        val_obj = Py2Bytes(target_mas_version.encode("ascii")) if isinstance(state[ver_key], Py2Bytes) else Py2Unicode(target_mas_version)
        state[ver_key] = val_obj
        return f"Aligned downgraded persistent.version_number {cur_ver!r} -> {target_mas_version!r}"

    return None
