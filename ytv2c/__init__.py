"""ytv2c: YouTube 影片 -> 手動標記片段 -> 剪成精華影片。

核心模組 (與介面無關):
    config   常數與預設值
    tools    找 FFmpeg / deno (開發環境與打包後的 exe 都適用)
    youtube  下載 YouTube 影片 (yt-dlp)
    project  片段 / 標籤資料結構, 存檔與排序
    render   用 FFmpeg 剪輯並串接成精華影片
"""

__version__ = "0.1.0"
APP_NAME = "YoutubeVideo2Clip"
