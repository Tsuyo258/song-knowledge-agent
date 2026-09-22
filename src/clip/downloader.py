"""
B站下载器 — 根据匹配结果批量下载视频/音频

改编自 cut/run_download.py，支持程序化调用。
"""
import os
import re
import yt_dlp


class BiliDownloader:
    """批量下载 B站 视频/音频（根据 BV 号）"""

    def __init__(self, output_dir: str):
        """
        Args:
            output_dir: 下载目标目录
        """
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)

    def _scan_existing(self) -> set[str]:
        """扫描已有 BV 号"""
        existing = set()
        if not os.path.exists(self.output_dir):
            return existing
        for f in os.listdir(self.output_dir):
            m = re.match(r'^(BV[0-9A-Za-z]+)', f)
            if m:
                existing.add(m.group(1))
        return existing

    def download_batch(self, records: list[dict], mode: str = "video") -> dict:
        """
        批量下载。

        Args:
            records: 匹配结果列表，每条包含 'BV号'
            mode:    'video' 或 'audio'

        Returns:
            {'success': int, 'skipped': int, 'failed': int, 'total': int}
        """
        existing = self._scan_existing()
        print(f"已有文件: {len(existing)} 个（自动跳过）")

        success = skipped = failed = 0
        bv_list = []

        for rec in records:
            bv = str(rec.get("BV号", "")).strip()
            if bv and bv.startswith("BV") and bv not in bv_list:
                bv_list.append(bv)

        total = len(bv_list)
        print(f"待下载: {total} 个 ({mode})")

        for i, bv in enumerate(bv_list, 1):
            if bv in existing:
                print(f"[{i}/{total}] ⏩ {bv} 已存在，跳过")
                skipped += 1
                continue

            print(f"[{i}/{total}] 📥 下载 {bv} ...")
            if self._download_one(bv, mode):
                success += 1
            else:
                failed += 1

        result = {"success": success, "skipped": skipped,
                  "failed": failed, "total": total}
        print(f"下载完成: 新增 {success}, 跳过 {skipped}, 失败 {failed}")
        return result

    def _download_one(self, bv_id: str, mode: str) -> bool:
        url = f"https://www.bilibili.com/video/{bv_id}"

        if mode == "audio":
            ydl_opts = {
                'outtmpl': os.path.join(self.output_dir, f"{bv_id}.%(ext)s"),
                'ignoreerrors': True,
                'quiet': True,
                'no_warnings': True,
                'format': 'bestaudio',
                'postprocessors': [{
                    'key': 'FFmpegExtractAudio',
                    'preferredcodec': 'mp3',
                    'preferredquality': '192',
                }],
            }
        else:
            ydl_opts = {
                'outtmpl': os.path.join(self.output_dir, f"{bv_id}.%(ext)s"),
                'ignoreerrors': True,
                'quiet': True,
                'no_warnings': True,
                'format': 'best[height<=480]/bestvideo+bestaudio/best',
                'merge_output_format': 'mp4',
            }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
        except Exception as e:
            print(f"  ❌ 下载异常: {e}")
            return False

        # 验证
        if os.path.exists(self.output_dir):
            for f in os.listdir(self.output_dir):
                if f.startswith(bv_id):
                    mb = os.path.getsize(os.path.join(self.output_dir, f)) / (1024 * 1024)
                    print(f"  ✅ {f} ({mb:.1f} MB)")
                    return True

        print(f"  ❌ 未找到下载文件")
        return False
