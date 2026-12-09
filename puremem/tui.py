"""Textual-based TUI frontend for puremem (power-user modular profile + selective retention)."""

from __future__ import annotations

from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    RichLog,
    Select,
    Static,
    TabbedContent,
    TabPane,
)

from .app_helpers import (
    build_effective_profile,
    detect_default_mas_paths,
    list_available_overlays,
    list_available_targets,
    suggest_output_paths,
)
from .cleaner import (
    PersistentPurifier,
    detect_outfit_preset_cross_warning,
    format_outfit_preset_cross_warning,
)
from .diagnostics import diagnose_save_file
from .extractor import build_overlay_from_findings, extract_profile_dict, write_extracted_profile
from .models import CleanOptions, Finding, RestoreOptions, ScanReport, StashItemMeta, StashManifest
from .profiles import ProfileRegistry
from .stash import TIER_RECOMMENDED, inspect_stash_package, restore_from_stash


class PurememTUI(App[None]):
    """Interactive Terminal UI for scanning, selective retention, and purifying MAS persistent files."""

    TITLE = "puremem — MAS 模块化记忆净化与转换工具 (TUI)"
    SUB_TITLE = "Power-User Terminal Interface"

    BINDINGS = [
        Binding("f5", "scan", "扫描(F5)"),
        Binding("f6", "clean", "执行(F6)"),
        Binding("space", "toggle_row", "切换行保留"),
        Binding("g", "toggle_group", "切换整组保留"),
        Binding("e", "export_overlay", "导出Overlay"),
        Binding("q", "quit", "退出"),
    ]

    CSS = """
    Screen {
        layout: vertical;
    }
    #config-box {
        height: auto;
        padding: 0 1;
        border: round $primary;
        margin: 0 1;
    }
    .form-row {
        height: 3;
        align-vertical: middle;
    }
    .form-label {
        width: 15;
        content-align: right middle;
        padding-right: 1;
        color: $text-muted;
    }
    .form-input {
        width: 1fr;
    }
    .profile-select {
        width: 1fr;
        margin-right: 1;
    }
    #options-row {
        height: 3;
        align-vertical: middle;
    }
    #options-row Checkbox {
        margin-right: 1;
    }
    #actions-row {
        height: 3;
    }
    #actions-row Button {
        margin-right: 2;
    }
    #summary-bar {
        height: auto;
        padding: 0 2;
        margin: 0 1;
        background: $boost;
        color: $text;
    }
    #findings-table, #restore-table {
        height: 1fr;
        margin: 0 1;
        border: round $accent;
    }
    #restore-config-box, #extract-config-box {
        height: auto;
        padding: 0 1;
        border: round $primary;
        margin: 0 1;
    }
    #restore-summary-bar, #extract-summary-bar {
        height: auto;
        padding: 0 2;
        margin: 0 1;
        background: $boost;
        color: $text;
    }
    #main-tabs {
        height: 1fr;
    }
    #log-box {
        height: 6;
        margin: 0 1;
        border: round $surface-lighten-2;
    }
    """

    def __init__(
        self,
        initial_persistent: str = "",
        initial_mcal: str = "",
        initial_output: str = "",
        initial_mcal_out: str = "",
        initial_target: str = "",
        initial_mode: str = "strict",
        profiles_dir: str = "",
    ) -> None:
        super().__init__()
        if not initial_persistent:
            det_p, det_m = detect_default_mas_paths()
            initial_persistent = det_p
            if not initial_mcal:
                initial_mcal = det_m
        if not initial_output and initial_persistent:
            sug_p, sug_m = suggest_output_paths(initial_persistent, initial_mcal)
            initial_output = sug_p
            if not initial_mcal_out:
                initial_mcal_out = sug_m

        self._init_p = initial_persistent
        self._init_m = initial_mcal
        self._init_out_p = initial_output
        self._init_out_m = initial_mcal_out
        self._profiles_dir = profiles_dir
        self._targets = list_available_targets(profiles_dir)
        self._overlays = list_available_overlays(profiles_dir)

        default_target = initial_target or ProfileRegistry.DEFAULT_TARGET_ID
        target_ids = [t.id for t in self._targets]
        self._initial_target_id = default_target if default_target in target_ids else (target_ids[0] if target_ids else "")
        self._initial_clean_mode = initial_mode if initial_mode in ("strict", "conservative") else "strict"

        self.last_report: ScanReport | None = None
        self.keep_finding_ids: set[str] = set()
        self._table_findings: list[Finding] = []
        self.last_manifest: StashManifest | None = None
        self.restore_selected_ids: set[str] = set()
        self._restore_items: list[StashItemMeta] = []

    def compose(self) -> ComposeResult:
        target_options = [(f"{t.id} — {t.name}", t.id) for t in self._targets]
        mode_options = [
            ("严格白名单 (strict)", "strict"),
            ("保守兼容 (conservative)", "conservative"),
        ]
        overlay_placeholder = (
            "可选 Overlay ID（逗号分隔），可用: " + ", ".join(o.id for o in self._overlays)
            if self._overlays
            else "可选 Overlay ID（逗号分隔）"
        )

        yield Header()
        with TabbedContent(id="main-tabs"):
            with TabPane("净化 / 转换 (Clean)", id="tab-clean"):
                with Vertical(id="config-box"):
                    with Horizontal(classes="form-row"):
                        yield Label("Persistent:", classes="form-label")
                        yield Input(value=self._init_p, placeholder="输入 MAS persistent 路径", id="input-persistent", classes="form-input")
                        yield Label("db.mcal:", classes="form-label")
                        yield Input(value=self._init_m, placeholder="可选 db.mcal 路径", id="input-mcal", classes="form-input")
                    with Horizontal(classes="form-row"):
                        yield Label("输出Persist:", classes="form-label")
                        yield Input(value=self._init_out_p, placeholder="输出 persistent 路径", id="input-out-p", classes="form-input")
                        yield Label("输出mcal:", classes="form-label")
                        yield Input(value=self._init_out_m, placeholder="可选输出 db.mcal 路径", id="input-out-m", classes="form-input")
                    with Horizontal(classes="form-row"):
                        yield Label("目标模板:", classes="form-label")
                        yield Select(target_options, value=self._initial_target_id, allow_blank=False, id="select-target", classes="profile-select")
                        yield Label("匹配模式:", classes="form-label")
                        yield Select(mode_options, value=self._initial_clean_mode, allow_blank=False, id="select-mode", classes="profile-select")
                    with Horizontal(classes="form-row"):
                        yield Label("Overlays:", classes="form-label")
                        yield Input(value="", placeholder=overlay_placeholder, id="input-overlays", classes="form-input")
                        yield Label("暂存.pmpatch:", classes="form-label")
                        yield Input(value="", placeholder="可选：保存被剔除数据的 .pmpatch 路径", id="input-stash-out", classes="form-input")
                    with Horizontal(classes="form-row"):
                        yield Label("扩展白名单:", classes="form-label")
                        yield Input(value="", placeholder="可选：参考存档或 MAS game/ 目录", id="input-whitelist", classes="form-input")
                    with Horizontal(id="options-row"):
                        yield Checkbox("重置语言(None)", value=True, id="chk-reset-lang")
                        yield Checkbox("清空翻译记录", value=True, id="chk-clear-trans")
                        yield Checkbox("清空Submod注册表", value=True, id="chk-clear-reg")
                        yield Checkbox("清理db.mcal", value=True, id="chk-clean-mcal")
                        yield Checkbox("仅预览(Dry-Run)", value=False, id="chk-dry-run")
                    with Horizontal(id="actions-row"):
                        yield Button("扫描体检 (F5)", id="btn-scan", variant="default")
                        yield Button("按目标模板净化 (F6)", id="btn-clean", variant="primary")
                        yield Button("好感/备份诊断", id="btn-diagnose", variant="default")
                        yield Button("自动探测本机 MAS", id="btn-autodetect", variant="default")

                yield Static("尚未扫描。按 F5 扫描体检；扫描后可在表格中按 Space 切换单条保留、按 G 切换整组 Submod 保留。", id="summary-bar")
                yield DataTable(id="findings-table", cursor_type="row")

            with TabPane("恢复剥离数据 (Restore .pmpatch)", id="tab-restore"):
                with Vertical(id="restore-config-box"):
                    with Horizontal(classes="form-row"):
                        yield Label("当前Persist:", classes="form-label")
                        yield Input(value=self._init_p, placeholder="输入当前最新 persistent 路径", id="input-restore-p", classes="form-input")
                        yield Label(".pmpatch包:", classes="form-label")
                        yield Input(value="", placeholder="输入 .pmpatch 暂存包路径", id="input-restore-stash", classes="form-input")
                    with Horizontal(classes="form-row"):
                        yield Label("合并输出:", classes="form-label")
                        yield Input(value="", placeholder="输出合并后的 persistent 路径", id="input-restore-out", classes="form-input")
                        yield Label("冲突策略:", classes="form-label")
                        yield Select(
                            [("保留现有目标 (keep-target)", "keep-target"), ("覆盖已选项 (overwrite)", "overwrite")],
                            value="keep-target",
                            allow_blank=False,
                            id="select-restore-conflict",
                            classes="profile-select",
                        )
                    with Horizontal(classes="form-row"):
                        yield Checkbox("含可选状态(外观/语言)", value=False, id="chk-restore-state")
                        yield Checkbox("含瞬态队列(不推荐)", value=False, id="chk-restore-ephemeral")
                        yield Button("读取 .pmpatch 清单", id="btn-stash-load", variant="default")
                        yield Button("执行选择性恢复", id="btn-stash-restore", variant="primary")

                yield Static("请填入 .pmpatch 路径并点击「读取 .pmpatch 清单」；按 Space 切换单条、按 G 切换整组恢复。", id="restore-summary-bar")
                yield DataTable(id="restore-table", cursor_type="row")

            with TabPane("提取模板 (Extract Profile)", id="tab-extract"):
                extends_options = [("独立完整模板 (无继承)", "")] + list(target_options)
                with Vertical(id="extract-config-box"):
                    with Horizontal(classes="form-row"):
                        yield Label("模板类型:", classes="form-label")
                        yield Select(
                            [("Target 目标版本", "target"), ("Overlay 叠加层/模组", "overlay")],
                            value="target",
                            allow_blank=False,
                            id="select-extract-kind",
                            classes="profile-select",
                        )
                        yield Label("模板ID:", classes="form-label")
                        yield Input(value="", placeholder="英文/数字代号，如 mas-mobile-custom", id="input-extract-id", classes="form-input")
                    with Horizontal(classes="form-row"):
                        yield Label("显示名称:", classes="form-label")
                        yield Input(value="", placeholder="可选：人类可读名称", id="input-extract-name", classes="form-input")
                        yield Label("MAS版本:", classes="form-label")
                        yield Input(value="", placeholder="可选：如 0.12.5 / 0.13.0", id="input-extract-ver", classes="form-input")
                    with Horizontal(classes="form-row"):
                        yield Label("增量继承:", classes="form-label")
                        yield Select(
                            extends_options,
                            value=self._initial_target_id,
                            allow_blank=False,
                            id="select-extract-extends",
                            classes="profile-select",
                        )
                        yield Label("目标引擎:", classes="form-label")
                        yield Select(
                            [("自动识别", ""), ("Ren'Py 6/7 (Py2)", "renpy6_py2"), ("Ren'Py 8 (Py3)", "renpy8_py3")],
                            value="",
                            allow_blank=False,
                            id="select-extract-engine",
                            classes="profile-select",
                        )
                    with Horizontal(classes="form-row"):
                        yield Label("APK路径:", classes="form-label")
                        yield Input(value="", placeholder="可选：Android .apk 路径", id="input-extract-apk", classes="form-input")
                        yield Label("游戏/模组目录:", classes="form-label")
                        yield Input(value="", placeholder="可选：PC game/ 或 Submod 目录", id="input-extract-dir", classes="form-input")
                    with Horizontal(classes="form-row"):
                        yield Label("参考存档:", classes="form-label")
                        yield Input(value="", placeholder="可选：参考 persistent 文件路径", id="input-extract-ref", classes="form-input")
                        yield Label("排除Overlays:", classes="form-label")
                        yield Input(value="", placeholder="可选：逗号分隔，如 mas-chinese-patch", id="input-extract-exclude-ov", classes="form-input")
                    with Horizontal(classes="form-row"):
                        yield Label("输出路径:", classes="form-label")
                        yield Input(value="", placeholder="留空则自动存入 profiles/{targets|overlays}/<id>.json", id="input-extract-out", classes="form-input")
                        yield Checkbox("含内置Submod", value=False, id="chk-extract-submods")
                        yield Button("执行提取并载入模板", id="btn-extract-run", variant="primary")

                yield Static(
                    "支持从 PC game/ 目录 (.rpy/.rpyc)、Android .apk 或参考 persistent 提取 Target / Overlay 模板并自动载入下拉列表。",
                    id="extract-summary-bar",
                )

        yield RichLog(id="log-box", highlight=True, markup=True)
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#findings-table", DataTable)
        table.add_columns("状态", "严重度", "层级", "动作", "Submod归属", "位置", "详情说明")
        rtable = self.query_one("#restore-table", DataTable)
        rtable.add_columns("恢复", "分级", "层级", "类型", "Submod归属", "位置", "说明")
        self._log(
            f"puremem TUI 已就绪（{len(self._targets)} 个目标模板 / {len(self._overlays)} 个叠加层）。"
            "F5 扫描 | Space 切换单条 | G 切换整组 | E 导出 Overlay | F6 执行。"
        )

    def _log(self, msg: str) -> None:
        self.query_one("#log-box", RichLog).write(msg)

    def _current_options(self) -> CleanOptions:
        mode_val = str(self.query_one("#select-mode", Select).value)
        stash_out = self.query_one("#input-stash-out", Input).value.strip() or None
        return CleanOptions(
            mode=mode_val,
            reset_language=self.query_one("#chk-reset-lang", Checkbox).value,
            clear_seen_translates=self.query_one("#chk-clear-trans", Checkbox).value,
            clear_submod_registry=self.query_one("#chk-clear-reg", Checkbox).value,
            clean_mcal=self.query_one("#chk-clean-mcal", Checkbox).value,
            dry_run=self.query_one("#chk-dry-run", Checkbox).value,
            keep_finding_ids=set(self.keep_finding_ids),
            stash_output_path=stash_out,
        )

    def _build_purifier(self) -> PersistentPurifier:
        target_id = str(self.query_one("#select-target", Select).value)
        raw_ov = self.query_one("#input-overlays", Input).value.strip()
        overlay_ids = [x.strip() for x in raw_ov.split(",") if x.strip()] if raw_ov else []
        extra = self.query_one("#input-whitelist", Input).value.strip()
        ref_p = extra if extra and Path(extra).is_file() else ""
        mas_d = extra if extra and Path(extra).is_dir() else ""
        profile = build_effective_profile(
            target_id=target_id,
            overlay_ids=overlay_ids,
            reference_path=ref_p,
            mas_dir=mas_d,
            extra_profiles_dir=self._profiles_dir,
        )
        return PersistentPurifier(profile)

    def _refresh_table_and_summary(self, preserve_cursor: bool = False) -> None:
        report = self.last_report
        if report is None:
            return
        table = self.query_one("#findings-table", DataTable)
        prev_row = table.cursor_row if preserve_cursor else 0

        kept_cnt = sum(1 for f in report.findings if f.id in self.keep_finding_ids or f.action == "review")
        clean_cnt = len(report.findings) - kept_cnt
        sev = report.count_by_severity()
        ov = ", ".join(report.applied_overlays) if report.applied_overlays else "无"
        summary = (
            f"源 v{report.mas_version or '?'} -> {report.target_profile_id} ({report.mode}) | "
            f"Overlays: {ov} | 总计 {len(report.findings)} (清理={clean_cnt}, 保留={kept_cnt}) | "
            f"Critical={sev['critical']} Warning={sev['warning']} Info={sev['info']}"
        )
        if report.affection_diagnostics is not None:
            ad = report.affection_diagnostics
            val_s = f"{ad.current_affection:.2f}" if ad.current_affection is not None else "invalid"
            mm_s = " [⚠ MISMATCH 回退风险]" if ad.has_backup_mismatch else ""
            summary += f" | 好感: {ad.status.upper()} v{ad.affection_version or '?'} ({val_s}){mm_s}"
        static_cross = detect_outfit_preset_cross_warning(report)
        static_cross_msg = format_outfit_preset_cross_warning(*static_cross) if static_cross else None
        warn_list = [w for w in report.warnings if w != static_cross_msg]
        dyn_cross = detect_outfit_preset_cross_warning(report, keep_finding_ids=self.keep_finding_ids)
        if dyn_cross is not None:
            warn_list.append(format_outfit_preset_cross_warning(*dyn_cross))
        if warn_list:
            summary += "\n[bold yellow]⚠ " + " | ".join(warn_list) + "[/bold yellow]"
        self.query_one("#summary-bar", Static).update(summary)

        table.clear()
        self._table_findings = list(report.findings)
        for f in self._table_findings:
            is_kept = f.id in self.keep_finding_ids or f.action == "review"
            status_lbl = "[KEEP]" if is_kept else "[CLEAN]"
            table.add_row(
                status_lbl,
                f.severity.upper(),
                f.layer,
                f.action,
                f.submod_hint or "-",
                f.location,
                f.detail,
            )
        if preserve_cursor and self._table_findings:
            table.move_cursor(row=min(prev_row, len(self._table_findings) - 1))

    def _render_report(self, report: ScanReport, reset_selection: bool = True) -> None:
        self.last_report = report
        valid_ids = {f.id for f in report.findings}
        if reset_selection:
            self.keep_finding_ids.clear()
        else:
            self.keep_finding_ids &= valid_ids
        self._refresh_table_and_summary(preserve_cursor=False)

    def _on_restore_tab(self) -> bool:
        try:
            return self.query_one("#main-tabs", TabbedContent).active == "tab-restore"
        except Exception:  # noqa: BLE001
            return False

    def _refresh_restore_table(self, preserve_cursor: bool = False) -> None:
        manifest = self.last_manifest
        if manifest is None:
            return
        rtable = self.query_one("#restore-table", DataTable)
        prev_row = rtable.cursor_row if preserve_cursor else 0
        tiers = manifest.count_by_tier()
        self.query_one("#restore-summary-bar", Static).update(
            f"暂存包源 v{manifest.source_mas_version or '?'} ({manifest.source_engine}) | "
            f"共 {len(manifest.items)} 项（已选恢复={len(self.restore_selected_ids)}） | "
            f"recommended={tiers['recommended']} optional_state={tiers['optional_state']} ephemeral={tiers['ephemeral']}"
        )
        rtable.clear()
        self._restore_items = list(manifest.items)
        for it in self._restore_items:
            mark = "[RESTORE]" if it.id in self.restore_selected_ids else "[SKIP]"
            rtable.add_row(mark, it.restore_tier, it.layer, it.kind, it.submod_hint or "-", it.location, it.detail)
        if preserve_cursor and self._restore_items:
            rtable.move_cursor(row=min(prev_row, len(self._restore_items) - 1))

    def action_toggle_row(self) -> None:
        if self._on_restore_tab():
            if not self._restore_items:
                return
            rtable = self.query_one("#restore-table", DataTable)
            idx = rtable.cursor_row
            if not (0 <= idx < len(self._restore_items)):
                return
            it = self._restore_items[idx]
            if it.id in self.restore_selected_ids:
                self.restore_selected_ids.remove(it.id)
            else:
                self.restore_selected_ids.add(it.id)
            self._refresh_restore_table(preserve_cursor=True)
            return
        if not self._table_findings:
            return
        table = self.query_one("#findings-table", DataTable)
        idx = table.cursor_row
        if not (0 <= idx < len(self._table_findings)):
            return
        f = self._table_findings[idx]
        if f.id in self.keep_finding_ids:
            self.keep_finding_ids.remove(f.id)
            self._log(f"取消保留: {f.location} ({f.id})")
        else:
            self.keep_finding_ids.add(f.id)
            self._log(f"[cyan]已标记保留: {f.location} ({f.id})[/cyan]")
        self._refresh_table_and_summary(preserve_cursor=True)

    def action_toggle_group(self) -> None:
        if self._on_restore_tab():
            if not self._restore_items:
                return
            rtable = self.query_one("#restore-table", DataTable)
            idx = rtable.cursor_row
            if not (0 <= idx < len(self._restore_items)):
                return
            target_group = self._restore_items[idx].submod_hint
            group_items = [it for it in self._restore_items if it.submod_hint == target_group]
            all_sel = all(it.id in self.restore_selected_ids for it in group_items)
            if all_sel:
                for it in group_items:
                    self.restore_selected_ids.discard(it.id)
            else:
                for it in group_items:
                    if it.restore_tier == TIER_RECOMMENDED or self.query_one("#chk-restore-state", Checkbox).value:
                        self.restore_selected_ids.add(it.id)
            self._refresh_restore_table(preserve_cursor=True)
            return
        if not self._table_findings:
            return
        table = self.query_one("#findings-table", DataTable)
        idx = table.cursor_row
        if not (0 <= idx < len(self._table_findings)):
            return
        target_group = self._table_findings[idx].submod_hint
        group_items = [f for f in self._table_findings if f.submod_hint == target_group]
        all_kept = all(f.id in self.keep_finding_ids for f in group_items)
        label = target_group or "未归类"
        if all_kept:
            for f in group_items:
                self.keep_finding_ids.discard(f.id)
            self._log(f"取消整组保留 [{label}] ({len(group_items)} 项)")
        else:
            for f in group_items:
                self.keep_finding_ids.add(f.id)
            self._log(f"[cyan]已整组标记保留 [{label}] ({len(group_items)} 项)[/cyan]")
        self._refresh_table_and_summary(preserve_cursor=True)

    def action_export_overlay(self) -> None:
        if not self._table_findings or not self.keep_finding_ids:
            self._log("[yellow]当前没有标记保留的条目，无法导出 Overlay。请先按 Space/G 标记要保留的 Submod 项。[/yellow]")
            return
        kept = [f for f in self._table_findings if f.id in self.keep_finding_ids]
        hints = sorted({f.submod_hint for f in kept if f.submod_hint})
        raw_name = hints[0].lower().replace(" ", "-").replace("+", "plus") if len(hints) == 1 else "custom-kept"
        overlay_id = "".join(c if (c.isalnum() or c in "-_") else "-" for c in raw_name).strip("-") or "custom-kept"
        doc = build_overlay_from_findings(overlay_id, kept, name=f"Custom Overlay ({', '.join(hints) or overlay_id})")
        out_dir = Path(self._profiles_dir) if self._profiles_dir else (Path.cwd() / "profiles")
        out_path = write_extracted_profile(out_dir / "overlays" / f"{overlay_id}.json", doc)
        self._log(f"[green]已将 {len(kept)} 项保留配置导出为 Overlay: {out_path}[/green]")

    def action_scan(self) -> None:
        p_path = self.query_one("#input-persistent", Input).value.strip()
        m_path = self.query_one("#input-mcal", Input).value.strip() or None
        if not p_path or not Path(p_path).is_file():
            self._log(f"[red]错误：找不到 persistent 文件: {p_path or '(空)'}[/red]")
            return
        try:
            purifier = self._build_purifier()
            _, report = purifier.scan(p_path, mcal_path=m_path, options=self._current_options())
            self._render_report(report, reset_selection=True)
            for w in report.warnings:
                self._log(f"[yellow]预警：{w}[/yellow]")
            if report.is_clean:
                self._log(f"[green]扫描完成：符合目标模板 {report.target_profile_id}（0 项差异）。[/green]")
            else:
                groups = report.group_by_submod()
                self._log(
                    f"[yellow]扫描完成：共 {len(report.findings)} 项（{len(groups)} 个分组）。"
                    "按 Space 切换单条保留，按 G 切换整组保留。[/yellow]"
                )
        except Exception as exc:
            self._log(f"[red]扫描失败：{exc}[/red]")

    def action_clean(self) -> None:
        p_path = self.query_one("#input-persistent", Input).value.strip()
        out_p = self.query_one("#input-out-p", Input).value.strip()
        m_path = self.query_one("#input-mcal", Input).value.strip() or None
        out_m = self.query_one("#input-out-m", Input).value.strip() or None
        opts = self._current_options()

        if not p_path or not Path(p_path).is_file():
            self._log(f"[red]错误：找不到源 persistent 文件: {p_path or '(空)'}[/red]")
            return
        if not opts.dry_run:
            if not out_p:
                self._log("[red]错误：请填写输出 Persistent 路径。[/red]")
                return
            if Path(p_path).resolve() == Path(out_p).resolve():
                self._log("[red]安全拦截：输出路径与源文件相同，请指定独立的输出路径。[/red]")
                return

        try:
            purifier = self._build_purifier()
            res = purifier.clean(
                persistent_path=p_path,
                output_persistent_path=out_p or p_path,
                mcal_path=m_path,
                output_mcal_path=out_m,
                options=opts,
            )
            self._render_report(res.report, reset_selection=False)
            if opts.dry_run:
                self._log(
                    f"[cyan][Dry-Run 预览] 将清理 {len(res.applied_findings)} 项、保留 {len(res.skipped_findings)} 项（未写入磁盘）。[/cyan]"
                )
            else:
                self._log(
                    f"[green]处理完成！清理 {len(res.applied_findings)} 项、保留 {len(res.skipped_findings)} 项，"
                    f"输出: {res.output_persistent_path} ({res.orig_size_bytes} -> {res.new_size_bytes} bytes)[/green]"
                )
                if res.output_mcal_path:
                    self._log(f"[green]日历已同步输出: {res.output_mcal_path}[/green]")
                if res.stash_output_path:
                    self._log(f"[green]已打包剥离暂存包: {res.stash_output_path} ({res.stashed_count} 项)[/green]")
        except Exception as exc:
            self._log(f"[red]处理失败：{exc}[/red]")

    def _action_load_stash(self) -> None:
        stash_p = self.query_one("#input-restore-stash", Input).value.strip()
        if not stash_p or not Path(stash_p).is_file():
            self._log(f"[red]错误：找不到 .pmpatch 暂存包: {stash_p or '(空)'}[/red]")
            return
        try:
            manifest = inspect_stash_package(stash_p)
            self.last_manifest = manifest
            self.restore_selected_ids = {it.id for it in manifest.items if it.restore_tier == TIER_RECOMMENDED}
            self._refresh_restore_table(preserve_cursor=False)
            self._log(f"[green]已读取 .pmpatch 清单：共 {len(manifest.items)} 项（默认勾选 {len(self.restore_selected_ids)} 项 recommended）。[/green]")
        except Exception as exc:
            self._log(f"[red]读取 .pmpatch 失败：{exc}[/red]")

    def _action_execute_restore(self) -> None:
        p_path = self.query_one("#input-restore-p", Input).value.strip()
        stash_p = self.query_one("#input-restore-stash", Input).value.strip()
        out_p = self.query_one("#input-restore-out", Input).value.strip()
        if not p_path or not Path(p_path).is_file():
            self._log(f"[red]错误：找不到当前 persistent 文件: {p_path or '(空)'}[/red]")
            return
        if not stash_p or not Path(stash_p).is_file():
            self._log(f"[red]错误：找不到 .pmpatch 暂存包: {stash_p or '(空)'}[/red]")
            return
        if not out_p:
            self._log("[red]错误：请填写合并输出路径。[/red]")
            return
        if Path(p_path).resolve() == Path(out_p).resolve():
            self._log("[red]安全拦截：输出路径与当前源文件相同，请指定独立的输出路径。[/red]")
            return
        try:
            opts = RestoreOptions(
                item_ids=set(self.restore_selected_ids),
                include_state=self.query_one("#chk-restore-state", Checkbox).value,
                include_ephemeral=self.query_one("#chk-restore-ephemeral", Checkbox).value,
                conflict_policy=str(self.query_one("#select-restore-conflict", Select).value),
            )
            res = restore_from_stash(p_path, stash_p, out_p, options=opts)
            self._log(
                f"[green]恢复完成！成功重新注入 {len(res.restored_items)} 项、跳过 {len(res.skipped_items)} 项，"
                f"输出: {res.output_persistent_path} ({res.orig_size_bytes} -> {res.new_size_bytes} bytes)[/green]"
            )
        except Exception as exc:
            self._log(f"[red]恢复失败：{exc}[/red]")

    def _reload_profile_selectors(self, select_target: str = "") -> None:
        self._targets = list_available_targets(self._profiles_dir)
        self._overlays = list_available_overlays(self._profiles_dir)
        target_options = [(f"{m.id} (v{m.mas_version or '?'})", m.id) for m in self._targets]
        if not target_options:
            target_options = [(ProfileRegistry.DEFAULT_TARGET_ID, ProfileRegistry.DEFAULT_TARGET_ID)]
        sel_target = self.query_one("#select-target", Select)
        cur_val = select_target or str(sel_target.value)
        sel_target.set_options(target_options)
        valid_ids = {v for _, v in target_options}
        sel_target.value = cur_val if cur_val in valid_ids else target_options[0][1]

        sel_ext = self.query_one("#select-extract-extends", Select)
        ext_cur = str(sel_ext.value)
        ext_options = [("独立完整模板 (无继承)", "")] + list(target_options)
        sel_ext.set_options(ext_options)
        sel_ext.value = ext_cur if ext_cur in ({""} | valid_ids) else ""

        ov_placeholder = ", ".join(m.id for m in self._overlays) or "可选 overlay ID (逗号分隔)"
        self.query_one("#input-overlays", Input).placeholder = ov_placeholder

    def _action_extract_profile(self) -> None:
        kind = str(self.query_one("#select-extract-kind", Select).value)
        raw_id = self.query_one("#input-extract-id", Input).value.strip()
        clean_id = "".join(c if (c.isalnum() or c in "._-") else "-" for c in raw_id).strip("-._")
        if not clean_id:
            self._log("[red]错误：请填写有效的模板ID（英文/数字/点/短横线）。[/red]")
            return

        apk_path = self.query_one("#input-extract-apk", Input).value.strip() or None
        game_dir = self.query_one("#input-extract-dir", Input).value.strip() or None
        ref_path = self.query_one("#input-extract-ref", Input).value.strip() or None
        if not (apk_path or game_dir or ref_path):
            self._log("[red]错误：请至少填写 APK路径、游戏/模组目录 或 参考存档 中的一项。[/red]")
            return

        name = self.query_one("#input-extract-name", Input).value.strip() or None
        mas_ver = self.query_one("#input-extract-ver", Input).value.strip() or None
        extends = str(self.query_one("#select-extract-extends", Select).value) or None
        engine = str(self.query_one("#select-extract-engine", Select).value) or None
        raw_excl = self.query_one("#input-extract-exclude-ov", Input).value.strip()
        exclude_ov = [x.strip() for x in raw_excl.split(",") if x.strip()] if raw_excl else None
        include_submods = self.query_one("#chk-extract-submods", Checkbox).value
        custom_out = self.query_one("#input-extract-out", Input).value.strip()

        try:
            reg = ProfileRegistry(search_dirs=[Path(self._profiles_dir)] if self._profiles_dir else None)
            doc = extract_profile_dict(
                clean_id,
                kind=kind,
                name=name or clean_id,
                mas_version=mas_ver,
                target_engine=engine if kind == "target" else None,
                extends=extends,
                exclude_overlays=exclude_ov,
                game_dir=game_dir,
                apk_path=apk_path,
                reference_persistent=ref_path,
                include_submods=include_submods,
                registry=reg,
            )
            if custom_out:
                out_file = Path(custom_out)
            else:
                out_root = Path(self._profiles_dir) if self._profiles_dir else (Path.cwd() / "profiles")
                subdir = "targets" if kind == "target" else "overlays"
                out_file = out_root / subdir / f"{clean_id}.json"
                if not self._profiles_dir:
                    self._profiles_dir = str(out_root)

            saved = write_extracted_profile(out_file, doc)
            top_cnt = len(doc.get("top_level_keys_add", doc.get("top_level_keys", [])))
            db_map = doc.get("databases_add", doc.get("databases", {}))
            db_cnt = sum(len(v) for v in db_map.values()) if isinstance(db_map, dict) else 0
            self._reload_profile_selectors(select_target=clean_id if kind == "target" and not custom_out else "")
            if kind == "overlay" and not custom_out:
                ov_input = self.query_one("#input-overlays", Input)
                existing = [x.strip() for x in ov_input.value.split(",") if x.strip()]
                if clean_id not in existing:
                    existing.append(clean_id)
                    ov_input.value = ", ".join(existing)

            summary = (
                f"提取成功：{clean_id} ({kind}, v{doc.get('mas_version') or '?'}, "
                f"engine={doc.get('target_engine') or '-'}) | +{top_cnt} 顶层键 / +{db_cnt} 数据库项 -> {saved}"
            )
            self.query_one("#extract-summary-bar", Static).update(summary)
            self._log(f"[green]{summary}[/green]")
        except Exception as exc:
            self._log(f"[red]提取模板失败：{exc}[/red]")

    def _action_diagnose(self) -> None:
        p_path = self.query_one("#input-persistent", Input).value.strip()
        if not p_path or not Path(p_path).is_file():
            self._log(f"[red]错误：找不到 persistent 文件: {p_path or '(空)'}[/red]")
            return
        diag = diagnose_save_file(p_path)
        if not diag.pickle_ok:
            self._log(f"[red][坏档诊断] Pickle 损坏：{diag.pickle_error}[/red]")
        else:
            ad = diag.affection
            if ad is not None:
                val_s = f"{ad.current_affection:.2f}" if ad.current_affection is not None else "invalid"
                last_s = f"{ad.last_backup_affection:.2f}" if ad.last_backup_affection is not None else "-"
                color = "green" if ad.status == "healthy" else ("yellow" if ad.status == "warning" else "red")
                self._log(
                    f"[{color}][好感诊断] {ad.status.upper()} | v{ad.affection_version or '?'} | "
                    f"当前={val_s} | 最新备份={last_s} | 备份={ad.backups_valid}/{ad.backups_total} 有效 "
                    f"| MISMATCH={ad.has_backup_mismatch}[/{color}]"
                )
                for issue in ad.issues:
                    self._log(f"[yellow]  - {issue}[/yellow]")
        if diag.sibling_backups:
            self._log(f"[cyan]同目录发现 {len(diag.sibling_backups)} 个官方 .bak 备份：[/cyan]")
            for c in diag.sibling_backups:
                rec = " [RECOMMENDED]" if c.recommended else ""
                if not c.pickle_ok:
                    self._log(f"  * {c.name}: [red]CORRUPTED ({c.error})[/red]")
                else:
                    ad = c.affection
                    val_s = f"{ad.current_affection:.2f}" if (ad and ad.current_affection is not None) else "?"
                    st_s = ad.status.upper() if ad else "UNKNOWN"
                    self._log(f"  * {c.name} (v{c.mas_version or '?'}): aff={val_s} [{st_s}]{rec}")
        else:
            self._log("[dim]同目录未发现 persistent*.bak 备份文件。[/dim]")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "btn-scan":
            self.action_scan()
        elif bid == "btn-clean":
            self.action_clean()
        elif bid == "btn-diagnose":
            self._action_diagnose()
        elif bid == "btn-stash-load":
            self._action_load_stash()
        elif bid == "btn-stash-restore":
            self._action_execute_restore()
        elif bid == "btn-extract-run":
            self._action_extract_profile()
        elif bid == "btn-autodetect":
            det_p, det_m = detect_default_mas_paths()
            if det_p:
                out_p, out_m = suggest_output_paths(det_p, det_m)
                self.query_one("#input-persistent", Input).value = det_p
                self.query_one("#input-mcal", Input).value = det_m
                self.query_one("#input-out-p", Input).value = out_p
                self.query_one("#input-out-m", Input).value = out_m
                self._log(f"[green]已自动填充路径: {det_p}[/green]")
            else:
                self._log("[yellow]未检测到本机默认 MAS 记忆目录。[/yellow]")


def run_tui(
    persistent: str = "",
    mcal: str = "",
    output: str = "",
    mcal_out: str = "",
    target_id: str = "",
    mode: str = "strict",
    profiles_dir: str = "",
) -> int:
    """Launch the Textual TUI application."""
    app = PurememTUI(
        initial_persistent=persistent,
        initial_mcal=mcal,
        initial_output=output,
        initial_mcal_out=mcal_out,
        initial_target=target_id,
        initial_mode=mode,
        profiles_dir=profiles_dir,
    )
    app.run()
    return 0
