"""
Evaluation Metrics — 5 维度评测体系

对应 PRD 第七章：Evaluation Framework

五个维度：
1. Accuracy    — 准确性：Top1 Match Accuracy
2. Automation  — 自动化程度：Auto Resolution Rate
3. Learning    — 学习能力：Memory Growth
4. Efficiency  — 效率：Processing Time / Token Cost
5. Business    — 业务价值：人工处理时间下降比例
"""
from src.storage.database import Database


def compute_accuracy(session_id: str) -> dict:
    """计算准确性指标。

    需要人工审核结果来判定正确率。
    Top1 Accuracy = 自动通过 + 人工批准 / 总审核数
    """
    db = Database.get()

    session = db.fetchone(
        "SELECT * FROM match_sessions WHERE id = ?", (session_id,)
    )
    if not session:
        return {"top1_accuracy": None, "error": "session not found"}

    total = session["total_songs"]
    auto = session["auto_accepted"]

    # 人工审核中批准+编辑的数量
    reviews = db.fetchall(
        "SELECT human_decision FROM reviews WHERE session_id = ?",
        (session_id,),
    )
    approved = sum(1 for r in reviews if r["human_decision"] in ("approved", "edited"))
    rejected = sum(1 for r in reviews if r["human_decision"] == "rejected")
    pending = sum(1 for r in reviews if r["human_decision"] == "pending")

    # Top1 Accuracy = (auto_accepted + human_approved) / (total - pending)
    denominator = total - pending
    if denominator > 0:
        top1_accuracy = round((auto + approved) / denominator * 100, 1)
    else:
        top1_accuracy = 0.0

    return {
        "top1_accuracy_pct": top1_accuracy,
        "total": total,
        "auto_accepted": auto,
        "human_approved": approved,
        "human_rejected": rejected,
        "pending": pending,
    }


def compute_automation(session_id: str) -> dict:
    """计算自动化程度。

    Auto Resolution Rate = 自动通过 / 总数
    Human Review Rate = 转人工审核 / 总数
    """
    db = Database.get()

    session = db.fetchone(
        "SELECT * FROM match_sessions WHERE id = ?", (session_id,)
    )
    if not session:
        return {"auto_rate": None, "error": "session not found"}

    total = session["total_songs"]
    auto = session["auto_accepted"]
    review = session["sent_to_review"]
    unknown = session["unknown"]

    auto_rate = round(auto / total * 100, 1) if total > 0 else 0
    review_rate = round(review / total * 100, 1) if total > 0 else 0
    unknown_rate = round(unknown / total * 100, 1) if total > 0 else 0

    return {
        "auto_rate_pct": auto_rate,
        "review_rate_pct": review_rate,
        "unknown_rate_pct": unknown_rate,
        "total": total,
    }


def compute_learning() -> dict:
    """计算学习能力指标。

    Memory Growth = Alias / Knowledge 条目数增长
    Alias Growth = 新增别名数
    """
    db = Database.get()

    songs_count = db.fetchone("SELECT COUNT(*) as cnt FROM songs")
    aliases_count = db.fetchone("SELECT COUNT(*) as cnt FROM aliases")
    reviews_count = db.fetchone("SELECT COUNT(*) as cnt FROM reviews")

    total_songs = songs_count["cnt"] if songs_count else 0
    total_aliases = aliases_count["cnt"] if aliases_count else 0
    total_reviews = reviews_count["cnt"] if reviews_count else 0

    # 别名覆盖率
    alias_coverage = round(total_aliases / total_songs * 100, 1) if total_songs > 0 else 0

    # 最近7天新增别名
    recent_aliases = db.fetchone(
        "SELECT COUNT(*) as cnt FROM aliases "
        "WHERE created_at >= datetime('now', '-7 days', 'localtime')"
    )
    recent_alias_count = recent_aliases["cnt"] if recent_aliases else 0

    # 最近7天新增曲目
    recent_songs = db.fetchone(
        "SELECT COUNT(*) as cnt FROM songs "
        "WHERE created_at >= datetime('now', '-7 days', 'localtime')"
    )
    recent_song_count = recent_songs["cnt"] if recent_songs else 0

    return {
        "total_songs": total_songs,
        "total_aliases": total_aliases,
        "total_reviews": total_reviews,
        "alias_coverage_pct": alias_coverage,
        "aliases_7d": recent_alias_count,
        "songs_7d": recent_song_count,
    }


