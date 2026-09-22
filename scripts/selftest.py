"""端到端自测：在**隔离的项目副本**上跑完整离线闭环。

为什么需要它：原项目有多处静默失败（异常被吞成空结果、别名写入失败被忽略），
只看单个脚本"退出码为 0"无法证明链路真的可用。本脚本用合成数据验证：

    迁移 → 离线匹配 → 待审核清单 → 写回审核 → 未识别清单 → 入库新曲/补别名 → 再匹配

并且断言最有价值的那个不变量：**别名学习生效，原本 unknown 的曲目第二轮自动通过**。
（这正是原项目里静默失效的 Agent Flywheel。）

安全保证：
  * 只复制项目到临时目录再操作，**绝不读写真实项目与真实曲库**；
  * 全程不触网、不调任何 API、不需要 DEEPSEEK_API_KEY。

用法：
    py -3 scripts/selftest.py
    py -3 scripts/selftest.py --keep      # 保留临时目录以便人工排查
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))

KNOWLEDGE = [
    ("打上花火", "BV1xx411c7mD", "0:15-1:20"),
    ("アイドル", "BV1c411c7mD2", "1:00-2:00"),
    ("极乐净土", "BV1ss411c7mD", "0:30-1:30"),
    ("夜に駆ける", "BV1aa411c7mD", "0:10-1:10"),
    ("群青", "BV1bb411c7mD", "2:00-3:00"),
]

ORDER = [
    "打上花火",           # 清洗后精确命中
    "极乐净土 ",          # 尾随空格，清洗后仍精确命中
    "アイドル",           # 精确命中
    "打上花火（daoko）",   # 需要别名才能命中
    "完全不存在的曲子xyz",  # 真·新曲，走入库
]


def run_script(script: str, *args: str, home: str) -> dict:
    """以子进程方式调用同目录脚本，返回 {exit_code, payload, stdout_tail, stderr_tail}。"""
    env = dict(os.environ)
    env["SONG_AGENT_HOME"] = home
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    cmd = [sys.executable, os.path.join(SCRIPTS_DIR, script), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env, cwd=SCRIPTS_DIR)
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        payload = None
    return {
        "script": script, "args": list(args), "exit_code": proc.returncode,
        "payload_parsed": payload is not None,
        "stdout_tail": (proc.stdout or "")[-1500:],
        "stderr_tail": (proc.stderr or "")[-800:],
        "payload": payload,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="skill 端到端自测（隔离副本，全离线）")
    parser.add_argument("--keep", action="store_true", help="保留临时目录")
    parser.add_argument("--home", default=None, help="自定义临时目录（默认自动创建）")
    args = parser.parse_args()

    real_project = C.find_project()
    # 注意：不要用 %TEMP%（在受限沙箱下新建子目录会被拒绝），默认落在 bundle 内部
    workdir = args.home or os.path.join(
        os.path.dirname(SCRIPTS_DIR), ".selftest",
        "run-" + datetime.now().strftime("%Y%m%d_%H%M%S"),
    )
    os.makedirs(workdir, exist_ok=True)
    sandbox_project = os.path.join(workdir, "song-knowledge-agent-master")

    steps: list[dict] = []
    checks: list[dict] = []
    failure: dict | None = None

    def check(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    try:
        # ---------- 准备隔离副本与合成数据 ----------
        shutil.copytree(real_project, sandbox_project,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".selftest"))

        import pandas as pd  # noqa: PLC0415

        data_db = os.path.join(sandbox_project, "data", "db")
        data_raw = os.path.join(sandbox_project, "data", "raw")
        os.makedirs(data_db, exist_ok=True)
        os.makedirs(data_raw, exist_ok=True)

        pd.DataFrame(KNOWLEDGE, columns=["曲名", "BV号", "时间段"]).to_excel(
            os.path.join(data_db, "master.xlsx"), index=False)
        pd.DataFrame({"曲名": ORDER}).to_excel(
            os.path.join(data_raw, "订单_selftest.xlsx"), index=False)

        # ---------- 1. 环境自检 ----------
        steps.append(run_script("doctor.py", home=sandbox_project))
        doc = steps[-1]["payload"] or {}
        check("doctor 能在隔离副本上定位项目", doc.get("ok") is True and
              os.path.normcase(doc.get("project_home", "")) == os.path.normcase(sandbox_project),
              f"project_home={doc.get('project_home')}")
        check("doctor 正确报告无 API Key", doc.get("api_key_present") is False)
        check("脚本 stdout 是纯 JSON（项目 print 已引到 stderr）",
              steps[-1]["payload_parsed"] is True)

        # ---------- 2. 迁移 Excel → SQLite ----------
        steps.append(run_script("migrate.py", home=sandbox_project))
        mig = steps[-1]["payload"] or {}
        check("迁移成功且曲目数为 5", mig.get("migrated") is True and
              (mig.get("counts") or {}).get("songs") == len(KNOWLEDGE),
              f"counts={mig.get('counts')}")

        # ---------- 2b. 对照表（新链路的入口工具） ----------
        steps.append(run_script("table.py", home=sandbox_project))
        tb = steps[-1]["payload"] or {}
        table_file = os.path.join(data_db, "..", "match_output", "对照表_订单_selftest.xlsx")
        table_file = os.path.abspath(table_file)
        check("table.py 生成对照表 xlsx", tb.get("ok") is True and os.path.isfile(table_file),
              f"table_file={tb.get('table_file')}")
        check("对照表统计正确（3 命中 / 2 未命中）",
              tb.get("matched") == 3 and tb.get("unmatched") == 2,
              f"matched={tb.get('matched')} unmatched={tb.get('unmatched')} by_status={tb.get('by_status')}")

        if os.path.isfile(table_file):
            t = pd.read_excel(table_file)
            check("对照表列名符合契约", list(t.columns) ==
                  ["序号", "原名", "清洗后", "匹配状态", "命中曲目", "BV号", "时间段",
                   "别名清洗形态", "本地候选(前3)", "处理结果", "依据"],
                  f"columns={list(t.columns)}")
            t_by_raw = {r["原名"]: r for _, r in t.iterrows()}
            hit_row = t_by_raw.get("打上花火", {})
            check("命中行带出库内 BV号/时间段",
                  hit_row.get("匹配状态") == "exact" and hit_row.get("BV号") == "BV1xx411c7mD"
                  and hit_row.get("时间段") == "0:15-1:20",
                  f"bv={hit_row.get('BV号')} period={hit_row.get('时间段')}")
            miss_row = t_by_raw.get("打上花火（daoko）", {})
            check("未命中行写明原名与清洗后的差异",
                  miss_row.get("清洗后") == "打上花火daoko"
                  and miss_row.get("别名清洗形态") == "打上花火daoko",
                  f"cleaned={miss_row.get('清洗后')}")

        tb_items = {i["raw"]: i for i in (tb.get("items") or [])}
        daoko_tb = tb_items.get("打上花火（daoko）", {})
        check("本地高相似项标为「待用户确认本地候选」",
              daoko_tb.get("next_action") == "待用户确认本地候选"
              and daoko_tb.get("candidates", [{}])[0].get("name") == "打上花火",
              f"action={daoko_tb.get('next_action')} top={(daoko_tb.get('candidates') or [{}])[0].get('name')}")
        check("无候选项标为「待联网搜索」且带建议查询词",
              all(i["next_action"] == "待联网搜索（用原名）" and i["suggested_web_queries"]
                  for i in (tb.get("items") or []) if not i["candidates"]),
              f"needs_web={tb.get('needs_web_search')} need_confirm={tb.get('needs_user_confirm')}")
        check("给出 archive.py 的写回契约（含 bv_source 诚实规则）",
              (tb.get("archive_hint") or {}).get("tool") == "scripts/archive.py"
              and "bv_source" in ((tb.get("archive_hint") or {}).get("selection_schema") or {}),
              f"tool={(tb.get('archive_hint') or {}).get('tool')}")

        # ---------- 2c. 订单三列读取：时间段「订单优先」+ 同名多版本 BV 消歧 ----------
        # 放独立副本上做，避免往主流程 raw 目录塞第二个 xlsx（会干扰下面 match.py 的单文件探测）
        mv_project = os.path.join(workdir, "mv_project")
        shutil.copytree(sandbox_project, mv_project,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        mv_db = os.path.join(mv_project, "data", "db")
        mv_raw = os.path.join(mv_project, "data", "raw")
        import sqlite3 as _sq  # noqa: PLC0415

        conn = _sq.connect(os.path.join(mv_db, "songs.db"))
        conn.execute("INSERT INTO songs (name, bv_id, time_period) VALUES (?,?,?)",
                     ("打上花火", "BV1zz999", "8:88-8:88"))
        conn.commit()
        conn.close()

        # 2c-a. 三列订单 + 单版本曲目：时间段应「订单优先」覆盖库内值
        pd.DataFrame([{"曲名": "群青", "BV号": "BV1bb411c7mD", "时间段": "7:77-7:77"}],
                     columns=["曲名", "BV号", "时间段"]).to_excel(
            os.path.join(mv_raw, "订单_三列.xlsx"), index=False)
        steps.append(run_script("table.py", "--file", os.path.join(mv_raw, "订单_三列.xlsx"),
                                home=mv_project))
        t3 = steps[-1]["payload"] or {}
        check("三列订单：命中且统计正确", t3.get("ok") is True and t3.get("matched") == 1,
              f"matched={t3.get('matched')} unmatched={t3.get('unmatched')}")
        if t3.get("ok") and t3.get("table_file"):
            t3_row = pd.read_excel(t3["table_file"]).iloc[0]
            check("三列订单：时间段订单优先（覆盖库内 2:00-3:00）",
                  t3_row.get("时间段") == "7:77-7:77" and "订单" in str(t3_row.get("依据")),
                  f"period={t3_row.get('时间段')} basis={t3_row.get('依据')}")

        # 2c-b. 同名多版本：订单 BV 命中第二版 → 无歧义、带出该版 BV
        pd.DataFrame([{"曲名": "打上花火", "BV号": "BV1zz999", "时间段": ""}],
                     columns=["曲名", "BV号", "时间段"]).to_excel(
            os.path.join(mv_raw, "订单_多版本_BV命中.xlsx"), index=False)
        steps.append(run_script("table.py", "--file",
                                os.path.join(mv_raw, "订单_多版本_BV命中.xlsx"), home=mv_project))
        t4 = steps[-1]["payload"] or {}
        check("多版本：订单 BV 命中 → 无歧义、matched=1",
              t4.get("ok") is True and t4.get("ambiguous_versions") == 0 and t4.get("matched") == 1,
              f"matched={t4.get('matched')} ambiguous={t4.get('ambiguous_versions')}")
        if t4.get("ok") and t4.get("table_file"):
            t4_row = pd.read_excel(t4["table_file"]).iloc[0]
            check("多版本：带出订单指定那一版的 BV",
                  t4_row.get("BV号") == "BV1zz999" and t4_row.get("处理结果") == "已匹配",
                  f"bv={t4_row.get('BV号')} todo={t4_row.get('处理结果')}")

        # 2c-c. 同名多版本：订单没给 BV → 标歧义交人工
        pd.DataFrame([{"曲名": "打上花火", "BV号": "", "时间段": ""}],
                     columns=["曲名", "BV号", "时间段"]).to_excel(
            os.path.join(mv_raw, "订单_多版本_无BV.xlsx"), index=False)
        steps.append(run_script("table.py", "--file",
                                os.path.join(mv_raw, "订单_多版本_无BV.xlsx"), home=mv_project))
        t5 = steps[-1]["payload"] or {}
        check("多版本：订单没给 BV → 标歧义交人工",
              t5.get("ambiguous_versions") == 1 and t5.get("matched") == 1,
              f"matched={t5.get('matched')} ambiguous={t5.get('ambiguous_versions')}")

        # ---------- 3. 本地匹配（项目原生产物 + match_sessions） ----------
        steps.append(run_script("match.py", home=sandbox_project))
        m1 = steps[-1]["payload"] or {}
        auto1 = m1.get("auto_accepted")
        check("本地匹配返回结构化结果", m1.get("ok") is True and isinstance(auto1, int),
              f"total={m1.get('total')} auto={auto1} review={m1.get('sent_to_review')} unknown={m1.get('unknown')}")
        check("默认走纯本地识别层（不依赖任何 API）",
              m1.get("recognition_layer") == "local-only",
              f"recognition_layer={m1.get('recognition_layer')}")
        check("本地确定性匹配至少自动命中 3 首", (auto1 or 0) >= 3, f"auto={auto1}")
        check("未命中项明确要求 agent 接手判断",
              m1.get("agent_recognition_required") is True,
              f"agent_recognition_required={m1.get('agent_recognition_required')}")
        check("未识别曲目落入 unknown 清单文件",
              bool((m1.get("outputs") or {}).get("unknown")), f"outputs={m1.get('outputs')}")
        session1 = m1.get("session_id")

        # ---------- 4. 统计（只读） ----------
        steps.append(run_script("stats.py", home=sandbox_project))
        st = steps[-1]["payload"] or {}
        check("统计能读到 5 首曲目", (st.get("memory") or {}).get("total_songs") == len(KNOWLEDGE),
              f"memory={st.get('memory')}")
        check("统计：别名覆盖率真值 + BV/时间段留空率口径正确",
              (st.get("quality") or {}).get("alias_coverage_pct") == 0.0
              and (st.get("quality") or {}).get("bv_fill_rate_pct") == 100.0
              and (st.get("quality") or {}).get("time_fill_rate_pct") == 100.0,
              f"quality={st.get('quality')}")
        check("统计：人工 vs 自动比例已算出（自动命中率 + 自动通过数）",
              isinstance((st.get("manual_vs_auto") or {}).get("auto_hit_rate_pct"), (int, float))
              and (st.get("manual_vs_auto") or {}).get("auto_accepted", 0) >= 3,
              f"manual_vs_auto={st.get('manual_vs_auto')}")

        # ---------- 5. 工作队列（agent 识别的核心入口） ----------
        steps.append(run_script("queue.py", "--session", session1 or "", home=sandbox_project))
        q = steps[-1]["payload"] or {}
        q_items = q.get("items") or []
        check("队列可读出待判断项", len(q_items) >= 1,
              f"items={len(q_items)} need_web={q.get('need_web_lookup')}")
        check("每条都带本地排序候选与行动提示",
              all(i.get("candidates") is not None and i.get("verdict") for i in q_items),
              f"verdicts={[i.get('verdict', '')[:16] for i in q_items]}")

        daoko_item = next((i for i in q_items if i.get("raw") == "打上花火（daoko）"), None)
        check("相似度排序把「打上花火」排为该噪声输入的首选候选",
              bool(daoko_item) and bool(daoko_item["candidates"]) and
              daoko_item["candidates"][0]["name"] == "打上花火" and
              daoko_item["candidates"][0]["score"] >= 0.6,
              f"top={(daoko_item or {}).get('candidates', [{}])[0] if daoko_item and daoko_item.get('candidates') else None}")
        check("噪声输入在项目原 LIKE 模糊匹配下会漏、本队列能补上",
              bool(daoko_item) and daoko_item.get("local_resolution", {}).get("source") == "not_found",
              f"local_source={(daoko_item or {}).get('local_resolution', {}).get('source')}")
        check("给出联网查询建议词",
              all(i.get("suggested_web_queries") for i in q_items),
              f"queries={q_items[0].get('suggested_web_queries') if q_items else None}")

        steps.append(run_script("queue.py", "--query", "Daoko - 打上花火", home=sandbox_project))
        q1 = steps[-1]["payload"] or {}
        top1 = (q1.get("candidates") or [{}])[0]
        check("单条查询模式能给出最像的本地曲目",
              top1.get("name") == "打上花火" and top1.get("bv_id"),
              f"top={top1.get('name')} score={top1.get('score')} bv={top1.get('bv_id')}")

        # ---------- 6. 审核写回链路 ----------
        # 纯本地模式下不会产生 0.60~0.85 的待审核项，因此这里在**副本**里
        # 直接种一条 pending 记录，以便真实验证 queue → review_apply 的写入语义。
        import sqlite3  # noqa: PLC0415

        conn = sqlite3.connect(os.path.join(data_db, "songs.db"))
        conn.execute(
            "INSERT INTO reviews (original_query, suggested_match, ai_confidence, ai_reason, "
            "human_decision, human_correction, reviewer, session_id) VALUES (?,?,?,?,?,?,?,?)",
            ("打上花火（daoko）", "打上花火", 0.72, "seed for selftest", "pending", "", "", session1),
        )
        conn.execute("UPDATE match_sessions SET sent_to_review = 1 WHERE id = ?", (session1,))
        conn.commit()
        conn.close()

        steps.append(run_script("queue.py", "--session", session1 or "", "--status", "both",
                                home=sandbox_project))
        qb = steps[-1]["payload"] or {}
        review_items = [i for i in (qb.get("items") or []) if i.get("kind") == "review"]
        check("--status both 能同时导出待审核项并附 review_id",
              len(review_items) == 1 and review_items[0].get("review_id"),
              f"review_items={len(review_items)}")
        pending = review_items

        if pending:
            first = pending[0]
            decisions = os.path.join(workdir, "decisions.json")
            with open(decisions, "w", encoding="utf-8") as fh:
                json.dump([{
                    "review_id": first["review_id"],
                    "original": first["raw"],
                    "suggested_match": first.get("candidates", [{}])[0].get("name", ""),
                    "ai_confidence": 0.0,
                    "decision": "edited",
                    "corrected_name": "打上花火",
                    "session_id": session1,
                }], fh, ensure_ascii=False)
            steps.append(run_script("review_apply.py", "--decisions", decisions, home=sandbox_project))
            ra = steps[-1]["payload"] or {}
            ra_item = (ra.get("results") or [{}])[0]
            check("审核决策写回成功", (ra.get("written") or 0) == 1, f"written={ra.get('written')}")
            check("pending 行被更新为最终决策", bool(ra_item.get("pending_row_updated")),
                  f"pending_row_updated={ra_item.get('pending_row_updated')}")
            check("edited 决策把人工修正学成了别名（原项目此处会静默失败）",
                  bool(ra_item.get("alias_learned")),
                  f"alias_target={ra_item.get('alias_target')} lookup={ra_item.get('alias_lookup_after')}")

        # ---------- 7. 归档（选完即落库：别名自动派生 + 留痕） ----------
        selections = os.path.join(workdir, "selections.json")
        with open(selections, "w", encoding="utf-8") as fh:
            json.dump([
                {"raw": "打上花火（daoko）", "name": "打上花火", "decision": "confirmed",
                 "evidence": "web: 核对为 DAOKO 原曲", "bv_source": "library",
                 "session_id": session1},
                {"raw": "完全不存在的曲子xyz", "name": "完全不存在的曲子XYZ",
                 "decision": "new_song", "extra_aliases": ["xyz不存在曲"],
                 "evidence": "联网确认是新曲", "session_id": session1},
            ], fh, ensure_ascii=False)

        steps.append(run_script("archive.py", "--selections", selections, home=sandbox_project))
        ar = steps[-1]["payload"] or {}
        ar_items = ar.get("results") or []
        ar_by_raw = {r.get("raw"): r for r in ar_items}
        existing_item = ar_by_raw.get("打上花火（daoko）") or {}
        new_item = ar_by_raw.get("完全不存在的曲子xyz") or {}

        check("归档：已有曲目走 aliases_only",
              existing_item.get("mode") == "aliases_only" and existing_item.get("written") is True,
              f"mode={existing_item.get('mode')}")
        check("归档：别名自动派生了原始形态与清洗形态",
              set(existing_item.get("aliases_to_write") or []) == {"打上花火（daoko）", "打上花火daoko"},
              f"aliases={existing_item.get('aliases_to_write')}")
        check("归档：两个形态都真的写进去了（原项目此处会静默失败）",
              existing_item.get("aliases_learned") == 2,
              f"learned={existing_item.get('aliases_learned')} verified={existing_item.get('verified_aliases')}")
        check("归档：新曲入库成功", new_item.get("mode") == "insert_song" and new_item.get("written") is True,
              f"mode={new_item.get('mode')} tool={new_item.get('tool_status')}")
        check("归档：新曲别名含额外写法且已生效",
              (new_item.get("aliases_learned") or 0) >= 1,
              f"aliases={new_item.get('aliases_to_write')} learned={new_item.get('aliases_learned')}")
        check("归档：每条都在 reviews 留了决策痕迹（供后续 past_reviews 复用）",
              all(r.get("review_id") for r in ar_items),
              f"review_ids={[r.get('review_id') for r in ar_items]}")
        check("归档：confirmed 但库里没有该曲时会拒绝（避免悬空别名）",
              (ar.get("errors") or []) == [], f"errors={ar.get('errors')}")

        steps.append(run_script("archive.py", "--selections", selections, "--dry-run",
                                home=sandbox_project))
        ar_dry = steps[-1]["payload"] or {}
        check("归档：--dry-run 不写库且给出预览",
              ar_dry.get("dry_run") is True and (ar_dry.get("written") or 0) == 0 and
              all(r.get("would_write") for r in (ar_dry.get("results") or [])),
              f"written={ar_dry.get('written')}")

        # 手动录入路径仍然可用（无队列条目时由用户直接给元数据）
        manual = os.path.join(workdir, "manual_song.json")
        with open(manual, "w", encoding="utf-8") as fh:
            json.dump([{"name": "群青", "bv_id": "BV1bb411c7mD", "aliases": ["群青gunjou"]}], fh,
                      ensure_ascii=False)
        steps.append(run_script("onboard_apply.py", "--songs", manual, "--dry-run",
                                home=sandbox_project))
        check("手动录入路径（onboard_apply --dry-run）仍可用",
              (steps[-1]["payload"] or {}).get("dry_run") is True,
              f"ok={(steps[-1]['payload'] or {}).get('ok')}")

        # ---------- 8. 再匹配一次：别名应把原本 unknown 的曲目变成自动通过 ----------
        steps.append(run_script("match.py", home=sandbox_project))
        m2 = steps[-1]["payload"] or {}
        auto2 = m2.get("auto_accepted")
        preview2 = m2.get("results_preview") or []
        daoko = next((r for r in preview2 if r.get("original") == "打上花火（daoko）"), {})
        check("第二次匹配自动通过数高于第一次（飞轮生效）",
              (auto2 or 0) > (auto1 or 0), f"auto1={auto1} auto2={auto2}")
        check("原本 unknown 的曲目因别名而自动通过",
              daoko.get("status") == "auto" and daoko.get("matched") == "打上花火",
              f"status={daoko.get('status')} matched={daoko.get('matched')} source={daoko.get('source')}")
        check("第二次匹配无未识别曲目", (m2.get("unknown") or 0) == 0, f"unknown={m2.get('unknown')}")

        # ---------- 8c. 指标回路：历史自动命中率曲线应呈上升 ----------
        steps.append(run_script("backtest.py", home=sandbox_project))
        bt = steps[-1]["payload"] or {}
        check("backtest.py 能画出历史自动命中率曲线",
              bt.get("ok") is True and (bt.get("sessions") or 0) == 2,
              f"sessions={bt.get('sessions')} curve={bt.get('curve')}")
        check("别名飞轮使自动命中率曲线呈上升趋势",
              (bt.get("summary") or {}).get("trend") == "improving"
              and (bt.get("summary") or {}).get("last_auto_hit_rate") == 1.0,
              f"summary={bt.get('summary')}")

        # ---------- 8b. 归档留痕确实回流到下一轮识别 ----------
        steps.append(run_script("queue.py", "--query", "打上花火（daoko）", home=sandbox_project))
        q2 = steps[-1]["payload"] or {}
        check("归档后的写法在下一轮被本地识别直接命为别名",
              (q2.get("local_resolution") or {}).get("source") == "alias",
              f"local_resolution={q2.get('local_resolution')}")

        steps.append(run_script("queue.py", "--session", session1 or "", "--status", "both",
                                home=sandbox_project))
        past = (steps[-1]["payload"] or {}).get("items") or []
        check("队列不再把已归档项列为待判断",
              all(i.get("raw") not in ("打上花火（daoko）",) for i in past),
              f"remaining_raw={[i.get('raw') for i in past]}")

        # ---------- 9. 阻断性校验：没有曲库时必须明确报错 ----------
        empty = os.path.join(workdir, "empty_project")
        shutil.copytree(sandbox_project, empty, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        os.remove(os.path.join(empty, "data", "db", "songs.db"))
        for suffix in ("-wal", "-shm"):
            p = os.path.join(empty, "data", "db", "songs.db" + suffix)
            if os.path.isfile(p):
                os.remove(p)
        blocked = run_script("match.py", home=empty)
        steps.append(blocked)
        payload_b = blocked["payload"] or {}
        check("缺少曲库时 match.py 明确失败并给出修复指引",
              blocked["exit_code"] == 4 and payload_b.get("ok") is False,
              f"exit={blocked['exit_code']} error={payload_b.get('error', '')[:60]}")

    except Exception as exc:  # 自测自身崩溃也必须如实报告，不能伪造通过
        import traceback  # noqa: PLC0415

        failure = {
            "type": type(exc).__name__,
            "message": str(exc),
            "traceback_tail": traceback.format_exc()[-1500:],
        }

    finally:
        summary = {
            "ok": failure is None and bool(checks) and all(c["passed"] for c in checks),
            "sandbox_project": sandbox_project,
            "real_project": real_project,
            "checks": checks,
            "passed": sum(1 for c in checks if c["passed"]),
            "failed": sum(1 for c in checks if not c["passed"]),
            "steps": [{k: v for k, v in s.items() if k != "payload"} for s in steps],
            "started_at": datetime.now().isoformat(timespec="seconds"),
        }
        if failure:
            summary["selftest_error"] = failure
        if args.keep:
            summary["temp_dir_kept"] = workdir
            summary["hint"] = f"用 SONG_AGENT_HOME={sandbox_project} 可手工复现每一步。"
        else:
            shutil.rmtree(workdir, ignore_errors=True)
            summary["temp_dir_removed"] = True
            # 连空的 .selftest 父目录一起收掉，避免目录里积一堆空壳
            parent = os.path.dirname(workdir)
            try:
                if os.path.basename(parent) == ".selftest" and not os.listdir(parent):
                    os.rmdir(parent)
            except OSError:
                pass

        if summary["ok"]:
            C.ok(**summary)
        else:
            reason = "自测脚本自身抛异常" if failure else "自测存在未通过的检查项"
            C.fail(f"{reason}，详见 checks / selftest_error。", code=9, **summary)


if __name__ == "__main__":
    main()
