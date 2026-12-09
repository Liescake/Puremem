# PureMem 项目开发计划与路线图 (ROADMAP)

## 已完成里程碑

- **v0.1.0 — 核心原型（第一阶段）**
  - 无执行、100% 兼容 Python 2.7 的 Pickle Protocol 2 保真编解码器（`puremem/pickle_ir.py`）
  - L1–L5 分层污染检测、`db.mcal` 清洗、好感度校验字段无损保护、状态安全回退
  - VMware 沙箱 MAS `0.12.20` 实机加载与自动回写验收通过
- **v0.2.0 — TUI & GUI 交互层（第二阶段）**
  - Textual TUI（面向专业用户）与 PySide6 GUI 桌面应用，全套无头/离屏自动化测试
- **v0.3.0 — 模块化配对架构重构**
  - 热插拔 `Target Profile`（支持 `extends` 增量继承与正则规则）、`Overlay Profile`、声明式字段/值映射与可选 Python `Transform` 插件
  - 严格白名单 / 保守兼容双模式、跨版本降级预警、自动化模板提取器（`puremem extract-profile`）
- **v0.4.0 — 选择性 Submod 保留与玩家友好化（第三阶段）**
  - 按模组分组一键保留、逐条勾选保留、一键将保留项存为可复用 Overlay 预设
  - GUI 全面白话化改写与新手 4 步引导/悬停提示
  - 真实多模组实战验收通过：Extra Plus 1.4.2 + Selector City 1.0.3 + 中国象棋 + 13 个第三方精灵包 + MAICA Blessland 1.9.6（联网 LLM Submod）

---

## 当前阶段：面向海外社区（International MAS Ecosystem）的跨端与跨模组兼容路线

> 战略调整（2026-12-09）：**停止为国内改版（KNE `CN801250`、P 版 `2.2.5a3`、国内二代 `CN901300` 等）投入新增适配**，全面转向海外官方与国际社区生态（GitHub `Monika-After-Story/MonikaModDev`、Reddit `r/MASFandom`、Traduction Club `MASL`）。
>
> **两大核心目标**：
> 1. **同版本号、不同 Submod / 不同穿着（Spritepacks & 自定义房间）之间的跨环境兼容（含跨平台）**：解决玩家换机、多端切换、或两侧安装的 Submod / 服装素材不一致时，直接搬运 `persistent` 导致缺资源崩溃的问题；配合 `.pmpatch` 实现剥离与切回无损恢复。
> 2. **国外安卓发行版（MASL / JoiPlay）↔ 官方 PC 发行版（`v0.12.20`）的尽可能无损双向转换**：覆盖同引擎（Py2 ↔ Py2）与跨引擎（MASL Ren'Py 8 Py3 ↔ PC Ren'Py 6.99 Py2）两条路径。

### 测试路线矩阵（面向国际发行版）

