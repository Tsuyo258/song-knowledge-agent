"""真实数据基准（只读）：回放技能第 1 层，对照 cut/data 的 golden 产物。

衡量「本地确定性层」（清洗 → 精确命中 → 回填 BV/时间段）在真实订单上的表现：

  * recall          —— 订单里能被确定性层命中的比例（其余需第 2 层 agent/别名）。
  * bv_accuracy     —— 命中后回填的 BV号 与 golden 一致的比例。
  * time_accuracy   —— 命中后回填的 时间段 与 golden 一致的比例。

注意：曲库在演进（历史上 golden 产自 345 首快照，当前曲库 387 首），BV/时间段 的一致性
会受「曲库漂移」影响；recall 才是最能反映确定性层能力的稳定指标。

用法：
    py -3 scripts/benchmark.py --data-dir "D:\\随舞\\脚本\\cut\\data"
    py -3 scripts/benchmark.py --data-dir ... --only 9.30加急
    py -3 scripts/benchmark.py --data-dir ... --library <音频数据库.xlsx>
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402

BV_COLS = ("BV号", "bv号", "bv", "bv_id", "bvid")
TIME_COLS = ("时间段", "time_range", "time_period", "timeperiod", "time")


def _col(df, names):
    lowered = {str(c).strip().lower() for c in df.columns}
    for n in names:
        if n.lower() in lowered:
            return next(c for c in df.columns if str(c).strip().lower() == n.lower())
    return None


def _col_or_pos(df, names, pos):
    """按列名找；找不到则回落到「曲名/BV号/时间段」约定位置（无表头文件常用）。"""
    c = _col(df, names)
    if c is not None:
        return c
    cols = list(df.columns)
    return cols[pos] if pos < len(cols) else None


def _find_latest_library(data_dir: str) -> str | None:
    xs = [p for p in glob.glob(os.path.join(data_dir, "xlsxes", "音频数据库-*.xlsx"))
          if not p.endswith(".000")]
    return max(xs, key=os.path.getmtime) if xs else None


def _pair_orders_with_golden(data_dir: str) -> list[tuple[str, str]]:
    """返回 [(订单路径, golden路径)]，配对规则 golden = match_output/get_bv_{订单名}.xlsx。"""
    orders_dir = os.path.join(data_dir, "match_input")
    golden_dir = os.path.join(data_dir, "match_output")
    pairs = []
    for order in sorted(glob.glob(os.path.join(orders_dir, "*.xlsx"))):
        base = os.path.splitext(os.path.basename(order))[0]
        golden = os.path.join(golden_dir, f"get_bv_{base}.xlsx")
        if os.path.isfile(golden):
            pairs.append((order, golden))
    return pairs


def main() -> None:
    parser = argparse.ArgumentParser(description="真实数据基准：回放第 1 层对照 golden（只读）")
    parser.add_argument("--data-dir", default=os.environ.get("SONG_BENCH_DATA", ""),
                        help="cut/data 目录；不设则读环境变量 SONG_BENCH_DATA")
    parser.add_argument("--library", default=None, help="曲库 xlsx；默认自动取最新音频数据库")
    parser.add_argument("--only", default=None, help="只测某个订单（去掉 .xlsx 扩展名的名字）")
    args = parser.parse_args()

    if not args.data_dir:
        C.fail("未指定测试数据目录。请用 --data-dir 指向 cut/data，或设环境变量 SONG_BENCH_DATA。",
               code=5)
    data_dir = os.path.abspath(args.data_dir)
    if not os.path.isdir(data_dir):
        C.fail(f"测试数据目录不存在：{data_dir}", code=5)

    C.bootstrap()
    import pandas as pd  # noqa: PLC0415
    from src.cleaner import clean_song_name  # noqa: PLC0415

    # ---- 载入曲库，建「清洗名 → 曲目」索引（真实曲库无重名，无需多版本消歧） ----
    lib_path = os.path.abspath(args.library) if args.library else _find_latest_library(data_dir)
    if not lib_path or not os.path.isfile(lib_path):
        C.fail(f"找不到曲库 xlsx（--library 或 {os.path.join(data_dir, 'xlsxes')} 下的音频数据库）。",
               code=5)
    lib = pd.read_excel(lib_path)
    name_col = C.find_name_column(lib)
    if name_col is None:
        C.fail("曲库第 1 列不是曲名（找不到曲名列）。", code=5)
    lib_bv = _col(lib, BV_COLS)
    lib_time = _col(lib, TIME_COLS)
    index: dict[str, dict] = {}
    for _, row in lib.iterrows():
        key = clean_song_name(C._normalize_cell_text(row[name_col]))
        if not key:
            continue
        index[key] = {
            "name": C._normalize_cell_text(row[name_col]),
            "bv": C._normalize_bv(row[lib_bv]) if lib_bv else "",
            "time": C._normalize_cell_text(row[lib_time]) if lib_time else "",
        }

    # ---- 逐个订单回放并对照 golden ----
    pairs = _pair_orders_with_golden(data_dir)
    if args.only:
        pairs = [(o, g) for o, g in pairs
                 if os.path.splitext(os.path.basename(o))[0] == args.only]
    if not pairs:
        C.fail("没有可基准的「订单 → get_bv_*.xlsx」配对。", code=5, data_dir=data_dir)

    per_order = []
    agg = {"orders": 0, "rows": 0, "resolved": 0, "unresolved": 0,
           "bv_comparable": 0, "bv_correct": 0, "time_comparable": 0, "time_correct": 0}
    unresolved_names = []

    for order, golden in pairs:
        odf = pd.read_excel(order)
        gdf = pd.read_excel(golden)
        o_name = C.find_name_column(odf)
        name_by_pos = o_name is None  # 无表头时回落到第 0 列（曲名）
        if name_by_pos and odf.shape[1] == 0:
            per_order.append({"order": os.path.basename(order), "skipped": "订单无曲名列"})
            continue
        g_name = C.find_name_column(gdf)
        g_bv = _col_or_pos(gdf, BV_COLS, 1)
        g_time = _col_or_pos(gdf, TIME_COLS, 2)
        if g_bv is None and g_time is None:
            per_order.append({"order": os.path.basename(order), "skipped": "golden 无 BV号/时间段 列"})
            continue

        # golden 可能是重命名/去重/补别名后的产物，行号不再与订单一一对应；
        # 因此按「清洗后曲名」建索引，BV/时间段靠名字对齐，而不是靠行号。
        golden_by_name: dict[str, dict] = {}
        for _, grow in gdf.iterrows():
            gkey = clean_song_name(
                C._normalize_cell_text(grow[g_name] if g_name is not None else grow.iloc[0]))
            if not gkey:
                continue
            golden_by_name[gkey] = {
                "bv": C._normalize_bv(grow[g_bv]) if g_bv else "",
                "time": C._normalize_cell_text(grow[g_time]) if g_time else "",
            }

        res = {"order": os.path.basename(order), "golden": os.path.basename(golden),
               "rows": len(odf), "row_count_mismatch": len(odf) != len(gdf),
               "resolved": 0, "unresolved": 0,
               "bv_comparable": 0, "bv_correct": 0,
               "time_comparable": 0, "time_correct": 0}

        for i in range(len(odf)):
            raw = C._normalize_cell_text(odf.iloc[i][o_name] if not name_by_pos else odf.iloc[i, 0])
            key = clean_song_name(raw)
            hit = index.get(key)
            agg["rows"] += 1
            if hit is None:
                res["unresolved"] += 1
                agg["unresolved"] += 1
                if len(unresolved_names) < 30:
                    unresolved_names.append({"order": os.path.basename(order), "raw": raw, "clean": key})
                continue
            res["resolved"] += 1
            agg["resolved"] += 1
            gexp = golden_by_name.get(key)
            if not gexp:
                continue
            if gexp["bv"]:
                res["bv_comparable"] += 1
                agg["bv_comparable"] += 1
                if hit["bv"] == gexp["bv"]:
                    res["bv_correct"] += 1
                    agg["bv_correct"] += 1
            if gexp["time"]:
                res["time_comparable"] += 1
                agg["time_comparable"] += 1
                if hit["time"] == gexp["time"]:
                    res["time_correct"] += 1
                    agg["time_correct"] += 1

        agg["orders"] += 1
        per_order.append(res)

    def _pct(part, whole):
        return round(part / whole * 100, 1) if whole else None

    C.ok(
        data_dir=data_dir,
        library=lib_path,
        library_size=len(index),
        per_order=per_order,
        aggregate={
            "orders": agg["orders"],
            "rows": agg["rows"],
            "resolved": agg["resolved"],
            "unresolved": agg["unresolved"],
            "recall_pct": _pct(agg["resolved"], agg["rows"]),
            "bv_accuracy_pct": _pct(agg["bv_correct"], agg["bv_comparable"]),
            "time_accuracy_pct": _pct(agg["time_correct"], agg["time_comparable"]),
            "bv_comparable": agg["bv_comparable"],
            "time_comparable": agg["time_comparable"],
        },
        unresolved_sample=unresolved_names,
        note=(
            "recall_pct 是第 1 层（清洗→精确命中）在真实订单上的命中率，最稳定；"
            "bv/time_accuracy_pct 按清洗后曲名与 golden 对齐（golden 可能是重命名/去重后的产物，"
            "行号不一一对应），且受曲库漂移影响（golden 产自旧快照），只作参考。"
            "unresolved 的那部分正是第 2 层（queue.py + 联网 + 用户确认 + archive 补别名）要接手的。"
        ),
    )


if __name__ == "__main__":
    main()
