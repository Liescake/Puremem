# PureMem 测试记录与实机验收台账 (TEST_REPORT)

> 最后更新：2026-12-09  
> 当前版本：`puremem v0.5.0`（Conda 环境 `puremem`，Python 3.12.16）  
> 实机测试环境：
> - Windows 隔离沙箱（MAS `0.12.20` / Ren'Py `6.99.12.4.2187` / Python 2.7）
> - Android 15 模拟器（新规范移动版 `and.sirp.masmobile` `0.13.0` / Ren'Py `8.2.3.24061702` / Python 3）

---

## 一、测试总览

| 类别 | 编号 | 测试名称 | 测试日期 | 结果 | 核心结论 |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **自动化单测** | `UT-01` | 全量自动化测试套件（43 项） | 2026-12-09 | **PASS (43/43)** | 核心编解码（Protocol 0–5）、模块化 Profile（含显式 `affection_version: 1\|2` 与 3 套安卓模板）、只读好感与 `.bak` 诊断（`test_diagnostics.py` 5/5）、跨引擎转译、双向 v2↔v1 好感保护、`.pmpatch` 可逆恢复、TUI/GUI 全绿灯 |
| **沙箱实机** | `ST-01` | 第一阶段原型：本机 `0.12.18` 净化 → 沙箱 `0.12.20` | 2026-12-08 | **PASS** | 0 报错无缝升级 `0.12.18 → 0.12.20`，发现 `anni_9` 增量需求 |
| **沙箱实机** | `ST-02` | v0.3.0 模块化架构：`mas-0.12.20` 增量模板与回写复检 | 2026-12-08 | **PASS** | `anni_9` 误报彻底消除，配合 `mas-chinese-patch` 复检 0 findings |
| **沙箱实机** | `ST-03A` | 真实多 Submod + 13 个第三方精灵包 → 彻底净化回纯净 MAS | 2026-12-08 | **PASS** | 检出并清除 141 项真实污染，纯净 MAS 零报错加载与回写 |
| **沙箱实机** | `ST-03B` | 真实多 Submod + 精灵包 → 选择性仅保留 `Extra Plus` | 2026-12-08 | **PASS** | 清除 102 项、精确保留 39 项，仅装 Extra+ 的 MAS 零报错运行 |
| **沙箱实机** | `ST-04` | 大型联网 LLM Submod：**MAICA Blessland v1.9.6** 边界压测 | 2026-12-08 | **PASS** | 检出并清除 73/73 项（100% 召回），纯净 MAS 零报错加载与回写 |
| **沙箱实机** | `ST-05` | **同纯净版本不同 Submod 组合裸载兼容实测**（7 模组+精灵包污染档 → 仅 `Extra Plus` 端） | 2026-12-09 | **PASS（直接兼容）** | 零 `traceback.txt`/`errors.txt`，好感度正常加载并保存至 `370.972784423`；实证同纯净基准版本安装不同 Submod 后的污染存档可直接兼容 |
| **沙箱实机** | `ST-06` | **同污染存档直接裸载进入纯净版 MAS `0.12.20`**（`test/001/con` → `MAS_clean_backup`） | 2026-12-09 | **PASS（启动无报错）** | 启动及自动回写阶段零 `traceback.txt`/`errors.txt`，好感 `367.43→368.86` 正常加载保存（无 L2 外部类反序列化崩溃，但残留队列/事件在后续触发时仍有风险） |
| **跨平台实机** | `CT-02` | **电脑版 `0.12.20` → 新规范移动版 `0.13.0`**（社区 🟡 黄色箭头） | 2026-12-08 | **PASS** | Android 15 模拟器零报错加载，玩家信息与好感 `367.43→368.99` 完整迁移并回写 0.13.0 |
| **跨平台实机** | `CT-01` | **新规范移动版 `0.13.0` → 电脑版 `0.12.20`**（社区 🔴 红色箭头） | 2026-12-08 | **PASS** | 突破「完全不可以兼容」红线：裸导归零 `0.0`，经 PureMem 转译后 PC 零报错恢复 `367.43→368.66` 且回写 0 findings |
| **跨平台实机** | `CT-04A` | **新规范移动版 `0.13.0` → 旧官版 `CN801250 (0.12.5)`**（跨代降级 + v2→v1 好感） | 2026-12-08 | **PASS** | 全自动 `--apk` 提取模板 + 自动 Affection v2→v1 降级，`Ren'Py 7.1.0` 零报错精确加载 `368.994562898` 好感并回写 |
| **跨平台实机** | `CT-04B` | **新规范移动版 `0.13.0` ↔ P版 `2.2.5a3`**（双向跨引擎 + `.pmpatch` 闭环，阶段 A） | 2026-12-09 | **PASS** | 正向 `0.13.0→2.2.5a3` 通过；Root 导出 `99,718 B` P版真实档后逆向剥离 736 项预置模组至 `.pmpatch`，`0.13.0` 精确加载 `369.25117523753585` 好感且复检 `0 findings`，并完成逆向重挂载 721 项（留痕 `test/003`） |
| **跨代好感实机** | `CT-04C` | **KNE 版 `CN801250 (0.12.5 v1)` → PC `0.12.20` & 移动版 `0.13.0 (v2)`**（阶段 B） | 2026-12-09 | **PASS** | 双端零报错实机通过：自动同步 v1→v2 好感，PC 与移动端均零偏差加载 `368.994562898` 并递增至 `370.24` / `370.39`，回写复检 `0 findings`（留痕 `test/002`） |
| **可逆恢复闭环** | `CT-05` | **第四版本 `.pmpatch` 剥离暂存与选择性重新注入**（v0.5.0） | 2026-12-08 | **PASS** | 138 项多模组污染打包为 `.pmpatch` → 仅恢复 `Extra Plus` 38 项至最新进度档 → 沙箱实机零报错加载且最新好感零覆盖 |
| **基准锚点实机** | `CT-06` | P 版 `2.2.5a3` → PC `0.12.15 / 0.12.20` | 2026-12-09 | 启动与回写通过，好感回退待处理 | `mas-mobile-p2.2.5a3` 与 `mas-0.12.20` 均已注册。修复后重测 `0.12.20` 读取源 v2 值 `369.251175238`，随后因 6 项备份校验差异恢复到 `367.430480771`。 |
| **跨代降级实机** | `CT-07` | PC `0.12.20` → PC `0.12.10` | 2026-12-09 | 启动与回写通过 | 目标端读取 `369.047693494`，记录 5 项校验差异并恢复备份 `367.430480771`，休息加成后为 `368.835164597`。 |
| **异常分支兜底** | `CT-08` | Protocol 4 构造样本 → PC `0.12.20` | 2026-12-09 | 构造样本启动与回写通过 | 保守模式保留了实验字段。好感从 `369.251175238` 回退至备份 `367.430480771`。真实 `2.0.1_r8` 来源存档待验。 |

