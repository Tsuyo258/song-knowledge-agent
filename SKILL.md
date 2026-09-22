---
name: song-knowledge-agent
description: 二次元随舞/MAD 曲目识别与曲库维护。用工具链把订单 xlsx 跑成闭环：table.py 生成「原名/清洗后」对照表并做本地精确匹配 → 工具搞不定的未命中项由模型联网查证 → 把候选（含库内 BV号/时间段）交用户选、允许手动改 → archive.py 归档「清洗后」形态的别名到 SQLite，下批自动命中。当用户提到随舞歌单、曲名匹配、订单识别、清洗对照表、未识别曲目、别名归档、BV号/时间段时使用。
whenToUse: 用户给出随舞订单 xlsx 要识别；要求整理/清洗曲名并生成对照表；要求把未识别的歌查出来并入曲库；要求提高下次自动识别率。
---

# 随舞曲目识别（工具驱动）

曲目识别与曲库维护。**确定性的事交给工具，需要判断的事你来**：
工具负责清洗、精确匹配、相似度排序、读写 xlsx/SQLite；
你负责联网查证、版本取舍、向用户确认。

## 调用约定（跨 agent 通用，先看这段）

- **工具目录**：本文件（`SKILL.md`）所在目录下的 `scripts/`。
  下面出现的 `scripts/<工具名>.py` 都指这里；**一律用相对路径调用，不写死盘符/绝对路径**。
- **解释器**：Windows 上用 **`py -3`**（PATH 上的 `python` 是 WindowsApps 存根，会静默 exit 1）；
  macOS / Linux 上用 `python3`。全程不依赖任何第三方服务，只需 `pandas` + `openpyxl` + 标准库。
- **工具名对应关系**（本文件用中性说法，各 agent 自行映射）：

  | 本文件说 | DSH | Claude Code |
  |---|---|---|
  | 提问工具（问用户） | `ask_user_question` | `AskUserQuestion` |
  | 联网搜索 | `web_search` | `WebSearch` / `WebFetch` |
  | 执行命令 | `pwsh` | `Bash` |

- **本文件本身就是完整入口**：任何 agent 直接读它就能干活（不需要 skill 机制）。
  若该 agent 有 skill/规则目录，把它放进去即可自动加载：
  DSH 用 `.dsh/skills/<name>/SKILL.md`，Claude Code 用 `.claude/skills/<name>/SKILL.md`
  （或项目根的 `CLAUDE.md`）。

## 阅读指引（省 token）

契约优先，按需读、别全读——工具行为已写在本文档与 `references/`，实现细节只在报错时看。

**必读（最小集）**
- `SKILL.md`（本文件）—— 完整入口，读完即可干活。
- `references/data-contract.md` —— 输入/输出/清洗/写回契约，列名与字段口径都在这里。

**出问题才读**
- `references/troubleshooting.md` —— 症状 → 处置。
- 报错对应的 `scripts/<工具>.py` —— 只读报错的那个，别顺带读别的。
- `config.py` —— 只在核对路径/阈值口径时。

**非必要不读（默认跳过，省 token）**
- `src/**` —— 引擎实现源码，量大；契约已由文档覆盖，只有 debug 引擎本身才读。
- `data/**` —— 运行时产物（xlsx / sqlite / 日志），大且与契约无关。
- `main.py` —— 交互式菜单入口（铁律 2 明确不运行），读它无益。
- `scripts/*.py` 的实现细节 —— 行为以文档为准，实现仅 debug 时按需定位。
- `CHANGELOG.md` —— 历史记录；新接手想快速了解背景可读，执行任务时非必需。
- `README.md` —— 面向人类/GitHub 的概览，内容与 SKILL.md 重复，agent 不必读。

## 架构：谁做什么

