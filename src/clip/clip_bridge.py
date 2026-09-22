"""
Clip Bridge — 匹配 → 剪辑 桥接层

连接 SongMatchingAgent 的输出与 VideoClipEngine/AudioClipEngine，
实现：匹配完成 → 自动下载 → 自动剪辑 的完整自动化流水线。
"""
import os
import glob
import pandas as pd
from datetime import datetime
from config import Config
from src.clip.video_editor import VideoClipEngine
from src.clip.audio_editor import AudioClipEngine
from src.clip.downloader import BiliDownloader


# ================================================================
# 默认路径配置（可被外部覆盖）
# ================================================================

DEFAULT_VIDEO_DIR = os.path.join(Config.BASE_DIR, "..", "cut", "input_video")
DEFAULT_MUSIC_DIR = os.path.join(Config.BASE_DIR, "..", "cut", "input_music")
DEFAULT_OUTPUT_DIR = os.path.join(Config.BASE_DIR, "..", "cut", "output")


def _resolve_path(path: str, fallback: str) -> str:
    """解析路径，若不存在则回退到 fallback 并自动创建。"""
    if os.path.exists(path):
        return path
    os.makedirs(fallback, exist_ok=True)
    return fallback


def list_match_outputs() -> list[str]:
    """列出 match_output 目录中所有 auto-matched 文件。"""
    out_dir = Config.PATHS["match_output"]
    if not os.path.exists(out_dir):
        return []
    files = glob.glob(os.path.join(out_dir, "matched_auto_*.xlsx"))
    return sorted(files, key=os.path.getmtime, reverse=True)


def select_match_file() -> str | None:
    """交互式选择匹配结果文件。"""
    files = list_match_outputs()
    if not files:
        print("❌ 没有找到匹配结果文件 (matched_auto_*.xlsx)")
        print("   请先执行智能匹配（菜单 3）")
        return None

    print("\n可用的匹配结果文件:")
    for i, f in enumerate(files, 1):
        name = os.path.basename(f)
        size = os.path.getsize(f)
        mtime = datetime.fromtimestamp(os.path.getmtime(f))
        print(f"  {i}. {name} ({size}B, {mtime.strftime('%m-%d %H:%M')})")

    while True:
        try:
            choice = int(input("\n选择文件编号 (0 取消): ").strip())
            if choice == 0:
                return None
            if 1 <= choice <= len(files):
                return files[choice - 1]
        except ValueError:
            pass
        print("输入无效，请重试")


def load_match_results(file_path: str) -> list[dict]:
    """加载匹配结果，返回 records 列表。"""
    df = pd.read_excel(file_path)
    records = df.to_dict(orient="records")
    # 标准化字段名
    for r in records:
        # 兼容不同列名
        if "BV号" not in r and "bv_id" in r:
            r["BV号"] = r["bv_id"]
        if "时间段" not in r and "time_period" in r:
            r["时间段"] = r["time_period"]
    print(f"加载匹配结果: {len(records)} 条")
    return records