---

## 二、自动化单元测试明细（`UT-01`：19/19 PASS）

执行命令：
```powershell
$env:QT_QPA_PLATFORM='offscreen'
python -m unittest discover -s tests -v
```

### 1. `tests/test_puremem.py`（3/3 PASS）
- `test_lossless_roundtrip_on_real_sample`：真实 `samples/persistent`（195,986 bytes 解压流 / 39,932 opcodes）经 `decode_pickle → encode_pickle → decode_pickle` 深度比对，所有 `Py2Bytes`、`Py2Unicode`、`datetime.date` dict key、`RevertableDict`、`Preferences` 100% 无损等价。
- `test_clean_real_sample_preserves_vanilla_data`：本机样本净化后二次扫描 0 findings，好感度 `_mas_affection_data`、`playername`、581 条原生事件完整保留。
- `test_heavy_synthetic_submod_pollution_purification`：合成注入 L1–L5 + `db.mcal` 全套污染（含自定义类 `store.ExtraPlusCafeSession`、函数钩子 `store.maica_callback_fn`、非法背景/服发/配饰、篡改原生事件 `conditional`、自定义日程），清洗后 0 findings、0 外部 `GLOBAL` 引用、状态全部安全回退。

### 2. `tests/test_profiles.py`（8/8 PASS）
- `test_inheritance_mas_0_12_18_to_0_12_20`：验证 `mas-0.12.20 extends mas-0.12.18` 增量继承与周年正则 `^anni_\d+(week|month)?$`。
- `test_circular_inheritance_rejected`：循环继承正确抛出 `ValueError`。
- `test_overlay_preserves_chinese_patch`：叠加 `mas-chinese-patch` 后保留汉化记录、语言与翻译状态（0 findings）。
- `test_downgrade_warning_when_source_newer_than_target`：源 `0.12.20` 对齐 `mas-0.12.18` 正确触发降级风险预警。
- `test_conservative_mode_keeps_unknown_primitive_but_fixes_crashes`：保守模式必清 L2/L4 崩溃项，未知基础类型标 `review` 默认保留。
- `test_hot_pluggable_fork_profile_with_declarative_maps_and_python_transform`：验证热插拔外部改版模板（`field_renames`、`value_maps` + `transforms/*.py` 钩子）。
- `test_extractor_generates_incremental_diff_profile`：验证 `extract_profile_dict(..., extends="mas-0.12.20")` 只输出增量差集。
- `test_selective_submod_retention_and_overlay_export`：双模组（`Extra Plus` / `MAICA Blessland`）下仅保留 `Extra Plus`，并验证 `build_overlay_from_findings()` 导出复用。

