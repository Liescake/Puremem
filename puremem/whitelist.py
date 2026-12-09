"""Backward-compatible whitelist facade backed by the modular Profile system."""

from __future__ import annotations

from pathlib import Path

from .profiles import (
    DEFAULT_MCAL_EVENTS as VANILLA_MCAL_EVENT_NAMES,
    DEFAULT_MCAL_PREFIXES as VANILLA_MCAL_PREFIXES,
    EffectiveProfile,
    ProfileRegistry,
)


class VanillaWhitelist(EffectiveProfile):
    """Compatibility alias exposing `EffectiveProfile` via the original `VanillaWhitelist` API."""

    @classmethod
    def load_default(cls, target_id: str | None = None) -> EffectiveProfile:
        return ProfileRegistry().resolve(target_id=target_id)

    @classmethod
    def load_from_json(cls, path: Path | str) -> EffectiveProfile:
        import json
        from .profiles import _apply_layer_dict

        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        prof = EffectiveProfile(
            id=raw.get("id", Path(path).stem),
            name=raw.get("name", Path(path).stem),
            description=raw.get("description", ""),
            mas_version=raw.get("mas_version"),
        )
        _apply_layer_dict(prof, raw)
        return prof


__all__ = [
    "EffectiveProfile",
    "ProfileRegistry",
    "VanillaWhitelist",
    "VANILLA_MCAL_EVENT_NAMES",
    "VANILLA_MCAL_PREFIXES",
]
