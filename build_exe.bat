@echo off
rem 打包成 exe: 輸出到 dist\ 資料夾 (含可上傳到 GitHub Releases 的 zip)
chcp 65001 >nul
cd /d "%~dp0"

where uv >nul 2>nul || (
    echo [ytv2c] 找不到 uv, 請先安裝: winget install astral-sh.uv
    pause
    exit /b 1
)

uv sync --group build || goto :fail
uv run --group build python build_exe.py || goto :fail
start "" explorer "%~dp0dist"
pause
exit /b 0

:fail
echo [ytv2c] 打包失敗, 請查看上方錯誤訊息
pause
exit /b 1
