# 变更日志

本文件记录本项目的每次改动：日期、改动、原因、验证结果、遗留问题、下一步，供下一个 agent 接手时快速对齐。

## 2026-09-22 · 合并为单仓库

- **改动**：把 `song-knowledge-agent-skill`（Agent 工具链 + 文档）整体并入 `song-knowledge-agent-master`（识别引擎），合为自包含单仓库。
- **搬移**：`scripts/`、`references/`、`SKILL.md`、`CHANGELOG.md`、`README.md` 移入引擎根目录；引擎原 README 改名 `README.engine.md` 保留。
- **修复**：`scripts/selftest.py` 的沙箱目录落进「待复制项目」内部导致 `copytree` 无限递归，已在忽略清单补 `.selftest`。
- **文档同步**：SKILL.md / README.md 中「依赖 master / 兄弟目录」等残留表述改为「本仓库自包含」，铁律 #4 改为「不碰引擎源码」。
- **验证**：合并后 `doctor.py` 定位正确、`selftest.py` 52/52 全通过。

## 2026-09-22 · 八点改进闭环（分阶段）

### 背景

对项目的 8 点改进指令，经用户「全部是，分阶段汇报」确认后执行，共 7 个阶段。目标：路径相对化、打分标准改为 ratio、订单三列读取 + 时间段/BV 回填 + 多版本消歧、文档精简、指标回路（stats/backtest）、真实数据基准（benchmark）、收尾验证。

### 改动清单（按阶段）

**Stage 1 · 路径相对化**
- `scripts/*.py`：所有路径改为相对 skill 目录定位，不写死盘符；统一 `sys.path.insert` + `bootstrap()`。

**Stage 2 · 打分标准 → ratio**
- 用字符串相似度 ratio 替代旧打分标准；决策分带 `HIGH_CONFIDENCE=0.90`、`REVIEW_FLOOR=0.60`（`_common.py` 内，与项目 `config.py` 的解耦副本）。

**Stage 3 · 订单三列读取 + 时间段/BV 回填 + 多版本消歧**
- `scripts/_common.py`：新增 `read_order_rows`（三列读取、列名识别 + 位置回落）、`group_songs_by_clean`、`pick_version`（同名多版本消歧）、`find_name_column` / `_find_time_column` / `_find_bv_column`、`_normalize_cell_text` / `_normalize_bv`。
- `scripts/table.py`：改为三列读取；时间段「订单优先，空则库内」；同名多版本按订单 BV 消歧；`处理结果` 新增「待用户确认版本」；统计补 `ambiguous_versions`。

**Stage 4 · 文档精简**
- 删除：`CLAUDE.md.disabled`、`references/workflow.md`、`references/agent-recognition.md`、`references/cli-and-config.md`。
- 保留：`SKILL.md`、`references/data-contract.md`、`references/troubleshooting.md`；修正其中硬编码路径、三列读取、铁律 5（订单文件为合法来源）。

**Stage 5 · 指标回路**
- `scripts/stats.py`：新增 `quality`（真值口径别名覆盖率、BV/时间段留空率——修正项目自带 `alias_coverage` 可 >100 的误导）、`manual_vs_auto`（自动/人工/未知聚合 + 别名来源分布）。
- `scripts/backtest.py`（新建）：历史自动命中率曲线 + 别名累计增长 + 趋势判断（improving/flat/declining，阈值 5pp）。

**Stage 6 · 真实数据基准**
- `scripts/benchmark.py`（新建）：回放第 1 层（清洗 → 精确命中 → 回填 BV/时间段）对照 `cut/data` 的 golden 产物，输出 recall / BV 一致性 / 时间一致性；`--data-dir` / `--library` / `--only`。
- `scripts/doctor.py`：补 `argparse`，`--help` 正常。
- 实测（5 订单 → golden 全配对，曲库 387）：recall **74.4%**、BV 一致性 **99.6%**、时间一致性 **94.0%**。
- **修复基准对齐 bug**：`五猛男` 等 golden 是「重命名/去重/补别名」后的产物，行号不与订单一一对应；由按行号对齐改为**按清洗后曲名对齐**（五猛男 BV 一致性由虚报的 76/81 修正为 83/83）。同时补上无表头订单的 col0 / col1 / col2 位置回落，3 个无表头订单不再被跳过。

**Stage 7 · 收尾验证 + 文档同步**
- `scripts/selftest.py`：断言补到 **52 项**。
- `SKILL.md`：工具清单补 `backtest.py`、`benchmark.py`；第 5 步补飞轮趋势验证；断言数 48→52。
- `references/troubleshooting.md`：断言数 48→52。
- `SKILL.md` + `references/data-contract.md`：写入「列名/列号不一致的订单先转标准三列」约定。
- 删除 `scripts/__pycache__/`（陈旧字节码缓存，`dont_write_bytecode` 已阻止新增）。

### 验证结果

- `scripts/selftest.py`：**52/52 断言通过、0 失败**（隔离副本、全程不触网）。
- 四个 CLI `doctor / stats / backtest / benchmark` 的 `--help` 均正常。
- 基准实测：recall 74.4% / BV 99.6% / 时间 94.0%（数据见上文 Stage 6）。

### 遗留问题

1. **Google 表单多列订单**（如「想要投稿的曲名（必填）/ 想要投稿的片段（必填）/ 来源视频BV号」）不在列名候选内，`table.py` 不会自动识别，需**先转成标准三列「曲名 / BV号 / 时间段」**（已写入文档约定，不做自动识别）。
2. **硬编码 API Key**：`D:\随舞\脚本\cut\data\data_match.py:12` 存在 `sk-...`；用户判定该文件属半废弃项目，**不处理**。如日后复用或共享该目录，请先吊销该 Key。

### 下一步（可选）

- 补一份 README / 交接说明（工具链速查 + 首次建库步骤），降低下个 agent 的上手成本。
