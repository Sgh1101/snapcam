"""Shared UI theme, custom toggle switch, SVG icons, and helper utilities."""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QByteArray, QPointF, QRect, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap, QRadialGradient
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QCheckBox, QWidget


# Refined modern dark palette (high readability, low eye strain)
BG_BASE = "#0F1219"
BG_SURFACE = "#161B26"
BG_CARD = "#1D2332"
BG_CARD_HOVER = "#242C3F"
BG_INPUT = "#131722"
BORDER = "#283044"
BORDER_LIGHT = "#38435E"

TEXT_PRIMARY = "#F1F5F9"
TEXT_SECONDARY = "#94A3B8"
TEXT_MUTED = "#64748B"

ACCENT_RED = "#FF4D5A"
ACCENT_RED_HOVER = "#FF6470"
ACCENT_BLUE = "#3B82F6"
ACCENT_BLUE_HOVER = "#5393FA"
ACCENT_GREEN = "#10B981"
ACCENT_AMBER = "#F59E0B"
ACCENT_PURPLE = "#8B5CF6"
ACCENT_CYAN = "#06B6D4"


class ToggleSwitch(QCheckBox):
    """Clean modern sliding toggle switch replacement for standard QCheckBox."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(26)

    def sizeHint(self) -> QSize:
        sh = super().sizeHint()
        return QSize(max(sh.width() + 26, 48), max(sh.height(), 26))

    def hitButton(self, pos) -> bool:  # type: ignore[override]
        return self.rect().contains(pos)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        track_w, track_h = 40, 22
        y = (self.height() - track_h) // 2
        track_rect = QRectF(0, y, track_w, track_h)

        # Track
        if self.isChecked():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ACCENT_BLUE))
        else:
            p.setPen(QPen(QColor(BORDER_LIGHT), 1.2))
            p.setBrush(QColor(BG_INPUT))
        p.drawRoundedRect(track_rect, track_h / 2, track_h / 2)

        # Thumb
        margin = 3
        thumb_d = track_h - margin * 2
        tx = (track_w - thumb_d - margin) if self.isChecked() else margin
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF") if self.isChecked() else QColor("#94A3B8"))
        p.drawEllipse(QRectF(tx, y + margin, thumb_d, thumb_d))

        # Label text
        if self.text():
            p.setPen(QColor(TEXT_PRIMARY))
            p.setFont(self.font())
            text_rect = QRect(track_w + 10, 0, self.width() - track_w - 10, self.height())
            p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())

        p.end()


def make_svg_icon(svg_body: str, color: str = "#F1F5F9", size: int = 20) -> QIcon:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round">{svg_body}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    renderer.render(painter)
    painter.end()
    return QIcon(pm)


# Clean Lucide-style SVG paths
SVG_ICONS = {
    "home": '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    "video": '<rect x="2" y="6" width="14" height="12" rx="2"/><path d="m16 10 6-3v10l-6-3z"/>',
    "camera": '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/>',
    "folder": '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
    "crop": '<path d="M6 2v14a2 2 0 0 0 2 2h14"/><path d="M18 22V8a2 2 0 0 0-2-2H2"/>',
    "monitor": '<rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    "gallery": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/>',
    "pen": '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    "highlighter": '<path d="m9 11-6 6v3h9l3-3"/><path d="m22 12-4.6 4.6a2 2 0 0 1-2.8 0l-5.2-5.2a2 2 0 0 1 0-2.8L14 4"/>',
    "line": '<line x1="5" y1="19" x2="19" y2="5"/>',
    "arrow": '<line x1="5" y1="19" x2="19" y2="5"/><polyline points="9 5 19 5 19 15"/>',
    "rect": '<rect x="4" y="4" width="16" height="16" rx="1"/>',
    "ellipse": '<ellipse cx="12" cy="12" rx="9" ry="7"/>',
    "text": '<polyline points="4 7 4 4 20 4 20 7"/><line x1="9" y1="20" x2="15" y2="20"/><line x1="12" y1="4" x2="12" y2="20"/>',
    "number": '<circle cx="12" cy="12" r="9"/><path d="M12 8v8"/><path d="M10 10l2-2"/>',
    "mosaic": '<rect x="3" y="3" width="6" height="6"/><rect x="15" y="3" width="6" height="6"/><rect x="9" y="9" width="6" height="6"/><rect x="3" y="15" width="6" height="6"/><rect x="15" y="15" width="6" height="6"/>',
    "blur": '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="7" stroke-dasharray="3 3"/><circle cx="12" cy="12" r="10" stroke-dasharray="2 4"/>',
    "undo": '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13"/>',
    "redo": '<path d="M21 7v6h-6"/><path d="M3 17a9 9 0 0 1 9-9 9 9 0 0 1 6 2.3L21 13"/>',
    "clear": '<path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="m10 11 4 4"/><path d="m14 11-4 4"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/>',
    "copy": '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    "save": '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/>',
    "pin": '<path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>',
    "close": '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
    "cursor": '<path d="m4 4 7 17 2.5-6.5L20 12z"/>',
    "pause": '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
    "play": '<polygon points="6 4 20 12 6 20 6 4"/>',
    "stop": '<rect x="5" y="5" width="14" height="14" rx="2"/>',
    "trash": '<polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
    "refresh": '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
    "select_all": '<rect x="3" y="3" width="18" height="18" rx="2" stroke-dasharray="4 3"/>',
    "timer": '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2 2"/><path d="M9 2h6"/><path d="M12 2v3"/>',
    "repeat": '<polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><polyline points="7 23 3 19 7 15"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/>',
    "gif": '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M7 10h2v4H7v-2h1"/><line x1="12" y1="10" x2="12" y2="14"/><path d="M15 14v-4h3"/><line x1="15" y1="12" x2="17" y2="12"/>',
    "keyboard": '<rect x="2" y="5" width="20" height="14" rx="2"/><line x1="6" y1="9" x2="6" y2="9"/><line x1="10" y1="9" x2="10" y2="9"/><line x1="14" y1="9" x2="14" y2="9"/><line x1="18" y1="9" x2="18" y2="9"/><line x1="7" y1="15" x2="17" y2="15"/>',
    "external": '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/>',
}


def icon(name: str, color: str = "#F1F5F9", size: int = 18) -> QIcon:
    return make_svg_icon(SVG_ICONS.get(name, ""), color=color, size=size)


def make_app_icon(size: int = 64) -> QIcon:
    """Load the high-craft SnapCam logo image if available, else render vector fallback."""
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    for fname in ("snapcam.png", "snapcam_v3.ico", "snapcam.ico"):
        candidate = base / fname
        if candidate.exists():
            ic = QIcon(str(candidate))
            if not ic.isNull():
                return ic

    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = float(size)
    pad = s * 0.04
    bg_grad = QLinearGradient(0, 0, s, s)
    bg_grad.setColorAt(0.0, QColor("#252D42"))
    bg_grad.setColorAt(1.0, QColor("#0F131E"))
    p.setPen(QPen(QColor(255, 255, 255, 42), max(1.0, s * 0.02)))
    p.setBrush(bg_grad)
    p.drawRoundedRect(QRectF(pad, pad, s - 2 * pad, s - 2 * pad), s * 0.24, s * 0.24)
    cx, cy = s * 0.5, s * 0.5
    p.setPen(QPen(QColor("#F8FAFC"), max(1.5, s * 0.04)))
    p.setBrush(QColor("#111623"))
    p.drawEllipse(QPointF(cx, cy), s * 0.25, s * 0.25)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(ACCENT_RED))
    p.drawEllipse(QPointF(cx, cy), s * 0.145, s * 0.145)
    p.end()
    return QIcon(pm)


def timestamp_filename(prefix: str, ext: str) -> str:
    now = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    return f"{prefix}_{now}.{ext.lstrip('.')}"


def format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"


def format_duration(seconds: float) -> str:
    s = max(0, int(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}"


MAIN_STYLESHEET = f"""
QWidget {{
    background-color: {BG_BASE};
    color: {TEXT_PRIMARY};
    font-family: "Malgun Gothic", "Segoe UI", sans-serif;
    font-size: 13px;
}}
QMainWindow {{
    background-color: {BG_BASE};
}}
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER_LIGHT};
    min-height: 30px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background: #4E5D80;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QComboBox, QLineEdit, QSpinBox {{
    background-color: {BG_INPUT};
    border: 1px solid {BORDER};
    border-radius: 9px;
    padding: 7px 11px;
    color: {TEXT_PRIMARY};
    min-height: 20px;
}}
QComboBox:hover, QLineEdit:hover, QSpinBox:hover {{
    border-color: {BORDER_LIGHT};
}}
QComboBox:focus, QLineEdit:focus {{
    border-color: {ACCENT_BLUE};
}}
QComboBox::drop-down {{
    border: none;
    width: 26px;
}}
QComboBox QAbstractItemView {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER_LIGHT};
    selection-background-color: {ACCENT_BLUE};
    color: {TEXT_PRIMARY};
    outline: none;
    border-radius: 8px;
}}
QPushButton {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER};
    border-radius: 9px;
    padding: 8px 14px;
    color: {TEXT_PRIMARY};
    font-weight: 500;
}}
QPushButton:hover {{
    background-color: {BG_CARD_HOVER};
    border-color: {BORDER_LIGHT};
}}
QPushButton:pressed {{
    background-color: {BG_SURFACE};
}}
QPushButton[pill="true"] {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER};
    border-radius: 15px;
    padding: 5px 13px;
    font-size: 12px;
    color: {TEXT_SECONDARY};
}}
QPushButton[pill="true"]:hover {{
    color: {TEXT_PRIMARY};
    border-color: {BORDER_LIGHT};
}}
QPushButton[pill="true"]:checked {{
    background-color: {ACCENT_BLUE};
    border-color: {ACCENT_BLUE};
    color: #FFFFFF;
    font-weight: 700;
}}
QPushButton[accent="red"] {{
    background-color: {ACCENT_RED};
    border: none;
    color: white;
    font-weight: 600;
}}
QPushButton[accent="red"]:hover {{
    background-color: {ACCENT_RED_HOVER};
}}
QPushButton[accent="blue"] {{
    background-color: {ACCENT_BLUE};
    border: none;
    color: white;
    font-weight: 600;
}}
QPushButton[accent="blue"]:hover {{
    background-color: {ACCENT_BLUE_HOVER};
}}
QToolTip {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_LIGHT};
    border-radius: 7px;
    padding: 6px 9px;
}}
"""
