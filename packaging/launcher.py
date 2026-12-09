"""Frozen entry point for the PureMem desktop GUI (PyInstaller launcher).

Packaging layer only -- it does not alter any puremem application source.
It adds: the early-test-build notice dialog, the contact banner (QQ / e-mail), a
window-title marker, the Windows version resource is handled by PyInstaller, and
a ``--self-test`` harness used to verify a frozen build (bundled profiles,
locales, Qt platform and the keys-only extraction path).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

APP_VERSION = "0.5.0"
BUILD_LABEL = "静态枚举测试版 / Static Enumeration Test Build"
CONTACT_QQ = "3869931049"
CONTACT_MAIL = "3869931049@qq.com"
NOTICE_MARKER = os.path.join(
    os.environ.get("APPDATA") or os.path.expanduser("~"), "PureMem", "notice_seen_v050_static_enum.txt"
)

NOTICE_HTML = (
    f"<div style='font-size:15pt; font-weight:600;'>PureMem v{APP_VERSION} &mdash; 静态枚举测试版</div>"
    "<div style='color:#b45309; font-weight:600;'>Static Enumeration &middot; Early Test Build &middot; 当前为测试阶段构建，仅用于收集测试反馈</div>"
    "<hr>"
    "<b>使用前请务必</b><br>"
    "① 先备份 <code>%APPDATA%&#92;RenPy&#92;Monika After Story&#92;</code> 整个文件夹<br>"
    "② 只在存档的<b>副本</b>上操作，不要拿唯一的那份试<br>"
    "③ 跨版本迁移 / 降级的结果请先用副本验证"
    "<hr>"
    "<b>反馈请联系</b><br>"
    f"QQ：<b style='font-size:12pt'>{CONTACT_QQ}</b><br>"
    f"邮箱：<b style='font-size:12pt'>{CONTACT_MAIL}</b><br>"
    "<span style='color:#475569'>反馈请附：MAS 版本（游戏根目录 log.txt 里能查到）、平台、"
    "装过的 Submod 与精灵包、复现步骤、界面扫描结果截图。</span>"
    "<hr>"
    "<b>不想交出存档也能帮忙</b><br>"
    "用「提取目标版本模板」向导选择你的存档，程序会<b>只导出结构</b>——只有字段名与数据库键名，"
    "<b>不含好感度、名字、会话记录等任何数值</b>。把这个 JSON 发我就行。"
    "<div style='color:#64748b;'>联系方式同时写在：窗口标题栏 &middot; exe 文件属性 → 详细信息 &middot; 压缩包内的说明文件。</div>"
)


def _build_notice_dialog(parent=None):
    """Build the early-test-build notice as a readable custom dialog."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout

    dlg = QDialog(parent)
    dlg.setWindowTitle(f"PureMem v{APP_VERSION} — {BUILD_LABEL}")
    dlg.setMinimumWidth(680)

    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(22, 18, 22, 16)
    lay.setSpacing(12)

    body = QLabel(NOTICE_HTML, dlg)
    body.setTextFormat(Qt.TextFormat.RichText)
    body.setWordWrap(True)
    body.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    lay.addWidget(body)

    buttons = QDialogButtonBox(dlg)
    ok = buttons.addButton("我已了解，继续（先用副本）", QDialogButtonBox.ButtonRole.AcceptRole)
    ok.setDefault(True)
    copy = buttons.addButton("复制联系方式", QDialogButtonBox.ButtonRole.ActionRole)

    def _copy() -> None:
        QGuiApplication.clipboard().setText(f"QQ {CONTACT_QQ} / {CONTACT_MAIL}")
        copy.setText("已复制 ✓")

    copy.clicked.connect(_copy)
    buttons.accepted.connect(dlg.accept)
    lay.addWidget(buttons)
    return dlg


def _show_notice(parent=None) -> None:
    """Show the early-test-build notice once per version."""
    try:
        if os.path.exists(NOTICE_MARKER):
            return
    except OSError:
        pass
    dlg = _build_notice_dialog(parent)
    dlg.exec()
    try:
        os.makedirs(os.path.dirname(NOTICE_MARKER), exist_ok=True)
        with open(NOTICE_MARKER, "w", encoding="utf-8") as fh:
            print(f"PureMem {APP_VERSION} early-test notice acknowledged", file=fh)
    except OSError:
        pass


def _render_notice(path: str) -> int:
    """Render the notice dialog to a PNG (verification helper)."""
    from PySide6 import QtWidgets

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dlg = _build_notice_dialog(None)
    dlg.layout().activate()
    dlg.adjustSize()
    pix = dlg.grab()
    ok = pix.save(path, "PNG")
    print(f"notice rendered -> {path} ({pix.width()}x{pix.height()}) ok={ok}", flush=True)
    return 0 if ok else 1


