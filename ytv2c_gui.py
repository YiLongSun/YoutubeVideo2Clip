"""YoutubeVideo2Clip 圖形介面 (PySide6)。

雙擊「YTV2C.bat」(或打包好的 YoutubeVideo2Clip.exe) 開啟。操作流程:
    ① 影片來源: 貼 YouTube 網址下載, 或選擇本機影片
    ② 輸出資料夾: 標記檔與剪好的影片都寫在這裡
    ③ 播放與標記: 按「Clip 開始 / Clip 結束」記錄片段, 並指定標籤 (不同顏色)
    ④ 剪輯: 依時間順序 (預設) 或依標籤順序, 串成一支精華影片
"""

from __future__ import annotations

import logging
import sys
import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSlider,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ytv2c import APP_NAME, __version__, tools
from ytv2c.config import (
    DEFAULT_DOWNLOAD_DIR,
    DEFAULT_FADE,
    DEFAULT_MAX_HEIGHT,
    MAX_HEIGHTS,
    ORDER_LABEL,
    ORDER_TIME,
    OUTPUT_SUFFIX,
    UNLABELED_COLOR,
)
from ytv2c.project import Clip, Project, fmt_ts, import_clips_txt, parse_ts, project_path
from ytv2c.render import Cancelled as RenderCancelled
from ytv2c.render import Renderer, RenderOptions
from ytv2c.youtube import COOKIE_BROWSERS, DownloadError, download_video, title_of
from ytv2c.youtube import Cancelled as DownloadCancelled

log = logging.getLogger("ytv2c")

UI_FONT = "Microsoft JhengHei UI"
VIDEO_FILTER = "影片 (*.mp4 *.mkv *.mov *.webm *.m4v *.avi *.ts);;所有檔案 (*.*)"
SPEEDS = (0.5, 1.0, 1.5, 2.0, 3.0, 4.0)
DEFAULT_LABELS = (("我方進攻", None), ("我方防守", None))

SHORTCUT_HELP = (
    "快捷鍵: 空白鍵 播放/暫停 · ←/→ 5 秒 · Shift+←/→ 1 秒 · Ctrl+←/→ 30 秒 · "
    ",/. 逐格 · I Clip 開始 · O Clip 結束 · 1~9 指定標籤 · 0 取消標籤 · Delete 刪除片段"
)


def color_icon(color: str, size: int = 14) -> QIcon:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(0, 0, size, size, 3, 3)
    p.end()
    return QIcon(pix)


# ── 時間軸 (顯示片段色塊, 可點擊 / 拖曳跳轉) ──────────────────


class Timeline(QWidget):
    seek = Signal(int)  # 毫秒

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.duration = 0
        self.position = 0
        self.segments: list[tuple[float, float, str]] = []  # (開始秒, 結束秒, 顏色)
        self.pending: float | None = None

    def sizeHint(self) -> QSize:
        return QSize(400, 34)

    def set_position(self, ms: int) -> None:
        self.position = ms
        self.update()

    def _x_to_ms(self, x: float) -> int:
        w = max(1, self.width() - 12)
        return int(max(0.0, min(1.0, (x - 6) / w)) * self.duration)

    def mousePressEvent(self, e) -> None:
        if self.duration and e.button() == Qt.MouseButton.LeftButton:
            self.seek.emit(self._x_to_ms(e.position().x()))

    def mouseMoveEvent(self, e) -> None:
        if self.duration and e.buttons() & Qt.MouseButton.LeftButton:
            self.seek.emit(self._x_to_ms(e.position().x()))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        x0, w, h = 6.0, max(1.0, self.width() - 12.0), float(self.height())
        track = QRectF(x0, h * 0.30, w, h * 0.40)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(pal.mid())
        p.drawRoundedRect(track, 4, 4)
        if self.duration:
            total = self.duration / 1000
            for start, end, color in self.segments:
                left = x0 + w * start / total
                p.setBrush(QColor(color))
                p.drawRect(QRectF(left, h * 0.18, max(2.0, w * (end - start) / total), h * 0.64))
            if self.pending is not None:
                left = x0 + w * self.pending / total
                cur = x0 + w * self.position / self.duration
                if cur > left:
                    c = QColor(UNLABELED_COLOR)
                    c.setAlpha(140)
                    p.setBrush(c)
                    p.drawRect(QRectF(left, h * 0.18, cur - left, h * 0.64))
                p.setPen(QPen(QColor("#e53935"), 2))
                p.drawLine(int(left), 2, int(left), int(h) - 2)
            px = x0 + w * self.position / self.duration
            p.setPen(QPen(pal.text().color(), 2))
            p.drawLine(int(px), 0, int(px), int(h))
        p.end()


# ── 背景工作的訊號 ────────────────────────────────────────────


class Bridge(QObject):
    download_progress = Signal(float, str)  # 比例 (<0 表示不確定), 說明
    download_done = Signal(object)  # VideoInfo
    download_failed = Signal(str)
    render_progress = Signal(int, int, str)
    render_done = Signal(object)  # Path
    render_failed = Signal(str)