| 层 | 谁做 | 内容 |
|---|---|---|
| ① 本地确定性 | **工具**（`table.py` / `match.py`） | 别名表 → 精确 → 大小写不敏感；命中即定，无需判断 |
| ② 相似度候选 | **工具**（`table.py`） | 未命中项按本地相似度排序候选，带库内 `BV号`/`时间段`/命中原因 |
| ③ 工具搞不定的 | **你**（联网 + 判断） | 无高相似候选时用**原名**联网搜；版本/译名分歧由你讲清楚 |
| ④ 用户拍板 | **用户** | 选项里永远留「我来给曲名」——用户手动给的名字优先 |
| ⑤ 写回 | **工具**（`archive.py`） | 归档**清洗后**形态的别名（自动派生两种形态）+ 留痕 |

**别绕过工具手写 SQL**：`archive.py` 已经处理了别名两种形态、外键坑、回读验证与留痕，
手写会漏（尤其会漏掉"清洗后"那个真正生效的键）。

## 铁律

1. **用对解释器调工具**：Windows → `py -3`；macOS/Linux → `python3`。
   PATH 上的 `python`（Windows）是存根，直接调用会静默 exit 1。
2. **绝不运行 `python main.py`**：交互式菜单会阻塞等 stdin，且入口强制要求 API Key。
3. **只信工具返回的 JSON**（stdout 是纯 JSON；项目自身的 print 已被引到 stderr）。
4. **不碰引擎源码**：`src/` 与 `config.py` 只读，不改源码、不改库结构。
5. **绝不编造 `BV号` / `时间段`**：只能来自①本地曲库记录，②订单文件直接给出（时间段，
   以及用于多版本消歧的 BV号），③用户明确提供，④联网搜到**且已向用户复述确认**
   （此时 `bv_source` 记 `web-confirmed`）。
   不确定就留空——填错的 BV 会让你剪错视频，而且会被别名命中反复放大。
6. **用户选择即确认**：拿到答复直接归档，不要就同一件事再问一轮。
7. **不碰剪辑子系统**（菜单 8/9）；菜单 9 因 `clip_bridge.py` 的错误 import 必崩。
8. **路径自适应**：工具按 `SONG_AGENT_HOME` 环境变量 → 从 `scripts/` 逐级向上 → 当前目录逐级向上
   的顺序自动定位 `config.py`，**换位置/换机器无需改任何路径**；特殊布局才用 `SONG_AGENT_HOME` 显式指定。

## 标准流程

### 第 0 步 · 自检（每次都先做）

```powershell
# Windows（在 skill 目录下用相对路径）
py -3 scripts/doctor.py
```
```bash
# macOS / Linux
python3 scripts/doctor.py
```

看 `capabilities`、`db_exists`、`library_size`、`degradations`。曲库为空就先建库。
**下面各步的命令路径同此约定，为可读性省略前缀。**

### 第 1 步 · 建库（`songs.db` 不存在时）

```powershell
py -3 scripts/migrate.py          # data/db/master.xlsx → SQLite（首次必做）
```

没有 `master.xlsx` 时先用 `scripts/build_db.py` 从 `data/raw/` 构建（会覆盖写，`--dry-run` 可预览）。

### 第 2 步 · 出对照表（入口工具）

```powershell
py -3 scripts/table.py --file "data/raw/9.29.xlsx"
```

订单优先读三列：**曲名 / 时间段 / BV号**（按列名识别，找不到再按位置回落「曲名/BV号/时间段」）。
单列订单也能跑，只是时间段/BV 自动回落到曲库。

> **列名/列号不一致的订单（如 Google 表单导出的「想要投稿的曲名（必填）/ 想要投稿的片段（必填）/
> 来源视频BV号」等多列格式），先转成标准三列「曲名 / BV号 / 时间段」再喂给 `table.py`**。
> 不要依赖位置回落——列数 ≥3 且列名不在候选内时，位置回落会把「片段」列误当 BV 列、把 BV 列误当时间段列。

工具产出：

