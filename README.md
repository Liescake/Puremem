# PureMem — Monika After Story Memory Purifier & Converter

> **Current Stage (`v0.5.0` — Static Enumeration Test Build / 静态枚举测试版)**: This release uses declarative static profile/overlay whitelists and prefix-based submod enumeration rules. It is an **early test build** — always back up your `Monika After Story` save directory and test on a copy first.

**PureMem** is a zero-code-execution, modular persistent memory (`persistent` & `db.mcal`) purifier, cross-engine/cross-version converter, reversible `.pmpatch` stash tool, and read-only save health diagnostics utility for *Monika After Story* (MAS).

## Key Features

- **Lossless Pickle (Protocol 0–5 Decode / Protocol 2 Encode) IR Codec** (`puremem/pickle_ir.py`): Decodes Ren'Py 6.99/7 (Python 2) and Ren'Py 8 (Python 3) `persistent` files in Python 3 without executing missing submod classes, preserves `Py2Bytes` vs `Py2Unicode` and shared/cyclic references, emits lean memo streams, and writes atomically with read-back verification.
- **Cross-Engine & Cross-Generation Compatibility** (`puremem/engine_compat.py`):
  - Bidirectional Ren'Py 6.99/7 (Py2) ↔ Ren'Py 8 (Py3) translation (`renpy.python.*` ↔ `renpy.revertable.*`, `_codecs.encode` binary/text disambiguation, `_preferences` version alignment, `version_number` normalization).
  - Automatic Affection v1 ↔ v2 compatibility across the MAS `0.12.8` boundary.
- **Reversible `.pmpatch` Detached Memory Stash** (`puremem/stash.py`):
  - Captures removed submod data into a standard ZIP `.pmpatch` package (`manifest.json` + `payload.ir.zlib` + optional `mcal_detached.json`) with three safety tiers (`recommended` / `optional_state` / `ephemeral`).
  - Selectively restores submod data back into a newer save without overwriting newer affection or core vanilla progress.
- **Read-Only Save & Affection Diagnostics** (`puremem/diagnostics.py`):
  - Strictly read-only (never modifies or fabricates affection values).
  - Checks `persistent` integrity, detects `_mas_affection_data` vs `_mas_affection_backups[-1]` mismatch risks before launch, and recommends the latest healthy official `persistent*.bak` in the same directory.
- **Modular Profile System & Automatic Extractor** (`puremem/profiles.py`, `puremem/extractor.py`):
  - Built-in Target Profiles (`mas-0.12.10`, `mas-0.12.15`, `mas-0.12.18`, `mas-0.12.20`, `mas-mobile-masl-0.12.20`, `mas-mobile-0.13.0`, `mas-mobile-cn801250`, `mas-mobile-p2.2.5a3`) and Overlays (`mas-official-spritepacks`, `mas-chinese-patch`).
  - Extracts profiles directly from PC `game/` directories (`.rpy`/`.rpyc` RPC2), Android `.apk` packages, or reference saves (keys/structure only — no personal values).
  - Security first: external `./profiles` directories and Python `Transform` hooks are disabled by default and require explicit opt-in.
- **Three Interfaces**:
  - **CLI** (`puremem`): Zero external runtime dependencies (`inspect`, `diagnose`, `clean`, `stash-inspect`, `restore`, `profiles`, `extract-profile`).
  - **TUI** (`puremem tui` / `puremem-tui`): Textual power-user interface (`Clean`, `Restore`, `Extract Profile` tabs).
  - **GUI** (`puremem gui` / `puremem-gui`): Localized PySide6 desktop app (`zh_CN` & `en_US`, live language switcher, player-friendly hints, built-in profile extraction wizard, read-only diagnostics dialog).

## Repository Layout

```text
puremem/
├── puremem/                 # Core Python package (CLI, TUI, GUI, codecs, profiles, stash, diagnostics)
│   ├── data/profiles/       # Built-in target & overlay JSON profiles
│   └── locales/             # Localized UI strings (en_US, zh_CN)
├── tests/                   # Automated unit, TUI (headless), and GUI (offscreen) tests
├── profiles/                # User custom profile directory documentation
├── packaging/               # Windows standalone PyInstaller packaging scaffold
├── docs/                    # Roadmap & verification reports
├── .github/workflows/       # GitHub Actions CI (Linux + Windows, Python 3.10 & 3.12)
├── pyproject.toml
├── LICENSE
└── README.md
```

## Installation

```bash
# Core CLI only (zero runtime dependencies)
pip install -e .

# With TUI (Textual) and GUI (PySide6)
pip install -e ".[all]"
```

## Quick Start

```bash
# List available built-in target profiles & overlays
puremem profiles

# Read-only save & affection health diagnostics (scans sibling persistent*.bak)
puremem diagnose path/to/persistent

# Read-only contamination inspection
puremem inspect path/to/persistent --mcal path/to/db.mcal --target mas-0.12.20

# Purify to vanilla MAS 0.12.20 and stash removed submod data to a .pmpatch archive
puremem clean path/to/persistent -o out/persistent \
  --mcal path/to/db.mcal --mcal-out out/db.mcal \
  --target mas-0.12.20 --stash out/detached.pmpatch

# Keep official spritepacks + Chinese patch + a specific submod
puremem clean path/to/persistent -o out/persistent --target mas-0.12.20 \
  --overlay mas-official-spritepacks --overlay mas-chinese-patch --keep-submod "Extra Plus"

# Inspect and selectively restore a submod from a .pmpatch archive into a newer save
puremem stash-inspect out/detached.pmpatch
puremem restore path/to/latest_persistent --from out/detached.pmpatch \
  -o out/restored_persistent --group "Extra Plus"

# Extract an incremental Target Profile from a MAS game directory or Android APK
puremem extract-profile --id mas-0.12.21 --mas-version 0.12.21 --extends mas-0.12.20 \
  --mas-dir path/to/MAS/game -o profiles/targets/mas-0.12.21.json

# Launch GUI (auto-detects OS language, or pass --lang en_US / zh_CN)
puremem gui --lang en_US

# Launch TUI
puremem tui
```

## Running Tests

```bash
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

> When local real saves under `samples/` are absent (such as in CI), the test suite automatically uses deterministic synthetic MAS fixtures from `tests/fixtures.py`.

## Documentation

- [docs/ROADMAP.md](docs/ROADMAP.md) — Development milestones, cross-version compatibility matrix & `.pmpatch` architecture
- [docs/TEST_REPORT.md](docs/TEST_REPORT.md) — Automated and sandbox verification records
- [profiles/README.md](profiles/README.md) — Authoring custom Target / Overlay / Transform modules
- [packaging/BUILD.md](packaging/BUILD.md) — Building standalone Windows executables with PyInstaller

## License

MIT — see [LICENSE](LICENSE).
