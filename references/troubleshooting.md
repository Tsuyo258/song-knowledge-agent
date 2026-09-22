# 排错：症状 → 处置

## 先做这两件事

> 命令里的 `scripts/` 指**本技能目录**下的 `scripts/`（绝对路径见 SKILL.md 的「调用约定」）；
> Windows 用 `py -3`，macOS/Linux 用 `python3`。

```powershell
py -3 <skill目录>\scripts\doctor.py      # 环境/曲库/能力自检
py -3 <skill目录>\scripts\selftest.py    # 端到端自测（隔离副本、52 项断言、全程不触网）
```

`selftest.py` 通过 = 底层链路健康，问题只在数据或用户输入上；
`selftest.py` 失败 = 环境问题（Python、依赖、权限），先修环境。

## 症状对照表

| 症状 | 真实原因 | 处置 |
|---|---|---|
| `python ...` 立即 exit 1、什么也不输出 | PATH 上的 `python` 是 WindowsApps 存根 | 用 `py -3` |
| 运行 `main.py` 卡住不动 | 交互式菜单在等 stdin | 不要运行 main.py，改用工具链 |
| 运行 `main.py` 立刻打印「❌ 未设置 DEEPSEEK_API_KEY」并退出 | `main.py:351` 的 `Config.validate()` 硬门槛，本地菜单也被挡 | 同上；工具链无需 Key |
| `table.py` 报「数据库尚未初始化」 | `data/db/songs.db` 不存在 | 先 `scripts/migrate.py`（需 `master.xlsx`）或 `scripts/build_db.py` |
| `table.py` 的 `unmatched` 很多 | **正常**：第 1 层只管确定性命中，剩下的交给模型判断 | 按 `next_action` 分流：本地高相似→问用户；无候选→用**原名**联网搜 |
| 明明库里就有这首歌却判了 `not_found` | 项目自带 `search_fuzzy` 只做 `LIKE '%清洗名%'` 字面子串匹配 | 看 `candidates`（复合打分能排出来）；确认后 `archive.py` 补别名 |
| 以为「没有候选」就是「库里没有」 | 候选为空只说明字面不连续 | 用 `queue.py --query "<写法>"` 复核；仍为空再联网/问用户 |
| `match.py` 返回 `ok=false`「返回空结果」 | `BaseAgent.run`（`base_agent.py:75-84`）吞异常；默认已短路 API，剩两种原因：曲库为空、订单第一列全空 | `scripts/doctor.py` 自检 + 确认列内容 |
| 别名覆盖率恒为 0、`alias_learned=false` | **原项目缺陷**：`aliases` 的外键指向 `songs` 的非唯一列，`PRAGMA foreign_keys=ON` 下 INSERT 报 `foreign key mismatch`，被 `alias_memory.py:53-55` 静默吞掉 | 用本技能脚本写入（它们在写入前 `PRAGMA foreign_keys=OFF` 并回查验证）。**不要**直接用原项目的 `learn_alias` |
| `onboard_apply.py` 里某条 `alias_skipped` | 目标标准曲名不在 `songs` 表里，学别名会造出悬空映射 | 先把该曲入库（同一次草稿里放一条 `name` 条目），或确认后可加 `--learn-alias-anyway` |
| `onboard_apply.py` 某条 `alias_conflicts` 非空 | 该别名已被别的曲目占用（`aliases.alias` 有 UNIQUE） | 让用户裁决归属；确认覆盖需 `--allow-dup-alias`（否则该别名被自动剔除） |
| `review_apply.py` 报 `decision=edited 必须提供 corrected_name` | `edited` 语义就是"给出正确曲名" | 补 `corrected_name`；只是接受建议请用 `approved` |
| 用 v1 匹配时 `TypeError: 'int' object is not subscriptable` | `matcher.py:73` 的 `name[:2]` 遇到非字符串（第 1 列混了数字/日期） | 清洗输入 xlsx 第 1 列为纯文本，或改用 v2 |
| `build_db.py` 报 `KeyError: '曲名'` | `merger.merge` 按列名索引 master.xlsx | master.xlsx 必须有 `曲名`/`BV号`/`时间段` 列 |
| 构建后 `time_period` 全空 | `builder.sync_to_sqlite` 把 `time_period` 写死为空串（`builder.py:56-58`，原项目行为） | 要保留时间段请用 `migrate.py` 走迁移路径 |
| 菜单 9 / 一键流水线崩溃 | `clip_bridge.py:227` 错误 import（`choose_match_file` 在 `main.py:48`，不在 `src.matcher`） | 不要用；剪辑不属于本技能范围 |
| 审计日志里的软失败 | 项目大量 `except: pass`（`audit_logger.py:49`、`base_tool.py:67`、`builder.py:66`、`song_matching_agent.py:471`） | 依赖脚本返回的结构化字段（`ok`/`alias_learned`/`verified_aliases`）判断成败，不要只看退出码 |
| 脚本 stdout 里有非 JSON 行 | 你调用的是原项目函数而不是本技能脚本 | 本技能脚本的 stdout 是纯 JSON，项目自身的 print 已被引到 stderr |