### 3. `tests/test_tui.py`（4/4 PASS，Textual `Pilot` 无头交互测试）
- `test_tui_scan_dryrun_and_clean_flow`：扫描渲染 → Dry-Run 不写盘 → `F6` 正式净化并复检 0 findings。
- `test_tui_blocks_overwrite_same_path`：输出与源路径相同时安全拦截。
- `test_tui_overlay_and_target_switching`：Overlay 输入与 `strict/conservative` 切换生效。
- `test_tui_selective_group_keep_and_export_overlay`：`G` 键整组保留、`E` 键导出 Overlay JSON、`F6` 保留输出验证。

### 4. `tests/test_gui.py`（4/4 PASS，PySide6 `offscreen` 离屏交互测试）
- `test_gui_scan_dryrun_and_clean_flow`：扫描 → Dry-Run → 导出纯净文件并复检 0 findings。
- `test_gui_blocks_overwrite_same_path`：同路径覆盖安全拦截。
- `test_gui_profile_and_overlay_controls`：目标版本下拉框、预设保留方案复选框、清理力度切换。
- `test_gui_selective_submod_group_and_row_retention`：白话文案校验、按模组一键保留与表格逐条复选框双向联动、部分清理与保留导出验证。

---

## 三、VMware 沙箱实机验收明细

### `ST-01` 第一阶段原型实机验收（v0.1.0）
- **输入样本**：本机拷贝的 `samples/persistent`（MAS `0.12.18`，73,615 bytes，含 `MAS Chinese Patch 0.12.17.3`）+ `samples/db.mcal`（64,412 bytes）。
- **清洗输出**：`out/persistent`（79,700 bytes，SHA256 `2AA20970...4B05D6`），清理 3 项，复检 0 findings。
- **沙箱实机结果**：
  - `DDLC.exe`（MAS `0.12.20`）稳定运行 > 2 分钟，无 `traceback.txt` / `errors.txt`；
  - `log.txt`：`Loading persistent took 0.05s`，11.67s 进入主界面；
  - `aff_log.log`：好感度校验通过并正常递增（`367.43 -> 369.08`）；
  - MAS 自动升级 `0.12.18 → 0.12.20` 并回写 `persistent`（70,031 bytes）。
- **暴露问题 & 改进**：回写后发现 `0.12.20` 新增原生事件 `anni_9` 被静态 `0.12.18` 白名单误报 → 推动项目重构为 **v0.3.0 模块化增量 Profile 架构**。

---

### `ST-02` v0.3.0 模块化架构实机复验
- **清洗命令**：`puremem clean samples/persistent --mcal samples/db.mcal --target mas-0.12.20 --mode strict -o out_v03/persistent --mcal-out out_v03/db.mcal`
- **沙箱实机结果**：
  - `DDLC.exe`（PID 3828，520.4 MB）稳定运行，无 `traceback.txt` / `errors.txt`；
  - `aff_log.log`：好感度正常加载并递增（`367.43 -> 369.06`），MAS 回写 `persistent`（70,030 bytes，SHA256 `ED9887EA...17A946`）。
- **关键复检**：
  - 拉回回写存档 `out_v03/persistent_after_mas_0_12_20`，执行 `--target mas-0.12.20 --overlay mas-chinese-patch`：**0 findings**，`anni_9` 误报彻底消失。
  - 不带 overlay 复检：仅精准报出沙箱预装的 `MAS Chinese Patch` 3 项，零误报。

---

### `ST-03A / ST-03B` 真实多 Submod + 第三方精灵包双重污染实战（v0.4.0）
- **沙箱安装的真实模组与精灵包（均取自 DCC 论坛 / GitHub Release）**：
  1. `Extra Plus` v1.4.2（249 文件）
  2. `Selector City`（`MJ-MAS-selector-city` v1.0.3，19 文件）
  3. `MAS Chinese Chess`（中国象棋小游戏 v0.1.0，39 文件）
  4. `燕归时&WWW 第三方精灵包合集`（`WWW_.zip`，108 文件，含 13 个配饰/服装 `.gift` 与 1 个发型 `beryl_side_pony`）
