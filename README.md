# 随舞曲库识别 Agent

> 让 LLM Agent 自动维护二次元随舞 / MAD 曲库的识别系统：把非标准订单曲名自动匹配到标准曲库、回填 BV号/时间段，并通过「别名飞轮」让系统越用越准。

本仓库自包含两部分：**识别引擎**（`src/` + `config.py` + `main.py`）与
**Agent 工具链**（`scripts/` + `SKILL.md`，面向 Claude Code / DSH 等 agent），补齐人机协同、写回归档、指标观测等闭环能力。
本工具完全开源免费，如果你是通过付费渠道获得到此工具的，请窒息。

## 它能做什么

- **订单 → 对照表**：读订单 xlsx（`曲名 / BV号 / 时间段` 三列，列名识别 + 位置回落），生成「原名 / 清洗后」对照表。
- **本地确定性识别**：别名表 → 精确匹配 → 大小写不敏感，命中即定，零 API 调用。
- **Agent 联网查证**：未命中项由 agent 拿本地相似度候选，必要时联网，交用户确认。
- **写回归档**：把「原始 + 清洗后」双形态别名写入 SQLite，下一批自动命中（别名飞轮）。
- **指标回路**：`stats` / `backtest` / `benchmark` 三件套，量化识别效果与飞轮趋势。

## 核心设计

| 概念 | 说明 |
|---|---|
| 三层识别 | ① 本地确定性（工具）→ ② Agent 判断（模型 + 联网）→ ③ 项目 API 兜底（默认关闭，成本可控） |
| 别名飞轮 | 每次人工确认自动沉淀别名，同类输入下次自动命中——把一次性劳动变成复利资产 |
| 诚实溯源 | BV号/时间段只来自曲库、订单或用户确认（`bv_source`: library / user / web-confirmed），宁留空不编造 |
| 同名多版本消歧 | 同一曲名多个 BV 版本时，用订单 BV 定位；没给/给错 → 标歧义交人工，不静默选版 |
| 纯 CLI + JSON | 15 个工具 stdout 纯 JSON，任何有 shell 的 agent 可直接调用；52 项隔离自测，全程不触网 |

## 目录结构

```
song-knowledge-agent/
├── SKILL.md                  # 入口：完整工作流 + 铁律 + 工具映射（agent 读它即可干活）
├── README.md                 # 本文件（概览）
├── README.engine.md          # 引擎原始 README（v2.0 定位与 src 分层说明）
├── CHANGELOG.md              # 变更日志（历史改动、验证结果、遗留问题）
├── config.py                 # 全局配置（环境变量 + 阈值 + 路径）
├── main.py                   # 引擎 CLI 入口（v1+v2 菜单；agent 不要运行，见铁律 2）
├── requirements.txt          # Python 依赖
├── src/                      # 识别引擎（agent / tools / memory / storage / eval / clip）
├── data/                     # 运行时数据（db / match_output / raw）
├── scripts/                  # 15 个纯 CLI 工具（纯 JSON 输出，agent 入口）
│   ├── _common.py            # 公共支撑：定位项目、JSON 协议、清洗、相似度、订单读取
│   ├── doctor.py             # 环境/曲库/能力自检
│   ├── migrate.py            # 首次建库（Excel → SQLite）
│   ├── build_db.py           # 从 data/raw 构建 master.xlsx + 双写 SQLite
│   ├── table.py              # 入口：对照表 + 本地匹配 + 待联网清单
│   ├── queue.py              # 跨会话聚合 / 单条查询
│   ├── archive.py            # 写回归档（别名自动派生 + 留痕）
│   ├── onboard_apply.py      # 用户口述元数据直接入库
│   ├── review_apply.py       # 处理 pending 决策
│   ├── match.py              # 项目原生格式产物 + 写 match_sessions
│   ├── stats.py              # 曲库/别名/审核统计 + 数据质量口径
│   ├── backtest.py           # 历史自动命中率曲线（飞轮趋势）
│   ├── benchmark.py          # 真实数据基准（recall / BV / 时间一致性）
│   └── selftest.py           # 52 项断言，隔离副本、全程不触网
└── references/
    ├── data-contract.md      # 输入/输出/清洗/写回契约
    └── troubleshooting.md    # 症状 → 处置
```

## 快速开始

### 前置

- Python 3.9+（开发用 3.13），Windows 上务必用 **`py -3`**（PATH 上的 `python` 是存根，会静默 exit 1）。
- 依赖见 `requirements.txt`；本地确定性流程只需 `pandas` + `openpyxl`。

### 路径定位（脚本如何找到项目根目录）

脚本运行时按以下顺序定位项目根目录（以 `config.py` + `src/agent/base_agent.py` 为特征）：

1. 环境变量 `SONG_AGENT_HOME`（显式覆盖，换机器/换布局时用）；
2. 从 `scripts/` 自身逐级向上、以及当前工作目录逐级向上（默认：脚本在本仓库内，向上即到仓库根）。

**换位置/换机器无需改任何路径**；只有脚本被移到仓库外等特殊布局，才用 `SONG_AGENT_HOME` 显式指定。

### 三步跑通

```powershell
# 1) 自检（确认环境、曲库、能力面）
py -3 scripts/doctor.py

# 2) 端到端自测（52 项断言，隔离副本、全程不触网）
py -3 scripts/selftest.py

# 3) 跑一份订单（对照表 + 本地匹配）
py -3 scripts/table.py --file "data/raw/9.29.xlsx"
```

### 标准工作流

```
table.py（对照表 + 本地匹配）
   └─ 未命中项 → queue.py（聚合/单条查询，给候选 + 建议查询词）
        └─ agent 联网查证 → 交用户确认
             └─ archive.py（写回：别名自动派生 + 留痕）
                  └─ match.py / table.py 重跑验证自动命中率上升
                        └─ stats.py / backtest.py 观测飞轮趋势
```

## 效果数据（真实数据基准）

`benchmark.py` 回放第 1 层对照人工产物（5 份订单、387 首曲库）：

| 指标 | 值 |
|---|---|
| 本地确定性命中率（recall） | **74.4%** |
| BV号回填一致性 | **99.6%** |
| 时间段回填一致性 | **94.0%** |
| 别名飞轮（二次匹配自动命中率） | **60% → 100%** |
| 隔离自测 | **52 项断言全通过** |

## 文档

- **`SKILL.md`** —— 入口，任何 agent 读它即可干活（工作流 / 铁律 / 工具映射 / 分层读取指引）。
- **`references/data-contract.md`** —— 数据契约（列名口径、清洗规则、写回字段）。
- **`references/troubleshooting.md`** —— 排错。
- **`CHANGELOG.md`** —— 变更历史与遗留问题。

## 铁律（务必遵守）

1. 用对解释器：Windows → `py -3`；macOS/Linux → `python3`。
2. **不要运行 `python main.py`**（交互式菜单会阻塞，且强制要求 API Key）。
3. 只信工具返回的 JSON（stdout 是纯 JSON）。
4. **不碰引擎源码**：`src/` 与 `config.py` 只读，不改源码、不改库结构。
5. **绝不编造 BV号 / 时间段**：只能来自曲库、订单、用户确认，或联网搜到且已向用户复述确认。

## License

本项目遵循根目录 `LICENSE` 的许可条款。