## 已知缺陷清单（原项目，不要"顺手修"）

若用户要求修复原项目，先说明影响面并征得同意；本技能默认**不改动源码**。

1. **`aliases` 非法外键** → 别名学习静默失效（见上）。
2. **`clip_bridge.py:227` 错误 import** → 菜单 9 必然崩溃。
3. **`BaseAgent.run` 吞掉一切异常**（`base_agent.py:75-84`）→ 失败表现为空 dict，无 Traceback。
4. **`migration.py:70` 硬编码 `doubt_all.xlsx`** → 实际产物是 `doubt_{base}.xlsx` / `doubt_review_{base}.xlsx`，历史审核几乎永远迁移不进来（`reviews` 迁移数恒 0）。
5. **`src/eval/tracker.py` 无人调用** → `eval_metrics` 永远空表；`view_stats` 的 docstring 声称有评测指标，实际没有。
6. **`human_decision` 口径不一致**：`onboarding_agent.py:250` 写的是 `human_approved`/`human_edited`，`metrics.py:38` 只认 `approved`/`edited` → 统计漏计。
7. **`main.py:181`** 会把 `skipped` 也写进 `reviews`，而 `get_stats` 的默认字典没有该键 → 统计里凭空多一个键。
8. **`merge()` 无容错**（`merger.py:10,15`）：列名不符直接 `KeyError`；`pd.concat` 列不齐静默产生 NaN。
9. **`build()` 覆盖写 master.xlsx** 不可逆；`versioning.backup` 只拷贝、不校验、不轮转、无上限。
10. **`Database` 单例 + `check_same_thread=True`**：多线程使用会 `ProgrammingError`；无 `rollback`、无 `delete`。
11. **片头缺失时剪辑必然失败而非降级**（`clip_bridge.py:177-180` 打印"将不使用片头继续"，但 `:191/198` 仍把空路径传下去 → 引擎立即 `return False`）。
12. **审计日志无脱敏、永不清理**（`AUDIT_RETENTION_DAYS` 无使用点），`input_data/output_data` 全量存原始订单曲名。

## 识别环节的坑（第 2 层）