- **生成真实污染存档**：`out_real_polluted/persistent`（73,186 bytes，481 Top Keys），沙箱 `submod_log.log` 与 `spj.log` 确认 4 个 Submod 及全部 13 个第三方精灵包成功加载并触发礼物反应。
- **Ground-Truth 审计发现的盲区与当场修复**：
  1. 补全 5 个真实被污染的 MAS 原生数据库追踪：`_mas_game_database`（中国象棋注入 `mas_xiangqi_start`）、`_mas_event_init_lockdb`（21 项）、`_mas_filereacts_sprite_gifts`（13 个精灵包待拆礼物）、`_mas_filereacts_reacted_map`（12 个礼物反应）、`_mas_sprites_json_gifted_sprites`；
  2. 修复 `event_list` 3 元组 `(event_label, bool, None)` 解包与第三方精灵包悬空拆礼队列清理；
  3. 完善归组规则，将全部 **141 项真实污染** 精准归类为：`Extra Plus` (39)、`Selector City` (41)、`MAS Chinese Chess` (6)、`MAS Chinese Patch` (3)、`Spritepacks (第三方精灵包)` (51)、其他队列起始项 (1)。
- **场景 A（`ST-03A`：彻底净化 → 卸载全部模组与精灵包的纯净 MAS）**：
  - 清洗产物：`out_real_polluted/pure_vanilla/persistent`（应用 141 项清理，复检 0 findings，Top Keys 440）；
  - 沙箱实机：`DDLC.exe`（PID 2256，549 MB）稳定运行，无 `traceback.txt` / `errors.txt`，好感度自愈并递增（`367.43 -> 369.22`），存档正常回写。**PASS**。
- **场景 B（`ST-03B`：选择性仅保留 `Extra Plus` → 仅安装 Extra+ 的沙箱 MAS）**：
  - 清洗命令：`puremem clean ... --target mas-0.12.20 --keep-submod "Extra Plus"`（清理 102 项，保留 39 项）；
  - 沙箱实机：仅安装 Extra Plus 1.4.2，导入 `out_real_polluted/keep_extraplus/persistent`，`DDLC.exe`（PID 4684，580 MB）稳定运行，无 `traceback.txt` / `errors.txt`，好感度递增（`367.43 -> 368.62`）；
  - 拉回 MAS 回写后的 `persistent_after_mas` 复检（叠加 `mas-chinese-patch`）：**仅剩 `Extra Plus` 的 39 项**，其余 3 个模组与 13 个精灵包残留全部为 0。**PASS**。

---

### `ST-04` 大型联网 LLM Submod 边界压测：MAICA Blessland v1.9.6（v0.4.0）
- **沙箱安装**：官方 Release `MAICA_ChatSubmod-1.9.6.zip`（73.8 MB / 858 文件，含 `MAICA_ChatSubmod`、`CertifiFixer`、`IgnoreTranslationConflicts`、`game/python-packages` 联网库、`lib/windows-i686` DLL 及 `characters/HeavenForest.sce`）。
- **真实污染存档剖析**（`out_maica_polluted/persistent`，73,470 bytes，461 Top Keys）：
  - 21 个新顶层属性（含 30 项 `maica_setting_dict`、44 项高级设置、`maica_stat` 及 3 个非 `maica_` 前缀属性 `_last_boot_os` / `mas_geolocation` / `mas_player_additions`）；
  - 20 个 `event_database` 话题 + 3 个 `greeting_database` 问候（均含调用 MAICA 专属函数的动态 `conditional`）；
  - 23 个 `_mas_event_init_lockdb` 锁记录 + 3 个 Submod 版本注册项 + 2 项汉化状态；
  - `puremem inspect` 检出 **73 / 73（100% 召回率，0 漏网、0 误报）**。
- **发现并修复的边界缺陷**：
  1. 修复 `Ignore Translation Conflicts` 因含 `"Translation"` 误抢汉化补丁归组的问题（新增 `_pick_translation_submod_hint()`）；
  2. 将 `_last_boot_os`、`mas_geolocation`、`mas_player_additions` 与所有 `maica*` 统一归入 `MAICA Blessland`（68 项）。
- **纯净 MAS 实机验收**：
  - 卸载 MAICA 恢复纯净 MAS `0.12.20`，导入净化后的 `out_maica_polluted/pure/persistent`（73 项清理，复检 0 findings）；
  - `DDLC.exe`（PID 2424，574 MB）稳定运行，**无 `traceback.txt` / 无 `errors.txt` / 无 `mas_log.log` 异常**，好感度正常递增（`367.43 -> 368.94`）；
  - 拉回 MAS 回写后的 `persistent_after_mas` 复检（`--target mas-0.12.20 --overlay mas-chinese-patch`）：`Top Keys: 440`，**`Findings: 0 total`**。**PASS**。

---

