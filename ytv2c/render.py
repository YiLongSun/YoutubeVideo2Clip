"""用 FFmpeg 把片段剪下來 (每段淡入淡出), 串成一支精華影片, 並輸出 YouTube 章節。

輸出 (都在輸出資料夾):
    <名稱>.mp4            精華影片
    <名稱>_chapters.txt   YouTube 章節 (貼到影片說明欄)
    <名稱>.srt            字幕 (每段開頭 4 秒顯示說明文字, 可上傳到 YouTube)
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import tools
from .project import Clip, Project, fmt_ts

log = logging.getLogger(__name__)

FONT_CANDIDATES = (
    "C:/Windows/Fonts/msjhbd.ttc",  # 微軟正黑體 粗體
    "C:/Windows/Fonts/msjh.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
)

ProgressCallback = Callable[[int, int, str], None]  # (完成段數, 總段數, 說明)


class Cancelled(Exception):
    pass


@dataclass(slots=True)
class RenderOptions:
    fade: float = 0.3
    max_height: int = 1080
    burn_captions: bool = False  # 把說明文字燒在畫面上 (每段開頭 4 秒)
    encoder: str = "auto"  # auto / nvenc / cpu


def _ff_path(p: Path | str) -> str:
    """ffmpeg filter 參數裡的路徑跳脫 (Windows 的 C: 要寫成 C\\:)。"""
    s = str(p).replace("\\", "/")
    return s.replace(":", "\\:").replace("'", "\\'")


def _find_font() -> str | None:
    return next((f for f in FONT_CANDIDATES if Path(f).exists()), None)


def pick_encoder(ffmpeg: str, prefer: str = "auto") -> list[str]:
    nvenc = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0"]
    x264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]
    if prefer == "cpu":
        return x264
    probe = tools.run_hidden(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=256x256:d=0.2",
            *nvenc,
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
    )
    if probe.returncode == 0:
        log.info("使用 NVENC (NVIDIA 顯卡) 編碼")
        return nvenc
    log.info("使用 CPU (libx264) 編碼")
    return x264


class Renderer:
    """可中途取消的剪輯工作 (在背景執行緒呼叫 run)。"""

    def __init__(self) -> None:
        self._proc = None
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True
        if self._proc and self._proc.poll() is None:
            self._proc.kill()

    def _run(self, cmd: list[str]) -> None:
        if self._cancelled:
            raise Cancelled
        self._proc = tools.popen_hidden(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        _, err = self._proc.communicate()
        if self._cancelled:
            raise Cancelled
        if self._proc.returncode != 0:
            tail = err.decode("utf-8", "replace")[-1500:]
            raise RuntimeError(f"FFmpeg 執行失敗 ({self._proc.returncode}):\n{tail}")

    def run(
        self,
        project: Project,
        output: Path,
        options: RenderOptions | None = None,
        progress: ProgressCallback | None = None,
    ) -> Path:
        opts = options or RenderOptions()
        clips = project.ordered_clips()
        if not clips:
            raise ValueError("沒有完整的片段 (需要同時有開始與結束時間)")
        video = Path(project.video)
        if not video.exists():
            raise FileNotFoundError(f"找不到影片: {video}")
        output.parent.mkdir(parents=True, exist_ok=True)

        ffmpeg = tools.find_ffmpeg()
        enc = pick_encoder(ffmpeg, opts.encoder)
        font = _find_font() if opts.burn_captions else None
        total = len(clips)
        work = Path(tempfile.mkdtemp(prefix="ytv2c_", dir=output.parent))
        try:
            parts = []
            for i, clip in enumerate(clips, 1):
                title = project.clip_title(clip)
                if progress:
                    progress(i - 1, total, f"剪輯第 {i}/{total} 段: {clip.range_text()} {title}")
                part = work / f"{i:04d}.mp4"
                self._run(self._clip_cmd(ffmpeg, enc, video, clip, title, part, work, i, opts, font))
                parts.append(part)

            if progress:
                progress(total, total, "合併所有片段...")
            concat = work / "concat.txt"
            concat.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
            tmp_out = work / "joined.mp4"
            self._run(
                [
                    ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat),
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(tmp_out),
                ]
            )
            output.unlink(missing_ok=True)
            shutil.move(str(tmp_out), output)
        finally:
            shutil.rmtree(work, ignore_errors=True)

        write_chapters(project, clips, output)
        log.info("完成: %s", output)
        return output

    @staticmethod
    def _clip_cmd(
        ffmpeg: str,
        enc: list[str],
        video: Path,
        clip: Clip,
        title: str,
        out: Path,
        work: Path,
        index: int,
        opts: RenderOptions,
        font: str | None,
    ) -> list[str]:
        dur = round(clip.duration, 3)
        fade = min(opts.fade, dur / 2)
        vf = [f"scale=-2:'min({opts.max_height},ih)'", "format=yuv420p"]
        af = ["aresample=48000"]
        if fade > 0:
            vf += [f"fade=t=in:st=0:d={fade}", f"fade=t=out:st={max(0.0, dur - fade):.3f}:d={fade}"]
            af += [f"afade=t=in:st=0:d={fade}", f"afade=t=out:st={max(0.0, dur - fade):.3f}:d={fade}"]
        if font and title:
            txt = work / f"{index:04d}.txt"
            txt.write_text(title, encoding="utf-8")
            vf.append(
                f"drawtext=fontfile='{_ff_path(font)}':textfile='{_ff_path(txt)}':"
                "fontsize=h/18:fontcolor=white:borderw=3:bordercolor=black@0.8:"
                f"x=(w-text_w)/2:y=h-text_h-h/12:enable='lte(t,{min(4.0, dur)})'"
            )
        return [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{clip.start:.3f}",
            "-i",
            str(video),
            "-t",
            f"{dur}",
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-vf",
            ",".join(vf),
            "-af",
            ",".join(af),
            *enc,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ac",
            "2",
            "-avoid_negative_ts",
            "make_zero",
            "-movflags",
            "+faststart",
            str(out),
        ]


def write_chapters(project: Project, clips: list[Clip], output: Path) -> tuple[Path, Path]:
    """依精華影片的時間軸寫出 YouTube 章節與 srt 字幕。"""
    chapters, srt, t = [], [], 0.0
    for i, clip in enumerate(clips, 1):
        title = project.clip_title(clip) or f"片段 {i}"
        chapters.append(f"{fmt_ts(t)} {title}")
        srt.append(f"{i}\n{fmt_ts(t, srt=True)} --> {fmt_ts(t + min(4.0, clip.duration), srt=True)}\n{title}\n")
        t += clip.duration
    chap_path = output.with_name(output.stem + "_chapters.txt")
    chap_path.write_text("\n".join(chapters) + "\n", encoding="utf-8")
    srt_path = output.with_suffix(".srt")
    srt_path.write_text("\n".join(srt), encoding="utf-8")
    return chap_path, srt_path
