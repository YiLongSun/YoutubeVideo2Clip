"""把 YoutubeVideo2Clip 打包成 Windows exe (PyInstaller, onedir), 並壓成 zip。

用法: 雙擊 build_exe.bat, 或 uv run --group build python build_exe.py
輸出:
    dist/YoutubeVideo2Clip/YoutubeVideo2Clip.exe       (整個資料夾一起才能執行)
    dist/YoutubeVideo2Clip-v<版本>-windows-x64.zip      (上傳到 GitHub Releases 給別人下載)

exe 內已包含 FFmpeg (imageio-ffmpeg), deno 與 yt-dlp, 使用者不需要另外安裝任何東西。
"""

from __future__ import annotations

import os
import platform
import shutil
import sys
from pathlib import Path

import deno
import PyInstaller.__main__

from ytv2c import APP_NAME, __version__

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"


def main() -> None:
    deno_bin = deno.find_deno_bin()
    args = [
        str(ROOT / "ytv2c_gui.py"),
        "--name",
        APP_NAME,
        "--windowed",  # 不開黑色命令列視窗
        "--onedir",  # 資料夾版: 啟動快, 比單一 exe 不易被防毒誤判
        "--noconfirm",
        "--clean",
        "--distpath",
        str(DIST),
        "--workpath",
        str(ROOT / "build"),
        "--specpath",
        str(ROOT / "build"),
        "--add-binary",
        f"{deno_bin}{os.pathsep}.",
        "--collect-data",
        "imageio_ffmpeg",
        "--collect-all",
        "yt_dlp_ejs",
        "--exclude-module",
        "tkinter",
    ]
    icon = ROOT / "assets" / "icon.ico"
    if icon.exists():
        args += ["--icon", str(icon)]
    print("PyInstaller", " ".join(args), flush=True)
    PyInstaller.__main__.run(args)

    folder = DIST / APP_NAME
    arch = "x64" if platform.machine().lower() in ("amd64", "x86_64") else platform.machine().lower()
    os_name = "windows" if sys.platform == "win32" else sys.platform
    zip_base = DIST / f"{APP_NAME}-v{__version__}-{os_name}-{arch}"
    print(f"壓縮 {zip_base}.zip ...", flush=True)
    shutil.make_archive(str(zip_base), "zip", root_dir=DIST, base_dir=APP_NAME)
    size = Path(f"{zip_base}.zip").stat().st_size / 1048576
    print(f"\n完成!\n  執行檔: {folder / (APP_NAME + '.exe')}\n  發佈用: {zip_base}.zip ({size:.0f} MB)")


if __name__ == "__main__":
    main()
