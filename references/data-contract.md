# 数据契约

## 输入

### 订单文件（要识别的曲目）

- 位置：`data/raw/`（`config.py:24`），任意文件名，**只支持 `.xlsx`**（openpyxl；全项目没有 `read_csv`）。
- **本技能 `table.py` 读三列**：`曲名 / 时间段 / BV号`，按列名识别（找不到再按位置回落「曲名/BV号/时间段」）；
  单列订单也能跑，时间段/BV 自动回落曲库。
  - 曲名列候选：`曲名 / 清洗后曲名 / 待识别曲名 / name / song_name / 原始输入`
  - 时间段列候选：`时间段 / time_range / time_period / timeperiod / time`
  - BV 列候选：`bv号 / bv / bv_id / bvid / bv号(bv)`
  - **列名/列号不一致的订单（如 Google 表单导出的「想要投稿的曲名（必填）/ 想要投稿的片段（必填）/
    来源视频BV号」等多列格式）：先转成标准三列「曲名 / BV号 / 时间段」再交给 `table.py`**。
    不要依赖位置回落——列数 ≥3 且列名不在候选内时，位置回落会把「片段」列误当 BV 列、把 BV 列误当时间段列。
- **原项目 `matcher.py` / `song_matching_agent.py` 仍只读第 1 列**（`df.iloc[:,0].dropna()`），表头名无所谓；
  第 1 列必须是曲名文本，混入数字/日期会让 v1 崩（`matcher.py:73` 的 `name[:2]` 对非字符串抛 `TypeError`，且不在 try 内）。
- 输出文件名由 `订单文件名（去扩展名）` 决定，例如 `9.29.xlsx` → `matched_auto_9.29.xlsx`。

### 曲库文件（构建/迁移用）

- `data/db/master.xlsx`，必须含列名 **`曲名` / `BV号` / `时间段`**（`merger.py:6` 按列名索引，不符会 `KeyError`）。
- 从 `data/raw/` 构建时按**位置**读取前 3 列（`builder.py:16-18`）。

### 时间段格式

`^\d+:\d+(:\d+)?-\d+:\d+(:\d+)?$`（如 `0:15-1:20`）。空值或 `nan` 表示**全曲模式**。

## 曲名清洗契约

`src/cleaner.py:4-10`：

```python
name = str(name).lower()
pattern = r'[^\u4e00-\u9fff\u3040-\u309f\u30a0-\u30ffa-z0-9?]'
return re.sub(pattern, '', name)
```

只保留：中文、平假名、片假名、小写 a-z、0-9、`?`。
**会删掉**：空格、全角标点、括号、连字符、罗马字重音符号。

推论（写别名时必须考虑）：

- `告五人-爱人错过` → `告五人爱人错过`
- `打上花火（daoko）` → `打上花火daoko`
- `Daoko - 打上花火` → `daoko打上花火`（**与上一行不是同一个键**）

因为别名表既可能以「原始输入」为键、也可能以「清洗后」为键被查询，
**给同一首歌补别名时，两种写法都写上**（`onboard_apply.py` 的 `aliases` 数组里各放一条），
这样无论查询走哪条路都能命中。`queue.py --query "<写法>"` 可以帮你确认库里最像谁、以及现有候选。

## 输出产物

| 流程 | 路径（相对项目根） | 文件名 |
|---|---|---|
| **对照表（入口工具）** | `data/match_output/` | `对照表_{订单名}.xlsx`（11 列，见下） |
| v2 匹配 | `data/match_output/` | `matched_auto_{订单名}.xlsx`、`doubt_review_{订单名}.xlsx`、`unknown_{订单名}.xlsx`（各自为空则不生成） |
| v1 匹配 | `data/match_output/` | `matched_{订单名}.xlsx`、`doubt_{订单名}.xlsx` |
| 构建曲库 | `data/db/`, `data/db/history/`, `data/db/logs/` | `master.xlsx`（覆盖写）、`master_%Y%m%d_%H%M%S.xlsx` 备份、`log_%Y%m%d_%H%M%S.xlsx` 新增日志 |
| 数据库 | `data/db/` | `songs.db`（WAL 模式，伴生 `-wal`/`-shm`） |
| 审计 | SQLite `audit_log` 表 | 项目内没有文件日志系统，全部 print + DB |

### v2 结果文件的列

`原始输入`、`匹配曲名`、`置信度`、`来源`、`状态`、`推理理由`，命中时补 `BV号`、`时间段`。

### 未识别清单的列

`原始输入`、`匹配曲名`、`置信度`、`来源`、`状态`、`推理理由`
（`queue.py` 按 `原始输入` → `original` → `曲名` 顺序取曲名列，与 `onboarding_agent.py:54` 一致）。