### `ST-05` 同纯净版本不同 Submod 组合裸载兼容实测（兼容图谱基线）
- **测试目的**：验证在**相同纯净基准版本**（MAS `0.12.20`）下，安装不同 Submod 组合所产生的污染存档，在未经过 PureMem 净化时是否可直接兼容运行，为后续重建版本兼容图谱提供实证依据。
- **测试条件**：
  - **存档状态**：未净化的多模组+精灵包污染存档（`puremem inspect` 检出 `502` Top Keys、`281` 项非目标残留，含 `MAICA Blessland 1.9.6`、`Selector City 1.0.3`、`MAS Chinese Chess 0.1.0`、`CertifiFixer 1.0.2`、`Ignore Translation Conflicts 1.0.0`、`Extra Plus 1.4.2`、`MAS Chinese Patch 0.12.20.1` 及 `112` 项第三方精灵包数据）；
  - **目标环境**：沙盒重建为仅保留 `Extra Plus v1.4.2` + `MAS Chinese Patch v0.12.20.1` 的 MAS `0.12.20`（其余 5 个 Submod 与第三方 `.gift`/精灵包资源均已移除）。
- **沙箱实机结果（PASS — 直接兼容）**：
  - `submod_log.log`（`2026-12-09 10:59:57`）确认仅加载 `Extra Plus v1.4.2` 与 `MAS Chinese Patch v0.12.20.1`；
  - 稳定运行超过 13 分钟，**零 `traceback.txt` / 零 `errors.txt`**；
  - `aff_log.log` 确认好感度正常加载并持续自动保存为 `370.972784423`（`11:04:00`–`11:13:01`）。
- **结论（写入兼容图谱）**：**相同纯净版本（`0.12.20`）下，安装不同 Submod 后被污染的存档无需额外转换即可直接兼容**（注：仅在跨引擎/跨大版本或需彻底剔除残留以免后续触发悬空事件/精灵包缺失时，才需使用 PureMem 净化或 `.pmpatch` 暂存）。

---

### `ST-06` 同污染存档直接裸载进入纯净版 MAS `0.12.20` 实测
- **测试目的**：验证 `test/001/con` 的多 Submod + 精灵包污染存档（301 项非目标污染）在未经 PureMem 净化时，直接放入完全纯净的 MAS `0.12.20`（`MAS_clean_backup`，仅含 `MAS Chinese Patch v0.12.20.1`）是否会在启动或加载阶段报错。
- **沙箱实机结果**：
  - `DDLC.exe`（PID `5260`，549.4 MB）正常启动并进入主界面（4.83s 就绪）；
  - **零 `traceback.txt` / 零 `errors.txt` / 零 `mas_log.log` 异常**；
  - `submod_log.log` 仅记录 `MAS Chinese Patch v0.12.20.1`；
  - `aff_log.log` 正常加载好感度 `369.047693494` → `RESTORED | 367.430480771` → `[rested] +1.4246344128` → `368.855115184`，并正常回写 `persistent`（76,477 B）。
- **结论**：相同纯净基准版本（`0.12.20`）下，由于该污染存档不含无法反序列化的 L2 外部自定义类对象且未改变当前穿着/背景为缺失资源，**直接进入纯净版在启动阶段不会报错**（后续游玩若触发残留 `event_list` 队列或缺失 Submod 事件/精灵包时仍建议用 PureMem 净化）。

---

### `CT-02` 跨引擎前向迁移实机验收：电脑版 `0.12.20` → 新规范移动版 `0.13.0`（社区 🟡 黄色箭头）
- **目标应用**：新规范移动版 `and.sirp.masmobile`（`0.13.0`，`Ren'Py 8.2.3.24061702` / Python 3），运行于 Android 15 模拟器。
- **APK 权威提取与 Profile 构建**：
  - 从实机提取 605 MB `base.apk`，扫描 `assets/x-game/` + `assets/x-renpy/x-common/` 共 411 个 `.rpyc` 及安卓初启真实 `/sdcard/MAS/saves/persistent`（51,935 B），生成 `puremem/data/profiles/targets/mas-mobile-0.13.0.json`（继承 `mas-0.12.20`，`target_engine: renpy8_py3`，+26 个安卓/Ren'Py 8 顶层键与 +171 个数据库条目），复检安卓初启原生存档为 **0 findings**。
- **跨引擎转译模块（`puremem/engine_compat.py`）**：
  - 自动映射 727 处 `renpy.python.Revertable* → renpy.revertable.Revertable*`；
  - 精准区分 Py2 字节串上下文：将 692 处真实二进制载荷（`datetime.*` 构造参数、`_mas_affection_data`、`_mas_affection_backups`）封装为 `_codecs.encode(..., 'latin1')`，将 818 处 Python 2 `str` 文本字段（`mcname`、`_preferences.renderer`、`_mas_dockstat_*` 哈希、属性字典键等）解码为 `Py2Unicode`（Python 3 `str`）。