#### 主线一：同版本号不同 Submod / 不同穿着（Spritepacks）兼容测试（含跨平台）
| 编号 / 优先级 | 测试场景 | 覆盖痛点与验收标准 | 状态 |
| :---: | :--- | :--- | :--- |
| **P0 / IT-01** | **不同穿着与 Spritepacks 互迁**（穿着第三方/豪华版服装、发型、配饰、自定义房间 → 无对应素材的同版本端） | 验证 PureMem 自动将当前穿着（L4 `monika_chr` 服装/发型/配饰/自定义房间）安全回退至原生默认，清理悬空礼物队列；目标端零报错启动且好感无损；切回原端时可通过 `.pmpatch` 恢复装扮与记录 | ✅ **已实机通过**（A 端穿着 `beryl_off_shoulder` + `beryl_side_pony` + `beryl_headband` → 净化至纯净 B 端零报错回写 → `--include-state` 回迁 A 端零报错恢复服发；发现 `L4:acs` 配饰槽位恢复待补强） |
| **P0 / IT-02** | **不同 Submod 组合互迁（A 端装集 X ↔ B 端装集 Y）** | 在 `v0.12.20` 上验证 A 端（如 Extra Plus + Selector City + Friends of Monika 插件等）与 B 端（纯净版或另一组 Submod）之间通过「选择性保留 + `.pmpatch`」双向切换，零崩溃、最新好感零覆盖、双方 Submod 进度互不丢失 | ✅ **已实机通过**（216 项污染净化 + `.pmpatch` 暂存 → 纯净 B 端运行推进好感至 `368.883` → 恢复 174 项回 A 端零报错且最新好感零覆盖，跳过 41 项瞬态队列） |
| **P1 / IT-03** | **官方 Standard (`Mod.zip`) ↔ Deluxe (`Mod-Dlx.zip` + `spritepacks-combined.zip`)** | 验证豪华版自带官方精灵包与标准版之间的无缝切换（叠加 `mas-official-spritepacks` Overlay 或安全回退） | ✅ **已实机通过**（审计官方 `v0.12.20` `spritepacks.zip` 162 项并补齐 `mas-official-spritepacks` 至 100% 覆盖；沙箱实测 Deluxe 穿着 `briaryoung_dress_dark_blue_sparkle` + `briaryoung_braid` → Standard 安全回退零报错推进好感至 `368.712` → `.pmpatch` 无损恢复且复检 `0 findings`） |
| **P1 / IT-04** | **同版本跨平台不同装扮/模组**（PC Windows ↔ Android MASL） | 结合主线二，验证跨平台且两侧 Submod/穿着不一致时的完整迁移与 `.pmpatch` 往返闭环 | ✅ **双向实机闭环通过**（PC 装 Extra++Selector City+象棋+13 第三方精灵包并穿着三件套 ↔ Android `MASL V3.0.2` 装 Extra++MASL 预装精灵包：正向保留交集 Extra+ 39 项零报错运行并推进好感至 `368.867`；逆向剥离 13 项 MASL 独占 + `.pmpatch` 恢复 55 项 PC 独占与三件套，PC 端零报错继承 `368.867→369.050`） |

