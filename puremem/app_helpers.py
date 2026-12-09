"""Shared helpers for CLI, TUI, and GUI frontends."""

from __future__ import annotations

import os
from pathlib import Path

from .profiles import EffectiveProfile, ProfileMeta, ProfileRegistry


def detect_default_mas_paths() -> tuple[str, str]:
    """Return (persistent_path, mcal_path) from local Ren'Py AppData if present."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        mas_dir = Path(appdata) / "RenPy" / "Monika After Story"
        p = mas_dir / "persistent"
        m = mas_dir / "db.mcal"
        if p.exists():
            return str(p), str(m) if m.exists() else ""
    sample_p = Path("samples") / "persistent"
    sample_m = Path("samples") / "db.mcal"
    if sample_p.exists():
        return str(sample_p.resolve()), str(sample_m.resolve()) if sample_m.exists() else ""
    return "", ""


def suggest_output_paths(persistent_path: str, mcal_path: str = "") -> tuple[str, str]:
    """Suggest safe non-overwriting output paths for persistent and db.mcal."""
    if not persistent_path:
        return "", ""
    p = Path(persistent_path)
    out_dir = p.parent / "puremem_out"
    out_p = str(out_dir / "persistent")
    out_m = str(out_dir / "db.mcal") if mcal_path else ""
    return out_p, out_m


def get_profile_registry(
    extra_profiles_dir: str = "",
    *,
    include_cwd_profiles: bool = False,
) -> ProfileRegistry:
    dirs = [extra_profiles_dir] if extra_profiles_dir and Path(extra_profiles_dir).is_dir() else None
    return ProfileRegistry(search_dirs=dirs, include_cwd_profiles=include_cwd_profiles)


def list_available_targets(
    extra_profiles_dir: str = "",
    *,
    include_cwd_profiles: bool = False,
) -> list[ProfileMeta]:
    return get_profile_registry(
        extra_profiles_dir, include_cwd_profiles=include_cwd_profiles
    ).list_targets()


def list_available_overlays(
    extra_profiles_dir: str = "",
    *,
    include_cwd_profiles: bool = False,
) -> list[ProfileMeta]:
    return get_profile_registry(
        extra_profiles_dir, include_cwd_profiles=include_cwd_profiles
    ).list_overlays()


def build_effective_profile(
    target_id: str | None = None,
    overlay_ids: list[str] | None = None,
    reference_path: str = "",
    mas_dir: str = "",
    extra_profiles_dir: str = "",
    *,
    allow_transforms: bool = False,
    include_cwd_profiles: bool = False,
) -> EffectiveProfile:
    """Resolve modular Target + Overlays and optionally merge dynamic reference sources."""
    reg = get_profile_registry(extra_profiles_dir, include_cwd_profiles=include_cwd_profiles)
    profile = reg.resolve(
        target_id=target_id or None,
        overlay_ids=overlay_ids or [],
        allow_transforms=allow_transforms,
    )
    if reference_path and Path(reference_path).is_file():
        profile.merge_reference_persistent(reference_path)
    if mas_dir and Path(mas_dir).is_dir():
        profile.merge_mas_game_dir(mas_dir)
    return profile


# Backward-compatible helper alias
def build_whitelist(reference_path: str = "", mas_dir: str = "") -> EffectiveProfile:
    return build_effective_profile(reference_path=reference_path, mas_dir=mas_dir)
