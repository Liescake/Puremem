# puremem 模块化配置目录 (`profiles/`)

此目录支持热插拔自定义匹配模式与转换模块，无需修改软件代码。`puremem` 启动时会自动扫描此目录，同名 `id` 的模块会覆盖内置模块。

## 目录结构

- `targets/*.json` — **目标环境模板（Target Profile）**
  - 定义目标 MAS 版本或第三方改版的合法字段集合、正则模式、默认回退值，以及可选的声明式字段映射（`field_renames` / `value_maps`）。
  - 支持通过 `"extends": "mas-0.12.18"` 继承基础版本，仅填写增量差异（`*_add` / `*_remove` / `*_patterns`）。
  - 可用命令自动生成：`puremem extract-profile --mas-dir <游戏目录> --id <新ID> --extends mas-0.12.18 -o profiles/targets/<新ID>.json`

- `overlays/*.json` — **叠加保留层（Overlay Profile）**
  - 定义某个 Submod 或补丁的额外合法字段与保留规则，可叠加在任意 Target Profile 之上。

- `transforms/*.py` — **可选结构转换插件（Transform Hook）**
  - 仅在跨改版/跨大版本需要复杂结构转换时使用。
  - 在插件文件中定义 `transform(ir, mcal_data, context)` 函数，并在 Target JSON 的 `"transforms": ["模块名"]` 中声明即可生效。