def run_auto_clip(match_file: str = None,
                  mode: str = "video",
                  quality: str = "quality",
                  video_dir: str = None,
                  music_dir: str = None,
                  output_dir: str = None,
                  download_first: bool = False) -> bool:
    """
    一键自动化：匹配结果 → [下载] → 剪辑 → 成品

    Args:
        match_file:     匹配结果文件路径（None 则交互选择）
        mode:           'video' | 'audio'
        quality:        'fast' | 'quality' (仅 video)
        video_dir:      视频目录
        music_dir:      音频目录
        output_dir:     成品输出目录
        download_first: 是否先下载缺失的视频/音频

    Returns:
        是否成功
    """
    # 1. 选择匹配文件
    if match_file is None:
        match_file = select_match_file()
    if not match_file or not os.path.exists(match_file):
        print("❌ 未选择有效的匹配文件")
        return False

    # 2. 加载匹配结果
    records = load_match_results(match_file)
    if not records:
        print("❌ 匹配结果为空")
        return False

    # 过滤掉没有 BV 号的记录
    valid_records = [r for r in records if str(r.get("BV号", "")).strip().startswith("BV")]
    if len(valid_records) < len(records):
        print(f"⚠️ {len(records) - len(valid_records)} 条无 BV 号，已过滤")
    if not valid_records:
        print("❌ 没有有效的 BV 号")
        return False

    # 3. 路径设置
    vdir = video_dir or os.path.abspath(DEFAULT_VIDEO_DIR)
    mdir = music_dir or os.path.abspath(DEFAULT_MUSIC_DIR)
    odir = output_dir or os.path.abspath(DEFAULT_OUTPUT_DIR)

    base_name = os.path.splitext(os.path.basename(match_file))[0]
    # 去掉 matched_auto_ 前缀
    if base_name.startswith("matched_auto_"):
        base_name = base_name[len("matched_auto_"):]

    # 4. 可选：先下载
    if download_first:
        print("\n--- 阶段 1: 下载 ---")
        if mode == "video":
            dl = BiliDownloader(vdir)
        else:
            dl = BiliDownloader(mdir)
        dl.download_batch(valid_records, mode)
        print()

    # 5. 检查文件是否存在
    if mode == "video":
        target_dir = vdir
        ext = ".mp4"
        intro_name = "intro.mp4"
    else:
        target_dir = mdir
        ext = ".mp3"
        intro_name = "intro.mp3"

    missing = []
    for r in valid_records:
        bv = str(r.get("BV号", "")).strip()
        fpath = os.path.join(target_dir, f"{bv}{ext}")
        if not os.path.exists(fpath):
            missing.append(bv)

    if missing:
        print(f"\n⚠️ 缺少 {len(missing)} 个{ext}文件:")
        for bv in missing[:10]:
            print(f"   - {bv}{ext}")
        if len(missing) > 10:
            print(f"   ... 等共 {len(missing)} 个")
        ans = input("\n是否继续剪辑（跳过缺失项）？(y/n): ").strip().lower()
        if ans != 'y':
            print("已取消")
            return False

    # 检查 intro
    intro_path = os.path.join(target_dir, intro_name)
    if not os.path.exists(intro_path):
        print(f"⚠️ 片头文件不存在: {intro_path}")
        print("  将不使用片头继续...")

    # 6. 执行剪辑
    print(f"\n--- 阶段 2: 剪辑 ({mode}) ---")
    output_name = f"{base_name}.mp4" if mode == "video" else f"{base_name}.mp3"

    if mode == "video":
        engine = VideoClipEngine(
            input_video_dir=target_dir,
            output_dir=odir,
        )
        ok = engine.process(valid_records, intro_file=intro_path,
                           output_name=output_name, quality=quality)
    else:
        engine = AudioClipEngine(
            input_music_dir=target_dir,
            output_dir=odir,
        )
        ok = engine.process(valid_records, intro_file=intro_path,
                           output_name=output_name)

    if ok:
        output_path = os.path.join(odir, output_name)
        print(f"\n✅ 自动化剪辑完成！")
        print(f"   成品: {output_path}")
        if os.path.exists(output_path):
            mb = os.path.getsize(output_path) / (1024 * 1024)
            print(f"   大小: {mb:.1f} MB")
    else:
        print("\n❌ 剪辑过程出现错误，请查看日志")

    return ok


def run_full_pipeline() -> bool:
    """
    完整自动化流水线：
    匹配(菜单3) → 下载 → 剪辑

    一站式：从原始订单到成品视频。
    """
    print("\n" + "=" * 50)
    print("  完整自动化流水线")
    print("  Smart Match → Download → Clip → Done")
    print("=" * 50)

    # Step 1: 选择要匹配的文件
    from src.matcher import choose_match_file
    input_file = choose_match_file()
    if not input_file:
        return False

    # Step 2: 智能匹配
    print("\n[1/3] 执行智能匹配...")
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    from src.agent.song_matching_agent import SongMatchingAgent
    agent = SongMatchingAgent()
    result = agent.run({
        "input_file": input_file,
        "session_id": session_id,
    })

    auto_count = result.get("auto_accepted", 0)
    print(f"  自动通过: {auto_count}")

    if auto_count == 0:
        print("❌ 没有自动匹配成功的曲目，无法继续剪辑")
        return False

    # Step 3: 找到刚生成的 matched_auto 文件
    base_name = os.path.splitext(os.path.basename(input_file))[0]
    auto_file = os.path.join(Config.PATHS["match_output"],
                            f"matched_auto_{base_name}.xlsx")
    if not os.path.exists(auto_file):
        print(f"❌ 未找到匹配输出: {auto_file}")
        return False

    # Step 4: 选择模式
    print("\n[2/3] 选择剪辑模式:")
    print("  1 - 视频 (MP4, 带片头)")
    print("  2 - 音频 (MP3, 带片头)")
    mode_choice = input("请选择 (1/2): ").strip()
    mode = "video" if mode_choice == "1" else "audio"

    quality = "quality"
    if mode == "video":
        print("\n  质量选择:")
        print("  1 - 高质量 (1080p, 文件大)")
        print("  2 - 快速 (480p, 文件小)")
        qc = input("  请选择 (1/2): ").strip()
        quality = "quality" if qc == "1" else "fast"

    # Step 5: 下载 + 剪辑
    print(f"\n[3/3] 下载并剪辑 ({mode})...")
    ok = run_auto_clip(
        match_file=auto_file,
        mode=mode,
        quality=quality,
        download_first=True,
    )

    return ok
