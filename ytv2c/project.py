"""片段 / 標籤的資料結構, 存檔 (JSON) 與剪輯順序。

一部影片對應一個專案檔, 存在輸出資料夾: <影片檔名>.clips.json
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .config import LABEL_COLORS, ORDER_LABEL, PROJECT_SUFFIX


def fmt_ts(sec: float, srt: bool = False, ms: bool = False) -> str:
    """秒數 -> 'm:ss' / 'h:mm:ss' (ms=True 時加一位小數), srt=True 時為 '00:00:00,000'。"""
    sec = max(0.0, sec)
    if srt:
        total_ms = round(sec * 1000)
        h, rem = divmod(total_ms, 3_600_000)
        m, rem = divmod(rem, 60_000)
        s, milli = divmod(rem, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"
    if ms:
        sec = round(sec, 1)
    h = int(sec // 3600)
    m = int(sec % 3600 // 60)
    s = sec % 60
    s_txt = f"{s:04.1f}" if ms else f"{int(s):02d}"
    return f"{h}:{m:02d}:{s_txt}" if h else f"{m}:{s_txt}"


def parse_ts(text: str) -> float:
    """'16:55', '1:02:03.5', '75' -> 秒數。格式錯誤時丟出 ValueError。"""
    text = text.strip().replace("：", ":")
    if not re.fullmatch(r"\d+(?::\d+){0,2}(?:\.\d+)?", text):
        raise ValueError(f"時間格式錯誤: {text!r} (請寫 mm:ss 或 h:mm:ss)")
    sec = 0.0
    for part in text.split(":"):
        sec = sec * 60 + float(part)
    return sec


@dataclass
class Label:
    id: int
    name: str
    color: str


@dataclass
class Clip:
    start: float
    end: float | None = None  # None = 已按「開始」, 還沒按「結束」
    label: int | None = None  # Label.id
    note: str = ""

    @property
    def complete(self) -> bool:
        return self.end is not None and self.end > self.start

    @property
    def duration(self) -> float:
        return (self.end - self.start) if self.end is not None else 0.0

    def range_text(self) -> str:
        return f"{fmt_ts(self.start)}~{fmt_ts(self.end) if self.end is not None else ''}"


@dataclass
class Project:
    video: str = ""  # 影片完整路徑
    url: str = ""
    title: str = ""
    labels: list[Label] = field(default_factory=list)
    clips: list[Clip] = field(default_factory=list)
    order: str = "time"

    # ── 標籤 ──

    def label_by_id(self, label_id: int | None) -> Label | None:
        return next((lb for lb in self.labels if lb.id == label_id), None)

    def add_label(self, name: str, color: str | None = None) -> Label:
        new_id = max((lb.id for lb in self.labels), default=0) + 1
        used = {lb.color for lb in self.labels}
        if color is None:
            color = next((c for c in LABEL_COLORS if c not in used), LABEL_COLORS[len(self.labels) % len(LABEL_COLORS)])
        label = Label(new_id, name, color)
        self.labels.append(label)
        return label

    def remove_label(self, label_id: int) -> None:
        self.labels = [lb for lb in self.labels if lb.id != label_id]
        for c in self.clips:
            if c.label == label_id:
                c.label = None

    # ── 片段 ──

    def sort_clips(self) -> None:
        self.clips.sort(key=lambda c: c.start)

    def complete_clips(self) -> list[Clip]:
        return [c for c in self.clips if c.complete]

    def ordered_clips(self, order: str | None = None) -> list[Clip]:
        """依剪輯順序回傳完整的片段。

        time:  全部依影片時間排序 (預設)
        label: 依標籤清單的順序分組 (每組內依時間), 沒有標籤的放最後
        """
        clips = sorted(self.complete_clips(), key=lambda c: c.start)
        if (order or self.order) != ORDER_LABEL:
            return clips
        rank = {lb.id: i for i, lb in enumerate(self.labels)}
        return sorted(clips, key=lambda c: (rank.get(c.label, len(rank)), c.start))

    def clip_title(self, clip: Clip) -> str:
        """片段在章節 / 字幕上顯示的文字: 說明 > 標籤名稱。"""
        label = self.label_by_id(clip.label)
        return clip.note.strip() or (label.name if label else "")

    # ── 存檔 ──

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Project:
        return cls(
            video=data.get("video", ""),
            url=data.get("url", ""),
            title=data.get("title", ""),
            labels=[Label(**lb) for lb in data.get("labels", [])],
            clips=[Clip(**c) for c in data.get("clips", [])],
            order=data.get("order", "time"),
        )

    def save(self, path: Path) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> Project:
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def to_text(self) -> str:
        """人看得懂的片段清單 (依目前的剪輯順序)。"""
        lines = [f"影片: {self.url or self.video}", ""]
        for c in self.ordered_clips():
            label = self.label_by_id(c.label)
            lines.append(f"{c.range_text()}  [{label.name if label else '未分類'}] {c.note}".rstrip())
        return "\n".join(lines) + "\n"


def project_path(output_dir: Path, video: Path) -> Path:
    return output_dir / f"{video.stem}{PROJECT_SUFFIX}"


_ITEM_RE = re.compile(r"^[*\-•]\s*([\d:.]+)\s*[-~–]\s*([\d:.]+)\s*(.*)$")


def import_clips_txt(project: Project, path: Path) -> int:
    """匯入舊版 clips.txt (YakyuV2V 的手動清單格式), 回傳匯入的片段數。

    每個「隊名 + 防守/進攻」變成一個標籤, 例如「巨龍隊防守」, 「巨龍隊進攻」。
    """
    team, side, count = "", "防守", 0
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or re.match(r"^(影片|video|source|順序)\s*[:：]", line, re.I):
            continue
        if re.fullmatch(r"-{3,}", line):
            side = "進攻"
            continue
        if m := _ITEM_RE.match(line):
            start, end = parse_ts(m.group(1)), parse_ts(m.group(2))
            if end <= start:
                continue
            name = f"{team}{side}" if team else ""
            label = None
            if name:
                label = next((lb for lb in project.labels if lb.name == name), None) or project.add_label(name)
            project.clips.append(Clip(start, end, label.id if label else None, m.group(3).strip()))
            count += 1
            continue
        team, side = line.rstrip(":："), "防守"
    project.sort_clips()
    return count