#### 主线二：国外安卓发行版 ↔ 官方 PC 发行版双向无损转换
| 编号 / 优先级 | 转换方向（源 → 目标） | 核心技术点与验收标准 | 状态 |
| :---: | :--- | :--- | :--- |
| **P0 / IT-05** | **PC 官方 `v0.12.20` (Py2) ↔ MASL (`MASL 6.99` & `MASL V3.0.2`, Ren'Py 6.99.14 Py2)** | 提取 MASL 安卓端专属字段 Profile，验证同引擎下剥离安卓端独占状态（如启动器/通知/路径差异）后的双向零报错无损互通与好感一致 | ✅ **双版本双向已实机通过 & 已内置模板**（已实测 `MASL 6.99` 与最新 `MASL V3.0.2`，均零报错加载 PC 档并回写 `71,749 B`；PureMem 精准剥离 13 项 MASL 独占键/预装精灵包回迁 PC 沙箱零报错；已内置 `mas-mobile-masl-0.12.20`，复检实机档 `0 findings`） |
| **P0 / IT-06** | **PC 官方 `v0.12.20` (Py2) ↔ MASL V3.0.2 MINE (Ren'Py 8.x Py3)** | 复用 `engine_compat.py` 的 `renpy6_py2 ↔ renpy8_py3` 双向转译引擎，实测 MASL Ren'Py 8 运行时与官方 PC 之间的双向无损转换与回写复检 | ⏳ **引擎就绪，待 Py3 MAS 脚本**：已实证 `MASL V3.0.2` 内置 8.0.3–8.5.3 运行时，但当前海外 MAS `0.12.20` 仍为 Py2 字节码，待官方/海外 Py3 MAS 脚本发布后第一时间对接实测 |
| **P2 / IT-07** | **PC 官方 `v0.12.20` ↔ 本地化纯翻译分支（如 `MonikaModDev-ES`）** | 验证纯多语言分支与官方英文版之间的无损互通 | ⏳ 按需验证 |
| **P2 / IT-08** | **现行官方 Py2 (`0.12.20`) → 未来官方 Py3 / Ren'Py 8 架构** | 提前预备旧式 Submod 剥离（`.pmpatch` 归档）与跨引擎转译能力，待官方 Py3 分支发布后第一时间适配 | ⏳ 持续跟进 |

> 历史记录：此前针对国内分支（`CT-01`–`CT-08`）完成的跨引擎（Py2 ↔ Py3）与跨好感代际（v1 ↔ v2）底层能力已沉淀至 `engine_compat.py`、`pickle_ir.py` 与 `stash.py`，继续为国际版路线提供底层支撑；相关历史实机验收记录归档于 [docs/TEST_REPORT.md](TEST_REPORT.md)。

### 底层技术准备（跨 Py2/Py3 & 跨 Ren'Py 6/7/8 转译）
1. ✅ 已扩展 `puremem/pickle_ir.py`：在保持 Protocol 2 100% 无损编码的基础上，已支持 **Protocol 0–5 全协议无执行解码**（`PROTO 3/4/5`、`SHORT_BINUNICODE`、`BINUNICODE8`、`SHORT_BINBYTES`、`BINBYTES`、`BINBYTES8`、`MEMOIZE`、`STACK_GLOBAL`、`EMPTY_SET`、`ADDITEMS`、`FROZENSET`、`NEWOBJ_EX`、`FRAME`）。
2. 在 Profile 层维护 `target_engine` 元数据（`renpy6_py2` / `renpy8_py3`）与 `mas_version` 分水岭，统一调度：
   - 命名空间双向映射（`renpy.python.Revertable*` ↔ `renpy.revertable.Revertable*`）
   - 字符串/字节串与 `datetime` 构造载荷的 Py2 ↔ Py3 精确转译
   - `Affection v1 ↔ v2`（`0.12.8` 分水岭）双向同步与降级
   - `_preferences` 版本对齐与 `version_number` 规范化

---

- **v0.5.0（静态枚举版本 / Static Enumeration Test Build）— `.pmpatch` 可逆剥离暂存、跨引擎转译、海外 MASL 适配、交互层交叉预警与双页签 GUI（测试阶段）**
  - 新增 `puremem/engine_compat.py`（Ren'Py 8/Py3 ↔ Ren'Py 6.99/Py2 跨引擎转译 + Affection v2→v1 降级）与 `extract-profile --apk` 全自动提取
  - 新增 `puremem/stash.py`（标准 ZIP `.pmpatch` 容器、三层 `restore_tier` 安全分级、`keep-target`/`overwrite` 冲突策略、硬性保护最新好感/进度）
  - CLI (`--stash` / `stash-inspect` / `restore`)、TUI 双页签、PySide6 GUI 双页签现代化主题美化与 100% i18n
  - 完成 `CT-01` / `CT-02` / `CT-04A` / `CT-05` 全闭环实机验收与 32/32 自动化单测

---

## 第四版本归档设计说明（v0.5.0，已落地实现）

### 核心目标：可逆转换 —— 剔除数据无损保留与重新添加（Detached Memory Archive & Re-attach）

解决痛点：玩家在不同改版、手机版与纯净版之间来回切换时，避免因单向净化导致旧改版/Submod 积累的专属记忆和进度永久丢失。

#### 1. 剥离数据包格式（`.pmpatch` 标准 ZIP 容器）
使用标准 ZIP 封装，透明可查、零自定义二进制格式成本、支持未来跨协议演进：
```text
detached_YYYYMMDD_HHMMSS.pmpatch  (ZIP)
├── manifest.json       # 元数据清单：源/目标 Profile、MAS 版本、按模组索引、每条的 restore_tier 分级
├── payload.ir.zlib     # zlib 压缩的单一保真 IR 字典（保留同批次对象间 memo 共享引用、raw_key、原始 IR 值与 _changed 时间戳）
└── mcal_detached.json  # （可选）被剔除的 db.mcal 自定义日程
```

#### 2. 必须遵循的 5 项安全防御策略（避免“时间倒流”与存档损坏）
1. **三层恢复分级（`restore_tier`），严禁一刀切全量回写**：
   - `recommended`（**默认勾选恢复**）：L1 模组顶层进度变量、L3 数据库条目（话题/小游戏/服发/配饰/背景）、L5 被清前的原生事件 `conditional`、MCAL 自定义日程。
   - `optional_state`（**默认不勾选，需用户显式确认**）：L4 当时穿着的服发/自定义房间/界面语言、`_mas_submod_version_data` 旧版本号（避免覆盖玩家新装扮或干扰新版模组升级逻辑）。
   - `ephemeral`（**默认禁用并折叠提示**）：`event_list` 悬空队列、`current_monikatopic`、`_mas_filereacts_sprite_gifts` 半截未拆礼物队列，防止将数月前的半截状态塞回当前对话流导致卡死或报错。
2. **硬性保护最新原生进度**：重新注入时强制跳过 `protected_keys`（`_mas_affection_*`、`sessions`、`playername`、生日等），绝不覆盖玩家在纯净期积累的新好感度与会话记录。
3. **单一根 IR 打包保留共享引用**：同次清洗剔除的所有条目统一序列化在同一根 IR 字典中，维持内部对象共享引用与 `Py2Bytes`/`Py2Unicode`/`GlobalRef` 类型精度。
4. **`_changed` 时间戳同步刷新**：恢复顶层属性时同步写入 `persistent._changed[key] = time.time()`，确保 Ren'Py 持久化合并机制正确识别更新。
5. **明确 `Transform` 逆向边界**：
   - 增删/重置/重命名类操作支持通用自动暂存与按策略恢复；
   - 跨改版的自定义 Python `Transform` 插件无法自动求逆，仅保存变更前原始快照，复杂逆向由对应反向 Transform 插件处理。

#### 3. 工程模块拆分
- **新增核心模块 `puremem/stash.py`**（约 300 行）：
  - `capture_before_apply(state, changed_dict, finding)`：在 `cleaner.py` 执行修改前精确捕获原始值与 `restore_tier`；
  - `save_stash_package()` / `inspect_stash_package()`：打包与只读秒级预览（仅读 `manifest.json`）；
  - `restore_from_stash(persistent_path, stash_path, output_path, options)`：支持 `keep-target`（默认，仅补缺失项）与 `overwrite`（覆写已选项）两种冲突策略，字典数据库按 key 增量合并，L5 `conditional` 仅在目标事件存在且当前为 `None` 时恢复（保留最新进度字段）。
- **薄钩子接入 `puremem/cleaner.py`**：`CleanOptions` 新增 `stash_output_path`，在 `_apply_finding` 前触发捕获。
- **三端入口**：
  - **CLI**：
    - `puremem clean ... --stash out/detached.pmpatch`
    - `puremem stash-inspect out/detached.pmpatch`
    - `puremem restore <latest_persistent> --from out/detached.pmpatch -o <out> [--mcal ... --mcal-out ...] [--group <模组名>] [--id <条目ID>] [--include-state] [--conflict keep-target|overwrite] [--dry-run]`
  - **TUI**：使用 Textual `TabbedContent` 增加 `Restore` 标签页，沿用 `Space` / `G` 按条/按组勾选操作。
  - **GUI（延续普通玩家白话风格）**：
    - 升级为双页签：**「净化与迁移记忆」** | **「恢复之前清理的数据」**；
    - 净化页默认勾选「自动备份本次清理掉的模组数据（.pmpatch，方便以后装回模组时一键找回）」；
    - 恢复页支持选择「当前最新记忆文件」+「`.pmpatch` 备份包」→ 按模组勾选要找回的进度（自动区分安全进度项与瞬态/外观项）→ 一键合并导出。

#### 4. 第四版本验收闭环
- **自动化测试（`tests/test_stash.py`）**：
  - 覆盖「重度污染（含 L2 外部类对象）→ 净化产出 `.pmpatch` → 模拟纯净期推进好感与新事件 → 选择性恢复单个模组」，验证最新好感/进度零覆盖、选中模组数据 100% 回归、瞬态队列默认不误恢复。
- **VMware 沙箱实机闭环**：
  - 多模组存档净化并生成 `.pmpatch` → 纯净沙箱运行推进好感度并回写 → 重装 `Extra Plus` 并从 `.pmpatch` 恢复其数据回最新存档 → 实机加载零报错且最新好感与旧模组进度同时完整保留。

---

## 下一阶段架构演进：引用完整性校验与工程拆分（v0.6.0 规划）

> 目标：将部分依赖人工白名单枚举的兼容性检查升级为**基于静态符号与引用图的完整性校验**，并拆解偏大的 UI 模块控制单文件复杂度。

### 1. 目标端符号索引（Profile Schema 扩展）
在 Target Profile JSON 中新增可选的 `symbols` 节（无该字段时平滑回退现有白名单逻辑）：
- `symbols.labels`：从 `.rpyc` AST `Label` 节点与 `.rpy` 提取的全量合法对话/事件入口。
- `symbols.store_globals`：从 `.rpyc` AST `Init` / `Python` / `Define` / `Default` 及 `class`/`def` 节点提取的合法 `store.*` 符号表。
- `symbols.builtin_modules`：按 `target_engine`（`renpy6_py2` / `renpy8_py3`）预置的 Ren'Py/Python 原生允许反序列化模块前缀。
- `symbols.resources`：从 `mod_assets/**/*.json` 与 `.rpyc` 注册语句提取的 `clothes` / `hair` / `acs` / `backgrounds` 资源 ID。

### 2. 引用完整性校验实现矩阵

| 校验对象 | 层级 | 校验算法 | 不通过时的处置策略 |
| :--- | :---: | :--- | :--- |
| **自定义类 / 函数对象** | L2 | Pickle IR `GLOBAL` / `callable_ref`：`store.*` 查 `symbols.store_globals`，其余查 `builtin_modules` | 剥离并暂存入 `.pmpatch`，防止反序列化崩溃 |
| **事件 / 对话入口** | L3 | 核对 `event_database` / `greeting_database` / `farewell_database` / `event_list` key ∈ `symbols.labels` | 剥离并暂存入 `.pmpatch`（`recommended`） |
| **条件表达式 (`conditional`)** | L5 | 用 `ast.parse(expr, mode="eval")` 提取所有自由变量/函数名，排除内置名后核对 `symbols.store_globals` | 原生事件 `conditional` 安全置 `None` 并暂存；提示缺失符号名（如 `mas_canShowisland`） |
| **当前穿戴与房间资源** | L4 | 核对当前服装/发型/配饰/背景是否存在于 `symbols.resources` | 安全回退为默认状态，原状态暂存 `.pmpatch` |
| **换装预设与精灵包交叉冲突** | L4+ | 检测到清理了 `Spritepacks` 且保留/允许了换装预设类 Submod | 在三端给出显式黄色预警，提醒补装精灵包或重存预设（不盲删未知字典） |
| **顶层孤立键 / 跨引擎与好感** | L1 / Compat | 维持现有 Profile 白名单（`strict`/`conservative`）+ `engine_compat.py` + `diagnostics.py` 只读校验 | 保持确定性语义转换与只读诊断底线 |

### 3. 模块改造与落地节奏
1. **Phase 1（优先，高性价比）**：在 `cleaner.py` 上线 `conditional` AST 未定义符号校验与换装/精灵包清理交叉预警；补充 `tests/test_integrity.py`。
2. **Phase 2（全量符号校验）**：扩展 `extractor.py` 解析 `.rpyc` 内嵌 `Python`/`Define`/`Default` 符号与 `profiles.py` `symbols` 合并，升级 L2 `GLOBAL` 与 L3 `labels` 校验并更新内置 Profile。
3. **Phase 3（现场索引与模块瘦身）**：三端接入 `--target-game-dir` 运行时实时符号索引（免预置 Profile 直用）；按页签与弹窗拆分 `gui.py`（控制单文件体量在舒适区）。