def _selftest(reference: str = "") -> int:
    try:  # console code page may be GBK
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ok = True
    import puremem

    print(f"[1] puremem imported from {os.path.dirname(puremem.__file__)}", flush=True)
    print(f"    build: v{APP_VERSION} {BUILD_LABEL}", flush=True)
    print(f"    contact: QQ {CONTACT_QQ} / {CONTACT_MAIL}", flush=True)

    from PySide6 import QtCore

    print(f"[2] PySide6 {QtCore.__version__}", flush=True)

    from puremem.app_helpers import list_available_overlays, list_available_targets

    targets = list_available_targets()
    overlays = list_available_overlays()
    print(f"[3] builtin targets={len(targets)} overlays={len(overlays)}", flush=True)
    for t in targets:
        print(f"      - {t.id:24s} v{t.mas_version}", flush=True)
    ok = ok and len(targets) >= 7 and len(overlays) >= 2

    from puremem.i18n import Translator

    zh = Translator(locale_code="zh_CN").t("btn.browse")
    en = Translator(locale_code="en_US").t("btn.browse")
    print(f"[4] locales zh_CN={zh!r} en_US={en!r}", flush=True)
    ok = ok and bool(zh) and bool(en) and zh != en

    from PySide6 import QtWidgets

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from puremem.gui import PurememMainWindow

    win = PurememMainWindow(locale_code="zh_CN")
    win.setWindowTitle(f"{win.windowTitle()}  |  v{APP_VERSION} {BUILD_LABEL}")
    print(f"[5] GUI window constructed: {win.windowTitle()!r}", flush=True)
    ok = ok and "测试版" in win.windowTitle()
    win.close()

    if reference:
        from puremem.extractor import extract_profile_dict

        doc = extract_profile_dict(profile_id="schema-only-selftest", reference_persistent=reference)
        keys = doc.get("top_level_keys", [])
        db_entries = sum(len(v) for v in doc.get("databases", {}).values())
        blob = json.dumps(doc, ensure_ascii=False, indent=2)
        out = os.path.join(tempfile.mkdtemp(prefix="puremem_selftest_"), "schema_only.json")
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(blob)
        print(
            f"[6] keys-only extract: top_level_keys={len(keys)} "
            f"db_entries={db_entries} chars={len(blob)}",
            flush=True,
        )
        print(f"    written to {out}", flush=True)
        for key in ("playername", "sessions", "gender", "mcname", "version_number"):
            leaked = f'"{key}":' in blob
            print(f"    value-leak check {key:<15}: {'LEAK' if leaked else 'clean'}", flush=True)
            ok = ok and not leaked
        from puremem.pickle_ir import as_str, load_persistent_ir

        ref_ir = load_persistent_ir(reference)
        probe_literals = [
            str(as_str(v))
            for k, v in (ref_ir.state or {}).items()
            if as_str(k) in ("playername", "mcname") and as_str(v)
        ] or ["Player"]
        for raw in dict.fromkeys(probe_literals):
            leaked = raw in blob
            print(f"    literal-leak check (len={len(raw):<2}) : {'LEAK' if leaked else 'clean'}", flush=True)
            ok = ok and not leaked
        ok = ok and len(keys) > 0

    print("SELFTEST " + ("OK" if ok else "FAILED"), flush=True)
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="PureMem", description=f"PureMem v{APP_VERSION} {BUILD_LABEL}"
    )
    parser.add_argument("--lang", default="", help="Initial UI language (zh_CN / en_US)")
    parser.add_argument("--persistent", default="", help="Initial persistent file")
    parser.add_argument("--mcal", default="", help="Initial db.mcal file")
    parser.add_argument("-o", "--output", default="", help="Initial output path")
    parser.add_argument("--mcal-out", default="", help="Initial db.mcal output path")
    parser.add_argument("--target", default="", help="Initial target profile id")
    parser.add_argument("--mode", default="strict", choices=("strict", "conservative"))
    parser.add_argument("--no-notice", action="store_true", help="Skip the early-test-build notice")
    parser.add_argument("--show-notice", action="store_true", help="Print the notice text and exit")
    parser.add_argument(
        "--render-notice", default="", help="Render the notice dialog to a PNG and exit"
    )
    parser.add_argument("--self-test", action="store_true", help="Run the bundled self-test and exit")
    parser.add_argument("--reference", default="", help="Reference persistent used by --self-test")
    args, _unknown = parser.parse_known_args()

    if args.show_notice:
        print(f"PureMem v{APP_VERSION} — {BUILD_LABEL}")
        print(f"QQ {CONTACT_QQ} / {CONTACT_MAIL}")
        return 0
    if args.render_notice:
        return _render_notice(args.render_notice)
    if args.self_test:
        return _selftest(reference=args.reference)

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("PureMem")
    app.setApplicationDisplayName(f"PureMem v{APP_VERSION} — {BUILD_LABEL}")
    app.setApplicationVersion(APP_VERSION)

    from puremem.gui import PurememMainWindow

    win = PurememMainWindow(
        initial_persistent=args.persistent,
        initial_mcal=args.mcal,
        initial_output=args.output,
        initial_mcal_out=args.mcal_out,
        initial_target=args.target,
        initial_mode=args.mode,
        locale_code=args.lang,
    )
    win.setWindowTitle(f"{win.windowTitle()}  |  v{APP_VERSION} {BUILD_LABEL}")
    if not args.no_notice:
        _show_notice(win)
    win.show()
    return int(app.exec())


if __name__ == "__main__":
    sys.exit(main())
