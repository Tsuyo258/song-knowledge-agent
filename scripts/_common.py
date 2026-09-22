"""随舞曲目知识 Agent skill —— 公共支撑模块。

所有脚本共用：
  * 定位原始项目（song-knowledge-agent-master）根目录；
  * 把项目根加入 sys.path，使 src.* / config 可被 import；
  * 统一的 JSON 输出与错误退出（供 agent 直接解析）。

设计约束：
  * 本模块与所有脚本都**不修改原始项目源码**，只 import 与调用；
  * 任何脚本都不得使用 input()，交互审批由调用方（agent）负责；
  * stdout 只输出 JSON，人类可读信息一律进 stderr。
"""
from __future__ import annotations

import json
import os
import sys
from difflib import SequenceMatcher
from typing import Any

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__


def _force_utf8_stdio() -> None:
    """把 stdout/stderr 固定为 UTF-8。

    中文 Windows 的 Python 默认用 cp936 写 stdout，而调用方（PowerShell /
    harness）按 UTF-8 解码，会让所有中文变成乱码。这里在 import 阶段就纠正，
    使脚本无论被怎样启动都能输出正确的中文 JSON。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):  # 被重定向到非文本流时忽略
            pass


_force_utf8_stdio()

#: 保存真正用于输出 JSON 的 stdout；项目自带的 print 会被改道到 stderr
_json_stream = None


def _claim_stdout() -> None:
    """把项目代码的 print() 全部引到 stderr，让 stdout 只承载我们的 JSON。

    原项目大量使用 print 输出进度（`[migration] ...`、`[Agent:Decision] ...`），
    若与我们的 JSON 混在同一个 stdout 里，调用方（agent）就无法直接 json.loads。
    真正的 stdout 句柄先保存下来，只由 emit() 写入。
    """
    global _json_stream
    if _json_stream is not None:
        return
    try:
        sys.stdout.flush()
    except (ValueError, OSError):
        pass
    _json_stream = sys.stdout
    sys.stdout = sys.stderr


# ---------------------------------------------------------------- 项目定位

#: 本 skill 自身根目录（``scripts/`` 的上一级），用于**相对**定位兄弟项目
_SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: 判定「这是原项目根目录」的特征文件
_MARKERS = ("config.py", os.path.join("src", "agent", "base_agent.py"))


def _looks_like_project(path: str) -> bool:
    return all(os.path.isfile(os.path.join(path, marker)) for marker in _MARKERS)


def _walk_up(start: str) -> list[str]:
    """从 ``start`` 逐级向上，返回其自身及所有祖先目录（已绝对化）。"""
    out: list[str] = []
    here = os.path.abspath(start)
    while True:
        out.append(here)
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return out


def find_project() -> str:
    """返回原始项目根目录（song-knowledge-agent-master）的绝对路径。

    定位顺序（全部相对，不硬编码盘符/绝对路径）：
      1. 环境变量 ``SONG_AGENT_HOME``（显式覆盖，换机器/换布局时用）；
      2. 与 skill 并列的兄弟目录 ``<skill 父目录>/song-knowledge-agent-master``
         （默认布局：skill 与 master 放在同一父目录下）；
      3. 从 skill 自身位置逐级向上（覆盖「skill 被放进 master 内部」的布局）；
      4. 从当前工作目录逐级向上（覆盖从任意目录调用脚本的情况）。
    找不到时抛 SystemExit(2)，由调用方以 JSON 形式报告。
    """
    candidates: list[str] = []
    env_home = os.environ.get("SONG_AGENT_HOME", "").strip()
    if env_home:
        candidates.append(env_home)
    # 相对定位：默认布局下 master 是 skill 的兄弟目录
    candidates.append(os.path.join(os.path.dirname(_SKILL_DIR), "song-knowledge-agent-master"))
    candidates.extend(_walk_up(_SKILL_DIR))
    candidates.extend(_walk_up(os.getcwd()))

    seen: set[str] = set()
    for candidate in candidates:
        if not candidate:
            continue
        resolved = os.path.abspath(candidate)
        if resolved in seen:
            continue
        seen.add(resolved)
        if _looks_like_project(resolved):
            return resolved

    fail(
        "找不到 song-knowledge-agent-master 项目根目录。"
        "已尝试 SONG_AGENT_HOME、skill 的兄弟目录、skill 自身向上、以及当前目录的各级父目录。"
        "请设置环境变量 SONG_AGENT_HOME 指向项目根目录后重试。",
        code=2,
    )
    raise AssertionError("unreachable")


def bootstrap() -> str:
    """定位项目、注入 sys.path，返回项目根目录。

    同时把 stdout 让给 JSON 输出（项目代码的 print 转去 stderr）。
    """
    root = find_project()
    _claim_stdout()
    if root not in sys.path:
        sys.path.insert(0, root)
    # 部分模块（clip 子系统、data/raw 相对查找）以 cwd 为基准，这里保持与 CLI 一致
    os.chdir(root)
    return root


# ---------------------------------------------------------------- 输出协议


def emit(payload: dict[str, Any]) -> None:
    """把结果以 JSON 写到 stdout（中文不转义，便于人读）。"""
    stream = _json_stream or sys.stdout
    json.dump(payload, stream, ensure_ascii=False, indent=2, default=str)
    stream.write("\n")
    stream.flush()


def ok(**payload: Any) -> None:
    emit({"ok": True, **payload})


def fail(message: str, code: int = 1, **payload: Any) -> None:
    """以非零码退出，并输出机器可读的错误对象。"""
    emit({"ok": False, "error": message, **payload})
    raise SystemExit(code)


def warn(message: str) -> None:
    print(f"[warn] {message}", file=sys.stderr)


# ---------------------------------------------------------------- 环境自检


def api_key_present() -> bool:
    """Deepseek API Key 是否可用（config.py 在 import 时读取 .env）。"""
    try:
        from config import Config  # noqa: PLC0415  (需在 bootstrap 之后导入)

        return bool(Config.DEEPSEEK_API_KEY)
    except Exception:  # pragma: no cover - 导入失败按缺失处理
        return False


def relax_foreign_keys(db) -> dict:
    """关闭本连接的外键强制（**只影响本次进程的连接**，不改源码、不改库结构）。

    原因（已实测）：原项目 schema 里 `aliases.canonical_name` 外键指向 `songs(name)`，
    而 `songs` 只有复合唯一约束 `UNIQUE(name, bv_id)`，父键不唯一 →
    `PRAGMA foreign_keys=ON` 下任何 `INSERT INTO aliases` 都会报
    `foreign key mismatch - "aliases" referencing "songs"`。
    该异常被 `alias_memory.py` 的 `except Exception: return None` 静默吞掉，
    结果是**别名永远学不进去**（Agent Flywheel 静默失效，别名覆盖率恒为 0）。

    本函数在连接上执行 `PRAGMA foreign_keys=OFF`，让别名写入恢复工作，
    同时保持原项目的源码与数据库结构原样不动。
    """
    try:
        row = db.fetchone("PRAGMA foreign_keys")
        before = list(row.values())[0] if row else None
        db.execute("PRAGMA foreign_keys=OFF")
        row = db.fetchone("PRAGMA foreign_keys")
        after = list(row.values())[0] if row else None
        return {"before": before, "after": after, "changed": before != after}
    except Exception as exc:  # pragma: no cover - 极少数连接状态下失败
        warn(f"无法关闭外键强制：{exc}")
        return {"error": str(exc)}


def require_api_key(action: str) -> None:
    """需要联网的流程前置检查：缺失时给出可执行的修复指引。"""
    if api_key_present():
        return
    fail(
        f"{action} 需要 Deepseek API，但未检测到 DEEPSEEK_API_KEY。"
        "请在项目根目录创建 .env 文件并写入 DEEPSEEK_API_KEY=你的key，"
        "或改用纯本地流程（本地命中 / 别名学习 / 统计 / 数据迁移）。",
        code=3,
        needs_api_key=True,
    )


# ---------------------------------------------------------------- 本地相似度
#
# 项目自带的 search_fuzzy 只做 SQL ``LIKE '%清洗名%'`` 子串匹配
# （song_knowledge_memory.py:145-174，三级退化到"首字符 LIKE"），
# 对「Daoko - 打上花火」这类噪声输入基本给不出候选。
# 这里补一个本地排序器，供 table.py / queue.py 共用。
#
# 打分口径对齐老项目（cut/data/data_match_older.py）的标准：
#   相似度主口径 = 序列相似度 ratio（老项目装 Levenshtein 时优先用，缺失回退 difflib）。
#   决策分档 = ≥0.90 高置信（可建议采纳）；0.60~0.90 待确认；<0.60 联网或用户直给。
#   包含/二元组/Jaccard 等复合信号只用于解释「为什么像」与并列排序，不抬高主分数。

HIGH_CONFIDENCE = 0.90   # ≥ 此分：高置信，可建议采纳（可合并批量确认）
REVIEW_FLOOR = 0.60      # ≥ 此分：待人工确认（0.60~0.90 区间）


def _bigrams(text: str) -> set[str]:
    if len(text) < 2:
        return {text} if text else set()
    return {text[i:i + 2] for i in range(len(text) - 1)}


def score_pair(query_clean: str, name_clean: str) -> tuple[float, str]:
    """返回 (0~1 相似度, 命中原因)。

    主分数 = 序列相似度 ratio（老项目打分标准），复合信号只生成命中原因、不抬高主分数
    （旧实现用 max(包含/Dice/Seq/Jaccard) 会把子串包含刷到 0.84，缺少校准基准）。
    """
    if not query_clean or not name_clean:
        return 0.0, "空"

    ratio = SequenceMatcher(None, query_clean, name_clean).ratio()

    # 命中原因（辅助解释，不改动主分数）
    if name_clean in query_clean:
        reason = f"库里名「{name_clean}」被输入完整包含（ratio={ratio:.2f}）"
    elif query_clean in name_clean:
        reason = f"输入被库里名完整包含，可能少写了后缀（ratio={ratio:.2f}）"
    else:
        a, b = _bigrams(query_clean), _bigrams(name_clean)
        dice = (2 * len(a & b) / (len(a) + len(b))) if (a and b) else 0.0
        sa, sb = set(query_clean), set(name_clean)
        jac = len(sa & sb) / len(sa | sb) if (sa | sb) else 0.0
        reason = "字符二元组重合" if dice >= jac else "字符集合重合（可能顺序不同）"
    return round(ratio, 4), reason


def rank_candidates(raw: str, songs: list[dict], clean, top: int, min_score: float) -> list[dict]:
    """在本地曲库里给一条输入排序候选。纯本地、无网络、无 API。"""
    query_clean = clean(raw)
    if not query_clean:
        return []

    query_chars = set(query_clean)
    scored: list[dict] = []
    for song in songs:
        name = song.get("name") or ""
        name_clean = clean(name)
        if not name_clean:
            continue
        # 廉价预筛：至少共用一个字符，否则一定不像（省掉大量 difflib 调用）
        if not (query_chars & set(name_clean)):
            continue
        score, reason = score_pair(query_clean, name_clean)
        if score < min_score:
            continue
        scored.append({
            "name": name,
            "score": score,
            "reason": reason,
            "bv_id": song.get("bv_id") or "",
            "time_period": song.get("time_period") or "",
            "source_work": song.get("source_work") or "",
            "style_tags": song.get("style_tags") or "",
            "bpm_range": song.get("bpm_range") or "",
        })

    scored.sort(key=lambda item: (-item["score"], len(item["name"])))
    return scored[:top]


def resolve_both(memory, raw: str, clean) -> tuple[dict, dict]:
    """分别用「清洗后形态」和「原始形态」做确定性解析，返回 (cleaned_form, raw_form)。

    为什么必须区分：`SongMatchingAgent._match_one_song`（`song_matching_agent.py:168`）
    查别名用的是 **清洗后** 的字符串，而别名表是按字面量存键的
    （`alias_memory.py:88` `WHERE LOWER(alias)=LOWER(?)`）。
    只把原始形态学成别名，下一轮仍然 miss——这正是"别名写了却还是 unknown"的根因。
    """
    cleaned = clean(raw)
    cleaned_res = memory.resolve_and_match(cleaned) if cleaned else (None, 0.0, "not_found")
    raw_res = memory.resolve_and_match(raw) if raw != cleaned else cleaned_res
    return (
        {"canonical": cleaned_res[0], "confidence": cleaned_res[1], "source": cleaned_res[2]},
        {"canonical": raw_res[0], "confidence": raw_res[1], "source": raw_res[2]},
    )


# ---------------------------------------------------------------- 订单读取与多版本消歧
#
# 移植自 songs_data 项目的 read_playlist_rows / pick_version 思路：
#   订单优先读「曲名 / 时间段 / BV号」三列（按列名，找不到再按位置回落）。
#   时间段：订单有值 → 用订单；订单空 / 无该列 → 回落数据库。
#   BV号：订单有值 → 用于「同名多版本」消歧；写库仍须用户确认（bv_source 机制不变）。

NAME_COLUMN_NAMES = ("曲名", "清洗后曲名", "待识别曲名", "name", "song_name", "原始输入")
_TIME_COLUMN_NAMES = {"时间段", "time_range", "time_period", "timeperiod", "time"}
_BV_COLUMN_NAMES = {"bv号", "bv", "bv_id", "bvid", "bv号(bv)"}


def _normalize_cell_text(value) -> str:
    """单元格值 → 文本；None / NaN / "nan" → ""（空串语义是「没填」，不是「全曲」）。"""
    if value is None:
        return ""
    try:
        import pandas as pd  # noqa: PLC0415

        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    return "" if text.lower() in ("nan", "none", "nat") else text


def _normalize_bv(value) -> str:
    """从单元格抽出规范 BV 号；只认形如 ``BV...`` 的值，抽不出返回 ""。"""
    import re  # noqa: PLC0415

    text = _normalize_cell_text(value)
    if not text:
        return ""
    match = re.search(r"(BV[0-9A-Za-z]+)", text)
    return match.group(1) if match else ""


def find_name_column(df):
    """找出歌单「曲名」列；找不到返回 None（调用方回落第 1 列）。"""
    lowered = {str(c).strip().lower(): c for c in df.columns}
    for wanted in NAME_COLUMN_NAMES:
        if wanted.lower() in lowered:
            return lowered[wanted.lower()]
    return None


def _find_time_column(df):
    """找出「时间段」列；找不到返回 None（None = 歌单无该列 → 回落数据库）。

    先按列名，再按位置取第 3 列（cut 表格约定：曲名 / BV号 / 时间段）。
    """
    for col in df.columns:
        if str(col).strip().lower() in _TIME_COLUMN_NAMES:
            return col
    if len(df.columns) >= 3:
        return df.columns[2]
    return None


def _find_bv_column(df):
    """找出「BV号」列；找不到返回 None（None = 用数据库里的 BV）。"""
    for col in df.columns:
        if str(col).strip().lower() in _BV_COLUMN_NAMES:
            return col
    if len(df.columns) >= 2:
        return df.columns[1]
    return None


def read_order_rows(df, clean):
    """把歌单 DataFrame 读成记录列表 ``[{"raw","clean","playlist_time","playlist_bv"}]``。

    ``playlist_time`` / ``playlist_bv`` 为 **None** 表示「歌单没有这一列」，
    ``""`` 表示「有这一列但这一格空」——这个区分决定时间段/BV 是「订单优先」还是「回落数据库」。
    """
    name_col = find_name_column(df)
    time_col = _find_time_column(df)
    has_time = time_col is not None
    bv_col = _find_bv_column(df)

    rows = []
    for _, row in df.iterrows():
        value = row[name_col] if name_col is not None else row.iloc[0]
        if _normalize_cell_text(value) == "":
            continue
        cleaned = clean(str(value))
        if not cleaned:
            continue
        rows.append({
            "raw": _normalize_cell_text(value),
            "clean": cleaned,
            "playlist_time": _normalize_cell_text(row[time_col]) if has_time else None,
            "playlist_bv": _normalize_bv(row[bv_col]) if bv_col is not None else None,
        })
    return rows


def group_songs_by_clean(songs, clean) -> dict:
    """按「清洗后曲名」分组，保留同名多版本（原曲 / 翻跳版各算一条）。"""
    grouped: dict = {}
    for row in songs or []:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        key = clean(name)
        if key:
            grouped.setdefault(key, []).append(row)
    return grouped


def pick_version(rows, bv_id: str = ""):
    """同名多版本里选出目标版本，返回 ``(选中行, 是否歧义, 说明)``。

    歧义只在「同名多版本」时出现：歌单 BV 命中某版 → 无歧义；多版但歌单没给/给错 BV
    → 标歧义交人工，不静默选版（随舞里选错版本 = 剪错视频）。
    """
    rows = list(rows or [])
    if not rows:
        return None, False, ""
    if len(rows) == 1:
        return rows[0], False, ""
    versions = "、".join(f"{r.get('name', '')}(BV={r.get('bv_id') or '无'})" for r in rows)
    wanted = str(bv_id or "").strip()
    if wanted:
        for row in rows:
            if str(row.get("bv_id") or "").strip() == wanted:
                return row, False, ""
        return rows[0], True, f"同名 {len(rows)} 个版本，订单 BV={wanted} 不在库中；候选：{versions}"
    return rows[0], True, f"同名 {len(rows)} 个版本，订单未给 BV；候选：{versions}"