- `data/match_output/对照表_{订单名}.xlsx`：`序号 / 原名 / 清洗后 / 匹配状态 / 命中曲目 / BV号 / 时间段 / 别名清洗形态 / 本地候选(前3) / 处理结果 / 依据`
- stdout JSON：`matched` / `unmatched` / `needs_web_search` / `needs_user_confirm` / `ambiguous_versions`，
  以及 `items[]`（每个未命中项含 `candidates`、`past_reviews`、`suggested_web_queries`、`next_action`，
  及订单直接给的 `playlist_time` / `playlist_bv`——归档新曲时优先带回 `time_period`/`bv_id`）

命中行的回填规则：

- **时间段**：订单有值 → 用订单；订单空/无该列 → 用库内 `time_period`（`依据` 列会写明「来自订单/数据库」）。
- **BV号**：写库仍须用户确认；订单里的 BV号 只用于「同名多版本」消歧，不擅自写进曲库。
- **同名多版本**：同名多版（不同 BV号）时，订单 BV 命中某版 → 无歧义；没给/给错 →
  `处理结果` 标「待用户确认版本」（`ambiguous_versions` 计数），由你列出版本差异让用户选，**不要静默挑一个**。

**看 `next_action` 分类处理**（`items[]` 里的分流依据）：

| `next_action` | 含义 | 你要做的 |
|---|---|---|
| `待用户确认本地候选` | 本地有 ≥0.6 的相似候选 | 把候选做成选项交用户确认（选项里已带库内 BV号/时间段） |
| `待联网搜索（用原名）` | 本地无高相似候选 | **先联网搜**，再给选项——不要空手问"这是什么歌" |

`suggested_web_queries` 用 **`原名`**（不是清洗后）：清洗会删掉空格/连字符/括号，
`Daoko - 打上花火` → `daoko打上花火` 作为搜索词更差。**搜索一律用原名。**

### 第 3 步 · 联网查证 + 给选项（你来做）

查询词顺序（逐个试，命中即停）：原名 → 原名+歌名 / +B站 → 去噪声词（DJ版/抖音/混剪/随舞）→
换写法（日文原名/罗马字/中文译名/英文名）→ 加作品名限定。
同一 `cleaned` 形态只搜一次；多条输入指向同一首歌时合并搜索。

用提问工具呈现，格式：

```
原名：Daoko - 打上花火        清洗后：daoko打上花火
  A. 打上花火          来源：本地候选 0.84  库内：BV1xx411c7mD / 0:15-1:20   置信：高
  B. 打上花火 (Cover)  来源：联网                                    置信：低（可能是翻唱版）
  C. 都不对，我来给曲名   ← 用户手输，优先级最高
  D. 跳过
```

要点：

- **版本要讲清**：原曲/翻唱/remix 的 BV号 不同，不要替用户决定用哪版。
- **查不到就明说**，请用户给标准曲名，**不要猜**。
- 用户给的名字不在 `songs` 里 → 按新曲处理（`decision: new_song`）。
- 批量：同一首歌的多种写法、或都是"高置信"的项，可合并成一次多选。

### 第 4 步 · 归档（工具）

```powershell
# selections.json：[{"raw":"Daoko - 打上花火","name":"打上花火","decision":"confirmed",
#   "bv_id":"","time_period":"","evidence":"本地候选 0.84 + 联网核对","bv_source":"library",
#   "session_id":"20260101_120000"}]
py -3 scripts/archive.py --selections selections.json
```

`decision`：`confirmed`（库里已有，补别名）/ `new_song`（新曲，先后插曲目）/ `skip`。

工具会：① 别名**自动派生「原名」与「清洗后」两种形态**（不要手写 alias 列表）、
② 新曲时插入 `songs`（`source_file` 记 BV号 来源便于溯源）、
③ 在 `reviews` 留一条决策痕迹（之后 `queue.py` 的 `past_reviews` 会复用它）。

返回里逐条给 `verified_aliases` / `aliases_learned` / `mode` / `review_id` 与
`alias_conflicts`（别名被别的曲目占用）。**用户改主意**：把 `name` 改成新值重跑，会自动改指向。

