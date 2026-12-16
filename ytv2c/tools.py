"""找外部程式 (FFmpeg / deno) 與資料夾位置。

同一份程式碼有兩種執行方式:
    - 開發 / .bat 啟動: uv 安裝的套件裡就有 FFmpeg (imageio-ffmpeg) 與 deno
    - 打包成 exe (PyInstaller): 兩者都包在 exe 資料夾內, 使用者不用另外安裝
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
from functools import cache
from pathlib import Path
from typing import Any

from . import APP_NAME

log = logging.getLogger(__name__)

FROZEN = getattr(sys, "frozen", False)
# exe 執行時的資源資料夾 (PyInstaller onedir: exe 旁的 _internal/)
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXE = ".exe" if sys.platform == "win32" else ""

# Windows: 從 GUI 呼叫命令列程式時不要跳出黑色視窗
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@cache
def find_ffmpeg() -> str:
    """回傳 ffmpeg 執行檔路徑。

    順序: 環境變數 YTV2C_FFMPEG -> imageio-ffmpeg 內建 (exe 也包了這份) -> 系統 PATH
    """
    if (env := os.environ.get("YTV2C_FFMPEG")) and Path(env).is_file():
        return env
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # 套件缺檔或平台不支援
        log.warning("imageio-ffmpeg 找不到 ffmpeg: %s", exc)
    if system := shutil.which("ffmpeg"):
        return system
    raise FileNotFoundError("找不到 FFmpeg。請重新執行 uv sync, 或安裝 FFmpeg (winget install Gyan.FFmpeg)。")


@cache
def find_deno() -> str | None:
    """回傳 deno 路徑 (yt-dlp 解 YouTube 的 JavaScript 挑戰需要), 找不到回傳 None。"""
    bundled = BUNDLE_DIR / f"deno{EXE}"
    if bundled.is_file():
        return str(bundled)
    try:
        import deno

        return deno.find_deno_bin()
    except Exception:
        pass
    return shutil.which("deno")


def run_hidden(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
    """執行命令列程式 (不跳視窗, 不讀 stdin)。"""
    return subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        creationflags=NO_WINDOW,
        **kwargs,
    )


def popen_hidden(cmd: list[str], **kwargs: Any) -> subprocess.Popen:
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, **kwargs)


# ── 使用者設定 ───────────────────────────────────────────────


def settings_path() -> Path:
    """exe: %APPDATA%/YoutubeVideo2Clip/settings.json; 原始碼執行: 專案資料夾的 gui_settings.json。"""
    if FROZEN:
        base = Path(os.environ.get("APPDATA") or Path.home()) / APP_NAME
        base.mkdir(parents=True, exist_ok=True)
        return base / "settings.json"
    return PROJECT_ROOT / "gui_settings.json"


def load_settings() -> dict[str, Any]:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_settings(data: dict[str, Any]) -> None:
    try:
        settings_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        log.warning("設定存檔失敗: %s", exc)


def open_in_explorer(path: Path) -> None:
    """用檔案總管開啟資料夾 (或選取檔案)。"""
    if sys.platform == "win32":
        if path.is_file():
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path if path.is_dir() else path.parent)])
    else:
        subprocess.Popen(["xdg-open", str(path if path.is_dir() else path.parent)])
