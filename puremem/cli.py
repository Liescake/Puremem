"""Command-line interface for puremem (modular profile-driven purifier & converter)."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

from .app_helpers import build_effective_profile, get_profile_registry
from .cleaner import PersistentPurifier
from .diagnostics import diagnose_save_file
from .extractor import extract_profile_dict, write_extracted_profile
from .models import CleanOptions, RestoreOptions, ScanReport
from .pickle_ir import InvalidPersistentError, atomic_write_bytes
from .stash import inspect_stash_package, restore_from_stash


def _print_report(report: ScanReport) -> None:
    print(f"File       : {report.source_path}")
    print(f"MAS Version: {report.mas_version or 'unknown'}")
    print(f"Target     : {report.target_profile_id} (v{report.target_mas_version or 'any'})")
    print(f"Overlays   : {', '.join(report.applied_overlays) if report.applied_overlays else '(none)'}")
    print(f"Mode       : {report.mode}")
    print(f"Top Keys   : {report.top_level_key_count}")
    if report.registered_submods:
        sub_str = ", ".join(f"{k} ({v})" for k, v in report.registered_submods.items())
        print(f"Submods    : {sub_str}")
    else:
        print("Submods    : (none)")

    if report.affection_diagnostics is not None:
        ad = report.affection_diagnostics
        val_s = f"{ad.current_affection:.2f}" if ad.current_affection is not None else "invalid"
        bak_s = f"{ad.backups_valid}/{ad.backups_total} valid"
        mm_s = " | MISMATCH (will rollback!)" if ad.has_backup_mismatch else ""
        print(
            f"Affection  : [{ad.status.upper()}] v{ad.affection_version or '?'} | "
            f"value={val_s} | backups={bak_s}{mm_s}"
        )

    for warn in report.warnings:
        print(f"[WARNING]  : {warn}")

    sev = report.count_by_severity()
    print(
        f"Findings   : {len(report.findings)} total "
        f"(critical={sev['critical']}, warning={sev['warning']}, info={sev['info']})"
    )
    if not report.findings:
        print("\n[OK] Persistent file matches the target profile cleanly.")
        return

    groups = report.group_by_submod()
    print("\n--- Submod Groups ---")
    for gname, items in groups.items():
        print(f"  * {gname}: {len(items)} item(s)")

    print("\n--- Findings ---")
    for f in report.findings:
        tag = f"[{f.severity.upper():8s}][{f.layer:9s}][{f.action:6s}]"
        hint = f" ({f.submod_hint})" if f.submod_hint else ""
        print(f"  {tag} {f.location}{hint}")
        print(f"      id={f.id} | {f.detail}")


def _resolve_profile_from_args(args: argparse.Namespace):
    return build_effective_profile(
        target_id=getattr(args, "target", None) or None,
        overlay_ids=getattr(args, "overlay", None) or [],
        reference_path=getattr(args, "reference", None) or "",
        mas_dir=getattr(args, "mas_dir", None) or "",
        extra_profiles_dir=getattr(args, "profiles_dir", None) or "",
        allow_transforms=bool(getattr(args, "allow_transforms", False)),
        include_cwd_profiles=bool(getattr(args, "use_cwd_profiles", False)),
    )


def _cmd_inspect(args: argparse.Namespace) -> int:
    try:
        profile = _resolve_profile_from_args(args)
        purifier = PersistentPurifier(profile)
        opts = CleanOptions(
            mode=args.mode,
            reset_language=not args.keep_language,
            clear_seen_translates=not args.keep_language,
        )
        _, report = purifier.scan(args.persistent, mcal_path=args.mcal, options=opts)
    except InvalidPersistentError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(dataclasses.asdict(report), indent=2, ensure_ascii=False))
    else:
        _print_report(report)
    return 0


def _cmd_diagnose(args: argparse.Namespace) -> int:
    diag = diagnose_save_file(args.persistent)
    if args.json:
        print(json.dumps(diag.to_dict(), indent=2, ensure_ascii=False))
        return 0 if diag.pickle_ok else 1

    print(f"File       : {diag.path} ({diag.size_bytes} bytes)")
    print(f"Pickle     : {'OK' if diag.pickle_ok else f'CORRUPTED ({diag.pickle_error})'}")
    if diag.pickle_ok:
        print(f"Engine     : {diag.engine or 'unknown'}")
        print(f"MAS Version: {diag.mas_version or 'unknown'}")
        if diag.affection is not None:
            ad = diag.affection
            val_s = f"{ad.current_affection:.2f}" if ad.current_affection is not None else "invalid"
            last_s = f"{ad.last_backup_affection:.2f}" if ad.last_backup_affection is not None else "-"
            print(
                f"Affection  : [{ad.status.upper()}] v{ad.affection_version or '?'} | "
                f"current={val_s} | last_backup={last_s} | "
                f"backups={ad.backups_valid}/{ad.backups_total} valid (corrupted={ad.backups_corrupted}) | "
                f"mismatches={ad.mismatch_counter}"
            )
            for issue in ad.issues:
                print(f"  [ISSUE]  : {issue}")

    if diag.sibling_backups:
        print("\n--- Sibling Official Backups (persistent*.bak) ---")
        for cand in diag.sibling_backups:
            tag = " [RECOMMENDED]" if cand.recommended else ""
            if not cand.pickle_ok:
                print(f"  * {cand.name:20s} ({cand.size_bytes} B) | CORRUPTED: {cand.error}")
            else:
                ad = cand.affection
                st_s = ad.status.upper() if ad else "UNKNOWN"
                val_s = f"{ad.current_affection:.2f}" if (ad and ad.current_affection is not None) else "?"
                mm_s = "MISMATCH" if (ad and ad.has_backup_mismatch) else "ok"
                print(
                    f"  * {cand.name:20s} ({cand.size_bytes} B) | v{cand.mas_version or '?'} | "
                    f"aff={val_s} ({st_s}, backup={mm_s}){tag}"
                )
    else:
        print("\nSibling Backups: (none found in directory)")

    return 0 if diag.pickle_ok else 1


def _cmd_clean(args: argparse.Namespace) -> int:
    in_path = Path(args.persistent).resolve()
    out_path = Path(args.output).resolve()
    is_same_file = in_path == out_path

    if not args.dry_run and is_same_file and not args.in_place:
        print(
            "Error: Output path matches input path. Specify a different -o path "
            "or pass --in-place explicitly.",
            file=sys.stderr,
        )
        return 2

    # F-3: Mandatory atomic backup before in-place overwrite
    backup_path: Path | None = None
    if not args.dry_run and is_same_file and args.in_place:
        backup_path = in_path.with_name(in_path.name + ".bak")
        atomic_write_bytes(backup_path, in_path.read_bytes())

    try:
        profile = _resolve_profile_from_args(args)
        purifier = PersistentPurifier(profile)
        opts = CleanOptions(
            mode=args.mode,
            reset_language=not args.keep_language,
            clear_seen_translates=not args.keep_language,
            dry_run=args.dry_run,
            keep_submods=set(args.keep_submod or []),
            keep_finding_ids=set(args.keep_id or []),
            stash_output_path=args.stash or None,
        )
        result = purifier.clean(
            persistent_path=args.persistent,
            output_persistent_path=args.output,
            mcal_path=args.mcal,
            output_mcal_path=args.mcal_out,
            options=opts,
        )
    except InvalidPersistentError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    _print_report(result.report)

    print("\n--- Clean Summary ---")
    mode_lbl = "DRY-RUN (no files written)" if args.dry_run else "COMPLETED"
    print(f"Status     : {mode_lbl}")
    print(f"Applied    : {len(result.applied_findings)} actions")
    print(f"Skipped    : {len(result.skipped_findings)} actions")
    if result.executed_transforms:
        print(f"Transforms : {', '.join(result.executed_transforms)}")
    if backup_path is not None:
        print(f"Backup     : {backup_path}")
    if not args.dry_run:
        print(f"Output     : {result.output_persistent_path}")
        print(f"Size       : {result.orig_size_bytes} -> {result.new_size_bytes} bytes")
        if result.output_mcal_path:
            print(f"MCAL Output: {result.output_mcal_path}")
        if result.stash_output_path:
            print(f"Stash Pack : {result.stash_output_path} ({result.stashed_count} item(s))")
    return 0


def _cmd_profiles(args: argparse.Namespace) -> int:
    reg = get_profile_registry(
        args.profiles_dir or "",
        include_cwd_profiles=bool(args.use_cwd_profiles),
    )
    print("=== Target Profiles ===")
    for meta in reg.list_targets():
        ext = f" extends={meta.extends}" if meta.extends else ""
        ver = f" v{meta.mas_version}" if meta.mas_version else ""
        tr = " [has transforms]" if meta.has_transforms else ""
        print(f"  - {meta.id:22s}{ver}{ext}{tr}")
        if meta.description:
            print(f"      {meta.description}")
        if meta.provenance:
            print(f"      provenance: {meta.provenance.get('sources', [])}")
        print(f"      sha256: {meta.sha256[:16]}... | source: {meta.source_path}")

    print("\n=== Overlay Profiles ===")
    overlays = reg.list_overlays()
    if not overlays:
        print("  (none)")
    for meta in overlays:
        print(f"  - {meta.id:24s} ({meta.name})")
        if meta.description:
            print(f"      {meta.description}")
        print(f"      sha256: {meta.sha256[:16]}... | source: {meta.source_path}")

    print("\n=== Transform Plugins ===")
    transforms = reg.list_transforms()
    if not transforms:
        print("  (none)")
    else:
        for t in transforms:
            print(f"  - {t} (disabled by default; requires --allow-transforms)")
    return 0


def _cmd_extract_profile(args: argparse.Namespace) -> int:
    reg = get_profile_registry(
        args.profiles_dir or "",
        include_cwd_profiles=bool(args.use_cwd_profiles),
    )
    doc = extract_profile_dict(
        profile_id=args.id,
        kind=args.kind,
        name=args.name,
        description=args.description or "",
        mas_version=args.mas_version,
        target_engine=args.target_engine,
        extends=args.extends,
        exclude_overlays=args.exclude_overlay,
        game_dir=args.mas_dir,
        apk_path=args.apk,
        reference_persistent=args.reference,
        include_submods=args.include_submods,
        registry=reg,
    )
    out = write_extracted_profile(args.output, doc)
    print(f"Extracted {args.kind} profile {args.id!r} -> {out}")
    if doc.get("target_engine"):
        print(f"  target_engine      : {doc['target_engine']}")
    if args.extends:
        print(f"  Incremental diff against base: {args.extends}")
        if args.exclude_overlay:
            print(f"  Excluded overlays  : {', '.join(args.exclude_overlay)}")
        print(f"  top_level_keys_add : {len(doc.get('top_level_keys_add', []))}")
        db_cnt = sum(len(v) for v in doc.get("databases_add", {}).values())
        print(f"  databases_add keys : {db_cnt}")
    else:
        print(f"  top_level_keys     : {len(doc.get('top_level_keys', doc.get('top_level_keys_add', [])))}")
    return 0


def _cmd_stash_inspect(args: argparse.Namespace) -> int:
    try:
        manifest = inspect_stash_package(args.stash)
    except InvalidPersistentError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False))
        return 0
    tiers = manifest.count_by_tier()
    print(f"Stash File : {args.stash}")
    print(f"Created At : {manifest.created_at}")
    print(f"Source     : {manifest.source_path} (MAS {manifest.source_mas_version or 'unknown'}, {manifest.source_engine})")
    print(f"Target Was : {manifest.target_profile_id} (v{manifest.target_mas_version or 'any'})")
    print(
        f"Items      : {len(manifest.items)} total "
        f"(recommended={tiers['recommended']}, optional_state={tiers['optional_state']}, ephemeral={tiers['ephemeral']})"
    )
    print(f"Has MCAL   : {'yes' if manifest.has_mcal else 'no'}")
    print("\n--- Detached Submod Groups ---")
    for gname, gitems in manifest.group_by_submod().items():
        print(f"  * {gname}: {len(gitems)} item(s)")
    print("\n--- Detached Items ---")
    for it in manifest.items:
        hint = f" ({it.submod_hint})" if it.submod_hint else ""
        print(f"  [{it.restore_tier:14s}][{it.layer:4s}][{it.kind:16s}] {it.location}{hint}")
        print(f"      id={it.id}")
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    in_path = Path(args.persistent).resolve()
    out_path = Path(args.output).resolve()
    is_same_file = in_path == out_path

    if not args.dry_run and is_same_file and not args.in_place:
        print(
            "Error: Output path matches input path. Specify a different -o path "
            "or pass --in-place explicitly.",
            file=sys.stderr,
        )
        return 2

    backup_path: Path | None = None
    if not args.dry_run and is_same_file and args.in_place:
        backup_path = in_path.with_name(in_path.name + ".bak")
        atomic_write_bytes(backup_path, in_path.read_bytes())

    try:
        opts = RestoreOptions(
            groups=set(args.group or []),
            item_ids=set(args.item_id or []),
            include_state=bool(args.include_state),
            include_ephemeral=bool(args.include_ephemeral),
            conflict_policy=args.conflict,
            dry_run=bool(args.dry_run),
        )
        res = restore_from_stash(
            persistent_path=args.persistent,
            stash_path=args.stash_from,
            output_persistent_path=args.output,
            mcal_path=args.mcal,
            output_mcal_path=args.mcal_out,
            options=opts,
        )
    except (InvalidPersistentError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    mode_lbl = "DRY-RUN (no files written)" if args.dry_run else "COMPLETED"
    print(f"Status     : {mode_lbl}")
    print(f"Stash Pack : {args.stash_from}")
    print(f"Restored   : {len(res.restored_items)} item(s)")
    print(f"Skipped    : {len(res.skipped_items)} item(s)")
    if backup_path is not None:
        print(f"Backup     : {backup_path}")
    if not args.dry_run:
        print(f"Output     : {res.output_persistent_path}")
        print(f"Size       : {res.orig_size_bytes} -> {res.new_size_bytes} bytes")
        if res.output_mcal_path:
            print(f"MCAL Output: {res.output_mcal_path}")
    return 0


def _cmd_tui(args: argparse.Namespace) -> int:
    try:
        from .tui import run_tui
    except ImportError as exc:
        print(
            f"Error: TUI dependencies not installed ({exc}). "
            "Install with: pip install -e '.[tui]'",
            file=sys.stderr,
        )
        return 1
    return run_tui(
        persistent=args.persistent or "",
        mcal=args.mcal or "",
        output=args.output or "",
        mcal_out=args.mcal_out or "",
        target_id=args.target or "",
        mode=args.mode,
        profiles_dir=args.profiles_dir or "",
    )


def _cmd_gui(args: argparse.Namespace) -> int:
    try:
        from .gui import run_gui
    except ImportError as exc:
        print(
            f"Error: GUI dependencies not installed ({exc}). "
            "Install with: pip install -e '.[gui]'",
            file=sys.stderr,
        )
        return 1
    return run_gui(
        persistent=args.persistent or "",
        mcal=args.mcal or "",
        output=args.output or "",
        mcal_out=args.mcal_out or "",
        target_id=args.target or "",
        mode=args.mode,
        profiles_dir=args.profiles_dir or "",
        locale=args.lang or "",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="puremem",
        description="Monika After Story modular persistent memory purifier & converter.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # Common parent options for inspect / clean
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("persistent", help="Path to MAS persistent file")
    common.add_argument("--mcal", help="Optional path to db.mcal calendar file")
    common.add_argument("--target", help="Target profile ID (default: mas-0.12.20)")
    common.add_argument(
        "--overlay",
        action="append",
        default=[],
        help="Optional overlay profile ID to compose (repeatable)",
    )
    common.add_argument(
        "--mode",
        choices=("strict", "conservative"),
        default="strict",
        help="Matching strictness: strict (whitelist) or conservative (crash-only cleanup)",
    )
    common.add_argument("--profiles-dir", help="Additional directory containing custom profiles/")
    common.add_argument(
        "--use-cwd-profiles",
        action="store_true",
        help="Opt-in to loading ./profiles from the current working directory",
    )
    common.add_argument(
        "--allow-transforms",
        action="store_true",
        help="Explicitly allow executing Python transform plugins declared by a profile (opt-in)",
    )
    common.add_argument("--reference", help="Optional known-clean persistent to dynamically extend profile")
    common.add_argument("--mas-dir", help="Optional vanilla MAS game/ directory to dynamically extend profile")
    common.add_argument(
        "--keep-language",
        action="store_true",
        help="Keep _preferences.language and _seen_translates untouched",
    )

    p_inspect = sub.add_parser("inspect", parents=[common], help="Scan persistent against a target profile")
    p_inspect.add_argument("--json", action="store_true", help="Output report as JSON")
    p_inspect.set_defaults(func=_cmd_inspect)

    p_diag = sub.add_parser(
        "diagnose",
        help="Read-only root-cause diagnosis of persistent integrity, affection health, and sibling .bak backups",
    )
    p_diag.add_argument("persistent", help="Path to MAS persistent file")
    p_diag.add_argument("--json", action="store_true", help="Output diagnosis as JSON")
    p_diag.set_defaults(func=_cmd_diagnose)

    p_clean = sub.add_parser("clean", parents=[common], help="Purify/convert persistent to match target profile")
    p_clean.add_argument("-o", "--output", required=True, help="Output path for cleaned persistent")
    p_clean.add_argument("--mcal-out", help="Output path for cleaned db.mcal (when --mcal is given)")
    p_clean.add_argument(
        "--keep-submod",
        action="append",
        default=[],
        help="Keep all findings belonging to a specific submod group (repeatable)",
    )
    p_clean.add_argument(
        "--keep-id",
        action="append",
        default=[],
        help="Keep a specific finding by its ID (repeatable)",
    )
    p_clean.add_argument(
        "--stash",
        help="Optional output path for a reversible .pmpatch archive storing all detached items",
    )
    p_clean.add_argument("--dry-run", action="store_true", help="Preview actions without writing files")
    p_clean.add_argument(
        "--in-place",
        action="store_true",
        help="Allow overwriting the input file (automatically creates a .bak backup first)",
    )
    p_clean.set_defaults(func=_cmd_clean)

    p_stash_inspect = sub.add_parser("stash-inspect", help="Inspect the manifest of a .pmpatch detached archive")
    p_stash_inspect.add_argument("stash", help="Path to .pmpatch archive")
    p_stash_inspect.add_argument("--json", action="store_true", help="Output manifest as JSON")
    p_stash_inspect.set_defaults(func=_cmd_stash_inspect)

    p_restore = sub.add_parser("restore", help="Selectively re-attach detached items from a .pmpatch archive")
    p_restore.add_argument("persistent", help="Path to current/latest MAS persistent file")
    p_restore.add_argument("--from", dest="stash_from", required=True, help="Path to .pmpatch detached archive")
    p_restore.add_argument("-o", "--output", required=True, help="Output path for merged persistent file")
    p_restore.add_argument("--mcal", help="Optional path to current db.mcal")
    p_restore.add_argument("--mcal-out", help="Optional output path for merged db.mcal")
    p_restore.add_argument("--group", action="append", default=[], help="Submod group name to restore (repeatable)")
    p_restore.add_argument("--id", dest="item_id", action="append", default=[], help="Specific item ID to restore (repeatable)")
    p_restore.add_argument("--include-state", action="store_true", help="Also restore optional_state items (cosmetics/language/submod version)")
    p_restore.add_argument("--include-ephemeral", action="store_true", help="Also restore ephemeral queue items (not recommended)")
    p_restore.add_argument(
        "--conflict",
        choices=("keep-target", "overwrite"),
        default="keep-target",
        help="Conflict policy when key already exists in target persistent (default: keep-target)",
    )
    p_restore.add_argument("--dry-run", action="store_true", help="Preview restore without writing files")
    p_restore.add_argument("--in-place", action="store_true", help="Allow overwriting input file (creates .bak backup)")
    p_restore.set_defaults(func=_cmd_restore)

    p_profiles = sub.add_parser("profiles", help="List available target profiles, overlays, and transforms")
    p_profiles.add_argument("--profiles-dir", help="Additional directory containing custom profiles/")
    p_profiles.add_argument("--use-cwd-profiles", action="store_true", help="Include ./profiles in cwd")
    p_profiles.set_defaults(func=_cmd_profiles)

    p_extract = sub.add_parser(
        "extract-profile",
        help="Generate a Target or Overlay JSON profile from a MAS/fork directory (.rpy/.rpyc), Android .apk, or reference persistent",
    )
    p_extract.add_argument("--id", required=True, help="Profile ID (e.g. mas-0.12.21 or fork-myver)")
    p_extract.add_argument("--kind", choices=("target", "overlay"), default="target", help="Profile kind")
    p_extract.add_argument("--name", help="Human-readable profile name")
    p_extract.add_argument("--description", help="Profile description")
    p_extract.add_argument("--mas-version", help="Target MAS version string")
    p_extract.add_argument(
        "--target-engine",
        choices=("renpy6_py2", "renpy8_py3"),
        help="Explicit target Ren'Py engine (auto-detected from --reference when omitted)",
    )
    p_extract.add_argument("--extends", help="Base target profile ID to generate an incremental diff against")
    p_extract.add_argument(
        "--exclude-overlay",
        action="append",
        default=[],
        help="Overlay ID to exclude from the diff (e.g. mas-chinese-patch when APK bundles Chinese Patch)",
    )
    p_extract.add_argument("--mas-dir", help="Path to MAS/fork/submod directory (.rpy/.rpyc)")
    p_extract.add_argument("--apk", help="Path to Android .apk (or .zip) archive containing assets/x-game/")
    p_extract.add_argument("--reference", help="Path to reference persistent file (metadata keys + engine only)")
    p_extract.add_argument("--include-submods", action="store_true", help="Include Submods/ folder when scanning --mas-dir or --apk")
    p_extract.add_argument("--profiles-dir", help="Additional directory containing base profiles")
    p_extract.add_argument("--use-cwd-profiles", action="store_true", help="Include ./profiles in cwd")
    p_extract.add_argument("-o", "--output", required=True, help="Output JSON file path")
    p_extract.set_defaults(func=_cmd_extract_profile)

    ui_common = argparse.ArgumentParser(add_help=False)
    ui_common.add_argument("persistent", nargs="?", default="", help="Optional initial persistent path")
    ui_common.add_argument("--mcal", default="", help="Optional initial db.mcal path")
    ui_common.add_argument("-o", "--output", default="", help="Optional initial output persistent path")
    ui_common.add_argument("--mcal-out", default="", help="Optional initial output db.mcal path")
    ui_common.add_argument("--target", default="", help="Initial target profile ID")
    ui_common.add_argument("--mode", choices=("strict", "conservative"), default="strict", help="Initial matching mode")
    ui_common.add_argument("--profiles-dir", default="", help="Additional custom profiles directory")

    p_tui = sub.add_parser("tui", parents=[ui_common], help="Launch interactive Textual TUI")
    p_tui.set_defaults(func=_cmd_tui)

    p_gui = sub.add_parser("gui", parents=[ui_common], help="Launch desktop PySide6 GUI")
    p_gui.add_argument("--lang", default="", help="Initial GUI locale (e.g. zh_CN, en_US)")
    p_gui.set_defaults(func=_cmd_gui)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
