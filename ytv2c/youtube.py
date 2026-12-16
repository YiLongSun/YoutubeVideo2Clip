"""下載 YouTube 影片 (yt-dlp), 改寫自 YoutubeVideo2Text 的下載邏輯。

- 依網址找出影片 ID, 下載資料夾已有同一部影片就直接重用 (不再連 YouTube)
- 優先下載 H.264 + AAC 的 mp4 (播放與剪輯相容性最好)
- 把 yt-dlp 的錯誤翻成看得懂的處理建議
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import tools

log = logging.getLogger(__name__)

_VIDEO_ID_PATTERN = re.compile(r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/)(?P<id>[0-9A-Za-z_-]{11})(?![0-9A-Za-z_-])")

# 給介面下拉選單: 顯示名稱 -> yt-dlp cookiesfrombrowser 名稱
COOKIE_BROWSERS: dict[str, str | None] = {
    "不使用 (建議)": None,
    "Firefox": "firefox",
    "Chrome": "chrome",
    "Edge": "edge",
    "Brave": "brave",
}

ProgressCallback = Callable[[float | None, str], None]  # (0~1 或 None, 說明文字)


@dataclass(frozen=True, slots=True)
class VideoInfo:
    path: Path
    title: str
    url: str = ""
    reused: bool = False


class DownloadError(RuntimeError):
    """下載失敗, 訊息內含給使用者的處理建議。"""


class Cancelled(Exception):
    pass


def extract_video_id(url: str) -> str | None:
    match = _VIDEO_ID_PATTERN.search(url)
    return match.group("id") if match else None


def find_existing_video(video_dir: Path, video_id: str) -> Path | None:
    """尋找先前下載過的 mp4 (檔名結尾為 [影片ID].mp4)。"""
    if not video_dir.is_dir():
        return None
    for candidate in video_dir.glob("*.mp4"):
        if candidate.stem.endswith(f"[{video_id}]"):
            return candidate
    return None


def title_of(path: Path) -> str:
    """影片標題: 讀 info.json, 沒有就用檔名 (去掉 [影片ID])。"""
    info = path.with_suffix(".info.json")
    if info.exists():
        try:
            return json.loads(info.read_text(encoding="utf-8")).get("title") or path.stem
        except (OSError, json.JSONDecodeError):
            pass
    return re.sub(r"\s*\[[0-9A-Za-z_-]{11}\]$", "", path.stem)


class _YdlLogger:
    """把 yt-dlp 的訊息導到 logging (打包成 exe 後沒有 console 可寫)。"""

    def debug(self, msg: str) -> None:
        if not msg.startswith("[debug] "):
            log.debug(msg)

    def info(self, msg: str) -> None:
        log.debug(msg)

    def warning(self, msg: str) -> None:
        log.warning(msg)

    def error(self, msg: str) -> None:
        log.error(msg)


def build_ydl_params(
    video_dir: Path,
    max_height: int = 1080,
    cookies_from_browser: str | None = None,
    cookie_file: Path | None = None,
) -> dict[str, Any]:
    h = max_height
    params: dict[str, Any] = {
        "format": (
            f"bv*[height<={h}][ext=mp4][vcodec^=avc1]+ba[ext=m4a]"
            f"/bv*[height<={h}][ext=mp4]+ba[ext=m4a]"
            f"/b[height<={h}][ext=mp4]"
            f"/bv*[height<={h}]+ba/b"
        ),
        "merge_output_format": "mp4",
        "outtmpl": str(video_dir / "%(title).80B [%(id)s].%(ext)s"),
        "windowsfilenames": True,
        "noplaylist": True,
        "writeinfojson": True,
        "clean_infojson": True,
        "retries": 5,
        "fragment_retries": 5,
        "extractor_retries": 3,
        "sleep_interval_requests": 0.5,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _YdlLogger(),
        "ffmpeg_location": tools.find_ffmpeg(),
    }
    if deno := tools.find_deno():
        params["js_runtimes"] = {"deno": {"path": deno}}
    if cookie_file:
        params["cookiefile"] = str(cookie_file)
    elif cookies_from_browser:
        params["cookiesfrombrowser"] = (cookies_from_browser,)
    return params


def download_video(
    url: str,
    video_dir: Path,
    max_height: int = 1080,
    cookies_from_browser: str | None = None,
    cookie_file: Path | None = None,
    progress: ProgressCallback | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> VideoInfo:
    """下載單一影片為 mp4; 資料夾內已有同一部影片就直接重用。"""
    import yt_dlp  # 延遲載入, 讓介面開啟比較快

    video_dir.mkdir(parents=True, exist_ok=True)
    video_id = extract_video_id(url)
    if video_id and (existing := find_existing_video(video_dir, video_id)):
        return VideoInfo(existing, title_of(existing), url, reused=True)

    # 影片 + 音訊分兩個檔下載, 進度分兩段顯示
    stage = {"n": 0, "last": ""}

    def hook(d: dict[str, Any]) -> None:
        if should_cancel and should_cancel():
            raise Cancelled
        if not progress:
            return
        if d["status"] == "downloading":
            if d.get("filename") != stage["last"]:
                stage["last"] = d.get("filename")
                stage["n"] += 1
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            done = d.get("downloaded_bytes") or 0
            part = "影片" if stage["n"] <= 1 else "音訊"
            speed = d.get("speed")
            speed_txt = f", {speed / 1048576:.1f} MB/s" if speed else ""
            if total:
                progress(done / total, f"下載{part}中 {done / 1048576:.0f}/{total / 1048576:.0f} MB{speed_txt}")
            else:
                progress(None, f"下載{part}中 {done / 1048576:.0f} MB{speed_txt}")
        elif d["status"] == "finished":
            progress(None, "下載完成, 合併影片與音訊中...")

    params = build_ydl_params(video_dir, max_height, cookies_from_browser, cookie_file)
    params["progress_hooks"] = [hook]
    if progress:
        progress(None, "取得影片資訊中...")
    try:
        with yt_dlp.YoutubeDL(params) as ydl:
            info = ydl.sanitize_info(ydl.extract_info(url, download=True))
            path = Path(info["requested_downloads"][0]["filepath"])
    except Cancelled:
        raise
    except yt_dlp.utils.DownloadError as exc:
        if isinstance(exc.exc_info[1] if exc.exc_info else None, Cancelled):
            raise Cancelled from exc
        raise DownloadError(explain_download_error(str(exc))) from exc

    for leftover in video_dir.glob(f"*[[]{info['id']}[]].f*.*"):
        leftover.unlink(missing_ok=True)
    return VideoInfo(path, info.get("title") or path.stem, info.get("webpage_url") or url)


def explain_download_error(message: str) -> str:
    lowered = message.lower()
    if "not a bot" in lowered or "sign in to confirm" in lowered:
        hint = (
            "YouTube 要求驗證 (判定為機器人)。建議: 1) 過一段時間再試; "
            "2) Cookies 選擇瀏覽器 (建議用小帳號); 3) 更新到最新版本。"
        )
    elif "try again later" in lowered or "429" in lowered or "too many requests" in lowered:
        hint = "請求過於頻繁被限流, 請等待 30 分鐘到數小時再試。"
    elif "requested format is not available" in lowered or "only images are available" in lowered:
        hint = "抓不到影片格式, 通常是下載元件過舊或 YouTube 改版, 請更新到最新版本。"
    elif "age" in lowered and ("restricted" in lowered or "confirm your age" in lowered):
        hint = "年齡限制影片, 需要選擇已登入帳號的瀏覽器 Cookies。"
    elif "private video" in lowered or "members-only" in lowered:
        hint = "私人或會員限定影片, 需要有權限帳號的 Cookies。"
    elif "could not copy" in lowered and "cookie" in lowered:
        hint = "讀不到瀏覽器 Cookies, 請先完全關閉該瀏覽器, 或改用 Firefox。"
    else:
        hint = "請確認網址正確, 或更新到最新版本後再試。"
    return f"{message.strip()}\n\n💡 {hint}"