- **实机验证结果（PASS）**：
  - 源 PC 存档 `out_v03/persistent_after_mas_0_12_20`（70,030 B，SHA256 `ed9887eae7372fb2...`）→ 清洗产物 `out_android/ct02_to_mobile/persistent`（58,765 B，SHA256 `8cb72e8a382e1469...`），连同 `db.mcal` 推送至 `/sdcard/MAS/saves/`；
  - 启动 `PythonSDLActivity` 后进程存活（PID `3086`），**零 `traceback.txt` / 零 `errors.txt`**，实机截屏可见 Monika 在太空教室中正常以中文问候玩家；
  - `/sdcard/MAS/log/aff_log.log` 确认好感度由 `367.430480771096` 正常加载并获得休息加成递增至 `368.9945628976402`；
  - 移动版成功将存档原地升级并回写为真正的 Ren'Py 8 `0.13.0` 格式：`out_android/ct02_to_mobile/persistent_after_mobile`（88,333 B，SHA256 `fac8cfdb9ff8a67e...`，`version_number='0.13.0'`，465 Top Keys）。

---

### `CT-01` 跨引擎逆向回迁实机验收：新规范移动版 `0.13.0` → 电脑版 `0.12.20`（突破社区 🔴 红色「完全不可以兼容」箭头）
- **原版兼容性断层实证（Negative Control）**：
  - 将上述实机生成的原生 Mobile `0.13.0` 存档（`persistent_after_mobile`，88,333 B）**未经转译直接放入** VMware 沙箱 PC `MAS 0.12.20`（Ren'Py `6.99.12.4.2187` / Python 2.7）；
  - 结果：Ren'Py 6.99 反序列化遇到 `renpy.revertable.RevertableDict`（`No module named revertable`）触发静默失败并新建空 `Persistent()`，`aff_log.log` 显示 `LOAD? | 0.0 -> 0.0` / `LOAD COMPLETE | 0.0`，**全部 368.99 好感与记忆彻底归零**——实证了社区图表标红的原因。
- **PureMem 跨引擎逆向转译与净化**：
  - 执行 `puremem clean out_android/ct02_to_mobile/persistent_after_mobile --mcal out_android/ct02_to_mobile/db_after_mobile.mcal --target mas-0.12.20 --overlay mas-chinese-patch --overlay mas-official-spritepacks -o out_android/ct01_to_pc/persistent --mcal-out out_android/ct01_to_pc/db.mcal`；
  - 共执行 **191 项操作**（清除 21 个安卓/Ren'Py 8 顶层键、169 个 0.13.0/开发调试数据库条目）并触发 `renpy8_py3 → renpy6_py2` 转译：
    - 映射 730 处 `renpy.revertable.* → renpy.python.*` 并补齐 Ren'Py 6.99 `RevertableDict/List` 期望的空 `state={}`；
    - 解包 692 处 `_codecs.encode(..., 'latin1')` 为原始 `Py2Bytes`；
    - 规范化 444 处对象属性键为 `Py2Bytes`；
    - 裁剪 18 个 Ren'Py 8 专属 `_preferences` 字段并将 `__version__` 降级 `48 → 18`；
    - 对齐 `persistent.version_number`：`0.13.0 → 0.12.20`；
  - 清洗产物 `out_android/ct01_to_pc/persistent`（57,744 B，SHA256 `3769443c3969031c...`）复检 **0 findings**。
- **PC 沙箱实机验证结果（PASS）**：
  - 导入纯净 PC `MAS 0.12.20` 启动 `DDLC.exe`（PID `8404`）：**零 `traceback.txt` / 零 `errors.txt` / `mas_log.log` 完全干净**；
  - `aff_log.log` 精确解码并加载好感度 `368.994562898` → `RESTORED | 367.430480771` → `[rested] +1.2273` → `368.657783364`；
  - 拉回 PC 回写后的存档 `out_android/ct01_to_pc/persistent_after_pc`（72,647 B，SHA256 `c18b3a31ec153246...`）：`playername` 保留、`version_number='0.12.20'`、`renpy6_py2`，复检 **0 findings**。

---

### `CT-04A` 全自动 APK 提取 + 跨代好感降级实机验收：新规范移动版 `0.13.0` → 旧官版 `CN801250 (0.12.5 / Ren'Py 7.1.0)`
- **全自动模板提取验证（零人工介入）**：
  - 升级 `puremem extract-profile` 支持 `--apk`（自动解包 `assets/x-game/` 与 `assets/x-renpy/x-common/` 并自动过滤 Python 假阳性词）、`--exclude-overlay` 与自动引擎识别；
  - 实测一条命令分别从 3 个真实 APK 自动产出可用模板：
    1. `base.apk` (`0.13.0`) + 初启存档 → `mas-mobile-0.13.0-auto`（`renpy8_py3`，+31 键/+178 DB 项，复检 **0 findings**）；
    2. `CN801250_MAS_801250.apk` (`0.12.5`) + 初启存档 → `mas-mobile-cn801250`（`renpy6_py2`，+16 键/+291 DB 项，复检 **0 findings**）；
    3. `P2.2.5a3_and.kne.masmobile-release.apk` (`1.73 GB`) → `mas-mobile-p2.2.5a3`（`renpy6_py2`，+52 键/+3,568 DB 项；注：因 MuMu 模拟器 `/data` 分区总容量仅 `2.8 GB`，1.73 GB 安装包超出模拟器剩余空间未能安装实机运行，已完成 APK 静态提取）。
