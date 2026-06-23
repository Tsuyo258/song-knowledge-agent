"""
Evaluation Tracker — 评测指标持久化

在每次匹配会话完成后计算并存储 5 维度指标到 eval_metrics 表。
"""
from src.storage.database import Database
from src.eval.metrics import compute_all


def track_session(session_id: str) -> dict:
    """计算并持久化一次会话的全部评测指标。

    Args:
        session_id: 匹配会话 ID

    Returns:
        全部指标 dict
    """
    metrics = compute_all(session_id)
    db = Database.get()

    stored = 0

    for dimension, dim_metrics in metrics.items():
        if not isinstance(dim_metrics, dict):
            continue

        for metric_name, value in dim_metrics.items():
            if value is None:
                continue
            if not isinstance(value, (int, float)):
                continue

            try:
                db.insert(
                    """INSERT INTO eval_metrics (session_id, dimension, metric_name, value)
                       VALUES (?, ?, ?, ?)""",
                    (session_id, dimension, metric_name, float(value)),
                )
                stored += 1
            except Exception:
                pass

    return metrics


def get_session_metrics(session_id: str) -> dict:
    """读取指定会话的评测指标。

    Args:
        session_id: 匹配会话 ID

    Returns:
        按维度组织的指标 dict
    """
    db = Database.get()
    rows = db.fetchall(
        "SELECT * FROM eval_metrics WHERE session_id = ? ORDER BY dimension, metric_name",
        (session_id,),
    )

    metrics = {}
    for r in rows:
        dim = r["dimension"]
        if dim not in metrics:
            metrics[dim] = {}
        metrics[dim][r["metric_name"]] = r["value"]

    return metrics


def get_trend(dimension: str, metric_name: str, limit: int = 10) -> list[dict]:
    """获取某项指标的时间趋势。

    Args:
        dimension:   维度名
        metric_name: 指标名
        limit:       最近 N 条记录

    Returns:
        [{"session_id": ..., "value": ..., "recorded_at": ...}, ...]
    """
    db = Database.get()
    rows = db.fetchall(
        """SELECT session_id, value, recorded_at
           FROM eval_metrics
           WHERE dimension = ? AND metric_name = ?
           ORDER BY recorded_at DESC LIMIT ?""",
        (dimension, metric_name, limit),
    )
    return [dict(r) for r in rows]