# ── 主視窗 ──────────────────────────────────────────────────


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__} — YouTube 影片標記剪輯")
        self.settings = tools.load_settings()
        self.project = Project()
        self.video_path: Path | None = None
        self.output_dir: Path | None = None
        self.bridge = Bridge()
        self._download_cancel = threading.Event()
        self._downloading = False
        self._renderer: Renderer | None = None
        self._refreshing = False
        self._save_timer = QTimer(self, singleShot=True, interval=400, timeout=self.save_project)

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)

        self._build_ui()
        self._connect()
        self._restore_settings()
        self._update_enabled()

    # ── 介面 ──

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(10, 8, 10, 8)

        # ① 影片來源
        src = QGroupBox("① 影片來源")
        g = QGridLayout(src)
        self.url_edit = QLineEdit(placeholderText="貼上 YouTube 網址, 例如 https://www.youtube.com/watch?v=...")
        self.download_btn = QPushButton("下載")
        self.local_btn = QPushButton("選擇本機影片…")
        g.addWidget(self.url_edit, 0, 0, 1, 4)
        g.addWidget(self.download_btn, 0, 4)
        g.addWidget(self.local_btn, 0, 5)
        self.download_dir_edit = QLineEdit(readOnly=True)
        self.download_dir_btn = QPushButton("變更…")
        self.height_combo = QComboBox()
        for hgt in MAX_HEIGHTS:
            self.height_combo.addItem(f"{hgt}p", hgt)
        self.cookie_combo = QComboBox()
        self.cookie_combo.addItems(list(COOKIE_BROWSERS))
        g.addWidget(QLabel("下載到:"), 1, 0)
        g.addWidget(self.download_dir_edit, 1, 1)
        g.addWidget(self.download_dir_btn, 1, 2)
        row = QHBoxLayout()
        row.addWidget(QLabel("畫質:"))
        row.addWidget(self.height_combo)
        row.addWidget(QLabel("Cookies:"))
        row.addWidget(self.cookie_combo)
        g.addLayout(row, 1, 3, 1, 3)
        self.download_bar = QProgressBar(textVisible=False, maximumHeight=8)
        self.download_bar.hide()
        self.source_status = QLabel("尚未選擇影片")
        self.source_status.setWordWrap(True)
        g.addWidget(self.download_bar, 2, 0, 1, 6)
        g.addWidget(self.source_status, 3, 0, 1, 6)
        g.setColumnStretch(1, 1)

        # ② 輸出資料夾
        out = QGroupBox("② 輸出資料夾")
        og = QGridLayout(out)
        self.output_edit = QLineEdit(readOnly=True, placeholderText="選擇資料夾, 標記檔與剪好的影片都會存在這裡")
        self.output_btn = QPushButton("選擇…")
        self.open_output_btn = QPushButton("開啟")
        og.addWidget(self.output_edit, 0, 0)
        og.addWidget(self.output_btn, 0, 1)
        og.addWidget(self.open_output_btn, 0, 2)
        self.output_status = QLabel("")
        self.output_status.setWordWrap(True)
        og.addWidget(self.output_status, 1, 0, 1, 3)
        og.setRowStretch(2, 1)

        top = QHBoxLayout()
        top.addWidget(src, 3)
        top.addWidget(out, 2)
        outer.addLayout(top)

        # ③ 播放與標記 (左) + 標籤 / 片段 / ④ 剪輯 (右)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        outer.addWidget(splitter, 1)

        left = QGroupBox("③ 播放與標記")
        lv = QVBoxLayout(left)
        self.video_widget = QVideoWidget()
        self.video_widget.setMinimumSize(480, 270)
        self.video_widget.setStyleSheet("background: black;")
        self.player.setVideoOutput(self.video_widget)
        lv.addWidget(self.video_widget, 1)
        self.timeline = Timeline()
        lv.addWidget(self.timeline)

        ctrl = QHBoxLayout()
        self.play_btn = QPushButton("▶ 播放")
        self.play_btn.setMinimumWidth(90)
        self.back_btn = QPushButton("⏪ 5 秒")
        self.fwd_btn = QPushButton("5 秒 ⏩")
        self.time_label = QLabel("0:00 / 0:00")
        self.time_label.setFont(QFont("Consolas", 11))
        self.jump_edit = QLineEdit(placeholderText="跳到 16:55", maximumWidth=110)
        self.speed_combo = QComboBox()
        for s in SPEEDS:
            self.speed_combo.addItem(f"{s:g}x", s)
        self.speed_combo.setCurrentIndex(SPEEDS.index(1.0))
        self.volume = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=100, value=80, maximumWidth=100)
        for w in (self.play_btn, self.back_btn, self.fwd_btn, self.time_label):
            ctrl.addWidget(w)
        ctrl.addStretch(1)
        ctrl.addWidget(self.jump_edit)
        ctrl.addWidget(QLabel("速度"))
        ctrl.addWidget(self.speed_combo)
        ctrl.addWidget(QLabel("音量"))
        ctrl.addWidget(self.volume)
        lv.addLayout(ctrl)

        mark = QHBoxLayout()
        self.start_btn = QPushButton("⏺ Clip 開始 (I)")
        self.end_btn = QPushButton("⏹ Clip 結束 (O)")
        for b in (self.start_btn, self.end_btn):
            b.setMinimumHeight(36)
            f = b.font()
            f.setPointSize(f.pointSize() + 1)
            f.setBold(True)
            b.setFont(f)
        self.mark_status = QLabel("")
        mark.addWidget(self.start_btn)
        mark.addWidget(self.end_btn)
        mark.addWidget(self.mark_status, 1)
        lv.addLayout(mark)
        hint = QLabel(SHORTCUT_HELP)
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")
        lv.addWidget(hint)
        splitter.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)

        lab = QGroupBox("標籤 (新片段會套用選取的標籤; 依標籤剪輯時照這裡的順序)")
        lgl = QHBoxLayout(lab)
        self.label_list = QListWidget()
        self.label_list.setMaximumHeight(130)
        self.label_list.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked)
        lgl.addWidget(self.label_list, 1)
        lbtns = QVBoxLayout()
        self.label_add_btn = QPushButton("新增")
        self.label_color_btn = QPushButton("顏色")
        self.label_del_btn = QPushButton("刪除")
        self.label_up_btn = QPushButton("上移 ↑")
        self.label_down_btn = QPushButton("下移 ↓")
        for b in (self.label_add_btn, self.label_color_btn, self.label_del_btn, self.label_up_btn, self.label_down_btn):
            lbtns.addWidget(b)
        lbtns.addStretch(1)
        lgl.addLayout(lbtns)
        rv.addWidget(lab)

        clips_box = QGroupBox("片段 (雙擊時間可修改, 雙擊列可跳到該段)")
        cv = QVBoxLayout(clips_box)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["#", "開始", "結束", "長度", "標籤", "說明"])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        hdr = self.table.horizontalHeader()
        for col, mode in enumerate(
            (QHeaderView.ResizeMode.ResizeToContents,) * 4
            + (QHeaderView.ResizeMode.Interactive, QHeaderView.ResizeMode.Stretch)
        ):
            hdr.setSectionResizeMode(col, mode)
        self.table.setColumnWidth(4, 140)
        cv.addWidget(self.table, 1)
        cb = QHBoxLayout()
        self.set_start_btn = QPushButton("開始 = 目前時間")
        self.set_end_btn = QPushButton("結束 = 目前時間")
        self.del_clip_btn = QPushButton("刪除")
        self.import_btn = QPushButton("匯入 clips.txt…")
        for b in (self.set_start_btn, self.set_end_btn, self.del_clip_btn):
            cb.addWidget(b)
        cb.addStretch(1)
        cb.addWidget(self.import_btn)
        cv.addLayout(cb)
        self.clip_summary = QLabel("")
        cv.addWidget(self.clip_summary)
        rv.addWidget(clips_box, 1)

        ren = QGroupBox("④ 剪輯")
        rg = QGridLayout(ren)
        self.order_time = QRadioButton("照時間順序 (預設)")
        self.order_label = QRadioButton("照標籤順序 (依上方標籤清單)")
        self.order_time.setChecked(True)
        self.order_group = QButtonGroup(self)
        self.order_group.addButton(self.order_time)
        self.order_group.addButton(self.order_label)
        rg.addWidget(QLabel("順序:"), 0, 0)
        rg.addWidget(self.order_time, 0, 1)
        rg.addWidget(self.order_label, 0, 2, 1, 2)
        self.fade_spin = QDoubleSpinBox(minimum=0.0, maximum=2.0, singleStep=0.1, value=DEFAULT_FADE, suffix=" 秒")
        self.out_height_combo = QComboBox()
        for hgt in (720, 1080, 1440, 2160):
            self.out_height_combo.addItem(f"最高 {hgt}p", hgt)
        self.out_height_combo.setCurrentIndex(1)
        self.caption_check = QCheckBox("在畫面上顯示說明文字")
        rg.addWidget(QLabel("淡入淡出:"), 1, 0)
        rg.addWidget(self.fade_spin, 1, 1)
        rg.addWidget(self.out_height_combo, 1, 2)
        rg.addWidget(self.caption_check, 1, 3)
        self.out_name_edit = QLineEdit()
        rg.addWidget(QLabel("檔名:"), 2, 0)
        rg.addWidget(self.out_name_edit, 2, 1, 1, 2)
        rg.addWidget(QLabel(".mp4"), 2, 3)
        self.render_btn = QPushButton("✂ 開始剪輯")
        self.render_btn.setMinimumHeight(36)
        self.render_bar = QProgressBar()
        self.render_bar.hide()
        self.render_status = QLabel("")
        self.render_status.setWordWrap(True)
        rg.addWidget(self.render_btn, 3, 0, 1, 4)
        rg.addWidget(self.render_bar, 4, 0, 1, 4)
        rg.addWidget(self.render_status, 5, 0, 1, 4)
        rg.setColumnStretch(2, 1)
        rv.addWidget(ren)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        # 快捷鍵
        def sc(key: str | QKeySequence, fn) -> None:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(fn)

        sc("Space", self.toggle_play)
        sc("Left", lambda: self.step(-5))
        sc("Right", lambda: self.step(5))
        sc("Shift+Left", lambda: self.step(-1))
        sc("Shift+Right", lambda: self.step(1))
        sc("Ctrl+Left", lambda: self.step(-30))
        sc("Ctrl+Right", lambda: self.step(30))
        sc(",", lambda: self.frame_step(-1))
        sc(".", lambda: self.frame_step(1))
        sc("I", self.mark_start)
        sc("O", self.mark_end)
        sc("Delete", self.delete_clips)
        for n in range(10):
            sc(str(n), lambda n=n: self.assign_label_index(n))

        about = QAction("關於", self)
        about.triggered.connect(self.show_about)
        self.menuBar().addAction(about)

    def _connect(self) -> None:
        b = self.bridge
        b.download_progress.connect(self._on_download_progress)
        b.download_done.connect(self._on_download_done)
        b.download_failed.connect(self._on_download_failed)
        b.render_progress.connect(self._on_render_progress)
        b.render_done.connect(self._on_render_done)
        b.render_failed.connect(self._on_render_failed)

        self.download_btn.clicked.connect(self.start_download)
        self.url_edit.returnPressed.connect(self.start_download)
        self.local_btn.clicked.connect(self.choose_local)
        self.download_dir_btn.clicked.connect(self.choose_download_dir)
        self.output_btn.clicked.connect(self.choose_output)
        self.open_output_btn.clicked.connect(lambda: self.output_dir and tools.open_in_explorer(self.output_dir))

        self.player.durationChanged.connect(self._on_duration)
        self.player.positionChanged.connect(self._on_position)
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.errorOccurred.connect(self._on_player_error)
        self.timeline.seek.connect(self.player.setPosition)
        self.play_btn.clicked.connect(self.toggle_play)
        self.back_btn.clicked.connect(lambda: self.step(-5))
        self.fwd_btn.clicked.connect(lambda: self.step(5))
        self.jump_edit.returnPressed.connect(self.jump_to)
        self.speed_combo.currentIndexChanged.connect(
            lambda: self.player.setPlaybackRate(self.speed_combo.currentData())
        )
        self.volume.valueChanged.connect(lambda v: self.audio.setVolume(v / 100))
        self.audio.setVolume(self.volume.value() / 100)

        self.start_btn.clicked.connect(self.mark_start)
        self.end_btn.clicked.connect(self.mark_end)

        self.label_add_btn.clicked.connect(self.add_label)
        self.label_color_btn.clicked.connect(self.change_label_color)
        self.label_del_btn.clicked.connect(self.delete_label)
        self.label_up_btn.clicked.connect(lambda: self.move_label(-1))
        self.label_down_btn.clicked.connect(lambda: self.move_label(1))
        self.label_list.itemChanged.connect(self._on_label_renamed)

        self.table.itemChanged.connect(self._on_clip_edited)
        self.table.cellDoubleClicked.connect(self._on_clip_double_clicked)
        self.table.itemSelectionChanged.connect(self._update_enabled)
        self.set_start_btn.clicked.connect(lambda: self.set_clip_time("start"))
        self.set_end_btn.clicked.connect(lambda: self.set_clip_time("end"))
        self.del_clip_btn.clicked.connect(self.delete_clips)
        self.import_btn.clicked.connect(self.import_txt)

        self.order_group.buttonToggled.connect(self._on_order_changed)
        self.render_btn.clicked.connect(self.start_or_cancel_render)

    # ── 設定 ──

    def _restore_settings(self) -> None:
        s = self.settings
        self.download_dir = Path(s.get("download_dir") or DEFAULT_DOWNLOAD_DIR)
        self.download_dir_edit.setText(str(self.download_dir))
        self.height_combo.setCurrentIndex(max(0, self.height_combo.findData(s.get("max_height", DEFAULT_MAX_HEIGHT))))
        self.cookie_combo.setCurrentText(s.get("cookies", next(iter(COOKIE_BROWSERS))))
        self.volume.setValue(int(s.get("volume", 80)))
        self.fade_spin.setValue(float(s.get("fade", DEFAULT_FADE)))
        self.out_height_combo.setCurrentIndex(max(0, self.out_height_combo.findData(s.get("out_height", 1080))))
        self.caption_check.setChecked(bool(s.get("captions", False)))
        if (out := s.get("output_dir")) and Path(out).is_dir():
            self.output_dir = Path(out)
            self.output_edit.setText(out)
        self.resize(*s.get("window_size", (1500, 920)))
        self._reset_project()

    def _save_settings(self) -> None:
        self.settings.update(
            download_dir=str(self.download_dir),
            max_height=self.height_combo.currentData(),
            cookies=self.cookie_combo.currentText(),
            volume=self.volume.value(),
            fade=self.fade_spin.value(),
            out_height=self.out_height_combo.currentData(),
            captions=self.caption_check.isChecked(),
            output_dir=str(self.output_dir) if self.output_dir else "",
            window_size=[self.width(), self.height()],
        )
        if self.project.labels:
            self.settings["labels"] = [[lb.name, lb.color] for lb in self.project.labels]
        tools.save_settings(self.settings)

    def _reset_project(self) -> None:
        """新專案: 標籤沿用上次使用的 (第一次用預設標籤)。"""
        self.project = Project()
        for name, color in self.settings.get("labels") or DEFAULT_LABELS:
            self.project.add_label(name, color)

    def closeEvent(self, e) -> None:
        if (
            self._renderer
            and QMessageBox.question(self, "剪輯中", "正在剪輯, 確定要關閉嗎?") != QMessageBox.StandardButton.Yes
        ):
            e.ignore()
            return
        if self._renderer:
            self._renderer.cancel()
        self._download_cancel.set()
        self.save_project()
        self._save_settings()
        e.accept()

    # ── ① 影片來源 ──

    def start_download(self) -> None:
        if self._downloading:
            self._download_cancel.set()
            self.source_status.setText("取消中...")
            return
        url = self.url_edit.text().strip()
        if not url.startswith(("http://", "https://")):
            QMessageBox.warning(self, "網址", "請貼上 YouTube 網址 (https://...)")
            return
        self._downloading = True
        self._download_cancel.clear()
        self.download_btn.setText("取消")
        self.local_btn.setEnabled(False)
        self.download_bar.setRange(0, 0)
        self.download_bar.show()
        cookies = COOKIE_BROWSERS.get(self.cookie_combo.currentText())
        height = self.height_combo.currentData()
        folder = self.download_dir

        def work() -> None:
            try:
                info = download_video(
                    url,
                    folder,
                    height,
                    cookies,
                    progress=lambda r, t: self.bridge.download_progress.emit(-1.0 if r is None else r, t),
                    should_cancel=self._download_cancel.is_set,
                )
                self.bridge.download_done.emit(info)
            except DownloadCancelled:
                self.bridge.download_failed.emit("")
            except DownloadError as exc:
                self.bridge.download_failed.emit(str(exc))
            except Exception as exc:
                log.exception("下載失敗")
                self.bridge.download_failed.emit(f"{type(exc).__name__}: {exc}")

        threading.Thread(target=work, daemon=True).start()

    def _download_finished(self) -> None:
        self._downloading = False
        self.download_btn.setText("下載")
        self.local_btn.setEnabled(True)
        self.download_bar.hide()

    def _on_download_progress(self, ratio: float, text: str) -> None:
        if ratio < 0:
            self.download_bar.setRange(0, 0)
        else:
            self.download_bar.setRange(0, 1000)
            self.download_bar.setValue(int(ratio * 1000))
        self.source_status.setText(text)

    def _on_download_done(self, info) -> None:
        self._download_finished()
        self.load_video(info.path, info.title, info.url, reused=info.reused)

    def _on_download_failed(self, msg: str) -> None:
        self._download_finished()
        if not msg:
            self.source_status.setText("已取消下載")
            return
        self.source_status.setText("下載失敗")
        QMessageBox.critical(self, "下載失敗", msg)

    def choose_local(self) -> None:
        start = str(self.video_path.parent if self.video_path else self.download_dir)
        path, _ = QFileDialog.getOpenFileName(self, "選擇本機影片", start, VIDEO_FILTER)
        if path:
            p = Path(path)
            self.load_video(p, title_of(p), "")

    def choose_download_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "下載到哪個資料夾", str(self.download_dir))
        if d:
            self.download_dir = Path(d)
            self.download_dir_edit.setText(d)

    def load_video(self, path: Path, title: str, url: str, reused: bool = False) -> None:
        self.save_project()
        self.video_path = path
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.source_status.setText(("♻️ 已下載過, 直接使用: " if reused else "🎬 ") + str(path))
        self.out_name_edit.setText(f"{title or path.stem}{OUTPUT_SUFFIX}"[:120])
        self._reset_project()
        self.project.video, self.project.title, self.project.url = str(path), title, url
        self._load_project_file()
        self.refresh()
        self.video_widget.setFocus()

    # ── ② 輸出資料夾 ──

    def choose_output(self) -> None:
        start = str(self.output_dir or (self.video_path.parent if self.video_path else Path.home()))
        d = QFileDialog.getExistingDirectory(self, "選擇輸出資料夾", start)
        if not d:
            return
        self.save_project()
        self.output_dir = Path(d)
        self.output_edit.setText(d)
        if self.video_path:
            had = bool(self.project.clips)
            path = project_path(self.output_dir, self.video_path)
            if path.exists() and had:
                ans = QMessageBox.question(
                    self,
                    "已有標記檔",
                    f"輸出資料夾已有這部影片的標記檔:\n{path.name}\n\n要載入它嗎?\n(選「否」會用目前的標記覆蓋)",
                )
                if ans == QMessageBox.StandardButton.Yes:
                    self._load_project_file()
                else:
                    self.save_project()
            else:
                self._load_project_file()
            self.save_project()
        self.refresh()

    def _project_file(self) -> Path | None:
        if self.output_dir and self.video_path:
            return project_path(self.output_dir, self.video_path)
        return None

    def _load_project_file(self) -> None:
        path = self._project_file()
        if not path or not path.exists():
            self.output_status.setText("")
            return
        try:
            loaded = Project.load(path)
        except Exception as exc:
            QMessageBox.warning(self, "讀取失敗", f"標記檔讀取失敗, 將重新開始:\n{exc}")
            return
        loaded.video = str(self.video_path)
        loaded.title = loaded.title or self.project.title
        loaded.url = loaded.url or self.project.url
        self.project = loaded
        self.order_label.setChecked(loaded.order == ORDER_LABEL)
        self.order_time.setChecked(loaded.order != ORDER_LABEL)
        self.output_status.setText(f"已載入先前的標記: {len(loaded.clips)} 個片段")

    def save_project(self) -> None:
        path = self._project_file()
        if not path or not self.video_path:
            return
        try:
            self.project.save(path)
            path.with_name(path.name.removesuffix(".json") + ".txt").write_text(
                self.project.to_text(), encoding="utf-8"
            )
        except OSError as exc:
            self.output_status.setText(f"⚠️ 存檔失敗: {exc}")

    def changed(self) -> None:
        """資料有變動: 更新畫面並 (稍後) 自動存檔。"""
        self.refresh()
        self._save_timer.start()

    # ── 播放 ──

    def toggle_play(self) -> None:
        if not self.video_path:
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def step(self, seconds: float) -> None:
        if self.video_path:
            pos = self.player.position() + int(seconds * 1000)
            self.player.setPosition(max(0, min(pos, self.player.duration())))

    def frame_step(self, frames: int) -> None:
        if self.video_path:
            self.player.pause()
            self.step(frames / 30)

    def jump_to(self) -> None:
        try:
            self.player.setPosition(int(parse_ts(self.jump_edit.text()) * 1000))
            self.jump_edit.clear()
            self.video_widget.setFocus()
        except ValueError as exc:
            QMessageBox.warning(self, "時間格式", str(exc))

    def now(self) -> float:
        return round(self.player.position() / 1000, 1)

    def _on_duration(self, ms: int) -> None:
        self.timeline.duration = ms
        self._on_position(self.player.position())

    def _on_position(self, ms: int) -> None:
        self.timeline.set_position(ms)
        self.time_label.setText(f"{fmt_ts(ms / 1000, ms=True)} / {fmt_ts(self.player.duration() / 1000)}")

    def _on_state(self, state) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_btn.setText("⏸ 暫停" if playing else "▶ 播放")

    def _on_player_error(self, _err, msg: str) -> None:
        if msg:
            QMessageBox.critical(self, "無法播放", f"影片無法播放:\n{msg}")

    # ── ③ 標記 ──

    def _pending(self) -> Clip | None:
        return next((c for c in self.project.clips if c.end is None), None)

    def _current_label_id(self) -> int | None:
        item = self.label_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def mark_start(self) -> None:
        if not self._can_mark():
            return
        t = self.now()
        pending = self._pending()
        if pending:  # 重按開始 = 修改開始時間
            pending.start = t
        else:
            self.project.clips.append(Clip(t, None, self._current_label_id()))
        self.project.sort_clips()
        self.changed()
        self._select_clip(self._pending())

    def mark_end(self) -> None:
        if not self._can_mark():
            return
        t = self.now()
        clip = self._pending()
        if not clip:
            QMessageBox.information(self, "Clip 結束", "請先按「Clip 開始」(I)。")
            return
        if t <= clip.start:
            QMessageBox.warning(self, "Clip 結束", f"結束時間 {fmt_ts(t)} 必須晚於開始時間 {fmt_ts(clip.start)}。")
            return
        clip.end = t
        self.changed()
        self._select_clip(clip)

    def _can_mark(self) -> bool:
        if not self.video_path:
            QMessageBox.information(self, "標記", "請先完成 ① 選擇影片。")
            return False
        if not self.output_dir:
            QMessageBox.information(self, "標記", "請先完成 ② 選擇輸出資料夾 (標記會自動存在那裡)。")
            return False
        return True

    def selected_clips(self) -> list[Clip]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.project.clips[r] for r in rows if r < len(self.project.clips)]

    def _select_clip(self, clip: Clip | None) -> None:
        if clip is None:
            return
        for r, c in enumerate(self.project.clips):
            if c is clip:
                self.table.selectRow(r)
                self.table.scrollToItem(self.table.item(r, 0))
                return

    def delete_clips(self) -> None:
        clips = self.selected_clips()
        if not clips:
            return
        ids = {id(c) for c in clips}
        self.project.clips = [c for c in self.project.clips if id(c) not in ids]
        self.changed()

    def set_clip_time(self, which: str) -> None:
        clips = self.selected_clips()
        if len(clips) != 1:
            return
        clip, t = clips[0], self.now()
        if which == "start":
            if clip.end is not None and t >= clip.end:
                QMessageBox.warning(self, "開始時間", "開始時間必須早於結束時間。")
                return
            clip.start = t
        else:
            if t <= clip.start:
                QMessageBox.warning(self, "結束時間", "結束時間必須晚於開始時間。")
                return
            clip.end = t
        self.project.sort_clips()
        self.changed()
        self._select_clip(clip)

    def assign_label_index(self, n: int) -> None:
        """數字鍵: 1~9 = 第 n 個標籤, 0 = 取消標籤。套用到選取的片段 (沒選就套用最後標記的)。"""
        if n and n > len(self.project.labels):
            return
        label_id = self.project.labels[n - 1].id if n else None
        clips = self.selected_clips()
        if not clips:
            if n:
                self.label_list.setCurrentRow(n - 1)
            return
        for c in clips:
            c.label = label_id
        self.changed()
        for c in clips:
            self._select_clip(c)

    def _on_clip_double_clicked(self, row: int, col: int) -> None:
        if col in (0, 3) and row < len(self.project.clips):
            self.player.setPosition(int(self.project.clips[row].start * 1000))
            self.player.play()

    def _on_clip_edited(self, item: QTableWidgetItem) -> None:
        if self._refreshing:
            return
        row, col = item.row(), item.column()
        if row >= len(self.project.clips):
            return
        clip = self.project.clips[row]
        text = item.text().strip()
        try:
            if col == 1:
                t = parse_ts(text)
                if clip.end is not None and t >= clip.end:
                    raise ValueError("開始時間必須早於結束時間")
                clip.start = t
                self.project.sort_clips()
            elif col == 2:
                if text:
                    t = parse_ts(text)
                    if t <= clip.start:
                        raise ValueError("結束時間必須晚於開始時間")
                    clip.end = t
            elif col == 5:
                clip.note = text
        except ValueError as exc:
            QMessageBox.warning(self, "修改失敗", str(exc))
        QTimer.singleShot(0, self.changed)

    def import_txt(self) -> None:
        if not self._can_mark():
            return
        path, _ = QFileDialog.getOpenFileName(self, "匯入 clips.txt", str(self.output_dir), "文字檔 (*.txt)")
        if not path:
            return
        try:
            n = import_clips_txt(self.project, Path(path))
        except Exception as exc:
            QMessageBox.critical(self, "匯入失敗", str(exc))
            return
        self.changed()
        QMessageBox.information(self, "匯入完成", f"匯入 {n} 個片段。")

    # ── 標籤 ──

    def add_label(self) -> None:
        name, ok = QInputDialog.getText(self, "新增標籤", "標籤名稱 (例如: 我方隊伍進攻):")
        if ok and name.strip():
            self.project.add_label(name.strip())
            self.changed()
            self.label_list.setCurrentRow(len(self.project.labels) - 1)

    def _selected_label(self):
        return self.project.label_by_id(self._current_label_id())

    def change_label_color(self) -> None:
        label = self._selected_label()
        if not label:
            return
        color = QColorDialog.getColor(QColor(label.color), self, f"「{label.name}」的顏色")
        if color.isValid():
            label.color = color.name()
            self.changed()

    def delete_label(self) -> None:
        label = self._selected_label()
        if not label:
            return
        used = sum(1 for c in self.project.clips if c.label == label.id)
        if (
            used
            and QMessageBox.question(
                self, "刪除標籤", f"有 {used} 個片段使用「{label.name}」, 刪除後這些片段會變成未分類。確定嗎?"
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.project.remove_label(label.id)
        self.changed()

    def move_label(self, delta: int) -> None:
        row = self.label_list.currentRow()
        new = row + delta
        if row < 0 or not 0 <= new < len(self.project.labels):
            return
        labels = self.project.labels
        labels[row], labels[new] = labels[new], labels[row]
        self.changed()
        self.label_list.setCurrentRow(new)

    def _on_label_renamed(self, item: QListWidgetItem) -> None:
        if self._refreshing:
            return
        label = self.project.label_by_id(item.data(Qt.ItemDataRole.UserRole))
        name = item.text().split(". ", 1)[-1].strip()
        if label and name:
            label.name = name
        QTimer.singleShot(0, self.changed)

    # ── ④ 剪輯 ──

    def _on_order_changed(self) -> None:
        self.project.order = ORDER_LABEL if self.order_label.isChecked() else ORDER_TIME
        self.changed()

    def start_or_cancel_render(self) -> None:
        if self._renderer:
            self._renderer.cancel()
            self.render_status.setText("取消中...")
            return
        clips = self.project.ordered_clips()
        if not clips:
            QMessageBox.information(self, "剪輯", "還沒有完整的片段 (需要有開始與結束時間)。")
            return
        name = self.out_name_edit.text().strip() or "highlights"
        name = "".join("_" if ch in '<>:"/\\|?*' else ch for ch in name)
        output = self.output_dir / f"{name}.mp4"
        if (
            output.exists()
            and QMessageBox.question(self, "覆蓋檔案", f"{output.name} 已存在, 要覆蓋嗎?")
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.save_project()
        opts = RenderOptions(
            fade=self.fade_spin.value(),
            max_height=self.out_height_combo.currentData(),
            burn_captions=self.caption_check.isChecked(),
        )
        renderer = self._renderer = Renderer()
        project = Project.from_dict(self.project.to_dict())  # 背景執行用副本
        self.render_btn.setText("取消剪輯")
        self.render_bar.setRange(0, len(clips) + 1)
        self.render_bar.setValue(0)
        self.render_bar.show()

        def work() -> None:
            try:
                out = renderer.run(project, output, opts, progress=self.bridge.render_progress.emit)
                self.bridge.render_done.emit(out)
            except RenderCancelled:
                self.bridge.render_failed.emit("")
            except Exception as exc:
                log.exception("剪輯失敗")
                self.bridge.render_failed.emit(str(exc))

        threading.Thread(target=work, daemon=True).start()
        self._update_enabled()

    def _render_finished(self) -> None:
        self._renderer = None
        self.render_btn.setText("✂ 開始剪輯")
        self.render_bar.hide()
        self._update_enabled()

    def _on_render_progress(self, done: int, total: int, text: str) -> None:
        self.render_bar.setValue(done)
        self.render_status.setText(text)

    def _on_render_done(self, out: Path) -> None:
        self._render_finished()
        self.render_status.setText(f"✅ 完成: {out.name} (另有 _chapters.txt 章節與 .srt 字幕)")
        tools.open_in_explorer(out)

    def _on_render_failed(self, msg: str) -> None:
        self._render_finished()
        self.render_status.setText("已取消" if not msg else "❌ 剪輯失敗")
        if msg:
            QMessageBox.critical(self, "剪輯失敗", msg)

    # ── 畫面更新 ──

    def refresh(self) -> None:
        self._refreshing = True
        try:
            self._refresh_labels()
            self._refresh_table()
        finally:
            self._refreshing = False
        p = self.project
        pending = self._pending()
        self.mark_status.setText(f"🔴 Clip 開始於 {fmt_ts(pending.start)}, 按「Clip 結束」(O) 完成" if pending else "")
        self.timeline.segments = [
            (c.start, c.end, (lb.color if (lb := p.label_by_id(c.label)) else UNLABELED_COLOR))
            for c in p.complete_clips()
        ]
        self.timeline.pending = pending.start if pending else None
        self.timeline.update()
        done = p.complete_clips()
        total = sum(c.duration for c in done)
        self.clip_summary.setText(f"共 {len(done)} 段, 精華總長 {fmt_ts(total)}")
        self._update_enabled()

    def _refresh_labels(self) -> None:
        current = self._current_label_id()
        self.label_list.clear()
        for i, lb in enumerate(self.project.labels, 1):
            prefix = f"{i}. " if i <= 9 else ""
            item = QListWidgetItem(color_icon(lb.color), f"{prefix}{lb.name}")
            item.setData(Qt.ItemDataRole.UserRole, lb.id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            self.label_list.addItem(item)
            if lb.id == current:
                self.label_list.setCurrentItem(item)
        if self.label_list.currentRow() < 0 and self.project.labels:
            self.label_list.setCurrentRow(0)

    def _refresh_table(self) -> None:
        selected = {id(c) for c in self.selected_clips()}
        p = self.project
        self.table.setRowCount(len(p.clips))
        for r, c in enumerate(p.clips):
            label = p.label_by_id(c.label)
            color = label.color if label else UNLABELED_COLOR
            cells = [
                QTableWidgetItem(color_icon(color), str(r + 1)),
                QTableWidgetItem(fmt_ts(c.start, ms=True)),
                QTableWidgetItem(fmt_ts(c.end, ms=True) if c.end is not None else "…"),
                QTableWidgetItem(f"{c.duration:.1f}s" if c.complete else ""),
                None,
                QTableWidgetItem(c.note),
            ]
            for col, item in enumerate(cells):
                if item is None:
                    continue
                if col in (0, 3):
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(r, col, item)
            combo = QComboBox()
            combo.addItem(color_icon(UNLABELED_COLOR), "(未分類)", None)
            for lb in p.labels:
                combo.addItem(color_icon(lb.color), lb.name, lb.id)
            combo.setCurrentIndex(max(0, combo.findData(c.label)))
            combo.currentIndexChanged.connect(lambda _i, c=c, cb=combo: self._set_clip_label(c, cb.currentData()))
            combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.table.setCellWidget(r, 4, combo)
        self.table.clearSelection()
        mode = self.table.selectionMode()
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        for r, c in enumerate(p.clips):
            if id(c) in selected:
                self.table.selectRow(r)
        self.table.setSelectionMode(mode)

    def _set_clip_label(self, clip: Clip, label_id: int | None) -> None:
        if self._refreshing:
            return
        clip.label = label_id
        QTimer.singleShot(0, self.changed)

    def _update_enabled(self) -> None:
        has_video = self.video_path is not None
        ready = has_video and self.output_dir is not None
        rendering = self._renderer is not None
        for w in (self.play_btn, self.back_btn, self.fwd_btn, self.jump_edit, self.speed_combo):
            w.setEnabled(has_video)
        for w in (self.start_btn, self.end_btn, self.import_btn):
            w.setEnabled(ready and not rendering)
        one = len(self.selected_clips()) == 1
        self.set_start_btn.setEnabled(ready and one)
        self.set_end_btn.setEnabled(ready and one)
        self.del_clip_btn.setEnabled(ready and bool(self.selected_clips()))
        self.render_btn.setEnabled(rendering or (ready and bool(self.project.complete_clips())))
        self.output_btn.setEnabled(not rendering)
        if not has_video:
            self.mark_status.setText("請先完成 ① 選擇影片")
        elif not self.output_dir:
            self.mark_status.setText("請先完成 ② 選擇輸出資料夾")

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            f"關於 {APP_NAME}",
            f"<b>{APP_NAME}</b> {__version__}<br>YouTube 影片 → 標記片段 → 剪成精華影片<br><br>"
            f"FFmpeg: {tools.find_ffmpeg()}<br>deno: {tools.find_deno() or '找不到'}<br>"
            f"設定檔: {tools.settings_path()}",
        )


def setup_logging() -> Path:
    log_path = tools.settings_path().with_name("ytv2c.log")
    handlers: list[logging.Handler] = [logging.FileHandler(log_path, encoding="utf-8", mode="w")]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)
    return log_path


def run_selftest(report: Path) -> int:
    """檢查打包是否完整: ffmpeg / deno / yt-dlp (+ejs) / QtMultimedia 播放 / 剪輯。

    用法: YoutubeVideo2Clip.exe --selftest C:/path/result.txt  (結果寫到檔案, 因為 exe 沒有 console)
    """
    import tempfile

    lines: list[str] = []
    ok_all = True

    def check(name: str, fn) -> None:
        nonlocal ok_all
        try:
            lines.append(f"PASS {name}: {fn()}")
        except Exception as exc:
            ok_all = False
            lines.append(f"FAIL {name}: {type(exc).__name__}: {exc}")
            log.exception("selftest %s", name)

    app = QApplication(sys.argv)
    work = Path(tempfile.mkdtemp(prefix="ytv2c_selftest_"))
    sample = work / "sample.mp4"

    def make_sample() -> str:
        ff = tools.find_ffmpeg()
        r = tools.run_hidden(
            [ff, "-y", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=6",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(sample)],
            capture_output=True,
        )
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode("utf-8", "replace")[-500:])
        return f"{ff} (sample {sample.stat().st_size} bytes)"

    def deno_check() -> str:
        d = tools.find_deno()
        if not d:
            raise FileNotFoundError("deno not found")
        r = tools.run_hidden([d, "--version"], capture_output=True, text=True)
        return f"{d} ({r.stdout.splitlines()[0] if r.stdout else r.returncode})"

    def ytdlp_check() -> str:
        import yt_dlp
        import yt_dlp_ejs

        return f"yt-dlp {yt_dlp.version.__version__}, yt_dlp_ejs at {Path(yt_dlp_ejs.__file__).parent}"

    def playback_check() -> str:
        player = QMediaPlayer()
        audio = QAudioOutput()
        player.setAudioOutput(audio)
        audio.setVolume(0)
        state = {"err": ""}
        player.errorOccurred.connect(lambda _e, s: state.__setitem__("err", s))
        player.setSource(QUrl.fromLocalFile(str(sample)))
        player.play()
        deadline = 0
        while deadline < 100 and player.position() < 500 and not state["err"]:
            app.processEvents()
            threading.Event().wait(0.05)
            deadline += 1
        pos, dur = player.position(), player.duration()
        player.stop()
        if state["err"]:
            raise RuntimeError(state["err"])
        if pos <= 0:
            raise RuntimeError(f"playback did not advance (duration={dur})")
        return f"position {pos} ms, duration {dur} ms"

    def render_check() -> str:
        project = Project(video=str(sample))
        a = project.add_label("A")
        b = project.add_label("B")
        project.clips = [Clip(0.5, 2.0, b.id), Clip(3.0, 4.5, a.id)]
        project.order = "label"
        out = Renderer().run(project, work / "out.mp4", RenderOptions(burn_captions=True))
        return f"{out.name} {out.stat().st_size} bytes"

    check("ffmpeg", make_sample)
    check("deno", deno_check)
    check("yt-dlp", ytdlp_check)
    check("qt-multimedia playback", playback_check)
    check("render", render_check)
    lines.append("ALL PASS" if ok_all else "SOME FAILED")
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    import shutil

    shutil.rmtree(work, ignore_errors=True)
    return 0 if ok_all else 1


def main() -> int:
    log_path = setup_logging()
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest":
        return run_selftest(Path(sys.argv[2]))
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    app.setFont(QFont(UI_FONT, 10))

    def excepthook(exc_type, exc, tb) -> None:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log.error(text)
        QMessageBox.critical(None, "程式錯誤", f"{exc}\n\n詳細記錄: {log_path}")

    sys.excepthook = excepthook
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
