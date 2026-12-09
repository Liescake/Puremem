"""Structured data models for scanning, transforming, and purifying MAS persistent files.

Designed to be UI-agnostic so CLI, TUI, and GUI layers share the exact same
report, profile selection, and execution interfaces.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Finding:
    """Represents a single detected non-target item, state fallback, or transform action."""

    id: str
    layer: str  # "TRANSFORM" | "L1" | "L2" | "L3" | "L4" | "L5" | "MCAL"
    category: str
    severity: str  # "critical" | "warning" | "info"
    location: str
    action: str  # "delete" | "reset" | "clear" | "rename" | "map" | "review"
    detail: str
    submod_hint: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScanReport:
    """Summary and detailed findings produced by scanning a persistent file against a Profile."""

    source_path: str
    mas_version: str | None
    top_level_key_count: int
    registered_submods: dict[str, str] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    mcal_path: str | None = None
    target_profile_id: str = "default"
    target_mas_version: str | None = None
    applied_overlays: list[str] = field(default_factory=list)
    mode: str = "strict"
    warnings: list[str] = field(default_factory=list)
    affection_diagnostics: Any = None

    def count_by_severity(self) -> dict[str, int]:
        counts = {"critical": 0, "warning": 0, "info": 0}
        for f in self.findings:
            counts[f.severity] = counts.get(f.severity, 0) + 1
        return counts

    def count_by_layer(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for f in self.findings:
            counts[f.layer] = counts.get(f.layer, 0) + 1
        return counts

    def group_by_submod(self, uncategorized_label: str = "Other / 未归类") -> dict[str, list[Finding]]:
        """Group findings by inferred submod/source label (preserving discovery order)."""
        groups: dict[str, list[Finding]] = {}
        for f in self.findings:
            key = f.submod_hint or uncategorized_label
            groups.setdefault(key, []).append(f)
        return groups

    @property
    def is_clean(self) -> bool:
        return len(self.findings) == 0


@dataclass
class CleanOptions:
    """Options controlling how purification / conversion is performed."""

    mode: str = "strict"  # "strict" | "conservative"
    reset_language: bool = True
    clear_seen_translates: bool = True
    clear_submod_registry: bool = True
    clean_mcal: bool = True
    apply_transforms: bool = True
    dry_run: bool = False
    # Selective retention controls (also used in Stage 3)
    keep_finding_ids: set[str] = field(default_factory=set)
    keep_submods: set[str] = field(default_factory=set)
    # Stage 4: optional reversible .pmpatch stash archive for detached items
    stash_output_path: str | None = None


@dataclass
class CleanResult:
    """Result of executing a clean/convert operation."""

    report: ScanReport
    applied_findings: list[Finding] = field(default_factory=list)
    skipped_findings: list[Finding] = field(default_factory=list)
    executed_transforms: list[str] = field(default_factory=list)
    output_persistent_path: str | None = None
    output_mcal_path: str | None = None
    stash_output_path: str | None = None
    stashed_count: int = 0
    orig_size_bytes: int = 0
    new_size_bytes: int = 0


@dataclass
class StashItemMeta:
    """Metadata for one detached item stored inside a `.pmpatch` archive."""

    id: str
    layer: str
    category: str
    location: str
    restore_tier: str  # "recommended" | "optional_state" | "ephemeral"
    kind: str  # "top_key" | "db_entry" | "state_value" | "prefs_value" | "moni_state_item" | "event_conditional" | "clear_set" | "mcal_event"
    detail: str
    submod_hint: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "layer": self.layer,
            "category": self.category,
            "location": self.location,
            "restore_tier": self.restore_tier,
            "kind": self.kind,
            "detail": self.detail,
            "submod_hint": self.submod_hint,
            "meta": self.meta,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "StashItemMeta":
        return cls(
            id=str(data["id"]),
            layer=str(data["layer"]),
            category=str(data["category"]),
            location=str(data["location"]),
            restore_tier=str(data.get("restore_tier", "recommended")),
            kind=str(data["kind"]),
            detail=str(data.get("detail", "")),
            submod_hint=data.get("submod_hint"),
            meta=dict(data.get("meta") or {}),
        )


@dataclass
class StashManifest:
    """Top-level manifest stored in `manifest.json` inside a `.pmpatch` ZIP archive."""

    schema_version: int
    created_at: str
    source_path: str
    source_mas_version: str | None
    source_engine: str
    target_profile_id: str
    target_mas_version: str | None
    applied_overlays: list[str] = field(default_factory=list)
    items: list[StashItemMeta] = field(default_factory=list)
    has_mcal: bool = False

    def group_by_submod(self, uncategorized_label: str = "Other / 未归类") -> dict[str, list[StashItemMeta]]:
        groups: dict[str, list[StashItemMeta]] = {}
        for item in self.items:
            key = item.submod_hint or uncategorized_label
            groups.setdefault(key, []).append(item)
        return groups

    def count_by_tier(self) -> dict[str, int]:
        counts = {"recommended": 0, "optional_state": 0, "ephemeral": 0}
        for item in self.items:
            counts[item.restore_tier] = counts.get(item.restore_tier, 0) + 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "created_at": self.created_at,
            "source_path": self.source_path,
            "source_mas_version": self.source_mas_version,
            "source_engine": self.source_engine,
            "target_profile_id": self.target_profile_id,
            "target_mas_version": self.target_mas_version,
            "applied_overlays": list(self.applied_overlays),
            "has_mcal": self.has_mcal,
            "items": [it.to_dict() for it in self.items],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "StashManifest":
        return cls(
            schema_version=int(data.get("schema_version", 1)),
            created_at=str(data.get("created_at", "")),
            source_path=str(data.get("source_path", "")),
            source_mas_version=data.get("source_mas_version"),
            source_engine=str(data.get("source_engine", "renpy6_py2")),
            target_profile_id=str(data.get("target_profile_id", "")),
            target_mas_version=data.get("target_mas_version"),
            applied_overlays=list(data.get("applied_overlays") or []),
            has_mcal=bool(data.get("has_mcal", False)),
            items=[StashItemMeta.from_dict(x) for x in data.get("items", [])],
        )


@dataclass
class RestoreOptions:
    """Options controlling selective re-attachment from a `.pmpatch` archive."""

    groups: set[str] = field(default_factory=set)
    item_ids: set[str] = field(default_factory=set)
    include_state: bool = False
    include_ephemeral: bool = False
    conflict_policy: str = "keep-target"  # "keep-target" | "overwrite"
    dry_run: bool = False
    protected_keys: set[str] = field(default_factory=set)


@dataclass
class RestoreResult:
    """Result of restoring detached memory items from a `.pmpatch` archive."""

    manifest: StashManifest
    restored_items: list[StashItemMeta] = field(default_factory=list)
    skipped_items: list[tuple[StashItemMeta, str]] = field(default_factory=list)
    output_persistent_path: str | None = None
    output_mcal_path: str | None = None
    orig_size_bytes: int = 0
    new_size_bytes: int = 0
