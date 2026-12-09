"""Modular Profile system for puremem.

Separates the purification engine from version/fork-specific rules via
declarative JSON profiles and explicitly opted-in Python transform hooks:

- Target Profiles (`targets/*.json`): define allowed globals/prefixes,
  keys, databases, regex patterns, declarative `submod_rules`, safe fallbacks,
  `provenance` metadata, and optional declarative field/value mappings.
- Overlay Profiles (`overlays/*.json`): additive rule packs composable on top
  of any Target Profile (e.g. official spritepacks, translation patches, submods).
- Transform Plugins (`transforms/*.py`): **disabled by default** (F-4 security);
  only loaded when caller explicitly enables `allow_transforms=True`.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

BUILTIN_PROFILES_DIR = Path(__file__).parent / "data" / "profiles"

DEFAULT_MCAL_EVENTS = {
    "new years day",
    "new year's day",
    "valentine",
    "spring",
    "april fools",
    "player-bday",
    "summer",
    "first_session",
    "monika's birthday",
    "autumn",
    "halloween",
    "thanksgiving",
    "winter",
    "christmas eve",
    "christmas",
    "new years eve",
    "new year's eve",
}
DEFAULT_MCAL_PREFIXES = ("anni_",)


def parse_version_tuple(ver: str | None) -> tuple[int, ...] | None:
    """Parse dotted semantic/MAS version string like '0.12.20' into int tuple."""
    if not ver:
        return None
    nums = re.findall(r"\d+", ver)
    if not nums:
        return None
    return tuple(int(n) for n in nums)


@dataclass
class SubmodRule:
    """Declarative rule mapping persistent keys / DB entries to a human-readable submod group."""

    group: str
    prefixes: tuple[str, ...] = ()
    contains: tuple[str, ...] = ()
    exact: tuple[str, ...] = ()
    databases: tuple[str, ...] = ()

    def matches(self, name: str, db_name: str | None = None) -> bool:
        if db_name and self.databases and db_name in self.databases:
            return True
        low = name.lower().lstrip("_")
        if self.exact and (low in self.exact or name.lower() in self.exact):
            return True
        if self.prefixes and any(low.startswith(p) for p in self.prefixes):
            return True
        if self.contains and any(c in low for c in self.contains):
            return True
        return False


@dataclass
class ProfileMeta:
    """Lightweight metadata for listing profiles in CLI/TUI/GUI."""

    id: str
    kind: str  # "target" | "overlay"
    name: str
    description: str
    mas_version: str | None
    extends: str | None
    source_path: str
    sha256: str = ""
    provenance: dict[str, Any] = field(default_factory=dict)
    has_transforms: bool = False


@dataclass
class EffectiveProfile:
    """Resolved, ready-to-use profile created by merging target inheritance + overlays."""

    id: str
    name: str
    description: str = ""
    mas_version: str | None = None
    target_engine: str | None = None  # "renpy6_py2" | "renpy8_py3"
    affection_version: int | None = None  # 1 (legacy dict) | 2 (encoded 7-double struct)
    inheritance_chain: list[str] = field(default_factory=list)
    applied_overlays: list[str] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)

    allowed_globals: set[str] = field(default_factory=set)
    allowed_global_prefixes: set[str] = field(default_factory=set)
    protected_keys: set[str] = field(default_factory=set)
    top_level_keys: set[str] = field(default_factory=set)
    top_level_key_patterns: list[re.Pattern[str]] = field(default_factory=list)

    databases: dict[str, set[str]] = field(default_factory=dict)
    database_key_patterns: dict[str, list[re.Pattern[str]]] = field(default_factory=dict)

    vanilla_backgrounds: set[str] = field(default_factory=lambda: {"spaceroom"})
    vanilla_clothes_default: str = "def"
    vanilla_hair_default: str = "def"

    mcal_events: set[str] = field(default_factory=lambda: set(DEFAULT_MCAL_EVENTS))
    mcal_event_prefixes: set[str] = field(default_factory=lambda: set(DEFAULT_MCAL_PREFIXES))
    mcal_event_patterns: list[re.Pattern[str]] = field(default_factory=list)

    # Declarative submod grouping rules (F-10)
    submod_rules: list[SubmodRule] = field(default_factory=list)

    # Overlay preservation controls
    preserve_languages: set[str] = field(default_factory=set)
    preserve_seen_translates: bool = False
    preserve_submod_registry_keys: set[str] = field(default_factory=set)

    # Declarative cross-fork / cross-version mappings
    field_renames: dict[str, str] = field(default_factory=dict)
    value_maps: dict[str, dict[str, Any]] = field(default_factory=dict)
    transform_names: list[str] = field(default_factory=list)
    transform_hooks: list[Callable[..., Any]] = field(default_factory=list)
    blocked_transforms: list[str] = field(default_factory=list)

    def is_allowed_global(self, qualname: str) -> bool:
        if qualname in self.allowed_globals:
            return True
        return any(qualname.startswith(pref) for pref in self.allowed_global_prefixes)

    def is_allowed_top_key(self, key: str) -> bool:
        if key in self.top_level_keys or key in self.protected_keys:
            return True
        return any(p.search(key) for p in self.top_level_key_patterns)

    def is_allowed_db_entry(self, db_name: str, entry_key: str) -> bool:
        allowed = self.databases.get(db_name)
        if allowed is not None and entry_key in allowed:
            return True
        patterns = self.database_key_patterns.get(db_name, [])
        return any(p.search(entry_key) for p in patterns)

    def is_allowed_mcal_event(self, event_name: str) -> bool:
        low = event_name.lower()
        if low in self.mcal_events:
            return True
        if any(low.startswith(p) for p in self.mcal_event_prefixes):
            return True
        return any(p.search(event_name) for p in self.mcal_event_patterns)

    def infer_submod_hint(self, name: str, db_name: str | None = None) -> str | None:
        """Match key/entry against profile-declared `submod_rules` (zero hardcoded guesses)."""
        # First evaluate non-database-catchall rules, then database-scoped catchalls
        for rule in self.submod_rules:
            if not rule.databases and rule.matches(name, db_name=db_name):
                return rule.group
        if db_name:
            for rule in self.submod_rules:
                if rule.databases and rule.matches(name, db_name=db_name):
                    return rule.group
        return None

    # Backward-compatible alias
    def is_vanilla_mcal_event(self, event_name: str) -> bool:
        return self.is_allowed_mcal_event(event_name)

    def merge_reference_persistent(self, persistent_path: Path | str) -> None:
        """Dynamically extend allowed keys from a known-clean persistent file."""
        from .pickle_ir import PickleObject, as_str, load_persistent_ir

        ir = load_persistent_ir(str(persistent_path))
        if not isinstance(ir, PickleObject) or not isinstance(ir.state, dict):
            return
        for k, v in ir.state.items():
            ks = as_str(k)
            if ks is None:
                continue
            self.top_level_keys.add(ks)
            if ks in self.databases and isinstance(v, PickleObject):
                for ek in v.dict_items:
                    eks = as_str(ek)
                    if eks is not None:
                        self.databases[ks].add(eks)

    def merge_mas_game_dir(self, game_dir: Path | str) -> None:
        """Dynamically scan `.rpy` and `.rpyc` scripts in a game directory to extend allowed keys."""
        from .extractor import scan_mas_game_dir

        extracted = scan_mas_game_dir(game_dir)
        self.top_level_keys.update(extracted["top_level_keys"])
        for db_name, keys in extracted["databases"].items():
            self.databases.setdefault(db_name, set()).update(keys)
        self.vanilla_backgrounds.update(extracted["vanilla_backgrounds"])


def _apply_layer_dict(profile: EffectiveProfile, raw: dict[str, Any]) -> None:
    """Apply either a base profile dict or an incremental diff/overlay dict onto `profile`."""
    if "provenance" in raw and isinstance(raw["provenance"], dict):
        profile.provenance = dict(raw["provenance"])
    if raw.get("target_engine"):
        profile.target_engine = str(raw["target_engine"])
    if raw.get("affection_version") is not None:
        profile.affection_version = int(raw["affection_version"])

    # Allowed globals & module prefixes (F-11)
    if "allowed_globals" in raw:
        profile.allowed_globals = set(raw["allowed_globals"])
    profile.allowed_globals.update(raw.get("allowed_globals_add", []))
    profile.allowed_globals.difference_update(raw.get("allowed_globals_remove", []))

    if "allowed_global_prefixes" in raw:
        profile.allowed_global_prefixes = set(raw["allowed_global_prefixes"])
    profile.allowed_global_prefixes.update(raw.get("allowed_global_prefixes_add", []))
    profile.allowed_global_prefixes.difference_update(raw.get("allowed_global_prefixes_remove", []))

    # Protected keys
    if "protected_keys" in raw:
        profile.protected_keys = set(raw["protected_keys"])
    profile.protected_keys.update(raw.get("protected_keys_add", []))
    profile.protected_keys.difference_update(raw.get("protected_keys_remove", []))

    # Top-level keys & regex patterns
    if "top_level_keys" in raw:
        profile.top_level_keys = set(raw["top_level_keys"])
    profile.top_level_keys.update(raw.get("top_level_keys_add", []))
    profile.top_level_keys.difference_update(raw.get("top_level_keys_remove", []))
    for pat in raw.get("top_level_key_patterns", []):
        profile.top_level_key_patterns.append(re.compile(pat))

    # Databases
    if "databases" in raw:
        for db_name, keys in raw["databases"].items():
            profile.databases[db_name] = set(keys)
    for db_name, keys in raw.get("databases_add", {}).items():
        profile.databases.setdefault(db_name, set()).update(keys)
    for db_name, keys in raw.get("databases_remove", {}).items():
        if db_name in profile.databases:
            profile.databases[db_name].difference_update(keys)
    for db_name, pats in raw.get("database_key_patterns", {}).items():
        compiled = profile.database_key_patterns.setdefault(db_name, [])
        for pat in pats:
            compiled.append(re.compile(pat))

    # Backgrounds & defaults
    if "vanilla_backgrounds" in raw:
        profile.vanilla_backgrounds = set(raw["vanilla_backgrounds"])
    profile.vanilla_backgrounds.update(raw.get("vanilla_backgrounds_add", []))
    profile.vanilla_backgrounds.difference_update(raw.get("vanilla_backgrounds_remove", []))

    defaults = raw.get("defaults", {})
    if "clothes" in defaults:
        profile.vanilla_clothes_default = defaults["clothes"]
    elif "vanilla_clothes_default" in raw:
        profile.vanilla_clothes_default = raw["vanilla_clothes_default"]
    if "hair" in defaults:
        profile.vanilla_hair_default = defaults["hair"]
    elif "vanilla_hair_default" in raw:
        profile.vanilla_hair_default = raw["vanilla_hair_default"]

    # MCAL calendar events
    if "mcal_events" in raw:
        profile.mcal_events = {x.lower() for x in raw["mcal_events"]}
    profile.mcal_events.update(x.lower() for x in raw.get("mcal_events_add", []))
    profile.mcal_events.difference_update(x.lower() for x in raw.get("mcal_events_remove", []))
    if "mcal_event_prefixes" in raw:
        profile.mcal_event_prefixes = {x.lower() for x in raw["mcal_event_prefixes"]}
    profile.mcal_event_prefixes.update(x.lower() for x in raw.get("mcal_event_prefixes_add", []))
    for pat in raw.get("mcal_event_patterns", []):
        profile.mcal_event_patterns.append(re.compile(pat))

    # Declarative submod grouping rules (F-10)
    if "submod_rules" in raw:
        profile.submod_rules = []
    for r in raw.get("submod_rules", []) + raw.get("submod_rules_add", []):
        if isinstance(r, dict) and r.get("group"):
            profile.submod_rules.append(
                SubmodRule(
                    group=str(r["group"]),
                    prefixes=tuple(x.lower() for x in r.get("prefixes", [])),
                    contains=tuple(x.lower() for x in r.get("contains", [])),
                    exact=tuple(x.lower() for x in r.get("exact", [])),
                    databases=tuple(r.get("databases", [])),
                )
            )

    # Preservation rules (primarily for overlays)
    profile.preserve_languages.update(x.lower() for x in raw.get("preserve_languages", []))
    if raw.get("preserve_seen_translates"):
        profile.preserve_seen_translates = True
    profile.preserve_submod_registry_keys.update(raw.get("preserve_submod_registry_keys", []))

    # Declarative transforms
    profile.field_renames.update(raw.get("field_renames", {}))
    for field_name, mapping in raw.get("value_maps", {}).items():
        profile.value_maps.setdefault(field_name, {}).update(mapping)
    for tname in raw.get("transforms", []):
        if tname not in profile.transform_names:
            profile.transform_names.append(tname)


class ProfileRegistry:
    """Discovers, validates, and resolves Target Profiles, Overlays, and optional Transforms.

    Security (F-4):
    - Only built-in profiles and caller-specified `search_dirs` are scanned by default
      (`include_cwd_profiles=False`). Untrusted `./profiles` folders in cwd are NOT
      auto-loaded unless explicitly opted in.
    - Python transform plugins (`transforms/*.py`) are NOT imported/executed unless
      `allow_transforms=True` is explicitly passed to `resolve()`.
    """

    DEFAULT_TARGET_ID = "mas-0.12.20"

    def __init__(
        self,
        search_dirs: list[Path | str] | None = None,
        *,
        include_cwd_profiles: bool = False,
    ) -> None:
        self.search_dirs: list[Path] = []
        if BUILTIN_PROFILES_DIR.exists():
            self.search_dirs.append(BUILTIN_PROFILES_DIR)
        if include_cwd_profiles:
            local_dir = Path.cwd() / "profiles"
            if local_dir.exists() and local_dir.resolve() != BUILTIN_PROFILES_DIR.resolve():
                self.search_dirs.append(local_dir)
        if search_dirs:
            for d in search_dirs:
                p = Path(d)
                if p.exists() and p.resolve() not in {x.resolve() for x in self.search_dirs}:
                    self.search_dirs.append(p)

        self._targets: dict[str, tuple[Path, dict[str, Any], str]] = {}
        self._overlays: dict[str, tuple[Path, dict[str, Any], str]] = {}
        self._transforms: dict[str, Path] = {}
        self.reload()

    def _read_and_verify_json(self, fp: Path) -> tuple[dict[str, Any], str]:
        raw_bytes = fp.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        data = json.loads(raw_bytes.decode("utf-8"))
        # Optional self-integrity check if caller embedded `content_sha256`
        expected_hash = data.get("content_sha256")
        if expected_hash:
            check_copy = dict(data)
            check_copy.pop("content_sha256", None)
            canonical = json.dumps(check_copy, sort_keys=True, ensure_ascii=False).encode("utf-8")
            actual = hashlib.sha256(canonical).hexdigest()
            if actual != expected_hash:
                raise ValueError(
                    f"Profile integrity check failed for {fp}: expected {expected_hash}, got {actual}"
                )
        return data, digest

    def reload(self) -> None:
        self._targets.clear()
        self._overlays.clear()
        self._transforms.clear()

        for root in self.search_dirs:
            targets_dir = root / "targets"
            if targets_dir.is_dir():
                for fp in sorted(targets_dir.glob("*.json")):
                    raw, digest = self._read_and_verify_json(fp)
                    pid = raw.get("id") or fp.stem
                    self._targets[pid] = (fp, raw, digest)

            overlays_dir = root / "overlays"
            if overlays_dir.is_dir():
                for fp in sorted(overlays_dir.glob("*.json")):
                    raw, digest = self._read_and_verify_json(fp)
                    pid = raw.get("id") or fp.stem
                    self._overlays[pid] = (fp, raw, digest)

            transforms_dir = root / "transforms"
            if transforms_dir.is_dir():
                for fp in sorted(transforms_dir.glob("*.py")):
                    if not fp.name.startswith("_"):
                        self._transforms[fp.stem] = fp

    def list_targets(self) -> list[ProfileMeta]:
        result: list[ProfileMeta] = []
        for pid, (fp, raw, digest) in sorted(self._targets.items()):
            result.append(
                ProfileMeta(
                    id=pid,
                    kind="target",
                    name=raw.get("name", pid),
                    description=raw.get("description", ""),
                    mas_version=raw.get("mas_version"),
                    extends=raw.get("extends"),
                    source_path=str(fp),
                    sha256=digest,
                    provenance=raw.get("provenance", {}),
                    has_transforms=bool(raw.get("transforms")),
                )
            )
        return result

    def list_overlays(self) -> list[ProfileMeta]:
        result: list[ProfileMeta] = []
        for pid, (fp, raw, digest) in sorted(self._overlays.items()):
            result.append(
                ProfileMeta(
                    id=pid,
                    kind="overlay",
                    name=raw.get("name", pid),
                    description=raw.get("description", ""),
                    mas_version=raw.get("mas_version"),
                    extends=raw.get("extends"),
                    source_path=str(fp),
                    sha256=digest,
                    provenance=raw.get("provenance", {}),
                    has_transforms=bool(raw.get("transforms")),
                )
            )
        return result

    def list_transforms(self) -> list[str]:
        return sorted(self._transforms.keys())

    def _load_transform_hook(self, name: str) -> Callable[..., Any]:
        if name not in self._transforms:
            raise KeyError(f"Transform plugin {name!r} not found in search paths")
        fp = self._transforms[name]
        spec = importlib.util.spec_from_file_location(f"puremem_transform_{name}", str(fp))
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load transform module from {fp}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        fn = getattr(mod, "transform", None)
        if not callable(fn):
            raise AttributeError(
                f"Transform plugin {fp} must define a callable `transform(ir, mcal_data, context)`"
            )
        return fn

    def _resolve_chain(self, target_id: str) -> list[tuple[str, dict[str, Any]]]:
        """Resolve `extends` inheritance chain from root ancestor to leaf target."""
        chain: list[tuple[str, dict[str, Any]]] = []
        visiting: set[str] = set()
        curr: str | None = target_id
        while curr is not None:
            if curr in visiting:
                raise ValueError(f"Circular profile inheritance detected involving {curr!r}")
            if curr not in self._targets:
                raise KeyError(
                    f"Target profile {curr!r} not found (available: {sorted(self._targets)})"
                )
            visiting.add(curr)
            _, raw, _ = self._targets[curr]
            chain.append((curr, raw))
            curr = raw.get("extends")
        chain.reverse()
        return chain

    def resolve(
        self,
        target_id: str | None = None,
        overlay_ids: list[str] | None = None,
        *,
        allow_transforms: bool = False,
    ) -> EffectiveProfile:
        """Resolve a target profile (with inheritance) plus optional overlays."""
        tid = target_id or (
            self.DEFAULT_TARGET_ID
            if self.DEFAULT_TARGET_ID in self._targets
            else next(iter(sorted(self._targets)))
        )
        chain = self._resolve_chain(tid)
        leaf_raw = chain[-1][1]

        profile = EffectiveProfile(
            id=tid,
            name=leaf_raw.get("name", tid),
            description=leaf_raw.get("description", ""),
            mas_version=leaf_raw.get("mas_version"),
            inheritance_chain=[cid for cid, _ in chain],
        )

        for _, raw in chain:
            _apply_layer_dict(profile, raw)
            if raw.get("mas_version"):
                profile.mas_version = raw["mas_version"]

        for oid in overlay_ids or []:
            if oid not in self._overlays:
                raise KeyError(
                    f"Overlay profile {oid!r} not found (available: {sorted(self._overlays)})"
                )
            _, oraw, _ = self._overlays[oid]
            _apply_layer_dict(profile, oraw)
            profile.applied_overlays.append(oid)

        # F-4: Never execute arbitrary Python transform plugins without explicit opt-in
        if profile.transform_names:
            if allow_transforms:
                for tname in profile.transform_names:
                    profile.transform_hooks.append(self._load_transform_hook(tname))
            else:
                profile.blocked_transforms = list(profile.transform_names)

        return profile
