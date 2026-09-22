"""
音频剪辑引擎 — 从匹配结果自动剪辑音频

改编自 cut/audio_editor.py，支持程序化调用（非交互式）。
输入：匹配后的 DataFrame（含 BV号、时间段）
输出：带片头的剪辑拼接成品 MP3
"""
import os
import subprocess
import re
import json
from datetime import datetime


class AudioClipEngine:
    """非交互式音频剪辑引擎 — 接收匹配结果，自动剪辑"""

    def __init__(self, input_music_dir: str, output_dir: str,
                 cutting_dir: str = None, log_file: str = None):
        """
        Args:
            input_music_dir: 已下载音频的目录（BV号.mp3）
            output_dir:      成品输出目录
            cutting_dir:     中间剪辑片段目录
            log_file:        日志文件路径
        """
        self.input_music_dir = input_music_dir
        self.output_dir = output_dir
        self.cutting_dir = cutting_dir or os.path.join(output_dir, "cutting_music")
        self.log_file = log_file or os.path.join(output_dir, "clip_audio_log.txt")

        for d in [self.input_music_dir, self.output_dir, self.cutting_dir]:
            os.makedirs(d, exist_ok=True)

        self._setup_logging()

    # ================================================================
    # 日志
    # ================================================================

    def _setup_logging(self):
        self._log(f"=== AudioClipEngine 初始化 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ===")

    def _log(self, message: str):
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        msg = f"[{timestamp}] {message}"
        print(msg)
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(msg + "\n")
        except:
            pass

    # ================================================================
    # FFmpeg 工具方法
    # ================================================================

    def _run_ffmpeg(self, cmd: list, timeout: int = 300) -> tuple[int, str, str]:
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                universal_newlines=True, encoding='utf-8', errors='replace')
            stdout, stderr = p.communicate(timeout=timeout)
            return p.returncode, stdout, stderr
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            return -1, "", "超时"
        except Exception as e:
            return -1, "", str(e)

    def _get_audio_info(self, path: str) -> dict | None:
        cmd = ["ffprobe", "-i", path, "-hide_banner", "-v", "quiet",
               "-print_format", "json", "-show_format", "-show_streams"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=30)
            if r.returncode == 0 and r.stdout.strip():
                return json.loads(r.stdout)
        except:
            pass
        return None

    def _time_to_seconds(self, time_str: str) -> float | None:
        if not time_str or str(time_str).strip() == '':
            return None
        parts = str(time_str).strip().split(':')
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        elif len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        raise ValueError(f"无效时间格式: {time_str}")

    def _validate_time_format(self, time_range) -> bool:
        if not time_range or str(time_range).strip() == '' or str(time_range) == 'nan':
            return True
        s = str(time_range).strip()
        if not re.match(r'^\d+:\d+(:\d+)?-\d+:\d+(:\d+)?$', s):
            return False
        try:
            a, b = s.split('-')
            return self._time_to_seconds(b) > self._time_to_seconds(a)
        except:
            return False

    # ================================================================
    # 核心：处理匹配结果
    # ================================================================

    def process(self, records: list[dict], intro_file: str = None,
                output_name: str = "成品.mp3") -> bool:
        """
        根据匹配结果批量剪辑音频。

        Args:
            records:     匹配结果列表，每条必须包含 'BV号'，可选 '时间段'
            intro_file:  片头文件路径（默认 input_music_dir/intro.mp3）
            output_name: 最终成品文件名

        Returns:
            是否成功
        """
        intro = intro_file or os.path.join(self.input_music_dir, "intro.mp3")
        if not os.path.exists(intro):
            self._log(f"错误: 片头文件不存在: {intro}")
            return False

        final_output = os.path.join(self.output_dir, output_name)
        clip_files = []
        success = 0
        total = len(records)

        self._log(f"开始处理 {total} 个音频")

        for i, rec in enumerate(records):
            bv_id = str(rec.get("BV号", "")).strip()
            time_range = rec.get("时间段", "")
            song_name = rec.get("匹配曲名", rec.get("原始输入", bv_id))

            self._log(f"[{i+1}/{total}] {song_name} (BV={bv_id})")

            audio_file = os.path.join(self.input_music_dir, f"{bv_id}.mp3")
            if not os.path.exists(audio_file):
                self._log(f"  错误: 音频不存在 {audio_file}，跳过")
                continue

            clip_file = os.path.join(self.cutting_dir, f"clip_{i:03d}.mp3")
            clip_files.append(clip_file)

            if not self._validate_time_format(time_range):
                # 全曲模式
                info = self._get_audio_info(audio_file)
                if not info:
                    self._log(f"  无法读取音频信息，跳过")
                    continue
                duration = float(info['format']['duration'])
                self._log(f"  全曲模式 (0 - {duration:.1f}s)")

                fc = (
                    f"[0:a]atrim=0:5,asetpts=PTS-STARTPTS[introa];"
                    f"[1:a]asetpts=PTS-STARTPTS[maina];"
                    f"[introa][maina]concat=n=2:v=0:a=1[outa]"
                )
            else:
                ts = str(time_range).strip()
                start_str, end_str = ts.split('-')
                start_sec = self._time_to_seconds(start_str)
                end_sec = self._time_to_seconds(end_str)
                self._log(f"  裁剪: {ts} ({end_sec - start_sec:.1f}s)")

                fc = (
                    f"[0:a]atrim=0:5,asetpts=PTS-STARTPTS[introa];"
                    f"[1:a]atrim=start={start_sec}:end={end_sec},asetpts=PTS-STARTPTS[maina];"
                    f"[introa][maina]concat=n=2:v=0:a=1[outa]"
                )

            cmd = [
                "ffmpeg", "-i", intro, "-i", audio_file,
                "-filter_complex", fc,
                "-map", "[outa]",
                "-c:a", "libmp3lame", "-b:a", "320k",
                "-ar", "44100", "-ac", "2", "-y",
                clip_file,
            ]

            rc, _, stderr = self._run_ffmpeg(cmd, timeout=300)
            if rc != 0:
                self._log(f"  剪辑失败: {stderr[:200]}")
                continue

            if os.path.exists(clip_file) and os.path.getsize(clip_file) > 1024:
                success += 1
                mb = os.path.getsize(clip_file) / (1024 * 1024)
                self._log(f"  成功 ({mb:.1f} MB)")
            else:
                self._log(f"  输出异常")

        if success == 0:
            self._log("没有成功处理的音频")
            return False

        # 拼接
        self._log(f"剪辑完成 ({success}/{total})，开始拼接...")
        ok = self._concat(clip_files, final_output)
        if ok:
            mb = os.path.getsize(final_output) / (1024 * 1024)
            self._log(f"拼接成功: {final_output} ({mb:.1f} MB)")
            self._cleanup()
        return ok

    def _concat(self, clip_files: list, output_path: str) -> bool:
        list_file = os.path.join(self.cutting_dir, "file_list.txt")
        with open(list_file, "w", encoding="utf-8") as f:
            for cf in clip_files:
                if os.path.exists(cf):
                    f.write(f"file '{os.path.abspath(cf)}'\n")

        cmd = ["ffmpeg", "-f", "concat", "-safe", "0", "-i", list_file,
               "-c", "copy", "-y", output_path]
        rc, _, stderr = self._run_ffmpeg(cmd, timeout=600)

        if os.path.exists(list_file):
            os.remove(list_file)

        if rc == 0 and os.path.exists(output_path) and os.path.getsize(output_path) > 1024*1024:
            return True

        self._log(f"拼接失败: {stderr[:200]}")
        return False

    def _cleanup(self):
        self._log("清理临时文件...")
        try:
            for f in os.listdir(self.cutting_dir):
                fp = os.path.join(self.cutting_dir, f)
                if os.path.isfile(fp):
                    os.remove(fp)
        except Exception as e:
            self._log(f"清理异常: {e}")