## table.py 的输出契约（入口工具）

产物 `data/match_output/对照表_{订单名}.xlsx`，固定 11 列：

| 列 | 含义 |
|---|---|
| `序号` | 订单内序号 |
| `原名` | 订单「曲名」列的原始写法（已 `strip`） |
| `清洗后` | 按项目清洗规则处理后的字符串 |
| `匹配状态` | `alias` / `exact` / `exact_ci` / `not_found` |
| `命中曲目` | 标准曲名（空 = 未命中） |
| `BV号` | 库内记录；订单 BV 只用于多版本消歧，不擅自写库 |
| `时间段` | **订单优先**（订单有值用订单，否则用库内 `time_period`） |
| `别名清洗形态` | 归档时要写的那个键（= `清洗后`） |
| `本地候选(前3)` | `曲名(相似度)` 形式，给人工扫一眼 |
| `处理结果` | `已匹配` / `待用户确认版本` / `待用户确认本地候选` / `待联网搜索（用原名）` |
| `依据` | 判定理由；命中行含「时间段来自订单/数据库」，多版本行含候选版本清单 |

stdout JSON 关键字段：`matched` / `unmatched` / `needs_web_search` / `needs_user_confirm` /
`ambiguous_versions` / `by_status`，以及 `items[]`——**每个未命中项**含
`candidates`（含库内 `bv_id`/`time_period`/`score`/`reason`）、`past_reviews`、
`suggested_web_queries`（用**原名**构造）、`next_action`、`alias_form_mismatch`、
以及订单直接给的 `playlist_time` / `playlist_bv`。

`next_action` 是模型的分流依据（`items[]` 里只出现下面两种；`待用户确认版本` 只出现在对照表 `处理结果` 列）：

- `待用户确认本地候选`：`candidates[0].score >= 0.6` —— 直接把候选（含库内 BV号）给用户选
- `待联网搜索（用原名）`：无高相似候选 —— 模型先用 `suggested_web_queries` 联网搜，再给选项

## queue.py 的输出契约（跨会话聚合 / 单条查询）

```jsonc
{
  "library_size": 390,                 // 参与排序的曲目数
  "total": 2,                          // 队列条目数
  "with_local_high_similarity": 1,     // 首个候选 >= 0.6 的条数
  "need_web_lookup": 1,                // 建议联网的条数
  "items": [
    {
      "kind": "unknown",               // unknown | review
      "raw": "打上花火（daoko）",        // 用户原始写法
      "cleaned": "打上花火daoko",        // 项目清洗规则下的形态
      "occurrences": 3,                // 跨会话出现次数（--all 模式下有意义）
      "sessions": ["20260101_120000"],
      "local_resolution": {"canonical": null, "confidence": 0.0, "source": "not_found"},
      "candidates": [                   // 本地相似度排序，带库内真实字段
        {"name": "打上花火", "score": 0.84, "reason": "库里名「打上花火」被输入完整包含",
         "bv_id": "BV1xx411c7mD", "time_period": "0:15-1:20",
         "source_work": "", "style_tags": "", "bpm_range": ""}
      ],
      "past_reviews": [ /* 历史上相似输入的人工决策 */ ],
      "suggested_web_queries": ["打上花火（daoko）", "打上花火（daoko） 歌名", "…B站"],
      "verdict": "本地最像「打上花火」（0.84）——先向用户确认这一项。"
    }
  ],
  "write_back_contract": { "unknown → onboard_apply": [...], "review → review_apply": [...] },
  "decision_contract": { "approved": "…", "edited": "…", "rejected": "…", "skipped": "…" }
}
```

`verdict` 的三种形态直接对应行动：本地已确定 / 本地有高相似候选 / 需联网或问人。
`score` 是启发式分数，不是事实——最终必须由用户确认。

## archive.py 的输入契约（选完归档）

```jsonc
[
  {
    "raw": "打上花火（daoko）",     // 必填：用户原始写法（队列里的 raw）
    "name": "打上花火",             // 必填：最终确定的标准曲名
    "decision": "confirmed",        // confirmed（库里已有）| new_song（新曲）| skip
    "bv_id": "BV1xx411c7mD",       // 可空。只能来自本地曲库或用户；见 bv_source
    "time_period": "0:15-1:20",    // 可空
    "source_work": "打上花火",       // 可空：仅新曲时写入（工具不写这三列，脚本会补 update）
    "style_tags": "", "bpm_range": "",  // 可空
    "extra_aliases": ["uchiage hanabi"], // 可空：其他写法（也会带清洗形态）
    "evidence": "本地候选 0.84 + web 核对为 DAOKO 原曲",  // 可空 → 写进 reviews.ai_reason
    "bv_source": "library",        // library | user | web-confirmed | none
    "agent_proposed": "打上花火",    // 可空：你原先的建议；与 name 不同则记为 edited
    "confidence": 0.84,            // 可空：写进 reviews.ai_confidence
    "session_id": "20260101_120000" // 可空
  }
]
```

