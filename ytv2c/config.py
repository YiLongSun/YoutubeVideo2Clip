"""設定值與常數。"""

from __future__ import annotations

from pathlib import Path

# 下載影片的最高解析度
MAX_HEIGHTS: tuple[int, ...] = (480, 720, 1080, 1440, 2160)
DEFAULT_MAX_HEIGHT = 1080

# 每段片段開頭 / 結尾的淡入淡出秒數
DEFAULT_FADE = 0.3

# 標籤顏色 (依序自動分配, 之後可在介面上改)
LABEL_COLORS: tuple[str, ...] = (
    "#e53935",  # 紅
    "#1e88e5",  # 藍
    "#43a047",  # 綠
    "#fb8c00",  # 橘
    "#8e24aa",  # 紫
    "#00acc1",  # 青
    "#fdd835",  # 黃
    "#6d4c41",  # 棕
    "#d81b60",  # 粉紅
    "#546e7a",  # 灰藍
)

# 沒有指定標籤的片段顯示的顏色
UNLABELED_COLOR = "#9e9e9e"

# 預設下載資料夾: 使用者的「影片」資料夾底下
DEFAULT_DOWNLOAD_DIR = Path.home() / "Videos" / "YoutubeVideo2Clip"

# 片段存檔的副檔名 (存在輸出資料夾, 檔名 = 影片檔名 + 這個)
PROJECT_SUFFIX = ".clips.json"

# 輸出精華影片的檔名後綴
OUTPUT_SUFFIX = "_highlights"

# 剪輯順序
ORDER_TIME = "time"
ORDER_LABEL = "label"