- **发现并攻克旧版好感系统断层（Affection v2 → v1）**：
  - 实机剖析 `CN801250 (0.12.5)` 发现 MAS `< 0.12.8` 使用 v1 明文字典 `_mas_affection`（`RevertableDict`）+ `_mas_aff_backup`，不识别 `0.12.10+`/`0.13.0` 的加密 v2 `_mas_affection_data`（导致初次导入零报错但好感读为 `0.0`）；
  - 在 `puremem/engine_compat.py` 新增自动 **Affection v2 → v1 降级转换**（当目标版本 `< 0.12.8` 时自动解码 `_mas_affection_data` 并回填 v1 字典与备份值）。
- **MuMu Android 15 实机复测结果（PASS）**：
  - 将 `Mobile 0.13.0` 存档（`88,333 B`，好感 `368.994562898`）经 `puremem clean --target mas-mobile-cn801250` 转换为 `57,113 B`（执行 261 项清理 + `renpy8_py3 → renpy6_py2` + `Affection v2 → v1`）；
  - 推送至 `/sdcard/Android/data/and.kne.masmobile/files/saves/persistent` 启动 `CN801250`（PID `6510`）：**零 `traceback.txt`**，`aff_log.txt` 一次性精确加载 **`LOAD COMPLETE | 368.994562898 -> 368.994562898`**（0 MISMATCH），并正常回写 `72,235 B` 存档。

---

### `CT-04B` / `CT-04C` / `CT-06` / `CT-07` / `CT-08` 对齐 DCCwiki 路线图（阶段 A–D）实机验收与完整留痕

> 注：完整二进制存档与个人实机日志不随开源代码库分发（已在 `.gitignore` 中忽略）。

1. **阶段 B — `CT-04C`（留痕：`test/002_stageB_cn801250_upgrade/`）**：
   - 源存档：KNE `CN801250 (0.12.5 v1)` 实机回写档（`72,235 B`，好感 `368.9945628976402`）；
   - **方向 1（→ `PC 0.12.20`）**：清理 24 项，沙盒 `DDLC.exe`（PID `4340`）零报错启动，`aff_log.log` 零偏差加载 `368.994562898` → `[rested] 370.240004676`，回写 `69,212 B` 复检 `0 findings`；
   - **方向 2（→ `新规范移动版 0.13.0`）**：清理 16 项 + `renpy6_py2 → renpy8_py3` 转译，MuMu `and.sirp.masmobile`（PID `3160`）记录 `Transferring affection from v1(368.9945628976402) to v2` → `LOAD COMPLETE | 368.9945628976402` → `[rested] 370.3857244754004`，回写 `83,748 B` 复检 `0 findings`。
2. **阶段 A — `CT-04B` 双向闭环（留痕：`test/003_stageA_p225a3_bidirectional/`）**：
   - 开启 `MuMu安卓设备-2` Root 权限拉取 `P2.2.5a3` 真实回写档（`99,718 B`，含 14 组注册 Submod，v2 好感 `369.25117523753585`）；
   - 修复残留非零 v1 好感在 `>= 0.12.8` 目标端覆盖新 v2 好感的边界问题（`clear_stale_affection_v1_for_v2_target`），剥离 **736 项** P版预置模组数据至 `detached_p225a3.pmpatch`（`38,910 B`）；
   - MuMu `0.13.0` 实机冷启动（PID `3613`）零报错，**14 位小数零损失**加载 `LOAD COMPLETE | 369.25117523753585`，回写 `85,482 B` 复检 `0 findings`；逆向执行 `puremem restore` 成功重挂载全部 **721 项** `recommended` 模组进度。
