import os
import glob
import sys
from datetime import datetime
from src.builder import load_raw_files, sync_to_sqlite
from src.merger import merge
from src.versioning import backup
from src.logger import log_added
from src.matcher import run_match
from config import Config
import pandas as pd


def ensure_dirs():
    for p in Config.PATHS.values():
        if isinstance(p, str) and '.' not in os.path.basename(p):
            os.makedirs(p, exist_ok=True)


def build():
    print("\n=== 构建数据库 ===")

    df_new = load_raw_files()

    if df_new.empty:
        print("❌ 没有检测到 raw 数据")
        return

    backup(Config.PATHS["master"], Config.PATHS["history"])

    if os.path.exists(Config.PATHS["master"]):
        df_master = pd.read_excel(Config.PATHS["master"])
    else:
        df_master = pd.DataFrame(columns=['曲名','BV号','时间段'])

    df_all, added = merge(df_master, df_new)

    df_all.to_excel(Config.PATHS["master"], index=False)

    log_added(added, Config.PATHS["logs"])

    # v2: 双写至 SQLite
    sync_to_sqlite(df_all, added)

    print(f"✅ 构建完成，新增加 {len(added)} 条")


def choose_match_file():
    folder = Config.PATHS["raw"]

    files = glob.glob(os.path.join(folder, "*.xlsx"))

    if not files:
        print("❌ 没有找到可匹配文件")
        return None

    print("\n请选择要匹配的文件：")
    for i, f in enumerate(files, 1):
        print(f"{i}. {os.path.basename(f)}")

    while True:
        try:
            choice = int(input("输入编号: "))
            if 1 <= choice <= len(files):
                return files[choice - 1]
        except:
            pass
        print("输入无效，请重试")


def match():
    print("\n=== 执行匹配 ===")

    file = choose_match_file()
    if not file:
        return

    run_match(file)
    print("✅ 匹配完成")


# ================================================================
# v2 功能（新增）
# ================================================================

def smart_match():
    """v2 智能匹配：使用 SongMatchingAgent。"""
    print("\n=== 执行智能匹配 (v2 Agent) ===")

    file = choose_match_file()
    if not file:
        return

    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")

    from src.agent.song_matching_agent import SongMatchingAgent

    agent = SongMatchingAgent()
    result = agent.run({
        "input_file": file,
        "session_id": session_id,
    })

    print("\n" + "=" * 40)
    print(" 智能匹配结果摘要 ")
    print("=" * 40)
    print(f"  总计:      {result.get('total', 0)}")
    print(f"  自动通过:  {result.get('auto_accepted', 0)}")
    print(f"  待审核:    {result.get('sent_to_review', 0)}")
    print(f"  未识别:    {result.get('unknown', 0)}")

    review_count = result.get("sent_to_review", 0)
    unknown_count = result.get("unknown", 0)

    if review_count > 0:
        print(f"\n  [TIP] {review_count} songs pending review (menu option 4)")
    if unknown_count > 0:
        print(f"  [TIP] {unknown_count} songs unknown (menu option 5)")

    print("✅ 智能匹配完成")


