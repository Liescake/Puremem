"""PySide6-based GUI frontend for puremem.

All user-visible strings are externalized into `puremem/locales/*.json` via
`puremem.i18n.Translator` (zero hardcoded Chinese strings in GUI source code),
with live language switching, per-submod & per-item retention toggles, and
explicit user confirmation before running any Python transform plugin.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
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
from .diagnostics import SaveDiagnosis, diagnose_save_file
from .extractor import build_overlay_from_findings, extract_profile_dict, write_extracted_profile
from .i18n import Translator, list_available_locales
from .models import (
    CleanOptions,
    CleanResult,
    Finding,
    RestoreOptions,
    RestoreResult,
    ScanReport,
    StashItemMeta,
    StashManifest,
)
from .profiles import ProfileRegistry
from .stash import (
    TIER_EPHEMERAL,
    TIER_OPTIONAL_STATE,
    TIER_RECOMMENDED,
    inspect_stash_package,
    restore_from_stash,
)

_SEV_COLORS: dict[str, QColor] = {
    "critical": QColor("#dc2626"),
    "warning": QColor("#d97706"),
    "info": QColor("#2563eb"),
}

_TIER_COLORS: dict[str, QColor] = {
    TIER_RECOMMENDED: QColor("#059669"),
    TIER_OPTIONAL_STATE: QColor("#d97706"),
    TIER_EPHEMERAL: QColor("#64748b"),
}

_APP_STYLESHEET = """
QMainWindow, QWidget#CentralRoot {
    background-color: #f6f7fb;
    color: #1e293b;
    font-family: "Segoe UI", "Microsoft YaHei UI", "PingFang SC", sans-serif;
    font-size: 13px;
}
QFrame#BrandHeader {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #fdf2f8, stop:0.5 #eef2ff, stop:1 #ecfdf5);
    border: 1px solid #e2e8f0;
    border-radius: 12px;
}
QLabel#BrandTitle {
    font-size: 18px;
    font-weight: 700;
    color: #1e1b4b;
}
QLabel#BrandSubtitle {
    font-size: 12px;
    color: #475569;
}
QTabWidget::pane {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background-color: #f8fafc;
    top: -1px;
    padding: 6px;
}
QTabBar::tab {
    background-color: #e2e8f0;
    color: #475569;
    padding: 9px 20px;
    margin-right: 6px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #ffffff;
    color: #4f46e5;
    border: 1px solid #e2e8f0;
    border-bottom: 2px solid #4f46e5;
}
QTabBar::tab:hover:!selected {
    background-color: #f1f5f9;
    color: #1e293b;
}
QGroupBox {
    background-color: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    margin-top: 12px;
    padding: 12px 12px 10px 12px;
    font-weight: 600;
    color: #334155;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #4338ca;
    background-color: #ffffff;
}
QLineEdit, QComboBox {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 5px 10px;
    color: #0f172a;
    min-height: 24px;
}
QLineEdit:focus, QComboBox:focus, QComboBox:on {
    border: 2px solid #4f46e5;
    background-color: #ffffff;
}
QComboBox {
    padding-right: 28px;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 26px;
    border-left: 1px solid #e2e8f0;
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
    background-color: #f8fafc;
}
QComboBox::drop-down:hover {
    background-color: #eef2ff;
}
QComboBox::down-arrow {
    width: 0px;
    height: 0px;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #475569;
}
QComboBox QAbstractItemView {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 4px;
    outline: none;
    selection-background-color: #eef2ff;
    selection-color: #3730a3;
}
QComboBox QAbstractItemView::item {
    background-color: #ffffff;
    color: #0f172a;
    padding: 7px 10px;
    min-height: 24px;
    border-radius: 4px;
}
QComboBox QAbstractItemView::item:hover {
    background-color: #f1f5f9;
    color: #0f172a;
}
QComboBox QAbstractItemView::item:selected {
    background-color: #eef2ff;
    color: #3730a3;
    font-weight: 600;
}
QToolTip {
    background-color: #1e293b;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 10px;
    font-size: 12px;
}
QScrollBar:vertical {
    background-color: #f8fafc;
    width: 10px;
    margin: 2px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background-color: #cbd5e1;
    min-height: 28px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background-color: #94a3b8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QMessageBox {
    background-color: #ffffff;
    color: #0f172a;
}
QMessageBox QLabel {
    color: #0f172a;
}
QPushButton {
    background-color: #ffffff;
    color: #334155;
    border: 1px solid #cbd5e1;
    border-radius: 7px;
    padding: 6px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #f1f5f9;
    border-color: #94a3b8;
}
QPushButton:pressed {
    background-color: #e2e8f0;
}
QPushButton:disabled {
    color: #94a3b8;
    background-color: #f8fafc;
    border-color: #e2e8f0;
}
QPushButton#PrimaryBtn {
    background-color: #4f46e5;
    color: #ffffff;
    border: 1px solid #4338ca;
    border-radius: 8px;
    padding: 7px 22px;
    font-weight: 700;
}
QPushButton#PrimaryBtn:hover {
    background-color: #4338ca;
}
QPushButton#PrimaryBtn:pressed {
    background-color: #3730a3;
}
QPushButton#SuccessBtn {
    background-color: #059669;
    color: #ffffff;
    border: 1px solid #047857;
    border-radius: 8px;
    padding: 7px 22px;
    font-weight: 700;
}
QPushButton#SuccessBtn:hover {
    background-color: #047857;
}
QPushButton#SecondaryAccentBtn {
    background-color: #eef2ff;
    color: #4338ca;
    border: 1px solid #c7d2fe;
    border-radius: 8px;
    padding: 7px 18px;
    font-weight: 600;
}
QPushButton#SecondaryAccentBtn:hover {
    background-color: #e0e7ff;
}
QTableWidget {
    background-color: #ffffff;
    alternate-background-color: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    gridline-color: #f1f5f9;
    selection-background-color: #eef2ff;
    selection-color: #1e293b;
}
QHeaderView::section {
    background-color: #f1f5f9;
    color: #334155;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #e2e8f0;
    font-weight: 700;
}
QPlainTextEdit#LogConsole {
    background-color: #0f172a;
    color: #e2e8f0;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 6px 8px;
    font-family: "Cascadia Mono", "Consolas", "Courier New", monospace;
    font-size: 12px;
}
QCheckBox {
    spacing: 6px;
    color: #334155;
}
"""


class ExtractTargetDialog(QDialog):
    """Modal wizard to extract a Target Profile from an Android .apk or PC game/ folder."""

    def __init__(
        self,
        translator: Translator,
        targets: list[Any],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._t = translator.t
        self.setWindowTitle(self._t("dialog.extract_target_title"))
        self.setMinimumWidth(600)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        hint = QLabel(self._t("dialog.extract_target_hint"))
        hint.setWordWrap(True)
        hint.setObjectName("HintLabel")
        root.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        # Row 0: APK
        self.edit_apk = QLineEdit()
        btn_apk = QPushButton(self._t("btn.browse"))
        btn_apk.clicked.connect(self._browse_apk)
        grid.addWidget(QLabel(self._t("dialog.extract_apk")), 0, 0)
        grid.addWidget(self.edit_apk, 0, 1)
        grid.addWidget(btn_apk, 0, 2)

        # Row 1: PC game/ dir
        self.edit_game_dir = QLineEdit()
        btn_dir = QPushButton(self._t("btn.browse"))
        btn_dir.clicked.connect(self._browse_game_dir)
        grid.addWidget(QLabel(self._t("dialog.extract_game_dir")), 1, 0)
        grid.addWidget(self.edit_game_dir, 1, 1)
        grid.addWidget(btn_dir, 1, 2)

        # Row 2: Optional reference persistent
        self.edit_ref = QLineEdit()
        btn_ref = QPushButton(self._t("btn.browse"))
        btn_ref.clicked.connect(self._browse_ref)
        grid.addWidget(QLabel(self._t("dialog.extract_ref_persistent")), 2, 0)
        grid.addWidget(self.edit_ref, 2, 1)
        grid.addWidget(btn_ref, 2, 2)

        # Row 3: Profile ID
        self.edit_id = QLineEdit()
        self.edit_id.setPlaceholderText("mas-mobile-custom")
        grid.addWidget(QLabel(self._t("dialog.extract_id")), 3, 0)
        grid.addWidget(self.edit_id, 3, 1, 1, 2)

        # Row 4: Display Name
        self.edit_name = QLineEdit()
        grid.addWidget(QLabel(self._t("dialog.extract_name")), 4, 0)
        grid.addWidget(self.edit_name, 4, 1, 1, 2)

        # Row 5: MAS Version
        self.edit_version = QLineEdit()
        self.edit_version.setPlaceholderText("0.12.5 / 0.13.0")
        grid.addWidget(QLabel(self._t("dialog.extract_version")), 5, 0)
        grid.addWidget(self.edit_version, 5, 1, 1, 2)

        # Row 6: Extends base profile
        self.combo_extends = QComboBox()
        self.combo_extends.addItem("-", "")
        default_idx = 0
        for idx, meta in enumerate(targets, start=1):
            self.combo_extends.addItem(f"{meta.name} ({meta.id})", meta.id)
            if meta.id == ProfileRegistry.DEFAULT_TARGET_ID:
                default_idx = idx
        self.combo_extends.setCurrentIndex(default_idx)
        grid.addWidget(QLabel(self._t("dialog.extract_extends")), 6, 0)
        grid.addWidget(self.combo_extends, 6, 1, 1, 2)

        # Row 7: Target engine
        self.combo_engine = QComboBox()
        self.combo_engine.addItem(self._t("dialog.extract_engine_auto"), "")
        self.combo_engine.addItem("Ren'Py 6 / 7 (Python 2)", "renpy6_py2")
        self.combo_engine.addItem("Ren'Py 8 (Python 3)", "renpy8_py3")
        grid.addWidget(QLabel(self._t("dialog.extract_engine")), 7, 0)
        grid.addWidget(self.combo_engine, 7, 1, 1, 2)

        # Row 8: Kind (Target vs Overlay)
        self.combo_kind = QComboBox()
        self.combo_kind.addItem(self._t("dialog.extract_kind_target"), "target")
        self.combo_kind.addItem(self._t("dialog.extract_kind_overlay"), "overlay")
        grid.addWidget(QLabel(self._t("dialog.extract_kind")), 8, 0)
        grid.addWidget(self.combo_kind, 8, 1, 1, 2)

        # Row 9: Exclude Overlays (comma-separated)
        self.edit_exclude_overlays = QLineEdit()
        self.edit_exclude_overlays.setPlaceholderText(self._t("dialog.extract_exclude_overlays_ph"))
        grid.addWidget(QLabel(self._t("dialog.extract_exclude_overlays")), 9, 0)
        grid.addWidget(self.edit_exclude_overlays, 9, 1, 1, 2)

        root.addLayout(grid)

        self.chk_include_submods = QCheckBox(self._t("dialog.extract_include_submods"))
        root.addWidget(self.chk_include_submods)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.btn_extract = QPushButton(self._t("dialog.extract_run"))
        self.btn_extract.setProperty("accent", "primary")
        self.btn_extract.clicked.connect(self._validate_and_accept)
        buttons.addButton(self.btn_extract, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _suggest_id_from_path(self, path_str: str) -> None:
        stem = Path(path_str).stem.lower()
        slug = "".join(c if (c.isalnum() or c in "._-") else "-" for c in stem).strip("-._")
        if slug and not self.edit_id.text().strip():
            self.edit_id.setText(f"mas-{slug[:36]}")
        if stem and not self.edit_name.text().strip():
            self.edit_name.setText(Path(path_str).stem)

    def _browse_apk(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            self._t("dialog.extract_target_title"),
            "",
            self._t("dialog.extract_apk_filter"),
        )
        if path:
            self.edit_apk.setText(path)
            self._suggest_id_from_path(path)

    def _browse_game_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, self._t("dialog.ref_dir"))
        if path:
            self.edit_game_dir.setText(path)
            parent_name = Path(path).parent.name if Path(path).name.lower() == "game" else Path(path).name
            self._suggest_id_from_path(parent_name)

    def _browse_ref(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self._t("dialog.ref_file"))
        if path:
            self.edit_ref.setText(path)

    def _validate_and_accept(self) -> None:
        if not (
            self.edit_apk.text().strip()
            or self.edit_game_dir.text().strip()
            or self.edit_ref.text().strip()
        ):
            QMessageBox.warning(
                self,
                self._t("dialog.extract_target_title"),
                self._t("dialog.extract_missing_source"),
            )
            return
        raw_id = self.edit_id.text().strip()
        clean_id = "".join(c for c in raw_id if c.isalnum() or c in "._-").strip("-._")
        if not clean_id:
            QMessageBox.warning(
                self,
                self._t("dialog.extract_target_title"),
                self._t("dialog.extract_missing_id"),
            )
            return
        self.edit_id.setText(clean_id)
        self.accept()

    def values(self) -> dict[str, Any]:
        raw_excl = self.edit_exclude_overlays.text().strip()
        excl = [x.strip() for x in raw_excl.split(",") if x.strip()] if raw_excl else None
        return {
            "profile_id": self.edit_id.text().strip(),
            "kind": str(self.combo_kind.currentData() or "target"),
            "name": self.edit_name.text().strip() or None,
            "mas_version": self.edit_version.text().strip() or None,
            "extends": str(self.combo_extends.currentData() or "") or None,
            "target_engine": str(self.combo_engine.currentData() or "") or None,
            "exclude_overlays": excl,
            "apk_path": self.edit_apk.text().strip() or None,
            "game_dir": self.edit_game_dir.text().strip() or None,
            "reference_persistent": self.edit_ref.text().strip() or None,
            "include_submods": self.chk_include_submods.isChecked(),
        }


class SaveDiagnosticsDialog(QDialog):
    """Read-only dialog displaying save integrity, affection health, and sibling .bak backups."""

    def __init__(
        self,
        translator: Translator,
        diag: SaveDiagnosis,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._t = translator.t
        self.setWindowTitle(self._t("dialog.diagnose_title"))
        self.setMinimumSize(700, 420)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        note = QLabel(self._t("dialog.diagnose_readonly_note"))
        note.setWordWrap(True)
        note.setObjectName("HintLabel")
        root.addWidget(note)

        lines = [
            f"File: {diag.path} ({diag.size_bytes} bytes)",
            f"Pickle: {'OK' if diag.pickle_ok else f'CORRUPTED ({diag.pickle_error})'}",
        ]
        if diag.pickle_ok:
            lines.append(f"Engine: {diag.engine or 'unknown'} | MAS Version: {diag.mas_version or 'unknown'}")
            if diag.affection is not None:
                ad = diag.affection
                val_s = f"{ad.current_affection:.2f}" if ad.current_affection is not None else "invalid"
                last_s = f"{ad.last_backup_affection:.2f}" if ad.last_backup_affection is not None else "-"
                lines.append(
                    f"Affection: [{ad.status.upper()}] v{ad.affection_version or '?'} | "
                    f"current={val_s} | last_backup={last_s} | "
                    f"backups={ad.backups_valid}/{ad.backups_total} valid | "
                    f"MISMATCH={ad.has_backup_mismatch}"
                )
                for issue in ad.issues:
                    lines.append(f"  - {issue}")

        summary_box = QPlainTextEdit("\n".join(lines))
        summary_box.setReadOnly(True)
        summary_box.setMaximumHeight(140)
        root.addWidget(summary_box)

        if diag.sibling_backups:
            tbl = QTableWidget(len(diag.sibling_backups), 5)
            tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            tbl.verticalHeader().setVisible(False)
            tbl.setHorizontalHeaderLabels(
                [
                    self._t("dialog.diagnose_col_file"),
                    self._t("dialog.diagnose_col_ver"),
                    self._t("dialog.diagnose_col_aff"),
                    self._t("dialog.diagnose_col_status"),
                    self._t("dialog.diagnose_col_rec"),
                ]
            )
            tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            for r, cand in enumerate(diag.sibling_backups):
                ad = cand.affection
                ver_s = cand.mas_version or "?"
                aff_s = f"{ad.current_affection:.2f}" if (ad and ad.current_affection is not None) else "-"
                st_s = (
                    "CORRUPTED"
                    if not cand.pickle_ok
                    else (ad.status.upper() if ad else "UNKNOWN")
                )
                rec_s = self._t("dialog.diagnose_recommended") if cand.recommended else ""
                for c, txt in enumerate((cand.name, ver_s, aff_s, st_s, rec_s)):
                    tbl.setItem(r, c, QTableWidgetItem(txt))
            root.addWidget(tbl, 1)
        else:
            empty_lbl = QLabel(self._t("dialog.diagnose_no_bak"))
            empty_lbl.setStyleSheet("color: #6b7280;")
            root.addWidget(empty_lbl)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        root.addWidget(buttons)


class PurememMainWindow(QMainWindow):
    """Localized desktop GUI for purifying MAS memories & selectively keeping submods."""

    def __init__(
        self,
        initial_persistent: str = "",
        initial_mcal: str = "",
        initial_output: str = "",
        initial_mcal_out: str = "",
        initial_target: str = "",
        initial_mode: str = "strict",
        profiles_dir: str = "",
        locale_code: str = "",
    ) -> None:
        super().__init__()
        self._tr = Translator(locale_code=locale_code)
        self.resize(1180, 900)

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

        self._profiles_dir = profiles_dir
        self._overlay_checks: dict[str, QCheckBox] = {}
        self._submod_keep_checks: dict[str, QCheckBox] = {}
        self._syncing_selection = False
        self._init_target = initial_target
        self._init_mode = initial_mode

        self.last_report: ScanReport | None = None
        self.last_result: CleanResult | None = None
        self.keep_finding_ids: set[str] = set()
        self._table_findings: list[Finding] = []

        self.last_manifest: StashManifest | None = None
        self.last_restore_result: RestoreResult | None = None
        self.restore_selected_ids: set[str] = set()
        self._restore_items: list[StashItemMeta] = []
        self._restore_group_checks: dict[str, QCheckBox] = {}
        self._syncing_restore = False

        self._apply_light_palette()
        self.setStyleSheet(_APP_STYLESHEET)
        self._build_ui(initial_persistent, initial_mcal, initial_output, initial_mcal_out)
        self._apply_interactive_polish()
        self.retranslate_ui()
        self.reload_profiles(select_target=self._init_target)
        self._log(self._t("log.welcome"))

    def _apply_light_palette(self) -> None:
        """Force a consistent high-contrast light QPalette so Windows 11 Dark Mode
        never turns QComboBox popups or dialogs into white-on-white."""
        app = QApplication.instance()
        if app is not None:
            app.setStyle("Fusion")
        pal = QPalette()
        pal.setColor(QPalette.ColorRole.Window, QColor("#f6f7fb"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#0f172a"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#f8fafc"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#0f172a"))
        pal.setColor(QPalette.ColorRole.Button, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#1e293b"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#eef2ff"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#3730a3"))
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#64748b"))
        pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#1e293b"))
        pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#f8fafc"))
        if app is not None:
            app.setPalette(pal)
        self.setPalette(pal)

    def _apply_interactive_polish(self) -> None:
        """Apply pointer cursor & explicit popup palette to interactive controls."""
        for btn in self.findChildren(QPushButton):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        for chk in self.findChildren(QCheckBox):
            chk.setCursor(Qt.CursorShape.PointingHandCursor)
        for combo in self.findChildren(QComboBox):
            combo.setCursor(Qt.CursorShape.PointingHandCursor)
            view = combo.view()
            if view is not None:
                view.setCursor(Qt.CursorShape.PointingHandCursor)
                vpal = view.palette()
                vpal.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
                vpal.setColor(QPalette.ColorRole.Text, QColor("#0f172a"))
                vpal.setColor(QPalette.ColorRole.Highlight, QColor("#eef2ff"))
                vpal.setColor(QPalette.ColorRole.HighlightedText, QColor("#3730a3"))
                view.setPalette(vpal)

    def _t(self, msg_key: str, /, **kwargs) -> str:
        return self._tr.t(msg_key, **kwargs)

    @property
    def current_locale(self) -> str:
        return self._tr.locale_code

    def set_locale(self, code: str) -> None:
        self._tr.set_locale(code)
        self.retranslate_ui()
        self.reload_profiles()
        if self.last_report is not None:
            self._render_report(self.last_report, reset_selection=False)
        if self.last_manifest is not None:
            self._render_manifest(self.last_manifest, reset_selection=False)

    def _build_ui(self, init_p: str, init_m: str, init_out_p: str, init_out_m: str) -> None:
        central = QWidget(self)
        central.setObjectName("CentralRoot")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(10)
        root.setContentsMargins(16, 14, 16, 14)

        # --- Brand Header Banner + Locale Switcher ---
        header_frame = QFrame()
        header_frame.setObjectName("BrandHeader")
        header_layout = QHBoxLayout(header_frame)
        header_layout.setContentsMargins(16, 10, 16, 10)
        self.lbl_brand_title = QLabel("PureMem")
        self.lbl_brand_title.setObjectName("BrandTitle")

        self.lbl_lang = QLabel()
        self.combo_lang = QComboBox()
        self.combo_lang.setMinimumWidth(120)
        for code, disp in list_available_locales():
            self.combo_lang.addItem(disp, code)
        lang_idx = self.combo_lang.findData(self._tr.locale_code)
        if lang_idx >= 0:
            self.combo_lang.setCurrentIndex(lang_idx)
        self.combo_lang.currentIndexChanged.connect(self._on_lang_changed)

        header_layout.addWidget(self.lbl_brand_title, 1)
        header_layout.addWidget(self.lbl_lang)
        header_layout.addWidget(self.combo_lang)
        root.addWidget(header_frame)

        # --- Main Dual-Tab Workbench ---
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 4)

        clean_tab = QWidget()
        clean_layout = QVBoxLayout(clean_tab)
        clean_layout.setSpacing(8)
        clean_layout.setContentsMargins(8, 8, 8, 8)

        self.lbl_guide = QLabel()
        self.lbl_guide.setWordWrap(True)
        self.lbl_guide.setStyleSheet(
            "background-color: #eef2ff; color: #3730a3; padding: 8px 12px; "
            "border: 1px solid #c7d2fe; border-radius: 8px; font-size: 12px;"
        )
        clean_layout.addWidget(self.lbl_guide)

        # --- 1. File Paths Group ---
        self.files_group = QGroupBox()
        grid = QGridLayout(self.files_group)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)

        self.lbl_persistent = QLabel()
        self.edit_persistent = QLineEdit(init_p)
        self.btn_browse_p = QPushButton()
        self.btn_browse_p.clicked.connect(self._browse_persistent)

        self.btn_autodetect = QPushButton()
        self.btn_autodetect.clicked.connect(self._autodetect_paths)

        self.lbl_mcal = QLabel()
        self.edit_mcal = QLineEdit(init_m)
        self.btn_browse_m = QPushButton()
        self.btn_browse_m.clicked.connect(self._browse_mcal)

        self.lbl_out_p = QLabel()
        self.edit_out_p = QLineEdit(init_out_p)
        self.btn_save_p = QPushButton()
        self.btn_save_p.clicked.connect(self._browse_out_persistent)

        self.lbl_out_m = QLabel()
        self.edit_out_m = QLineEdit(init_out_m)
        self.btn_save_m = QPushButton()
        self.btn_save_m.clicked.connect(self._browse_out_mcal)

        self.lbl_ref = QLabel()
        self.edit_whitelist = QLineEdit("")
        self.btn_wl_file = QPushButton()
        self.btn_wl_file.clicked.connect(self._browse_whitelist_file)
        self.btn_wl_dir = QPushButton()
        self.btn_wl_dir.clicked.connect(self._browse_whitelist_dir)

        grid.addWidget(self.lbl_persistent, 0, 0)
        grid.addWidget(self.edit_persistent, 0, 1)
        grid.addWidget(self.btn_browse_p, 0, 2)
        grid.addWidget(self.btn_autodetect, 0, 3)

        grid.addWidget(self.lbl_mcal, 1, 0)
        grid.addWidget(self.edit_mcal, 1, 1)
        grid.addWidget(self.btn_browse_m, 1, 2)

        grid.addWidget(self.lbl_out_p, 2, 0)
        grid.addWidget(self.edit_out_p, 2, 1)
        grid.addWidget(self.btn_save_p, 2, 2)

        grid.addWidget(self.lbl_out_m, 3, 0)
        grid.addWidget(self.edit_out_m, 3, 1)
        grid.addWidget(self.btn_save_m, 3, 2)

        grid.addWidget(self.lbl_ref, 4, 0)
        grid.addWidget(self.edit_whitelist, 4, 1)
        grid.addWidget(self.btn_wl_file, 4, 2)
        grid.addWidget(self.btn_wl_dir, 4, 3)
        grid.setColumnStretch(1, 1)
        clean_layout.addWidget(self.files_group)

        # --- 2. Target Version, Mode & Preset Overlays ---
        self.profile_group = QGroupBox()
        p_layout = QVBoxLayout(self.profile_group)
        p_layout.setSpacing(6)

        p_row = QHBoxLayout()
        self.lbl_target = QLabel()
        self.combo_target = QComboBox()
        self.lbl_mode = QLabel()
        self.combo_mode = QComboBox()
        self.combo_mode.addItem("", "strict")
        self.combo_mode.addItem("", "conservative")
        mode_idx = self.combo_mode.findData(self._init_mode)
        if mode_idx >= 0:
            self.combo_mode.setCurrentIndex(mode_idx)

        self.btn_reload_profiles = QPushButton()
        self.btn_reload_profiles.clicked.connect(lambda: self.reload_profiles())
        self.btn_extract_target = QPushButton()
        self.btn_extract_target.clicked.connect(self._on_open_extract_target_dialog)

        p_row.addWidget(self.lbl_target)
        p_row.addWidget(self.combo_target, 2)
        p_row.addWidget(self.lbl_mode)
        p_row.addWidget(self.combo_mode, 1)
        p_row.addWidget(self.btn_reload_profiles)
        p_row.addWidget(self.btn_extract_target)
        p_layout.addLayout(p_row)

        self.overlay_row = QHBoxLayout()
        self.lbl_overlays = QLabel()
        self.overlay_row.addWidget(self.lbl_overlays)
        p_layout.addLayout(self.overlay_row)

        opts_layout = QHBoxLayout()
        self.chk_reset_lang = QCheckBox()
        self.chk_reset_lang.setChecked(True)
        self.chk_clear_trans = QCheckBox()
        self.chk_clear_trans.setChecked(True)
        self.chk_clear_reg = QCheckBox()
        self.chk_clear_reg.setChecked(True)
        self.chk_clean_mcal = QCheckBox()
        self.chk_clean_mcal.setChecked(True)
        self.chk_auto_stash = QCheckBox()
        self.chk_auto_stash.setChecked(True)
        self.chk_dry_run = QCheckBox()
        self.chk_dry_run.setChecked(False)

        for chk in (
            self.chk_reset_lang,
            self.chk_clear_trans,
            self.chk_clear_reg,
            self.chk_clean_mcal,
            self.chk_auto_stash,
            self.chk_dry_run,
        ):
            opts_layout.addWidget(chk)
        opts_layout.addStretch()
        p_layout.addLayout(opts_layout)
        clean_layout.addWidget(self.profile_group)

        # --- 3. Selective Submod Retention Panel ---
        self.submod_group = QGroupBox()
        sg_layout = QHBoxLayout(self.submod_group)
        self.submod_checks_layout = QHBoxLayout()
        self.lbl_submod_placeholder = QLabel()
        self.lbl_submod_placeholder.setStyleSheet("color: #64748b;")
        self.submod_checks_layout.addWidget(self.lbl_submod_placeholder)
        self.submod_checks_layout.addStretch()

        self.btn_clear_kept = QPushButton()
        self.btn_clear_kept.clicked.connect(self._clear_all_kept)
        self.btn_clear_kept.setEnabled(False)

        self.btn_save_overlay = QPushButton()
        self.btn_save_overlay.clicked.connect(self._save_kept_as_overlay)
        self.btn_save_overlay.setEnabled(False)

        sg_layout.addLayout(self.submod_checks_layout, 1)
        sg_layout.addWidget(self.btn_clear_kept)
        sg_layout.addWidget(self.btn_save_overlay)
        clean_layout.addWidget(self.submod_group)

        # --- Action Row & Warning Banner ---
        actions_row = QHBoxLayout()
        self.btn_scan = QPushButton()
        self.btn_scan.setObjectName("SecondaryAccentBtn")
        self.btn_scan.setMinimumHeight(38)
        self.btn_scan.clicked.connect(self.run_scan)

        self.btn_clean = QPushButton()
        self.btn_clean.setObjectName("PrimaryBtn")
        self.btn_clean.setMinimumHeight(38)
        self.btn_clean.clicked.connect(self.run_clean)

        self.btn_diagnose = QPushButton()
        self.btn_diagnose.setMinimumHeight(38)
        self.btn_diagnose.clicked.connect(self._on_open_diagnose_dialog)

        self.lbl_summary = QLabel()
        self.lbl_summary.setStyleSheet("padding-left: 10px; font-weight: 600; color: #334155;")

        actions_row.addWidget(self.btn_scan)
        actions_row.addWidget(self.btn_clean)
        actions_row.addWidget(self.btn_diagnose)
        actions_row.addWidget(self.lbl_summary, 1)
        clean_layout.addLayout(actions_row)

        self.lbl_warning = QLabel("")
        self.lbl_warning.setWordWrap(True)
        self.lbl_warning.setStyleSheet(
            "background-color: #fef3c7; color: #92400e; padding: 7px 12px; border: 1px solid #f59e0b; border-radius: 7px;"
        )
        self.lbl_warning.setVisible(False)
        clean_layout.addWidget(self.lbl_warning)

        # --- 4. Interactive Findings Table ---
        self.table = QTableWidget(0, 6)
        self.table.setMinimumHeight(180)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.verticalHeader().setVisible(False)
        self.table.itemChanged.connect(self._on_table_item_changed)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(4, 240)
        clean_layout.addWidget(self.table, 3)

        self.tabs.addTab(clean_tab, "")

        # --- Tab 2: Restore Detached Data (.pmpatch) ---
        restore_tab = QWidget()
        r_layout = QVBoxLayout(restore_tab)
        r_layout.setSpacing(8)
        r_layout.setContentsMargins(8, 8, 8, 8)

        self.lbl_restore_guide = QLabel()
        self.lbl_restore_guide.setWordWrap(True)
        self.lbl_restore_guide.setStyleSheet(
            "background-color: #ecfdf5; color: #065f46; padding: 8px 12px; "
            "border: 1px solid #a7f3d0; border-radius: 8px; font-size: 12px;"
        )
        r_layout.addWidget(self.lbl_restore_guide)

        self.restore_files_group = QGroupBox()
        rgrid = QGridLayout(self.restore_files_group)
        rgrid.setHorizontalSpacing(8)
        rgrid.setVerticalSpacing(6)

        self.lbl_restore_p = QLabel()
        self.edit_restore_p = QLineEdit(init_p)
        self.btn_browse_rp = QPushButton()
        self.btn_browse_rp.clicked.connect(self._browse_restore_p)

        self.lbl_restore_stash = QLabel()
        self.edit_restore_stash = QLineEdit("")
        self.btn_browse_stash = QPushButton()
        self.btn_browse_stash.clicked.connect(self._browse_restore_stash)

        self.lbl_restore_out = QLabel()
        self.edit_restore_out = QLineEdit("")
        self.btn_save_rout = QPushButton()
        self.btn_save_rout.clicked.connect(self._browse_restore_out)

        rgrid.addWidget(self.lbl_restore_p, 0, 0)
        rgrid.addWidget(self.edit_restore_p, 0, 1)
        rgrid.addWidget(self.btn_browse_rp, 0, 2)
        rgrid.addWidget(self.lbl_restore_stash, 1, 0)
        rgrid.addWidget(self.edit_restore_stash, 1, 1)
        rgrid.addWidget(self.btn_browse_stash, 1, 2)
        rgrid.addWidget(self.lbl_restore_out, 2, 0)
        rgrid.addWidget(self.edit_restore_out, 2, 1)
        rgrid.addWidget(self.btn_save_rout, 2, 2)
        rgrid.setColumnStretch(1, 1)
        r_layout.addWidget(self.restore_files_group)

        self.restore_opts_group = QGroupBox()
        ro_v = QVBoxLayout(self.restore_opts_group)
        ro_row = QHBoxLayout()
        self.lbl_restore_conflict = QLabel()
        self.combo_restore_conflict = QComboBox()
        self.combo_restore_conflict.addItem("", "keep-target")
        self.combo_restore_conflict.addItem("", "overwrite")
        self.chk_restore_state = QCheckBox()
        self.chk_restore_state.setChecked(False)
        self.chk_restore_ephemeral = QCheckBox()
        self.chk_restore_ephemeral.setChecked(False)
        ro_row.addWidget(self.lbl_restore_conflict)
        ro_row.addWidget(self.combo_restore_conflict, 1)
        ro_row.addWidget(self.chk_restore_state)
        ro_row.addWidget(self.chk_restore_ephemeral)
        ro_row.addStretch()
        ro_v.addLayout(ro_row)

        self.restore_groups_layout = QHBoxLayout()
        self.lbl_restore_groups_placeholder = QLabel()
        self.lbl_restore_groups_placeholder.setStyleSheet("color: #64748b;")
        self.restore_groups_layout.addWidget(self.lbl_restore_groups_placeholder)
        self.restore_groups_layout.addStretch()
        ro_v.addLayout(self.restore_groups_layout)
        r_layout.addWidget(self.restore_opts_group)

        r_act = QHBoxLayout()
        self.btn_restore_load = QPushButton()
        self.btn_restore_load.setObjectName("SecondaryAccentBtn")
        self.btn_restore_load.setMinimumHeight(38)
        self.btn_restore_load.clicked.connect(self.run_load_stash)

        self.btn_restore_exec = QPushButton()
        self.btn_restore_exec.setObjectName("SuccessBtn")
        self.btn_restore_exec.setMinimumHeight(38)
        self.btn_restore_exec.clicked.connect(self.run_restore)

        self.lbl_restore_summary = QLabel()
        self.lbl_restore_summary.setStyleSheet("padding-left: 10px; font-weight: 600; color: #334155;")
        r_act.addWidget(self.btn_restore_load)
        r_act.addWidget(self.btn_restore_exec)
        r_act.addWidget(self.lbl_restore_summary, 1)
        r_layout.addLayout(r_act)

        self.restore_table = QTableWidget(0, 6)
        self.restore_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.restore_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.restore_table.setAlternatingRowColors(True)
        self.restore_table.verticalHeader().setDefaultSectionSize(28)
        self.restore_table.verticalHeader().setVisible(False)
        self.restore_table.itemChanged.connect(self._on_restore_table_item_changed)
        rheader = self.restore_table.horizontalHeader()
        rheader.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        rheader.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        rheader.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        rheader.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        rheader.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        rheader.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.restore_table.setColumnWidth(4, 240)
        r_layout.addWidget(self.restore_table, 3)

        self.tabs.addTab(restore_tab, "")

        # --- Execution Log Console ---
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("LogConsole")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(110)
        root.addWidget(self.log_view, 1)

    def retranslate_ui(self) -> None:
        """Apply active locale catalog to every widget without recreating the window."""
        self.setWindowTitle(self._t("window.title"))
        self.tabs.setTabText(0, self._t("tab.clean"))
        self.tabs.setTabText(1, self._t("tab.restore"))
        self.lbl_guide.setText(self._t("guide.banner"))
        self.lbl_lang.setText(self._t("topbar.language"))

        self.files_group.setTitle(self._t("group.files"))
        self.lbl_persistent.setText(self._t("label.persistent"))
        self.edit_persistent.setPlaceholderText(self._t("placeholder.persistent"))
        self.edit_persistent.setToolTip(self._t("tooltip.persistent"))
        self.btn_browse_p.setText(self._t("btn.browse"))
        self.btn_autodetect.setText(self._t("btn.autodetect"))
        self.btn_autodetect.setToolTip(self._t("tooltip.autodetect"))

        self.lbl_mcal.setText(self._t("label.mcal"))
        self.edit_mcal.setPlaceholderText(self._t("placeholder.mcal"))
        self.edit_mcal.setToolTip(self._t("tooltip.mcal"))
        self.btn_browse_m.setText(self._t("btn.browse"))

        self.lbl_out_p.setText(self._t("label.out_persistent"))
        self.edit_out_p.setPlaceholderText(self._t("placeholder.out_persistent"))
        self.edit_out_p.setToolTip(self._t("tooltip.out_persistent"))
        self.btn_save_p.setText(self._t("btn.save_as"))

        self.lbl_out_m.setText(self._t("label.out_mcal"))
        self.edit_out_m.setPlaceholderText(self._t("placeholder.out_mcal"))
        self.btn_save_m.setText(self._t("btn.save_as"))

        self.lbl_ref.setText(self._t("label.reference"))
        self.edit_whitelist.setPlaceholderText(self._t("placeholder.reference"))
        self.edit_whitelist.setToolTip(self._t("tooltip.reference"))
        self.btn_wl_file.setText(self._t("btn.ref_file"))
        self.btn_wl_dir.setText(self._t("btn.ref_dir"))

        self.profile_group.setTitle(self._t("group.profile"))
        self.lbl_target.setText(self._t("label.target"))
        self.combo_target.setToolTip(self._t("tooltip.target"))
        self.lbl_mode.setText(self._t("label.mode"))
        self.combo_mode.setItemText(0, self._t("mode.strict"))
        self.combo_mode.setItemText(1, self._t("mode.conservative"))
        self.combo_mode.setToolTip(self._t("tooltip.mode"))
        self.btn_reload_profiles.setText(self._t("btn.reload_profiles"))
        self.btn_reload_profiles.setToolTip(self._t("tooltip.reload_profiles"))
        self.btn_extract_target.setText(self._t("btn.extract_target"))
        self.btn_extract_target.setToolTip(self._t("tooltip.extract_target"))
        self.lbl_overlays.setText(self._t("label.overlays"))
        self.lbl_overlays.setToolTip(self._t("tooltip.overlays"))

        self.chk_reset_lang.setText(self._t("chk.reset_lang"))
        self.chk_reset_lang.setToolTip(self._t("tooltip.reset_lang"))
        self.chk_clear_trans.setText(self._t("chk.clear_trans"))
        self.chk_clear_trans.setToolTip(self._t("tooltip.clear_trans"))
        self.chk_clear_reg.setText(self._t("chk.clear_reg"))
        self.chk_clear_reg.setToolTip(self._t("tooltip.clear_reg"))
        self.chk_clean_mcal.setText(self._t("chk.clean_mcal"))
        self.chk_clean_mcal.setToolTip(self._t("tooltip.clean_mcal"))
        self.chk_auto_stash.setText(self._t("chk.auto_stash"))
        self.chk_auto_stash.setToolTip(self._t("tooltip.auto_stash"))
        self.chk_dry_run.setText(self._t("chk.dry_run"))
        self.chk_dry_run.setToolTip(self._t("tooltip.dry_run"))

        self.submod_group.setTitle(self._t("group.submods"))
        if self.last_report is None:
            self.lbl_submod_placeholder.setText(self._t("submods.placeholder"))
        self.btn_clear_kept.setText(self._t("btn.clear_kept"))
        self.btn_clear_kept.setToolTip(self._t("tooltip.clear_kept"))
        self.btn_save_overlay.setText(self._t("btn.save_overlay"))
        self.btn_save_overlay.setToolTip(self._t("tooltip.save_overlay"))

        self.btn_scan.setText(self._t("btn.scan"))
        self.btn_scan.setToolTip(self._t("tooltip.scan"))
        self.btn_clean.setText(self._t("btn.clean"))
        self.btn_clean.setToolTip(self._t("tooltip.clean"))
        self.btn_diagnose.setText(self._t("btn.diagnose"))
        self.btn_diagnose.setToolTip(self._t("tooltip.diagnose"))
        if self.last_report is None:
            self.lbl_summary.setText(self._t("summary.initial"))

        self.table.setHorizontalHeaderLabels(
            [
                self._t("table.col.action"),
                self._t("table.col.severity"),
                self._t("table.col.submod"),
                self._t("table.col.category"),
                self._t("table.col.item"),
                self._t("table.col.detail"),
            ]
        )

        # Restore tab i18n
        self.lbl_restore_guide.setText(self._t("restore.guide"))
        self.restore_files_group.setTitle(self._t("restore.group.files"))
        self.lbl_restore_p.setText(self._t("restore.label.current_p"))
        self.edit_restore_p.setPlaceholderText(self._t("restore.placeholder.current_p"))
        self.btn_browse_rp.setText(self._t("btn.browse"))
        self.lbl_restore_stash.setText(self._t("restore.label.stash"))
        self.edit_restore_stash.setPlaceholderText(self._t("restore.placeholder.stash"))
        self.btn_browse_stash.setText(self._t("btn.browse"))
        self.lbl_restore_out.setText(self._t("restore.label.out_p"))
        self.edit_restore_out.setPlaceholderText(self._t("restore.placeholder.out_p"))
        self.btn_save_rout.setText(self._t("btn.save_as"))

        self.restore_opts_group.setTitle(self._t("restore.group.options"))
        self.lbl_restore_conflict.setText(self._t("restore.label.conflict"))
        self.combo_restore_conflict.setItemText(0, self._t("restore.conflict.keep_target"))
        self.combo_restore_conflict.setItemText(1, self._t("restore.conflict.overwrite"))
        self.chk_restore_state.setText(self._t("restore.chk.include_state"))
        self.chk_restore_state.setToolTip(self._t("restore.tooltip.include_state"))
        self.chk_restore_ephemeral.setText(self._t("restore.chk.include_ephemeral"))
        self.chk_restore_ephemeral.setToolTip(self._t("restore.tooltip.include_ephemeral"))
        if self.last_manifest is None:
            self.lbl_restore_groups_placeholder.setText(self._t("restore.groups.placeholder"))
            self.lbl_restore_summary.setText(self._t("restore.summary.initial"))
        self.btn_restore_load.setText(self._t("restore.btn.load"))
        self.btn_restore_exec.setText(self._t("restore.btn.exec"))
        self.restore_table.setHorizontalHeaderLabels(
            [
                self._t("restore.col.select"),
                self._t("restore.col.tier"),
                self._t("restore.col.submod"),
                self._t("restore.col.kind"),
                self._t("restore.col.item"),
                self._t("restore.col.detail"),
            ]
        )

    def _on_lang_changed(self, _index: int) -> None:
        code = str(self.combo_lang.currentData() or "")
        if code and code != self._tr.locale_code:
            self.set_locale(code)

    def _friendly_location(self, f: Finding) -> str:
        loc = f.location
        if loc == "persistent._preferences.language":
            return self._t("loc.language")
        if loc == "persistent._seen_translates":
            return self._t("loc.seen_translates")
        if loc == "persistent._mas_current_background":
            return self._t("loc.background")
        if loc.startswith("persistent._mas_previous_moni_state[0]"):
            return self._t("loc.clothes")
        if loc.startswith("persistent._mas_previous_moni_state[1]"):
            return self._t("loc.hair")
        if loc.startswith("persistent._mas_acs_"):
            return self._t("loc.accessory")
        if loc.startswith("persistent._mas_submod_version_data"):
            return self._t("loc.submod_reg", key=f.meta.get("entry_key", ""))
        if loc.startswith("persistent.event_database"):
            return self._t("loc.event", key=f.meta.get("entry_key", loc))
        if loc.startswith("persistent.greeting_database"):
            return self._t("loc.greeting", key=f.meta.get("entry_key", loc))
        if loc.startswith("persistent.farewell_database"):
            return self._t("loc.farewell", key=f.meta.get("entry_key", loc))
        if loc.startswith("persistent._mas_game_database"):
            return self._t("loc.game", key=f.meta.get("entry_key", loc))
        if loc.startswith("persistent._mas_event_init_lockdb"):
            return self._t("loc.lockdb", key=f.meta.get("entry_key", loc))
        if loc.startswith("persistent._mas_filereacts_sprite_gifts"):
            return self._t("loc.sprite_gift", key=f.meta.get("entry_key", loc))
        if loc.startswith("persistent._mas_filereacts_reacted_map"):
            return self._t("loc.reacted_gift", key=f.meta.get("entry_key", loc))
        if loc.startswith("persistent.event_list"):
            key = loc.split("(", 1)[-1].rstrip(")") if "(" in loc else loc
            return self._t("loc.event_list", key=key)
        if loc.startswith("persistent._mas_selspr_clothes_db"):
            return self._t("loc.clothes_db", key=f.meta.get("entry_key", loc))
        if loc.startswith("persistent._mas_selspr_hair_db"):
            return self._t("loc.hair_db", key=f.meta.get("entry_key", loc))
        if loc.startswith("persistent._mas_selspr_acs_db"):
            return self._t("loc.acs_db", key=f.meta.get("entry_key", loc))
        if loc.startswith("persistent._mas_background_MBGdata"):
            return self._t("loc.bg_db", key=f.meta.get("entry_key", loc))
        if loc.startswith("db.mcal"):
            return self._t("loc.calendar", key=f.meta.get("event_name", loc))
        if loc.startswith("persistent."):
            return loc[len("persistent."):]
        return loc

    def _friendly_detail(self, f: Finding) -> str:
        if f.category == "submod_registry":
            return self._t("detail.submod_reg", key=f.meta.get("entry_key", ""))
        if f.category == "translation_state":
            if f.meta.get("prefs_key") == "language":
                return self._t("detail.language", lang=f.meta.get("language", ""))
            return self._t("detail.seen_translates")
        if f.category == "active_state":
            if f.meta.get("key") == "_mas_current_background":
                return self._t("detail.active_bg")
            if "moni_state_index" in f.meta:
                return self._t("detail.active_clothes" if f.meta["moni_state_index"] == 0 else "detail.active_hair")
            if f.meta.get("list_key", "").startswith("_mas_acs_"):
                return self._t("detail.active_acs", val=f.meta.get("value", ""))
            return self._t("detail.active_queue")
        if f.layer == "L2":
            return self._t("detail.l2_foreign")
        if f.layer == "L5":
            return self._t("detail.l5_conditional")
        return f.detail

    def reload_profiles(self, select_target: str = "") -> None:
        """Reload available Target and Overlay profiles."""
        prev_target = select_target or (self.combo_target.currentData() or ProfileRegistry.DEFAULT_TARGET_ID)
        prev_checked = {oid for oid, chk in self._overlay_checks.items() if chk.isChecked()}

        targets = list_available_targets(self._profiles_dir)
        self.combo_target.clear()
        for meta in targets:
            label = meta.name if meta.id in meta.name else f"{meta.name} ({meta.id})"
            self.combo_target.addItem(label, meta.id)
            idx = self.combo_target.count() - 1
            tip = self._t(
                "profile.tooltip_template",
                description=meta.description,
                id=meta.id,
                source=meta.source_path,
            )
            if meta.extends:
                tip += self._t("profile.tooltip_extends", extends=meta.extends)
            self.combo_target.setItemData(idx, tip, Qt.ItemDataRole.ToolTipRole)

        idx = self.combo_target.findData(prev_target)
        if idx >= 0:
            self.combo_target.setCurrentIndex(idx)

        while self.overlay_row.count() > 1:
            item = self.overlay_row.takeAt(1)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._overlay_checks.clear()

        overlays = list_available_overlays(self._profiles_dir)
        if not overlays:
            lbl = QLabel(self._t("overlays.empty"))
            lbl.setStyleSheet("color: #6b7280;")
            self.overlay_row.addWidget(lbl)
        else:
            for meta in overlays:
                chk = QCheckBox(self._t("overlay.keep_prefix", name=meta.name))
                chk.setToolTip(
                    self._t(
                        "profile.tooltip_template",
                        description=meta.description,
                        id=meta.id,
                        source=meta.source_path,
                    )
                )
                chk.setChecked(meta.id in prev_checked)
                self._overlay_checks[meta.id] = chk
                self.overlay_row.addWidget(chk)
        self.overlay_row.addStretch()

    def _log(self, text: str) -> None:
        self.log_view.appendPlainText(text)

    def _selected_overlays(self) -> list[str]:
        return [oid for oid, chk in self._overlay_checks.items() if chk.isChecked()]

    def _current_options(self) -> CleanOptions:
        stash_path: str | None = None
        if self.chk_auto_stash.isChecked() and not self.chk_dry_run.isChecked():
            out_p = self.edit_out_p.text().strip()
            if out_p:
                op = Path(out_p)
                stash_path = str(op.with_name(op.name + ".pmpatch"))
        return CleanOptions(
            mode=str(self.combo_mode.currentData() or "strict"),
            reset_language=self.chk_reset_lang.isChecked(),
            clear_seen_translates=self.chk_clear_trans.isChecked(),
            clear_submod_registry=self.chk_clear_reg.isChecked(),
            clean_mcal=self.chk_clean_mcal.isChecked(),
            dry_run=self.chk_dry_run.isChecked(),
            keep_finding_ids=set(self.keep_finding_ids),
            stash_output_path=stash_path,
        )

    def _build_purifier(self, *, prompt_transforms: bool = False) -> PersistentPurifier:
        target_id = str(self.combo_target.currentData() or "")
        extra = self.edit_whitelist.text().strip()
        ref_p = extra if extra and Path(extra).is_file() else ""
        mas_d = extra if extra and Path(extra).is_dir() else ""
        profile = build_effective_profile(
            target_id=target_id,
            overlay_ids=self._selected_overlays(),
            reference_path=ref_p,
            mas_dir=mas_d,
            extra_profiles_dir=self._profiles_dir,
            allow_transforms=False,
        )
        # F-4: Explicit GUI confirmation if profile declares Python transform plugins
        if prompt_transforms and profile.blocked_transforms:
            reply = QMessageBox.question(
                self,
                self._t("dialog.transform_title"),
                self._t(
                    "dialog.transform_msg",
                    profile=profile.id,
                    plugins=", ".join(profile.blocked_transforms),
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                profile = build_effective_profile(
                    target_id=target_id,
                    overlay_ids=self._selected_overlays(),
                    reference_path=ref_p,
                    mas_dir=mas_d,
                    extra_profiles_dir=self._profiles_dir,
                    allow_transforms=True,
                )
        return PersistentPurifier(profile)

    def _rebuild_submod_group_checks(self, report: ScanReport) -> None:
        while self.submod_checks_layout.count() > 0:
            item = self.submod_checks_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._submod_keep_checks.clear()

        uncat = self._t("submods.uncategorized")
        groups = report.group_by_submod(uncategorized_label=uncat)
        if not groups:
            lbl = QLabel(self._t("submods.all_clean"))
            lbl.setStyleSheet("color: #15803d; font-weight: 600;")
            self.submod_checks_layout.addWidget(lbl)
            self.submod_checks_layout.addStretch()
            self.btn_clear_kept.setEnabled(False)
            self.btn_save_overlay.setEnabled(False)
            return

        for gname, items in groups.items():
            chk = QCheckBox(self._t("submods.keep_group", group=gname, count=len(items)))
            chk.setToolTip(self._t("tooltip.keep_group", group=gname, count=len(items)))
            all_kept = all(f.id in self.keep_finding_ids for f in items)
            chk.setChecked(all_kept)
            chk.toggled.connect(lambda checked, grp=gname: self._on_submod_group_toggled(grp, checked))
            self._submod_keep_checks[gname] = chk
            self.submod_checks_layout.addWidget(chk)

        self.submod_checks_layout.addStretch()
        self.btn_clear_kept.setEnabled(True)
        self.btn_save_overlay.setEnabled(bool(self.keep_finding_ids))

    def _on_submod_group_toggled(self, group_name: str, keep: bool) -> None:
        if self._syncing_selection or self.last_report is None:
            return
        groups = self.last_report.group_by_submod(uncategorized_label=self._t("submods.uncategorized"))
        items = groups.get(group_name, [])
        has_critical = False
        for f in items:
            if keep:
                self.keep_finding_ids.add(f.id)
                if f.severity == "critical":
                    has_critical = True
            else:
                self.keep_finding_ids.discard(f.id)

        if keep and has_critical:
            self._log(self._t("log.warn_keep_critical_group", group=group_name))
        self._sync_table_checks_and_summary()

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._syncing_selection or item.column() != 0:
            return
        row = item.row()
        if not (0 <= row < len(self._table_findings)):
            return
        f = self._table_findings[row]
        will_clean = item.checkState() == Qt.CheckState.Checked
        if will_clean:
            self.keep_finding_ids.discard(f.id)
        else:
            self.keep_finding_ids.add(f.id)
            if f.severity == "critical":
                self._log(self._t("log.warn_keep_critical_item", item=self._friendly_location(f)))
        self._sync_group_checks_and_summary()

    def _action_cell_text(self, f: Finding, is_kept: bool) -> str:
        if f.action == "review":
            return self._t("table.act.review")
        return self._t("table.act.keep") if is_kept else self._t("table.act.clean")

    def _sync_table_checks_and_summary(self) -> None:
        self._syncing_selection = True
        try:
            for row, f in enumerate(self._table_findings):
                cell = self.table.item(row, 0)
                if cell is None:
                    continue
                is_kept = f.id in self.keep_finding_ids or f.action == "review"
                cell.setCheckState(Qt.CheckState.Unchecked if is_kept else Qt.CheckState.Checked)
                cell.setText(self._action_cell_text(f, is_kept))
            self._update_summary_label()
            self.btn_save_overlay.setEnabled(bool(self.keep_finding_ids))
        finally:
            self._syncing_selection = False

    def _sync_group_checks_and_summary(self) -> None:
        if self.last_report is None:
            return
        self._syncing_selection = True
        try:
            groups = self.last_report.group_by_submod(uncategorized_label=self._t("submods.uncategorized"))
            for gname, chk in self._submod_keep_checks.items():
                items = groups.get(gname, [])
                chk.setChecked(bool(items) and all(f.id in self.keep_finding_ids for f in items))
            for row, f in enumerate(self._table_findings):
                cell = self.table.item(row, 0)
                if cell is not None:
                    is_kept = f.id in self.keep_finding_ids or f.action == "review"
                    cell.setText(self._action_cell_text(f, is_kept))
            self._update_summary_label()
            self.btn_save_overlay.setEnabled(bool(self.keep_finding_ids))
        finally:
            self._syncing_selection = False

    def _clear_all_kept(self) -> None:
        self.keep_finding_ids.clear()
        self._sync_group_checks_and_summary()
        self._sync_table_checks_and_summary()
        self._log(self._t("log.cleared_kept"))

    def _save_kept_as_overlay(self) -> None:
        if not self.keep_finding_ids or not self._table_findings:
            return
        kept = [f for f in self._table_findings if f.id in self.keep_finding_ids]
        hints = sorted({f.submod_hint for f in kept if f.submod_hint})
        default_id = (
            hints[0].lower().replace(" ", "-").replace("+", "plus")
            if len(hints) == 1
            else "my-kept-submods"
        )
        default_id = "".join(c if (c.isalnum() or c in "-_") else "-" for c in default_id).strip("-") or "my-kept-submods"

        overlay_id, ok = QInputDialog.getText(
            self,
            self._t("dialog.save_overlay_title"),
            self._t("dialog.save_overlay_prompt"),
            text=default_id,
        )
        if not ok or not overlay_id.strip():
            return
        clean_id = "".join(c if (c.isalnum() or c in "-_") else "-" for c in overlay_id.strip()).strip("-")
        if not clean_id:
            return
        doc = build_overlay_from_findings(
            clean_id,
            kept,
            name=self._t("dialog.save_overlay_name", label=", ".join(hints) or clean_id),
        )
        out_root = Path(self._profiles_dir) if self._profiles_dir else (Path.cwd() / "profiles")
        saved = write_extracted_profile(out_root / "overlays" / f"{clean_id}.json", doc)
        if not self._profiles_dir:
            self._profiles_dir = str(out_root)
        self.reload_profiles()
        if clean_id in self._overlay_checks:
            self._overlay_checks[clean_id].setChecked(True)
        self._log(self._t("log.saved_overlay", count=len(kept), path=saved))

    def extract_target_profile(
        self,
        *,
        profile_id: str,
        kind: str = "target",
        name: str | None = None,
        mas_version: str | None = None,
        extends: str | None = None,
        target_engine: str | None = None,
        exclude_overlays: list[str] | None = None,
        apk_path: str | None = None,
        game_dir: str | None = None,
        reference_persistent: str | None = None,
        include_submods: bool = False,
    ) -> Path | None:
        """Extract a new Target or Overlay Profile from an APK / game dir / reference save and load it."""
        clean_id = "".join(c if (c.isalnum() or c in "._-") else "-" for c in profile_id.strip()).strip("-._")
        if not clean_id:
            return None
        norm_kind = "overlay" if kind == "overlay" else "target"
        try:
            reg = ProfileRegistry(search_dirs=[Path(self._profiles_dir)] if self._profiles_dir else None)
            doc = extract_profile_dict(
                clean_id,
                kind=norm_kind,
                name=name or clean_id,
                mas_version=mas_version,
                target_engine=target_engine if norm_kind == "target" else None,
                extends=extends,
                exclude_overlays=exclude_overlays,
                game_dir=game_dir,
                apk_path=apk_path,
                reference_persistent=reference_persistent,
                include_submods=include_submods,
                registry=reg,
            )
            out_root = Path(self._profiles_dir) if self._profiles_dir else (Path.cwd() / "profiles")
            subdir = "targets" if norm_kind == "target" else "overlays"
            saved = write_extracted_profile(out_root / subdir / f"{clean_id}.json", doc)
            if not self._profiles_dir:
                self._profiles_dir = str(out_root)
            self.reload_profiles(select_target=clean_id if norm_kind == "target" else "")
            if norm_kind == "overlay" and clean_id in self._overlay_checks:
                self._overlay_checks[clean_id].setChecked(True)
            top_cnt = len(doc.get("top_level_keys_add", doc.get("top_level_keys", [])))
            db_map = doc.get("databases_add", doc.get("databases", {}))
            db_cnt = sum(len(v) for v in db_map.values()) if isinstance(db_map, dict) else 0
            self._log(
                self._t(
                    "log.extracted_target",
                    name=doc.get("name", clean_id),
                    top=top_cnt,
                    db=db_cnt,
                    path=saved,
                )
            )
            return saved
        except Exception as exc:  # noqa: BLE001
            self._log(self._t("log.extract_target_error", error=exc))
            return None

    def _on_open_extract_target_dialog(self) -> None:
        targets = list_available_targets(self._profiles_dir)
        dlg = ExtractTargetDialog(self._tr, targets, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.extract_target_profile(**dlg.values())

    def run_diagnose(self) -> SaveDiagnosis | None:
        """Run read-only save & affection health diagnosis and log summary."""
        p_path = self.edit_persistent.text().strip()
        if not p_path or not Path(p_path).is_file():
            self._log(self._t("log.missing_persistent", path=p_path or "(empty)"))
            return None
        diag = diagnose_save_file(p_path)
        ad = diag.affection
        self._log(
            self._t(
                "log.diagnose_done",
                file=Path(p_path).name,
                pickle="OK" if diag.pickle_ok else "CORRUPTED",
                status=ad.status.upper() if ad else "UNKNOWN",
                ver=ad.affection_version if ad and ad.affection_version is not None else "?",
                val=f"{ad.current_affection:.2f}" if ad and ad.current_affection is not None else "invalid",
                valid=ad.backups_valid if ad else 0,
                total=ad.backups_total if ad else 0,
                bak_count=len(diag.sibling_backups),
            )
        )
        return diag

    def _on_open_diagnose_dialog(self) -> None:
        diag = self.run_diagnose()
        if diag is not None:
            dlg = SaveDiagnosticsDialog(self._tr, diag, parent=self)
            dlg.exec()

    def _refresh_warning_banner(self) -> None:
        report = self.last_report
        if report is None:
            self.lbl_warning.setVisible(False)
            return
        static_cross = detect_outfit_preset_cross_warning(report)
        static_cross_msg = format_outfit_preset_cross_warning(*static_cross) if static_cross else None
        msgs = [w for w in report.warnings if w != static_cross_msg]
        dyn_cross = detect_outfit_preset_cross_warning(report, keep_finding_ids=self.keep_finding_ids)
        if dyn_cross is not None:
            cnt, mods = dyn_cross
            msgs.append(self._t("warn.outfit_preset_cross", count=cnt, submods=", ".join(mods)))
        if msgs:
            self.lbl_warning.setText("⚠ " + "\n⚠ ".join(msgs))
            self.lbl_warning.setVisible(True)
        else:
            self.lbl_warning.clear()
            self.lbl_warning.setVisible(False)

    def _update_summary_label(self) -> None:
        report = self.last_report
        if report is None:
            return
        kept_cnt = sum(1 for f in report.findings if f.id in self.keep_finding_ids or f.action == "review")
        clean_cnt = len(report.findings) - kept_cnt
        sev = report.count_by_severity()
        if not report.findings:
            self.lbl_summary.setText(
                self._t("summary.clean", src_ver=report.mas_version or "?", target=report.target_profile_id)
            )
        else:
            self.lbl_summary.setText(
                self._t(
                    "summary.dirty",
                    src_ver=report.mas_version or "?",
                    target=report.target_profile_id,
                    total=len(report.findings),
                    clean=clean_cnt,
                    kept=kept_cnt,
                    critical=sev["critical"],
                )
            )
        self._refresh_warning_banner()

    def _render_report(self, report: ScanReport, reset_selection: bool = True) -> None:
        self.last_report = report
        valid_ids = {f.id for f in report.findings}
        if reset_selection:
            self.keep_finding_ids.clear()
        else:
            self.keep_finding_ids &= valid_ids

        self._refresh_warning_banner()

        self._table_findings = list(report.findings)
        self._syncing_selection = True
        try:
            self.table.setRowCount(len(self._table_findings))
            uncat = self._t("submods.uncategorized")
            for row, f in enumerate(self._table_findings):
                is_kept = f.id in self.keep_finding_ids or f.action == "review"
                act_item = QTableWidgetItem(self._action_cell_text(f, is_kept))
                if f.action != "review":
                    act_item.setFlags(act_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    act_item.setCheckState(Qt.CheckState.Unchecked if is_kept else Qt.CheckState.Checked)
                    act_item.setToolTip(self._t("tooltip.act.checkable"))
                else:
                    act_item.setToolTip(self._t("tooltip.act.review"))

                sev_item = QTableWidgetItem(self._t(f"sev.{f.severity}"))
                sev_item.setForeground(_SEV_COLORS.get(f.severity, QColor("#374151")))
                sev_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

                sub_item = QTableWidgetItem(f.submod_hint or uncat)
                cat_item = QTableWidgetItem(self._t(f"cat.{f.category}"))

                loc_item = QTableWidgetItem(self._friendly_location(f))
                loc_item.setToolTip(self._t("tooltip.location_meta", location=f.location, id=f.id))

                det_item = QTableWidgetItem(self._friendly_detail(f))
                det_item.setToolTip(f.detail)

                self.table.setItem(row, 0, act_item)
                self.table.setItem(row, 1, sev_item)
                self.table.setItem(row, 2, sub_item)
                self.table.setItem(row, 3, cat_item)
                self.table.setItem(row, 4, loc_item)
                self.table.setItem(row, 5, det_item)

            self._rebuild_submod_group_checks(report)
            self._update_summary_label()
        finally:
            self._syncing_selection = False

    def run_scan(self) -> ScanReport | None:
        p_path = self.edit_persistent.text().strip()
        m_path = self.edit_mcal.text().strip() or None
        if not p_path or not Path(p_path).is_file():
            self._log(self._t("log.missing_persistent", path=p_path or "-"))
            return None
        try:
            purifier = self._build_purifier(prompt_transforms=False)
            _, report = purifier.scan(p_path, mcal_path=m_path, options=self._current_options())
            self._render_report(report, reset_selection=True)
            for w in report.warnings:
                self._log(self._t("log.warning", warning=w))
            if report.is_clean:
                self._log(self._t("log.scan_clean", target=report.target_profile_id))
            else:
                groups = report.group_by_submod(uncategorized_label=self._t("submods.uncategorized"))
                self._log(self._t("log.scan_found", total=len(report.findings), groups=len(groups)))
            return report
        except Exception as exc:
            self._log(self._t("log.scan_error", error=exc))
            return None

    def run_clean(self) -> CleanResult | None:
        p_path = self.edit_persistent.text().strip()
        out_p = self.edit_out_p.text().strip()
        m_path = self.edit_mcal.text().strip() or None
        out_m = self.edit_out_m.text().strip() or None
        opts = self._current_options()

        if not p_path or not Path(p_path).is_file():
            self._log(self._t("log.missing_persistent", path=p_path or "-"))
            return None
        if not opts.dry_run:
            if not out_p:
                self._log(self._t("log.missing_output"))
                return None
            if Path(p_path).resolve() == Path(out_p).resolve():
                self._log(self._t("log.same_path_blocked"))
                return None

        try:
            purifier = self._build_purifier(prompt_transforms=not opts.dry_run)
            res = purifier.clean(
                persistent_path=p_path,
                output_persistent_path=out_p or p_path,
                mcal_path=m_path,
                output_mcal_path=out_m,
                options=opts,
            )
            self.last_result = res
            self._render_report(res.report, reset_selection=False)
            if opts.dry_run:
                self._log(
                    self._t(
                        "log.clean_dryrun",
                        applied=len(res.applied_findings),
                        skipped=len(res.skipped_findings),
                    )
                )
            else:
                self._log(
                    self._t(
                        "log.clean_success",
                        applied=len(res.applied_findings),
                        skipped=len(res.skipped_findings),
                        path=res.output_persistent_path,
                        orig_size=res.orig_size_bytes,
                        new_size=res.new_size_bytes,
                    )
                )
                if res.output_mcal_path:
                    self._log(self._t("log.clean_mcal_success", path=res.output_mcal_path))
                if res.stash_output_path:
                    self._log(
                        self._t(
                            "log.clean_stash_success",
                            count=res.stashed_count,
                            path=res.stash_output_path,
                        )
                    )
                    self.edit_restore_stash.setText(res.stash_output_path)
            return res
        except Exception as exc:
            self._log(self._t("log.clean_error", error=exc))
            return None

    # --- Stage 4: Restore (.pmpatch) tab handlers ---
    def _update_restore_summary(self) -> None:
        m = self.last_manifest
        if m is None:
            self.lbl_restore_summary.setText(self._t("restore.summary.initial"))
            return
        tiers = m.count_by_tier()
        self.lbl_restore_summary.setText(
            self._t(
                "restore.summary.loaded",
                src_ver=m.source_mas_version or "?",
                engine=m.source_engine,
                total=len(m.items),
                selected=len(self.restore_selected_ids),
                rec=tiers[TIER_RECOMMENDED],
                opt=tiers[TIER_OPTIONAL_STATE],
                eph=tiers[TIER_EPHEMERAL],
            )
        )

    def _rebuild_restore_group_checks(self, manifest: StashManifest) -> None:
        while self.restore_groups_layout.count() > 0:
            item = self.restore_groups_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._restore_group_checks.clear()

        uncat = self._t("submods.uncategorized")
        groups = manifest.group_by_submod(uncategorized_label=uncat)
        if not groups:
            lbl = QLabel(self._t("restore.groups.placeholder"))
            lbl.setStyleSheet("color: #64748b;")
            self.restore_groups_layout.addWidget(lbl)
            self.restore_groups_layout.addStretch()
            return

        for gname, gitems in groups.items():
            chk = QCheckBox(self._t("restore.group.check", group=gname, count=len(gitems)))
            rec_ids = [it.id for it in gitems if it.restore_tier == TIER_RECOMMENDED]
            chk.setChecked(bool(rec_ids) and all(iid in self.restore_selected_ids for iid in rec_ids))
            chk.stateChanged.connect(lambda state, gn=gname: self._on_restore_group_toggled(gn, state))
            self._restore_group_checks[gname] = chk
            self.restore_groups_layout.addWidget(chk)
        self.restore_groups_layout.addStretch()

    def _on_restore_group_toggled(self, group_name: str, state: int) -> None:
        if self._syncing_restore or self.last_manifest is None:
            return
        checked = state == Qt.CheckState.Checked.value
        uncat = self._t("submods.uncategorized")
        include_state = self.chk_restore_state.isChecked()
        include_eph = self.chk_restore_ephemeral.isChecked()
        self._syncing_restore = True
        try:
            for row, it in enumerate(self._restore_items):
                gname = it.submod_hint or uncat
                if gname != group_name:
                    continue
                if checked:
                    eligible = (
                        it.restore_tier == TIER_RECOMMENDED
                        or (it.restore_tier == TIER_OPTIONAL_STATE and include_state)
                        or (it.restore_tier == TIER_EPHEMERAL and include_eph)
                    )
                    if eligible:
                        self.restore_selected_ids.add(it.id)
                else:
                    self.restore_selected_ids.discard(it.id)
                cell = self.restore_table.item(row, 0)
                if cell is not None:
                    sel = it.id in self.restore_selected_ids
                    cell.setCheckState(Qt.CheckState.Checked if sel else Qt.CheckState.Unchecked)
                    cell.setText(self._t("restore.act.yes" if sel else "restore.act.no"))
            self._update_restore_summary()
        finally:
            self._syncing_restore = False

    def _on_restore_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._syncing_restore or item.column() != 0:
            return
        row = item.row()
        if not (0 <= row < len(self._restore_items)):
            return
        it = self._restore_items[row]
        sel = item.checkState() == Qt.CheckState.Checked
        self._syncing_restore = True
        try:
            if sel:
                self.restore_selected_ids.add(it.id)
            else:
                self.restore_selected_ids.discard(it.id)
            item.setText(self._t("restore.act.yes" if sel else "restore.act.no"))
            self._update_restore_summary()
        finally:
            self._syncing_restore = False

    def _render_manifest(self, manifest: StashManifest, reset_selection: bool = True) -> None:
        self.last_manifest = manifest
        if reset_selection:
            self.restore_selected_ids = {it.id for it in manifest.items if it.restore_tier == TIER_RECOMMENDED}
        else:
            valid = {it.id for it in manifest.items}
            self.restore_selected_ids &= valid

        self._restore_items = list(manifest.items)
        self._syncing_restore = True
        try:
            self.restore_table.setRowCount(len(self._restore_items))
            uncat = self._t("submods.uncategorized")
            for row, it in enumerate(self._restore_items):
                sel = it.id in self.restore_selected_ids
                act_item = QTableWidgetItem(self._t("restore.act.yes" if sel else "restore.act.no"))
                act_item.setFlags(act_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                act_item.setCheckState(Qt.CheckState.Checked if sel else Qt.CheckState.Unchecked)

                tier_item = QTableWidgetItem(self._t(f"restore.tier.{it.restore_tier}"))
                tier_item.setForeground(_TIER_COLORS.get(it.restore_tier, QColor("#334155")))
                tier_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

                sub_item = QTableWidgetItem(it.submod_hint or uncat)
                kind_item = QTableWidgetItem(it.kind)
                loc_item = QTableWidgetItem(it.location)
                det_item = QTableWidgetItem(it.detail)

                self.restore_table.setItem(row, 0, act_item)
                self.restore_table.setItem(row, 1, tier_item)
                self.restore_table.setItem(row, 2, sub_item)
                self.restore_table.setItem(row, 3, kind_item)
                self.restore_table.setItem(row, 4, loc_item)
                self.restore_table.setItem(row, 5, det_item)

            self._rebuild_restore_group_checks(manifest)
            self._update_restore_summary()
        finally:
            self._syncing_restore = False

    def run_load_stash(self) -> StashManifest | None:
        stash_p = self.edit_restore_stash.text().strip()
        if not stash_p or not Path(stash_p).is_file():
            self._log(self._t("log.restore_missing_stash", path=stash_p or "-"))
            return None
        try:
            manifest = inspect_stash_package(stash_p)
            self._render_manifest(manifest, reset_selection=True)
            self._log(
                self._t(
                    "log.restore_loaded",
                    total=len(manifest.items),
                    selected=len(self.restore_selected_ids),
                )
            )
            return manifest
        except Exception as exc:
            self._log(self._t("log.restore_load_error", error=exc))
            return None

    def run_restore(self) -> RestoreResult | None:
        p_path = self.edit_restore_p.text().strip()
        stash_p = self.edit_restore_stash.text().strip()
        out_p = self.edit_restore_out.text().strip()
        if not p_path or not Path(p_path).is_file():
            self._log(self._t("log.missing_persistent", path=p_path or "-"))
            return None
        if not stash_p or not Path(stash_p).is_file():
            self._log(self._t("log.restore_missing_stash", path=stash_p or "-"))
            return None
        if not out_p:
            self._log(self._t("log.missing_output"))
            return None
        if Path(p_path).resolve() == Path(out_p).resolve():
            self._log(self._t("log.same_path_blocked"))
            return None

        try:
            opts = RestoreOptions(
                item_ids=set(self.restore_selected_ids),
                include_state=self.chk_restore_state.isChecked(),
                include_ephemeral=self.chk_restore_ephemeral.isChecked(),
                conflict_policy=str(self.combo_restore_conflict.currentData() or "keep-target"),
            )
            res = restore_from_stash(p_path, stash_p, out_p, options=opts)
            self.last_restore_result = res
            self._log(
                self._t(
                    "log.restore_success",
                    restored=len(res.restored_items),
                    skipped=len(res.skipped_items),
                    path=res.output_persistent_path,
                    orig_size=res.orig_size_bytes,
                    new_size=res.new_size_bytes,
                )
            )
            return res
        except Exception as exc:
            self._log(self._t("log.restore_error", error=exc))
            return None

    def _browse_restore_p(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self._t("dialog.browse_persistent"))
        if path:
            self.edit_restore_p.setText(path)
            if not self.edit_restore_out.text().strip():
                self.edit_restore_out.setText(str(Path(path).with_name("persistent_restored")))

    def _browse_restore_stash(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            self._t("dialog.browse_stash"),
            filter=self._t("dialog.stash_filter"),
        )
        if path:
            self.edit_restore_stash.setText(path)

    def _browse_restore_out(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, self._t("dialog.save_persistent"), self.edit_restore_out.text() or "persistent_restored"
        )
        if path:
            self.edit_restore_out.setText(path)

    # --- File dialogs ---
    def _browse_persistent(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self._t("dialog.browse_persistent"))
        if path:
            self.edit_persistent.setText(path)
            if not self.edit_out_p.text().strip():
                out_p, out_m = suggest_output_paths(path, self.edit_mcal.text().strip())
                self.edit_out_p.setText(out_p)
                if out_m and not self.edit_out_m.text().strip():
                    self.edit_out_m.setText(out_m)

    def _browse_mcal(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            self._t("dialog.browse_mcal"),
            filter=self._t("dialog.mcal_filter"),
        )
        if path:
            self.edit_mcal.setText(path)
            if not self.edit_out_m.text().strip() and self.edit_persistent.text().strip():
                _, out_m = suggest_output_paths(self.edit_persistent.text().strip(), path)
                self.edit_out_m.setText(out_m)

    def _browse_out_persistent(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, self._t("dialog.save_persistent"), self.edit_out_p.text() or "persistent"
        )
        if path:
            self.edit_out_p.setText(path)

    def _browse_out_mcal(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, self._t("dialog.save_mcal"), self.edit_out_m.text() or "db.mcal"
        )
        if path:
            self.edit_out_m.setText(path)

    def _browse_whitelist_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self._t("dialog.ref_file"))
        if path:
            self.edit_whitelist.setText(path)

    def _browse_whitelist_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, self._t("dialog.ref_dir"))
        if path:
            self.edit_whitelist.setText(path)

    def _autodetect_paths(self) -> None:
        det_p, det_m = detect_default_mas_paths()
        if det_p:
            out_p, out_m = suggest_output_paths(det_p, det_m)
            self.edit_persistent.setText(det_p)
            self.edit_mcal.setText(det_m)
            self.edit_out_p.setText(out_p)
            self.edit_out_m.setText(out_m)
            self._log(self._t("log.autodetect_ok", path=det_p))
        else:
            QMessageBox.information(
                self,
                self._t("dialog.autodetect_title"),
                self._t("dialog.autodetect_missing"),
            )


def run_gui(
    persistent: str = "",
    mcal: str = "",
    output: str = "",
    mcal_out: str = "",
    target_id: str = "",
    mode: str = "strict",
    profiles_dir: str = "",
    locale: str = "",
) -> int:
    """Launch the PySide6 GUI application."""
    app = QApplication.instance() or QApplication(sys.argv)
    win = PurememMainWindow(
        initial_persistent=persistent,
        initial_mcal=mcal,
        initial_output=output,
        initial_mcal_out=mcal_out,
        initial_target=target_id,
        initial_mode=mode,
        profiles_dir=profiles_dir,
        locale_code=locale,
    )
    win.show()
    return int(app.exec())
