"""Lightweight JSON-based i18n loader for puremem GUI."""

from __future__ import annotations

import json
import locale
from pathlib import Path
from typing import Any

LOCALES_DIR = Path(__file__).parent / "locales"
DEFAULT_FALLBACK_LOCALE = "en_US"


def list_available_locales(locales_dir: Path = LOCALES_DIR) -> list[tuple[str, str]]:
    """Return sorted list of (locale_code, display_name) pairs discovered in locales/."""
    found: list[tuple[str, str]] = []
    if not locales_dir.is_dir():
        return [("en_US", "English")]
    for fp in sorted(locales_dir.glob("*.json")):
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
            label = str(data.get("_locale_name", fp.stem))
            found.append((fp.stem, label))
        except (OSError, json.JSONDecodeError):
            continue
    return found or [("en_US", "English")]


def detect_system_locale(available: list[str] | None = None) -> str:
    """Detect system UI locale and match against available translation packs."""
    avail = available or [code for code, _ in list_available_locales()]
    try:
        sys_loc = locale.getlocale()[0] or ""
    except ValueError:
        sys_loc = ""
    low = sys_loc.lower()
    if low.startswith(("zh", "chinese")) and "zh_CN" in avail:
        return "zh_CN"
    for code in avail:
        if low.startswith(code.lower().split("_")[0]):
            return code
    return DEFAULT_FALLBACK_LOCALE if DEFAULT_FALLBACK_LOCALE in avail else avail[0]


class Translator:
    """Loads locale JSON catalogs with automatic fallback to `en_US`."""

    def __init__(self, locale_code: str = "", locales_dir: Path = LOCALES_DIR) -> None:
        self.locales_dir = locales_dir
        self._fallback: dict[str, str] = self._load_catalog(DEFAULT_FALLBACK_LOCALE)
        self.locale_code: str = ""
        self._catalog: dict[str, str] = {}
        self.set_locale(locale_code or detect_system_locale())

    def _load_catalog(self, code: str) -> dict[str, str]:
        fp = self.locales_dir / f"{code}.json"
        if not fp.is_file():
            return {}
        try:
            raw = json.loads(fp.read_text(encoding="utf-8"))
            return {k: str(v) for k, v in raw.items() if isinstance(k, str)}
        except (OSError, json.JSONDecodeError):
            return {}

    def set_locale(self, code: str) -> None:
        self.locale_code = code
        self._catalog = self._load_catalog(code) or dict(self._fallback)

    def t(self, msg_key: str, /, **kwargs: Any) -> str:
        tmpl = self._catalog.get(msg_key) or self._fallback.get(msg_key) or msg_key
        if kwargs:
            try:
                return tmpl.format(**kwargs)
            except (KeyError, ValueError):
                return tmpl
        return tmpl