def review_pending():
    """v2 人工审核：CLI 交互式审核待定匹配。"""
    print("\n=== 审核待定匹配 (Human-in-the-Loop) ===")

    from src.review.cli_reviewer import CLIReviewer
    from src.memory.memory_manager import MemoryManager

    memory = MemoryManager()
    db = memory.songs.db

    sessions = db.fetchall(
        "SELECT id, input_file, sent_to_review FROM match_sessions "
        "WHERE sent_to_review > 0 ORDER BY started_at DESC LIMIT 5"
    )

    if not sessions:
        print("没有待审核的匹配记录。")
        return

    print("\n最近的匹配会话：")
    for i, s in enumerate(sessions, 1):
        print(f"  {i}. {s['id']} - {os.path.basename(s['input_file'])} "
              f"({s['sent_to_review']} pending)")

    try:
        choice = int(input("\n选择会话编号（0 取消）: "))
        if choice == 0:
            return
        session = sessions[choice - 1]
    except (ValueError, IndexError):
        print("无效选择")
        return

    session_id = session["id"]

    pending = memory.reviews.get_pending_reviews(session_id)
    if not pending:
        print("该会话没有待审核项。")
        return

    review_items = []
    for p in pending:
        review_items.append({
            "original": p["original_query"],
            "ai_suggestion": p["suggested_match"],
            "confidence": p["ai_confidence"],
            "ai_reason": p.get("ai_reason", ""),
            "review_id": p["id"],
        })

    reviewer = CLIReviewer()
    decisions = reviewer.review_batch(review_items)

    for item, decision in zip(review_items, decisions):
        memory.record_review(
            original_query=item["original"],
            suggested_match=item["ai_suggestion"],
            ai_confidence=item["confidence"],
            human_decision=decision["decision"],
            human_correction=decision.get("corrected_name", ""),
            ai_reason=item.get("ai_reason", ""),
            reviewer="cli_user",
            session_id=session_id,
        )
        memory.reviews.update(item["review_id"], {
            "human_decision": decision["decision"],
            "human_correction": decision.get("corrected_name", ""),
            "reviewer": "cli_user",
            "reviewed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })

    print(f"\n✅ 审核完成：{len(decisions)} songs processed")


def onboard_new_songs():
    """v2 导入新歌：将未知曲目录入知识库。"""
    print("\n=== 导入新歌 (Onboarding) ===")

    from src.agent.onboarding_agent import OnboardingAgent
    from src.memory.memory_manager import MemoryManager

    memory = MemoryManager()
    db = memory.songs.db

    sessions = db.fetchall(
        "SELECT id, input_file, unknown FROM match_sessions "
        "WHERE unknown > 0 ORDER BY started_at DESC LIMIT 5"
    )

    if not sessions:
        print("没有未识别的曲目记录。")
        manual = input("是否手动输入新歌？(y/n): ").strip().lower()
        if manual != 'y':
            return
        agent = OnboardingAgent()
        agent.run_interactive()
        return

    print("\n最近的匹配会话：")
    for i, s in enumerate(sessions, 1):
        print(f"  {i}. {s['id']} - {os.path.basename(s['input_file'])} "
              f"({s['unknown']} unknown)")

    try:
        choice = int(input("\n选择会话编号（0 手动输入）: "))
        if choice == 0:
            agent = OnboardingAgent()
            agent.run_interactive()
            return
        session = sessions[choice - 1]
    except (ValueError, IndexError):
        print("无效选择")
        return

    session_id = session["id"]
    input_file = session["input_file"]
    base_name = os.path.splitext(os.path.basename(input_file))[0]
    unknown_path = os.path.join(Config.PATHS["match_output"],
                                f"unknown_{base_name}.xlsx")

    agent = OnboardingAgent()

    if os.path.exists(unknown_path):
        df = pd.read_excel(unknown_path)
        unknown_list = df.to_dict(orient="records")
        agent.run({"unknown_songs": unknown_list, "session_id": session_id})
    else:
        print(f"未找到文件: {unknown_path}")
        agent.run_interactive()


def migrate_data():
    """v2 数据迁移：Excel → SQLite。"""
    print("\n=== 迁移数据 (Excel -> SQLite) ===")

    from src.storage.migration import migrate_excel_to_sqlite, is_migration_needed

    if not is_migration_needed():
        print("数据库已有数据。是否重新迁移？（会跳过重复记录）")
        confirm = input("确认重新迁移？(y/n): ").strip().lower()
        if confirm != 'y':
            print("已取消")
            return

    stats = migrate_excel_to_sqlite(Config.PATHS["master"], Config.PATHS["match_output"])
    print(f"\n✅ 迁移完成")


def view_stats():
    """v2 查看统计：Memory 统计 + 评测指标。"""
    print("\n=== 系统统计 ===")

    from src.memory.memory_manager import MemoryManager
    memory = MemoryManager()

    stats = memory.get_memory_stats()
    print("\n-- Memory 统计 --")
    print(f"  曲目总数:     {stats['total_songs']}")
    print(f"  别名总数:     {stats['total_aliases']}")
    print(f"  审核记录:     {stats['total_reviews']}")
    print(f"  别名覆盖率:   {stats['alias_coverage']}%")

    review_stats = memory.reviews.get_stats()
    print(f"\n-- 审核统计 --")
    print(f"  总计:         {review_stats['total']}")
    print(f"  已批准:       {review_stats['approved']}")
    print(f"  已编辑:       {review_stats['edited']}")
    print(f"  已拒绝:       {review_stats['rejected']}")
    print(f"  待审核:       {review_stats['pending']}")

    db = memory.songs.db
    sessions = db.fetchall(
        "SELECT * FROM match_sessions ORDER BY started_at DESC LIMIT 5"
    )
    if sessions:
        print(f"\n-- 最近匹配会话 --")
        for s in sessions:
            print(f"  {s['id']}: {os.path.basename(s['input_file'])} "
                  f"total={s['total_songs']} auto={s['auto_accepted']} "
                  f"review={s['sent_to_review']} unknown={s['unknown']}")

    aliases = db.fetchall(
        "SELECT date(created_at) as dt, COUNT(*) as cnt "
        "FROM aliases GROUP BY dt ORDER BY dt DESC LIMIT 10"
    )
    if aliases:
        print(f"\n-- 别名增长趋势（近10天）--")
        for a in aliases:
            print(f"  {a['dt']}: +{a['cnt']} aliases")

    print()


def auto_clip_after_match():
    """v2 自动剪辑：匹配结果 → 自动剪辑（菜单 8）"""
    print("\n=== 自动剪辑（匹配 → 剪辑）===")

    from src.clip.clip_bridge import run_auto_clip

    # 选择模式
    print("请选择剪辑模式:")
    print("  1 - 视频 (MP4, 带片头)")
    print("  2 - 音频 (MP3, 带片头)")
    mode_choice = input("请选择 (1/2): ").strip()
    mode = "video" if mode_choice == "1" else "audio"

    quality = "quality"
    if mode == "video":
        print("\n质量选择:")
        print("  1 - 高质量 (1080p, 文件大)")
        print("  2 - 快速 (480p, 文件小)")
        qc = input("请选择 (1/2): ").strip()
        quality = "quality" if qc == "1" else "fast"

    # 是否先下载
    dl = input("\n是否先下载缺失的视频/音频？(y/n): ").strip().lower()
    download_first = (dl == 'y')

    run_auto_clip(mode=mode, quality=quality, download_first=download_first)


def full_pipeline():
    """v2 完整流水线：匹配 + 下载 + 剪辑（菜单 9）"""
    from src.clip.clip_bridge import run_full_pipeline
    run_full_pipeline()


def main_menu():
    if not Config.validate():
        sys.exit(1)

    while True:
        print("\n" + "=" * 40)
        print(" 随舞数据处理工具 v2.1 ")
        print("=" * 40)
        print("v1 功能:")
        print("  1. 构建数据库")
        print("  2. 执行匹配 (v1)")
        print("v2 功能:")
        print("  3. 执行智能匹配 (v2 Agent)")
        print("  4. 审核待定匹配 (Human Review)")
        print("  5. 导入新歌 (Onboarding)")
        print("  6. 迁移数据 (Excel -> SQLite)")
        print("  7. 查看统计 (Metrics)")
        print("v2.1 剪辑集成:")
        print("  8. 自动剪辑 (Match → Clip)")
        print("  9. 一键流水线 (Match → Download → Clip)")
        print("  0. 退出")
        print("-" * 40)

        choice = input("请选择: ").strip()

        if choice == "1":
            build()
        elif choice == "2":
            match()
        elif choice == "3":
            smart_match()
        elif choice == "4":
            review_pending()
        elif choice == "5":
            onboard_new_songs()
        elif choice == "6":
            migrate_data()
        elif choice == "7":
            view_stats()
        elif choice == "8":
            auto_clip_after_match()
        elif choice == "9":
            full_pipeline()
        elif choice == "0":
            print("退出")
            break
        else:
            print("❌ 无效输入")


if __name__ == "__main__":
    ensure_dirs()
    main_menu()
