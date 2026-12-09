"""Shared test fixtures with synthetic MAS 0.12.18 fallback when local samples/ is absent."""

from __future__ import annotations

import atexit
import base64
import json
import os
import shutil
import struct
import tempfile
from pathlib import Path

from puremem.pickle_ir import (
    GlobalRef,
    PickleObject,
    Py2Bytes,
    Py2Unicode,
    save_persistent_ir,
)
from puremem.profiles import ProfileRegistry

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples"
REAL_SAMPLE_PERSISTENT = SAMPLES_DIR / "persistent"
REAL_SAMPLE_MCAL = SAMPLES_DIR / "db.mcal"

_SYNTHETIC_CACHE: tuple[Path, Path] | None = None


def _encode_affection_v2(aff: float = 367.43) -> Py2Bytes:
    raw = struct.pack("!ddddddd", aff, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    return Py2Bytes(base64.b64encode(raw.hex().encode("ascii")))


def _revertable_dict(items: dict | None = None) -> PickleObject:
    return PickleObject(
        "newobj",
        GlobalRef("renpy.python", "RevertableDict"),
        (),
        state={},
        dict_items=items or {},
        build_before_items=False,
    )


def _revertable_list(items: list | None = None) -> PickleObject:
    return PickleObject(
        "newobj",
        GlobalRef("renpy.python", "RevertableList"),
        (),
        state={},
        list_items=items or [],
        build_before_items=False,
    )


def _build_synthetic_samples() -> tuple[Path, Path]:
    tmp_dir = Path(tempfile.mkdtemp(prefix="puremem_synth_sample_"))
    atexit.register(lambda: shutil.rmtree(tmp_dir, ignore_errors=True))

    prof = ProfileRegistry().resolve("mas-0.12.18")
    vanilla_events = sorted(prof.databases.get("event_database", ()))

    def _ev_tuple(ev_id: str) -> tuple:
        return (
            Py2Unicode(ev_id),
            Py2Unicode(ev_id),
            None,
            None,
            None,
            None,
            None,
            None,
            0,
            None,
        )

    ev_items: dict = {
        Py2Unicode("monika_foundation"): _ev_tuple("monika_foundation"),
        Py2Unicode("monika_players_control"): _ev_tuple("monika_players_control"),
    }
    for ev_id in vanilla_events[:250]:
        k = Py2Unicode(ev_id)
        if k not in ev_items:
            ev_items[k] = _ev_tuple(ev_id)

    aff_bytes = _encode_affection_v2(367.43)
    aff_backups = _revertable_list([(1700000000.0, aff_bytes)])

    prefs = PickleObject(
        "newobj",
        GlobalRef("renpy.preferences", "Preferences"),
        (),
        state={
            Py2Bytes(b"__version__"): 18,
            Py2Bytes(b"language"): Py2Unicode("chinese"),
            Py2Bytes(b"fullscreen"): False,
        },
    )

    seen_translates = PickleObject(
        "reduce",
        GlobalRef("__builtin__", "set"),
        ([Py2Unicode("chinese_sample_id")],),
    )

    root = PickleObject(
        "newobj",
        GlobalRef("renpy.persistent", "Persistent"),
        (),
        state={
            Py2Bytes(b"version_number"): Py2Unicode("0.12.18"),
            Py2Bytes(b"playername"): Py2Unicode("TestPlayer"),
            Py2Bytes(b"mcname"): Py2Unicode("TestPlayer"),
            Py2Bytes(b"_mas_affection_data"): aff_bytes,
            Py2Bytes(b"_mas_affection_backups"): aff_backups,
            Py2Bytes(b"_mas_affection_version"): 2,
            Py2Bytes(b"_mas_current_background"): Py2Unicode("spaceroom"),
            Py2Bytes(b"_mas_background_MBGdata"): _revertable_dict({Py2Unicode("spaceroom"): [True]}),
            Py2Bytes(b"current_monikatopic"): None,
            Py2Bytes(b"event_list"): _revertable_list([]),
            Py2Bytes(b"_mas_acs_bbh_list"): _revertable_list([]),
            Py2Bytes(b"_mas_previous_moni_state"): (
                Py2Unicode("def"),
                Py2Unicode("def"),
                Py2Unicode("def"),
                None,
            ),
            Py2Bytes(b"event_database"): _revertable_dict(ev_items),
            Py2Bytes(b"_mas_submod_version_data"): _revertable_dict(
                {Py2Unicode("MAS Chinese Patch"): Py2Unicode("0.12.17.3")}
            ),
            Py2Bytes(b"_mas_windowreacts_database"): _revertable_dict(
                {
                    Py2Unicode("mas_wrs_bilibili"): True,
                    Py2Unicode("mas_wrs_monikacloud"): True,
                }
            ),
            Py2Bytes(b"_preferences"): prefs,
            Py2Bytes(b"_seen_translates"): seen_translates,
            Py2Bytes(b"_changed"): {
                Py2Bytes(b"version_number"): 1700000000.0,
                Py2Bytes(b"playername"): 1700000000.0,
                Py2Bytes(b"_mas_current_background"): 1700000000.0,
                Py2Bytes(b"_mas_previous_moni_state"): 1700000000.0,
                Py2Bytes(b"event_database"): 1700000000.0,
                Py2Bytes(b"_preferences"): 1700000000.0,
            },
        },
    )

    sample_p = tmp_dir / "persistent"
    save_persistent_ir(root, sample_p)

    sample_m = tmp_dir / "db.mcal"
    mcal_data = {
        "1": {"1": {"New years day": [1, 1]}},
        "9": {"22": {"Monika's Birthday": [9, 22]}},
    }
    sample_m.write_text(json.dumps(mcal_data), encoding="utf-8")
    return sample_p, sample_m


def get_sample_files(*, force_synthetic: bool = False) -> tuple[Path, Path]:
    """Return real local sample files if present, otherwise a deterministic synthetic fixture."""
    global _SYNTHETIC_CACHE
    use_synth = force_synthetic or os.environ.get("PUREMEM_FORCE_SYNTHETIC_FIXTURES") == "1"
    if not use_synth and REAL_SAMPLE_PERSISTENT.is_file() and REAL_SAMPLE_MCAL.is_file():
        return REAL_SAMPLE_PERSISTENT, REAL_SAMPLE_MCAL
    if _SYNTHETIC_CACHE is None or not _SYNTHETIC_CACHE[0].is_file():
        _SYNTHETIC_CACHE = _build_synthetic_samples()
    return _SYNTHETIC_CACHE