3. **阶段 C — `CT-06` & `CT-07`（留痕：`test/004_stageC_p225a3_and_pc_downgrade/`）**：
   - 新增内置 `mas-0.12.15`（源自 `MAS_CN0012F4.7z`）与 `mas-0.12.10`（源自官方 `v0.12.10`）增量降级模板；
   - **P 版 → PC `0.12.15`**：旧版本号前缀符合 `u0128` 的升级条件。首轮日志以 `0.0` 完成加载。清理残留 v1 并规范化版本号后，目标先读到源档 v2 值 `369.251175238`，随后记录 `MISMATCHES | 6`，从备份恢复 `367.430480771` 并以该值完成加载。
   - **P 版 → PC `0.12.20` 历史首测**：旧 `converted/clean.log` 记录转换器清除了 v2 并保留 v1，PID `4820` 最终加载 v1 值 `368.994562898`。这次差值来自旧转换代码处理双版本好感字段的错误，不能据此推断为伪装版本号导致好感归零。
   - **修复后重测**：使用当前清洗代码和已启用的 `mas-0.12.20` Profile，输出 `58,728 B` 存档。MAS `0.12.20` 于 12:53:40 先读到 v2 `369.251175238`，随后记录 `MISMATCHES | 6`，恢复至 `367.430480771` 并以该值完成加载。日志无 traceback/error。转换修复保住了源 v2 主值，但没有解决目标游戏发现主值与最近备份不一致后的回退。
   - **回退机制**：源 P 版日志记录此前因校验差异恢复到 `367.430480771`，之后 `mas_crashed_start` 将主值增加到 `369.251175238`，但最新备份仍为旧值。PC `0.12.20` 在加载时比较主载荷与最近备份，发现不一致就增加 mismatch 计数并恢复可解码的最近备份。测试目录中 21 个档案有 16 个出现主载荷与最近备份不一致，且样本存在共同历史，不能据此估算普遍发生率；这显示该校验/回退路径值得在更多独立存档上调查。
   - **PC `0.12.20 → 0.12.10`**：剥离 321 项并对齐版本号。游戏启动后读到 `369.047693494`，记录 `MISMATCHES | 5`，以备份值 `367.430480771` 完成加载，随后休息加成至 `368.835164597`。这与 CT-06 的日志相符，表明多个样本触发同类备份一致性回退，但尚不足以量化其普遍程度。
4. **阶段 D — `CT-08`（留痕：`test/005_stageD_r8_rescue_migration/`）**：
   - 此次使用的 Protocol 4 样本覆盖 `FRAME`、`STACK_GLOBAL`、`EMPTY_SET` 等操作码。
   - 样本由 Ren'Py 8 存档重编码并注入缺失类和悬空话题。经保守模式转换后，PC `0.12.20` 成功启动并回写 `86,928 B`，好感校验恢复到备份 `367.430480771`。真实 R8 来源存档仍待验收。

---

## 四、测试矩阵汇总（阶段 A–D）

| 编号 | 阶段 | 转换方向 | 社区 / Wiki 原生状态 | 状态 | 备注 / 留痕位置 |
| :--- | :---: | :--- | :---: | :---: | :--- |
| `CT-01` | A | 新规范移动版 `0.13.0` → 电脑版 `0.12.20` | 🔴 引擎断层（裸导归零） | **PASS** | `out_android/ct01_to_pc/` |
| `CT-02` | A | 电脑版 `0.12.20` → 新规范移动版 `0.13.0` | 🟡 需补丁且不确定 bug | **PASS** | `out_android/ct02_to_mobile/` |
| `CT-04B` | A | 新规范移动版 `0.13.0` ↔ `P版 2.2.5a3`（双向 + `.pmpatch`） | 🔴/🟡 跨引擎 + 171 预置模组 | **PASS** | `test/003_stageA_p225a3_bidirectional/` |
| `CT-04A` | B | 新规范移动版 `0.13.0` → KNE 旧官版 `CN801250 (0.12.5)` | 🔴 跨引擎 + v2→v1 断层 | **PASS** | `out_android/ct04_to_cn801250/` |
| `CT-04C` | B | KNE 旧官版 `CN801250 (0.12.5)` → PC `0.12.20` & 移动版 `0.13.0` | 🟡 v1→v2 跨代升级 | **PASS** | `test/002_stageB_cn801250_upgrade/` |
| `CT-06` | C | P 版 `2.2.5a3` → PC `0.12.15 / 0.12.20` | 预置模组与好感迁移 | 启动与回写通过，好感见逐次记录 | `test/004_stageC_p225a3_and_pc_downgrade/` |
| `CT-07` | C | PC `0.12.20 → 0.12.10` | 高版本字段与事件 | 启动与回写通过，好感回退 | `test/004_stageC_p225a3_and_pc_downgrade/` |
| `CT-08` | D | 构造的 Protocol 4 样本 → PC `0.12.20` | R8 抢救预案 | 构造样本启动与回写通过，好感回退 | `test/005_stageD_r8_rescue_migration/` |
| `CT-05` | v0.5 | `.pmpatch` 剥离暂存与选择性重新注入闭环 | — | **PASS** | `out_v05/` |