`bv_source` 取值必须诚实（写在 selections 里）：

| `bv_source` | 含义 | 什么时候用 |
|---|---|---|
| `library` | 来自本地曲库记录（采纳候选时拿到的） | 最可信，直接用 |
| `user` | 用户明说的 | 直接用 |
| `web-confirmed` | 联网搜到且已向用户复述并获确认 | 可用，但说明"未二次复核" |
| `none` | 没有 BV号 | 留空 `""`，绝不用猜测填 |

归档一次做三件事，全部在一个事务性流程里完成：

| 写什么 | 细节 |
|---|---|
| `songs` | 仅 `new_song` 且库中不存在时插入；`source_file` 记 provenance（如 `agent_skill:web-confirmed`）、`confirmed_by='user'` |
| `aliases` | **自动派生**：`raw` 与 `clean(raw)` 两条（若两者不同），外加 `extra_aliases` 及其清洗形态；与标准名清洗后相同的形态会被跳过（精确匹配本来就能命中） |
| `reviews` | 一条决策痕迹（`approved`/`edited`），`ai_reason` 存 `evidence`，`reviewer` 默认 `agent_web+user` |

返回值里逐条给出 `aliases_to_write`、`verified_aliases`、`aliases_learned`、`mode`、`review_id`，
以及 `alias_conflicts`（别名被别的曲目占用）与 `alias_warning`（写了但没生效）。

### 为什么别名必须写「清洗形态」

- 别名查询是**字面量**匹配：`alias_memory.py:88` `WHERE LOWER(alias) = LOWER(?)`。
- `match.py` 传进去的是**清洗后**的字符串：`song_matching_agent.py:168` `self.alias_tool(query=clean)`。
- 所以只有把 `clean(raw)` 作为别名行写进去，下一轮才会自动通过。
  `archive.py` 会自动派生，**不要手写 alias 列表**（手写极易只写原始形态，那样飞轮空转）。

反过来，若 `clean(raw)` 恰好等于 `clean(标准名)`，精确索引（`song_matching_agent.py:80` 用清洗名建键）
本来就能命中，无需别名——脚本会跳过这种自指向的形态。

## 数据库结构（`src/storage/schema.py`）

| 表 | 关键列 | 备注 |
|---|---|---|
| `songs` | `id`, `name`, `bv_id`, `time_period`, `bpm_range`, `style_tags`, `source_work`, `key_timestamps`, `source_file`, `added_by`, `confirmed_by`, `created_at`, `updated_at` | `UNIQUE(name, bv_id)`；**v2 匹配的唯一知识来源** |
| `aliases` | `id`, `alias`(UNIQUE), `canonical_name`, `source`, `confidence`, `created_at` | 飞轮载体；`canonical_name` 上有**非法外键**（见 troubleshooting） |
| `reviews` | `id`, `original_query`, `suggested_match`, `ai_confidence`, `ai_reason`, `human_decision`, `human_correction`, `reviewer`, `session_id`, `reviewed_at` | `human_decision` 无默认值；待审 = `'pending'` |
| `audit_log` | `id`, `timestamp`, `agent_type`, `tool_name`, `action`, `input_data`, `output_data`, `status`, `duration_ms` | 全量存 JSON、无脱敏；`AUDIT_RETENTION_DAYS` 实际无人使用，永不清理 |
| `match_sessions` | `id`(TEXT 主键，即 session_id), `input_file`, `total_songs`, `auto_accepted`, `sent_to_review`, `unknown`, `started_at`, `completed_at` | 每次匹配一行 |
| `eval_metrics` | `id`, `session_id`, `dimension`, `metric_name`, `value`, `recorded_at` | 本仓**没有任何调用点** → 永远空表 |

`human_decision` 的取值：本技能的脚本只写 `approved` / `edited` / `rejected`
（与 `metrics.py:38` 的统计口径一致）。原项目的 onboarding 会写成
`human_approved` / `human_edited`，会让 `ReviewMemory.get_stats` 多出无关键——不要模仿。

## 写入副作用清单（要写盘前先跟用户说清楚）

`master.xlsx`（覆盖写，不可逆）、`history/*.xlsx` 备份（只拷不轮转、无上限）、
`logs/*.xlsx`、`match_output/*.xlsx`、`songs.db(+wal/shm)`。
**仅"打开数据库"也会创建 `songs.db`**，所以 `stats.py` 虽然是只读逻辑，仍建议先确认库已存在。