### 第 5 步 · 验证飞轮

```powershell
py -3 scripts/table.py --file "data/raw/9.29.xlsx"   # 同一批订单，未命中应减少
py -3 scripts/match.py --file "data/raw/9.29.xlsx"   # 要项目原生产物时用
py -3 scripts/stats.py                               # 曲库/别名/审核统计
py -3 scripts/backtest.py                            # 历史自动命中率曲线（飞轮趋势 improving/flat/declining）
```

验收：同一批订单的 `unmatched` 下降、`匹配状态` 变成 `alias`、别名覆盖率上升。
没变化就查归档返回里的 `aliases_learned` / `verified_aliases`；长期趋势看 `backtest.py` 的 `trend`。

## 工具清单

所有工具都在 `<本文件所在目录>\scripts\` 下，均为纯 CLI（参数化、无交互、stdout 输出 JSON），
因此**任何有 shell 的 agent 都能直接调用**。

| 工具 | 何时用 | 写盘 |
|---|---|---|
| `scripts/doctor.py` | 每次先自检环境/曲库/能力面 | 只读 |
| `scripts/migrate.py` | 首次建库（Excel → SQLite） | 写 SQLite |
| `scripts/build_db.py` | 从 `data/raw/` 构建 master.xlsx + 双写 SQLite | 写 xlsx/日志/SQLite |
| `scripts/table.py` | **入口**：对照表 + 本地匹配 + 待联网清单 | 写对照表 xlsx |
| `scripts/queue.py` | 跨会话聚合 `--all`；单条查询 `--query "写法"`；带 `--status both` 时含待审核项 | 只读 |
| `scripts/archive.py` | **写回**：选完归档（别名自动派生 + 留痕） | 写 SQLite |
| `scripts/onboard_apply.py` | 用户直接口述元数据、不是来自对照表的场景 | 写 SQLite |
| `scripts/review_apply.py` | 处理 `reviews` 里的 pending 决策 | 写 SQLite |
| `scripts/match.py` | 要项目原生格式产物（`matched_auto_*` 等）+ 写 `match_sessions` | 写 xlsx/SQLite |
| `scripts/stats.py` | 曲库/别名/审核/会话统计与 5 维指标 | 只读 |
| `scripts/backtest.py` | 历史自动命中率曲线，验证别名飞轮趋势 | 只读 |
| `scripts/benchmark.py` | 真实数据基准：回放第 1 层对照 golden（recall / BV / 时间一致性） | 只读 |
| `scripts/selftest.py` | 证明链路健康（隔离副本、52 项断言、全程不触网） | 只写临时副本 |

## 别名机制（唯一容易致命的细节）

- 别名查询是**字面量**匹配：`alias_memory.py:88` → `WHERE LOWER(alias) = LOWER(?)`
- 而匹配链路传进去的是**清洗后**串：`song_matching_agent.py:168` → `alias_tool(query=clean)`
- 清洗规则：`src/cleaner.py` —— 只保留中文/假名/小写字母数字/`?`，删空格、全角标点、连字符

所以 **`clean(原名)` 才是让下批自动命中的那个键**。只归档原名形态 = 下批照样未命中。
`archive.py` 两种都写，你不用操心；但**别自己手写 SQL 归档**。

`queue.py --query "写法"` 会同时给 `local_resolution`（清洗形态，与 match 口径一致）和
`raw_resolution`（原始形态）；两者不一致（`alias_form_mismatch`）就说明只学了一半。

## 汇报

给出：订单总量、`matched` / `unmatched` 数量、你联网查证的结果与依据、产物路径
（对照表 + 项目原生 xlsx）、曲库与别名增量、留空的 `BV号`/`时间段` 清单（请用户补）、
以及下一批预计自动命中的数量。失败时给可执行修复动作（工具名 + 确切命令 + 缺什么）。