| 症状 | 真实原因 | 处置 |
|---|---|---|
| 用户写法去噪后与库里名只差标点/空格，却仍报 unknown | 清洗会删掉空格与标点，但别名查询是**字面量**匹配（`alias_memory.py:88`），而 `match` 查的是**清洗后**串（`song_matching_agent.py:168`） | 用 `archive.py` 归档（它会**自动**派生原始形态 + 清洗形态）；不要手写 alias 列表 |
| 别名写了但下次还是 unknown | 只学了原始形态，没学清洗形态——`queue.py --query` 会给出 `alias_form_mismatch: true` | 重新归档一次即可补齐；`queue` 的 `local_resolution`（清洗形态）与 `raw_resolution`（原始形态）不一致就是这个信号 |
| `archive.py` 返回 `alias_conflicts` 非空 | 该别名已被别的曲目占用（`aliases.alias` 有 UNIQUE） | 让用户裁决归属；确认覆盖需 `--allow-dup-alias`，否则该别名被自动剔除并在 `alias_warning` 里列出 |
| `archive.py` 拒绝写入并警告「confirmed 但 songs 里没有」 | `confirmed` 表示"库里已有"，但曲目不存在，继续写只会造出悬空别名 | 改用 `decision=new_song` 重新归档 |
| 归档后重跑 match 仍未命中 | 检查 `verified_aliases`：可能标准名写错、或别名被冲突剔除 | 用 `py -3 scripts/queue.py --query "<原写法>"` 看 `local_resolution.source` 是否为 `alias` |
| 联网查到的 BV号 要写进库吗 | `songs` 是长期知识，一条错 BV 会导致后续剪错视频并被别名命中反复放大 | 只在用户确认后可写，且 `bv_source` 标 `web-confirmed`；否则留空并把 `bv_source` 设 `none` |
| 联网查到多个版本（原曲/翻唱/remix）不知选哪个 | 不同版本 BV号 不同，属于**需要用户决策**的事 | 把版本差异讲清并列成选项，不要替用户定 |
| 想把 BV号 一次填对 | BV号 只能来自本地曲库记录或用户明确提供 | 库里已有该曲时直接采用候选里的 `bv_id`；否则留空 |
| 错误别名污染了后续匹配 | 别名一旦写入，之后所有 `source=alias` 的自动通过都依赖它 | 用 `scripts/stats.py` 复核 `alias_coverage`；错的那条用 `py -3 -c` 直接 SQL 删除或改指向（写库前先备份 `songs.db`） |
| 疑似 agent 把相似当相同 | `score` 是启发式分数，不是事实 | 严格执行 SKILL.md「铁律 5」与提问确认流程；0.84 只是「很像」 |

## 可选的项目 API 兜底（默认关闭）

项目自带的 Deepseek 识别路径现在**只在显式加 `--use-project-ai` 时启用**，且需要 `DEEPSEEK_API_KEY`。
不加该参数时，`match.py` 会把 `agent.ai_client.match_song` 与 v1 的 `ask_ai` 短路成 `NOT_FOUND`，
因此**不经网络、不花额度、也不会踩那个把异常吞成空结果的分支**。

启用后要注意：

- 失败仍会被 `BaseAgent.run` 静默吞掉（返回空 dict），只能靠 `match.py` 的空结果检测发现。
- 它给不出「证据」，只有 `match`/`confidence`/`reason`；判断质量低于第 2 层的 agent。
- 需要人工审核的区间（0.60~0.85）才会重新出现。

## 无 API Key 时的可用范围（当前默认形态）

| 可用 | 不可用（且都不影响识别） |
|---|---|
| 第 1 层：`match.py`（别名 + 精确 + 大小写不敏感） | 第 3 层项目 API 兜底（`--use-project-ai`） |
| 第 2 层：`queue.py`（本地相似度排序候选 + 历史参考）+ agent 联网查证 | 项目的新曲特征推断 `extract_song_features`（原 onboarding 每首必调，已由 agent 直接问用户取代） |
| 写回：`onboard_apply` / `review_apply` | B站下载 `BiliDownloader`（与识别无关） |
| 管理：`doctor` / `stats` / `migrate` / `build_db` / `selftest` | — |
| 剪辑引擎（需本机 ffmpeg，不需网络） | — |

结论：**识别全链路完全不需要 API Key**。联网查证用的是 agent 自己的联网搜索工具，与项目无关。