def compute_efficiency(session_id: str) -> dict:
    """计算效率指标。

    Order Processing Time = 从会话开始到完成的耗时
    Token Cost Per Order 需要从审计日志中估算（此处以 API 调用次数近似）
    """
    db = Database.get()

    session = db.fetchone(
        "SELECT * FROM match_sessions WHERE id = ?", (session_id,)
    )
    if not session:
        return {"avg_time_s": None, "error": "session not found"}

    total = session["total_songs"]

    # API 调用次数（从审计日志中统计）
    api_calls = db.fetchone(
        "SELECT COUNT(*) as cnt FROM audit_log "
        "WHERE tool_name = 'ai_match' AND status = 'success'"
    )
    api_call_count = api_calls["cnt"] if api_calls else 0

    # 估算：每次 API 调用消耗 token
    estimated_tokens = api_call_count * 500  # 平均 ~500 tokens/call

    return {
        "total_songs": total,
        "api_calls": api_call_count,
        "estimated_tokens": estimated_tokens,
        "tokens_per_song": round(estimated_tokens / total, 0) if total > 0 else 0,
    }


def compute_business() -> dict:
    """计算业务价值指标。

    人工处理时间下降比例 = (原始耗时 - 当前耗时) / 原始耗时
    原始耗时参考值：8 分钟/首（PRD 目标）
    """
    db = Database.get()

    # 总处理歌曲数
    songs_count = db.fetchone("SELECT COUNT(*) as cnt FROM songs")
    total_songs = songs_count["cnt"] if songs_count else 0

    # 会话数
    sessions_count = db.fetchone("SELECT COUNT(*) as cnt FROM match_sessions")
    total_sessions = sessions_count["cnt"] if sessions_count else 0

    # 自动处理率
    all_sessions = db.fetchall("SELECT total_songs, auto_accepted FROM match_sessions")
    total_processed = sum(s["total_songs"] for s in all_sessions)
    total_auto = sum(s["auto_accepted"] for s in all_sessions)
    overall_auto_rate = round(total_auto / total_processed * 100, 1) if total_processed > 0 else 0

    # 节省的人工时间估算（原始 8 分钟/首，当前自动处理的不需要人工）
    original_manual_time_min = total_processed * 8  # 原始全人工
    current_manual_time_min = (total_processed - total_auto) * 8  # 当前仅非自动的需要人工
    time_saved_pct = round(
        (original_manual_time_min - current_manual_time_min) / original_manual_time_min * 100, 1
    ) if original_manual_time_min > 0 else 0

    return {
        "total_songs_in_kb": total_songs,
        "total_sessions": total_sessions,
        "total_processed": total_processed,
        "overall_auto_rate_pct": overall_auto_rate,
        "estimated_time_saved_pct": time_saved_pct,
        "original_est_min": original_manual_time_min,
        "current_est_min": current_manual_time_min,
    }


def compute_all(session_id: str = None) -> dict:
    """计算全部 5 维度指标。

    Args:
        session_id: 可选，指定会话 ID

    Returns:
        {"accuracy": {...}, "automation": {...}, "learning": {...},
         "efficiency": {...}, "business": {...}}
    """
    result = {
        "learning": compute_learning(),
        "business": compute_business(),
    }

    if session_id:
        result["accuracy"] = compute_accuracy(session_id)
        result["automation"] = compute_automation(session_id)
        result["efficiency"] = compute_efficiency(session_id)
    else:
        # 获取最近一个会话
        db = Database.get()
        latest = db.fetchone(
            "SELECT id FROM match_sessions ORDER BY started_at DESC LIMIT 1"
        )
        if latest:
            sid = latest["id"]
            result["accuracy"] = compute_accuracy(sid)
            result["automation"] = compute_automation(sid)
            result["efficiency"] = compute_efficiency(sid)

    return result
