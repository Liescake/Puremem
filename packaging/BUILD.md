# 打包说明（Windows 免安装 exe）

本目录是 PureMem 桌面版（GUI）的打包脚手架，**只影响分发产物，不修改 `puremem/` 应用代码**。
产物为单文件 exe，内置 7 套目标版本模板与中英双语词条，无需安装 Python。

- 当前产物：`dist/PureMem.exe`（v0.5.0 早期测试版，win64，约 48 MB）
- 分发包：`dist/PureMem_v0.5.0_EarlyTest_win64.zip`（exe + 使用说明 + 反馈模板 + SHA256SUMS）

## 1. 环境

```bash
conda activate puremem                 # Python 3.12.16，已装 PySide6 6.12.x
python -m pip install pyinstaller      # 仅打包机需要
```

## 2. 打包

```bash
cd <项目根>
PKG=packaging

# (a) 自检用控制台版：能在终端里跑 --self-test，验证打包是否完整
pyinstaller --noconfirm --clean --console --name PureMem-dev \
  --paths "$(pwd)" \
  --add-data "$(pwd)/puremem/data;puremem/data" \
  --add-data "$(pwd)/puremem/locales;puremem/locales" \
  --icon "$PKG/icon.ico" --version-file "$PKG/version_info.txt" \
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets \
  --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick --exclude-module PySide6.QtQuick3D \
  --exclude-module PySide6.Qt3DCore --exclude-module PySide6.QtCharts --exclude-module PySide6.QtPdf \
  --exclude-module PySide6.QtMultimedia --exclude-module PySide6.QtSql --exclude-module PySide6.QtTest \
  --exclude-module textual --exclude-module rich --exclude-module tkinter \
  --exclude-module numpy --exclude-module pandas --exclude-module matplotlib --exclude-module PIL \
  "$PKG/launcher.py"

# (b) 正式发布版：单文件 + 无控制台窗口
pyinstaller --noconfirm --clean --onefile --windowed --name PureMem deps... (同上参数)
```

> `--add-data` 的两条是**必需**的：内置 Profile（`puremem/data/profiles/**`）与词条
> （`puremem/locales/*.json`）不在包代码里，而是按 `Path(__file__).parent` 定位，
> 冻结后必须落到 `_internal/puremem/{data,locales}` 下。

## 3. 打包后验证

```bash
# 控制台版：完整自检（Profile/词条/Qt/GUI 构造 + 只导出结构的隐私检查）
./dist/PureMem-dev/PureMem-dev.exe --self-test --reference <某个 persistent 副本>

# 正式版：能起窗口即可（无控制台，如需截图可用 packaging 外的 QA 脚本）
QT_QPA_PLATFORM=offscreen ./dist/PureMem.exe --no-notice
```

自检通过标准：`SELFTEST OK`，且 6 项 `value-leak check` / 3 项 `literal-leak check` 全部 `clean`。

## 4. 早期测试版标识与联系方式的位置

| 位置 | 内容 | 修改点 |
| :--- | :--- | :--- |
| 启动时的一次性提示框 | 「早期测试版」+ 备份/副本提醒 + QQ/邮箱 + 只导出结构说明 + 复制按钮 | `launcher.py` → `NOTICE_HTML` |
| 主窗口标题栏 | `…  \|  v0.5.0 早期测试版 / Early Test Build` | `launcher.py` → `main()` |
| exe 文件属性 → 详细信息 | 文件描述 / 产品名含 Early Test Build，备注含 QQ/邮箱 | `version_info.txt` |
| 压缩包内文档 | 使用说明、反馈模板、SHA256 | `dist/*.zip` 内 |

联系人与版本号常量集中在 `launcher.py` 顶部（`APP_VERSION` / `BUILD_LABEL` / `CONTACT_QQ` / `CONTACT_MAIL`）。

提示框「每个版本只弹一次」，标记文件在 `%APPDATA%\PureMem\notice_seen_v050.txt`；
想再看一次就删掉它，或改 `APP_VERSION` 让标记文件换名。

## 5. 已知事项

- exe **未做代码签名**，首次运行会触发 SmartScreen「未知发布者」，属正常；分发时在说明里写明。
- 单文件包首次启动需解包（本机实测约 1.5 s 完成启动），后续更快。
- 杀软对 PyInstaller 单文件的误报偶发，可在说明中提示加白名单。
- 图标由 `make_icon.py` 用 Qt 绘制后封装为 ICO，换图标改该脚本重跑即可。
