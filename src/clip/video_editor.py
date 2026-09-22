"""
视频剪辑引擎 — 从匹配结果自动剪辑视频

改编自 cut/video_editor.py，支持程序化调用（非交互式）。
输入：匹配后的 DataFrame（含 BV号、时间段）
输出：带片头的剪辑拼接成品
"""
import os
import subprocess
import re
import json
from datetime import datetime


class VideoClipEngine:
    """非交互式视频剪辑引擎 — 接收匹配结果，自动剪辑"""

    def __init__(self, input_video_dir: str, output_dir: str,
                 cutting_dir: str = None, log_file: str = None,
                 base_dir: str = None):
        """
        Args:
            input_video_dir: 已下载视频的目录（BV号.mp4）
            output_dir:      成品输出目录
            cutting_dir:     中间剪辑片段目录（默认 output_dir/cutting_video）
            log_file:        日志文件路径
            base_dir:        基础目录（用于默认值）
        """
        self.base_dir = base_dir or os.path.dirname(os.path.abspath(__file__))
        self.input_video_dir = input_video_dir
        self.output_dir = output_dir

        if cutting_dir:
            self.cutting_dir = cutting_dir
        else:
            self.cutting_dir = os.path.join(output_dir, "cutting_video")

        self.log_file = log_file or os.path.join(output_dir, "clip_video_log.txt")

        # 确保目录存在
        for d in [self.input_video_dir, self.output_dir, self.cutting_dir]:
            os.makedirs(d, exist_ok=True)

        self.gpu_available = self._detect_gpu()
        self._setup_logging()

    # ================================================================
    # 日志
    # ================================================================

    def _setup_logging(self):
        self._log(f"=== VideoClipEngine 初始化 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ===")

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
    # GPU 检测
    # ================================================================

    def _detect_gpu(self) -> str | None:
        try:
            r = subprocess.run(["nvidia-smi"], capture_output=True, text=True)
            if r.returncode == 0:
                self._log("检测到 NVIDIA GPU")
                return "nvidia"

            r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"],
                             capture_output=True, text=True)
            if "h264_qsv" in r.stdout:
                self._log("检测到 Intel QSV")
                return "intel"
            if "h264_amf" in r.stdout:
                self._log("检测到 AMD GPU")
                return "amd"
        except Exception as e:
            self._log(f"GPU检测失败: {e}")

        self._log("使用 CPU 编码")
        return None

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

    def _get_video_info(self, path: str) -> dict | None:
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
    # 编码器设置
    # ================================================================

    def _get_encoder_settings(self, quality: str = "quality") -> dict:
        if quality == "fast":
            nv_cq, intel_q, amd_qp, cpu_crf = "32", "32", "32", "32"
            preset = "ultrafast"
            audio_br = "64k"
            scale = "scale=854:480:flags=lanczos,setsar=1:1"
        else:
            nv_cq, intel_q, amd_qp, cpu_crf = "22", "22", "22", "22"
            preset = "medium"
            audio_br = "160k"
            scale = "scale=1920:1080:flags=lanczos,setsar=1:1"

        settings = {
            "audio_bitrate": audio_br,
            "scale_filter": scale,
            "preset": preset,
            "quality_level": "low" if quality == "fast" else "high",
        }

        if self.gpu_available == "nvidia":
            settings.update({
                "video_encoder": "h264_nvenc",
                "enc_preset": "p6",
                "extra_params": ["-rc", "vbr", "-cq", nv_cq, "-b_ref_mode", "0",
                                "-g", "120", "-bf", "2", "-rc-lookahead", "20",
                                "-fflags", "+genpts"],
            })
        elif self.gpu_available == "intel":
            settings.update({
                "video_encoder": "h264_qsv",
                "enc_preset": "faster",
                "extra_params": ["-global_quality", intel_q, "-g", "120",
                                "-fflags", "+genpts"],
            })
        elif self.gpu_available == "amd":
            settings.update({
                "video_encoder": "h264_amf",
                "enc_preset": "speed",
                "extra_params": ["-quality", "speed", "-rc", "cqp",
                                "-qp_i", amd_qp, "-qp_p", amd_qp,
                                "-g", "120", "-fflags", "+genpts"],
            })
        else:
            settings.update({
                "video_encoder": "libx264",
                "enc_preset": preset,
                "extra_params": ["-g", "120", "-keyint_min", "24",
                                "-x264opts", "keyint=120:min-keyint=24:no-scenecut",
                                "-fflags", "+genpts", "-crf", cpu_crf],
            })
        return settings

    # ================================================================
    # 核心：处理匹配结果
    # ================================================================

    def process(self, records: list[dict], intro_file: str = None,
                output_name: str = "成品.mp4", quality: str = "quality") -> bool:
        """
        根据匹配结果批量剪辑视频。

        Args:
            records:     匹配结果列表，每条必须包含 'BV号'，可选 '时间段'
            intro_file:  片头文件路径（默认 input_video_dir/intro.mp4）
            output_name: 最终成品文件名
            quality:     'fast' | 'quality'

        Returns:
            是否成功
        """
        intro = intro_file or os.path.join(self.input_video_dir, "intro.mp4")
        if not os.path.exists(intro):
            self._log(f"错误: 片头文件不存在: {intro}")
            return False

        enc = self._get_encoder_settings(quality)
        final_output = os.path.join(self.output_dir, output_name)
        clip_files = []
        success = 0
        total = len(records)

        self._log(f"开始处理 {total} 个视频，质量={quality}")

        for i, rec in enumerate(records):
            bv_id = str(rec.get("BV号", "")).strip()
            time_range = rec.get("时间段", "")
            song_name = rec.get("匹配曲名", rec.get("原始输入", bv_id))

            self._log(f"[{i+1}/{total}] {song_name} (BV={bv_id})")

            video_file = os.path.join(self.input_video_dir, f"{bv_id}.mp4")
            if not os.path.exists(video_file):
                self._log(f"  错误: 视频不存在 {video_file}，跳过")
                continue

            clip_file = os.path.join(self.cutting_dir, f"clip_{i:03d}.mp4")
            clip_files.append(clip_file)

            # 构建 FFmpeg filter_complex
            sf = enc["scale_filter"]

            if not self._validate_time_format(time_range):
                # 全曲模式
                info = self._get_video_info(video_file)
                if not info:
                    self._log(f"  无法读取视频信息，跳过")
                    continue
                duration = float(info['format']['duration'])
                self._log(f"  全曲模式 (0 - {duration:.1f}s)")

                fc = (
                    f"[0:v]trim=0:5,{sf},fps=25,setpts=PTS-STARTPTS[introv];"
                    f"[0:a]atrim=0:5,asetpts=PTS-STARTPTS[introa];"
                    f"[1:v]{sf},fps=25,setpts=PTS-STARTPTS[mainv];"
                    f"[1:a]asetpts=PTS-STARTPTS[maina];"
                    f"[introv][introa][mainv][maina]concat=n=2:v=1:a=1[outv][outa]"
                )
            else:
                ts = str(time_range).strip()
                start_str, end_str = ts.split('-')
                start_sec = self._time_to_seconds(start_str)
                end_sec = self._time_to_seconds(end_str)
                self._log(f"  裁剪: {ts} ({end_sec - start_sec:.1f}s)")

                fc = (
                    f"[0:v]trim=0:5,{sf},fps=25,setpts=PTS-STARTPTS[introv];"
                    f"[0:a]atrim=0:5,asetpts=PTS-STARTPTS[introa];"
                    f"[1:v]trim=start={start_sec}:end={end_sec},{sf},fps=25,setpts=PTS-STARTPTS[mainv];"
                    f"[1:a]atrim=start={start_sec}:end={end_sec},asetpts=PTS-STARTPTS[maina];"
                    f"[introv][introa][mainv][maina]concat=n=2:v=1:a=1[outv][outa]"
                )

            cmd = [
                "ffmpeg", "-i", intro, "-i", video_file,
                "-filter_complex", fc,
                "-map", "[outv]", "-map", "[outa]",
                "-c:v", enc["video_encoder"],
                "-preset", enc["enc_preset"],
                "-movflags", "+faststart",
                "-c:a", "aac", "-b:a", enc["audio_bitrate"],
                "-ar", "44100", "-r", "25", "-y",
            ]
            cmd.extend(enc["extra_params"])
            cmd.append(clip_file)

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
            self._log("没有成功处理的视频")
            return False

        # 拼接
        self._log(f"剪辑完成 ({success}/{total})，开始拼接...")
        ok = self._concat(clip_files, enc, final_output)
        if ok:
            mb = os.path.getsize(final_output) / (1024 * 1024)
            self._log(f"拼接成功: {final_output} ({mb:.1f} MB)")
            self._cleanup()
        return ok

    def _concat(self, clip_files: list, enc: dict, output_path: str) -> bool:
        list_file = os.path.join(self.cutting_dir, "file_list.txt")
        with open(list_file, "w", encoding="utf-8") as f:
            for cf in clip_files:
                if os.path.exists(cf):
                    f.write(f"file '{os.path.abspath(cf)}'\n")

        # 方式1: stream copy
        cmd = ["ffmpeg", "-f", "concat", "-safe", "0", "-i", list_file,
               "-c", "copy", "-movflags", "+faststart", "-y", output_path]
        rc, _, stderr = self._run_ffmpeg(cmd, timeout=600)

        if os.path.exists(list_file):
            os.remove(list_file)

        if rc == 0 and os.path.exists(output_path) and os.path.getsize(output_path) > 1024*1024:
            return True

        # 方式2: re-encode
        self._log("stream copy 失败，尝试重新编码拼接...")
        list_file2 = os.path.join(self.cutting_dir, "file_list.txt")
        with open(list_file2, "w", encoding="utf-8") as f:
            for cf in clip_files:
                if os.path.exists(cf):
                    f.write(f"file '{os.path.abspath(cf)}'\n")

        cmd2 = ["ffmpeg", "-f", "concat", "-safe", "0", "-i", list_file2,
                "-vf", "setsar=1:1",
                "-c:v", enc["video_encoder"], "-preset", enc["enc_preset"],
                "-c:a", "aac", "-b:a", enc["audio_bitrate"],
                "-movflags", "+faststart", "-y"]
        cmd2.extend(enc["extra_params"])
        cmd2.append(output_path)
        rc2, _, _ = self._run_ffmpeg(cmd2, timeout=600)

        if os.path.exists(list_file2):
            os.remove(list_file2)

        return rc2 == 0 and os.path.exists(output_path) and os.path.getsize(output_path) > 1024*1024

    def _cleanup(self):
        self._log("清理临时文件...")
        try:
            for f in os.listdir(self.cutting_dir):
                fp = os.path.join(self.cutting_dir, f)
                if os.path.isfile(fp):
                    os.remove(fp)
        except Exception as e:
            self._log(f"清理异常: {e}")
