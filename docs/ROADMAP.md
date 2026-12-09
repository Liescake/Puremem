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

## 当前阶段（前置里程碑）：对齐 DCCwiki 的跨版本与跨平台兼容性测试路线

> 参考基准：[MAS百科 - DCCwiki](https://wiki.monika.love/index.php?title=MAS%E7%99%BE%E7%A7%91)（按 PC 官方/汉化版及移动端五大分支：`KNE 版`、`P 版(旧)`、`R8 测试版(旧)`、`新规范移动版(早期)`、`新规范移动版(CN901300)` 划分）。
>
> 测试重心说明：相同纯净版本下孤立子模组键差集具备一定直接容忍度，因此本路线聚焦于**跨引擎（Py2 ↔ Py3）**、**跨好感代际（v1 ↔ v2）**、**跨主版本降级**及**预置模组整合包与纯净版互转**等硬性兼容断层。

- **实机验证环境**：Android SDK / `adb` / `apktool`、Android 15 模拟器与 Windows 沙箱环境。

### 测试路线矩阵（对齐 Wiki 分支）

#### 阶段 A：跨引擎路线（Ren'Py 6.99/7 Py2 ↔ Ren'Py 8 Py3）
| 编号 / 优先级 | 转换方向（源 → 目标） | Wiki 原生兼容现状 | 进展与核心策略 |
| :---: | :--- | :--- | :--- |
| **P0 / CT-01** | **新规范移动版(早期 `0.13.0`) → PC `0.12.18/0.12.20`** | 🔴 需补丁且存在引擎断层（裸导归零） | ✅ **已实机突破**：通过 `engine_compat.py` 逆向转译（`renpy.revertable.* → renpy.python.*`、`_codecs` 解包、属性键转字节、`_preferences v48→v18`）+ `mas-0.12.20` 清洗实现零报错回迁 |
| **P0 / CT-02** | **PC `0.12.18/0.12.20` → 新规范移动版(早期 `0.13.0`)** | 🟡 需补丁且存在不确定 bug | ✅ **已实机通过**：内置 `mas-mobile-0.13.0`（APK 提取），区分 Py2 文本/二进制载荷并完成 `renpy6_py2 → renpy8_py3` 转译 |
| **P1 / CT-04B** | **新规范移动版(早期 `0.13.0`) ↔ P版(旧) `2.2.5a3`** | 🔴/🟡 跨引擎 + 预置模组差异 | ✅ **双向已实机闭环**：`0.13.0 → 2.2.5a3` 与 `2.2.5a3 → 0.13.0`（剥离 736 项预置 Submod 至 `.pmpatch`、无损加载 `369.25` 好感并验证逆向重挂载 721 项）均已通过 |
| **P1** | **新规范移动版(二代 `CN901300`) ↔ PC / 早期 `0.13.0`** | ⚪ 尚未正式投用（同属 Ren'Py 8） | ⏳ **待正式投用**：投用后通过 `extract-profile --apk` 提取 `mas-mobile-cn901300`（继承 `mas-mobile-0.13.0`）并实机验证 |

#### 阶段 B：跨好感代际路线（`0.12.8` 分水岭：Affection v1 ↔ v2）
| 编号 / 优先级 | 转换方向（源 → 目标） | Wiki 原生兼容现状 | 进展与核心策略 |
| :---: | :--- | :--- | :--- |
| **P0 / CT-04A** | **新规范移动版 `0.13.0` → KNE 版 `CN801250`** | 🔴 跨引擎 + 好感 v2→v1 断层 | ✅ **已实机突破**：内置 `mas-mobile-cn801250` + 自动 `Affection v2 → v1` 降级，精准恢复好感并零报错回写 |
| **P1 / CT-04C** | **KNE 版 `CN801250` → PC `0.12.20` / 移动版 `0.13.0`** | 🟡 跨代升级（含历史 v2 残留冲突风险） | ✅ **双端已实机通过**：PC `0.12.20` 沙箱与移动版 `0.13.0` 模拟器均零报错零偏差完成 v1→v2 迁移并回写 `0 findings` |

#### 阶段 C：Wiki 基准锚点与跨主版本降级路线（Py2 同侧）
| 优先级 | 转换方向（源 → 目标） | Wiki 兼容说明与风险 | 攻关策略 |
| :---: | :--- | :--- | :--- |
| **P1 / CT-06** | **P 版 `2.2.5a3` ↔ PC `0.12.15 / 0.12.20`** | Wiki 标注 P 版与 `0.12.15` 互相兼容，P 版另含预置模组 | P 版来源 Profile `mas-mobile-p2.2.5a3` 和 PC 目标 Profile `mas-0.12.20` 均已启用。修复后重测 `0.12.20` 先读到源 v2 好感，后因主载荷与最近备份不一致回退；`0.12.15` 也有同类回退。反向迁移待验。详见 [TEST_REPORT.md](TEST_REPORT.md)。 |
| **P2 / CT-07** | **PC `0.12.20` / P 版 `2.2.5` → PC `0.12.15 / 0.12.10`** | 降级可能引用高版本字段与事件 | PC `0.12.20 → 0.12.10` 样本已启动并回写，好感从 `369.047693494` 回退到备份 `367.430480771`。P 版 → PC `0.12.15` 的结果见 CT-06。 |
| **P2** | **P版(旧) `2.2.4` ↔ PC `0.12.10 (CN0012A0)`** | Wiki 标注两者性质相似、互相兼容 | ⏳ 按需纳入基准对比验证 |

#### 阶段 D：未来演进与异常分支兜底
| 优先级 | 目标方向 | 说明与策略 |
| :---: | :--- | :--- |
| **P1** | **新规范移动版 (`0.13.0` / `CN901300`) ↔ 官方 PC `0.13`（开发中）** | ⏳ 待官方 PC `0.13` 发布后解包比对字段与 Pickle 协议，建立双向 Target Profile |
| **P3 / CT-08** | **R8 测试版(旧) `2.0.1_r8` → 稳定版（抢救性迁移）** | 使用构造的 Protocol 4 样本与目标 `mas-0.12.20` 验证保守转换后可启动和回写，好感回退至备份。真实 R8 存档待验，本路线没有独立的 R8 目标 Profile。CT-06、CT-07、CT-08 的回退记录提示备份不一致校验值得跨来源调查，当前样本不能用于估计普遍发生率。详见 [TEST_REPORT.md](TEST_REPORT.md)。 |

### 底层技术准备（跨 Py2/Py3 & 跨 Ren'Py 6/7/8 转译）
1. ✅ 已扩展 `puremem/pickle_ir.py`：在保持 Protocol 2 100% 无损编码的基础上，已支持 **Protocol 0–5 全协议无执行解码**（`PROTO 3/4/5`、`SHORT_BINUNICODE`、`BINUNICODE8`、`SHORT_BINBYTES`、`BINBYTES`、`BINBYTES8`、`MEMOIZE`、`STACK_GLOBAL`、`EMPTY_SET`、`ADDITEMS`、`FROZENSET`、`NEWOBJ_EX`、`FRAME`）。
2. 在 Profile 层维护 `target_engine` 元数据（`renpy6_py2` / `renpy8_py3`）与 `mas_version` 分水岭，统一调度：
   - 命名空间双向映射（`renpy.python.Revertable*` ↔ `renpy.revertable.Revertable*`）
   - 字符串/字节串与 `datetime` 构造载荷的 Py2 ↔ Py3 精确转译
   - `Affection v1 ↔ v2`（`0.12.8` 分水岭）双向同步与降级
   - `_preferences` 版本对齐与 `version_number` 规范化

---

- **v0.5.0 — `.pmpatch` 可逆剥离暂存、跨引擎转译与现代化双页签 GUI（第四阶段，已完成）**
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
