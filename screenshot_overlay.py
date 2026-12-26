"""Lightshot-inspired fullscreen screenshot overlay with rich annotation tools."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QWheelEvent,
)
from PyQt6.QtWidgets import (
    QApplication,
    QColorDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from config import AppSettings
from ui_theme import (
    ACCENT_BLUE,
    ACCENT_RED,
    BG_CARD,
    BG_SURFACE,
    BORDER_LIGHT,
    TEXT_PRIMARY,
    icon,
    timestamp_filename,
)


PRESET_COLORS = [
    "#FF3B30",  # Red
    "#FF9500",  # Orange
    "#FFCC00",  # Yellow
    "#34C759",  # Green
    "#00C7BE",  # Teal
    "#3B82F6",  # Blue
    "#AF52DE",  # Purple
    "#FFFFFF",  # White
    "#111827",  # Dark
]


@dataclass
class Annotation:
    kind: str  # pen, highlighter, line, arrow, rect, ellipse, text, number, mosaic
    color: QColor
    width: int
    points: List[QPointF] = field(default_factory=list)
    start: QPointF = field(default_factory=lambda: QPointF(0, 0))
    end: QPointF = field(default_factory=lambda: QPointF(0, 0))
    text: str = ""
    number: int = 1


def capture_virtual_desktop() -> Tuple[QPixmap, QRect]:
    """Capture the entire virtual desktop across all monitors."""
    screens = QGuiApplication.screens()
    if not screens:
        return QPixmap(), QRect(0, 0, 1920, 1080)

    virtual_rect = screens[0].geometry()
    for s in screens[1:]:
        virtual_rect = virtual_rect.united(s.geometry())

    # Grab each screen and compose onto a high-DPI pixmap
    primary = QGuiApplication.primaryScreen()
    dpr = primary.devicePixelRatio() if primary else 1.0
    canvas = QPixmap(int(virtual_rect.width() * dpr), int(virtual_rect.height() * dpr))
    canvas.setDevicePixelRatio(dpr)
    canvas.fill(QColor("#000000"))

    painter = QPainter(canvas)
    for s in screens:
        geo = s.geometry()
        grab = s.grabWindow(0)
        target = QRect(
            geo.x() - virtual_rect.x(),
            geo.y() - virtual_rect.y(),
            geo.width(),
            geo.height(),
        )
        painter.drawPixmap(target, grab)
    painter.end()
    return canvas, virtual_rect


def draw_annotation(painter: QPainter, ann: Annotation, base_image: Optional[QImage] = None, dpr: float = 1.0) -> None:
    """Render a single annotation item onto painter (in logical coordinates)."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    if ann.kind == "blur":
        rect = QRectF(ann.start, ann.end).normalized()
        if base_image is not None and rect.width() >= 2 and rect.height() >= 2:
            src_rect = QRect(
                int(rect.x() * dpr),
                int(rect.y() * dpr),
                max(1, int(rect.width() * dpr)),
                max(1, int(rect.height() * dpr)),
            ).intersected(base_image.rect())
            if not src_rect.isEmpty():
                cropped = base_image.copy(src_rect)
                factor = max(6, ann.width * 2 + 4)
                small_w = max(2, src_rect.width() // factor)
                small_h = max(2, src_rect.height() // factor)
                blurred = cropped.scaled(
                    small_w, small_h,
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                ).scaled(
                    src_rect.width(), src_rect.height(),
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                painter.drawImage(rect, blurred)
        painter.restore()
        return

    if ann.kind == "mosaic":
        rect = QRectF(ann.start, ann.end).normalized()
        if base_image is not None and rect.width() >= 2 and rect.height() >= 2:
            src_rect = QRect(
                int(rect.x() * dpr),
                int(rect.y() * dpr),
                max(1, int(rect.width() * dpr)),
                max(1, int(rect.height() * dpr)),
            ).intersected(base_image.rect())
            if not src_rect.isEmpty():
                cropped = base_image.copy(src_rect)
                block = max(8, ann.width * 3)
                small_w = max(1, src_rect.width() // block)
                small_h = max(1, src_rect.height() // block)
                pixelated = cropped.scaled(
                    small_w, small_h,
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.FastTransformation,
                ).scaled(
                    src_rect.width(), src_rect.height(),
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.FastTransformation,
                )
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
                painter.drawImage(rect, pixelated)
        painter.restore()
        return

    if ann.kind == "pen":
        if len(ann.points) >= 2:
            pen = QPen(ann.color, ann.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            path = QPainterPath(ann.points[0])
            for pt in ann.points[1:]:
                path.lineTo(pt)
            painter.drawPath(path)
        elif len(ann.points) == 1:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ann.color)
            r = ann.width / 2.0
            painter.drawEllipse(ann.points[0], r, r)

    elif ann.kind == "highlighter":
        if len(ann.points) >= 2:
            col = QColor(ann.color)
            col.setAlpha(95)
            pen = QPen(col, max(12, ann.width * 4), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            path = QPainterPath(ann.points[0])
            for pt in ann.points[1:]:
                path.lineTo(pt)
            painter.drawPath(path)

    elif ann.kind == "line":
        pen = QPen(ann.color, ann.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(ann.start, ann.end)

    elif ann.kind == "arrow":
        dx = ann.end.x() - ann.start.x()
        dy = ann.end.y() - ann.start.y()
        length = math.hypot(dx, dy)
        if length > 2:
            pen = QPen(ann.color, ann.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            angle = math.atan2(dy, dx)
            head_len = max(12.0, ann.width * 4.2)
            head_angle = math.radians(28)
            # Shorten shaft slightly so it meets arrowhead cleanly
            shaft_end = QPointF(
                ann.end.x() - math.cos(angle) * (head_len * 0.65),
                ann.end.y() - math.sin(angle) * (head_len * 0.65),
            )
            painter.drawLine(ann.start, shaft_end)

            p1 = ann.end
            p2 = QPointF(
                ann.end.x() - head_len * math.cos(angle - head_angle),
                ann.end.y() - head_len * math.sin(angle - head_angle),
            )
            p3 = QPointF(
                ann.end.x() - head_len * math.cos(angle + head_angle),
                ann.end.y() - head_len * math.sin(angle + head_angle),
            )
            painter.setBrush(ann.color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon(QPolygonF([p1, p2, p3]))

    elif ann.kind == "rect":
        pen = QPen(ann.color, ann.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(ann.start, ann.end).normalized())

    elif ann.kind == "ellipse":
        pen = QPen(ann.color, ann.width, Qt.PenStyle.SolidLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(ann.start, ann.end).normalized())

    elif ann.kind == "text":
        if ann.text:
            font = QFont("Malgun Gothic", max(12, 10 + ann.width * 2), QFont.Weight.Bold)
            painter.setFont(font)
            # Subtle dark outline/shadow for readability over any background
            painter.setPen(QColor(0, 0, 0, 170))
            painter.drawText(ann.start + QPointF(1.5, 1.5), ann.text)
            painter.setPen(ann.color)
            painter.drawText(ann.start, ann.text)

    elif ann.kind == "number":
        radius = max(12.0, 9.0 + ann.width * 1.5)
        painter.setPen(QPen(QColor("#FFFFFF"), 2.0))
        painter.setBrush(ann.color)
        painter.drawEllipse(ann.start, radius, radius)
        font = QFont("Segoe UI", max(10, int(radius * 0.85)), QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF") if ann.color.lightness() < 180 else QColor("#111827"))
        r = QRectF(ann.start.x() - radius, ann.start.y() - radius, radius * 2, radius * 2)
        painter.drawText(r, Qt.AlignmentFlag.AlignCenter, str(ann.number))

    painter.restore()


class _ToolButton(QPushButton):
    def __init__(self, icon_name: str, tooltip: str, checkable: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(32, 32)
        self.setCheckable(checkable)
        self.setToolTip(tooltip)
        self.setIcon(icon(icon_name, "#F1F5F9", 17))
        self.setIconSize(QSize(17, 17))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            f"""
            QPushButton {{
                background: transparent;
                border: none;
                border-radius: 6px;
                padding: 0px;
            }}
            QPushButton:hover {{
                background: rgba(255, 255, 255, 0.13);
            }}
            QPushButton:checked {{
                background: {ACCENT_BLUE};
            }}
            """
        )


class ScreenshotOverlay(QWidget):
    """Fullscreen frozen-screen capture and Lightshot-like annotation editor."""

    saved = pyqtSignal(str)
    copied = pyqtSignal()
    pinned = pyqtSignal(QPixmap, QPoint)
    color_copied = pyqtSignal(str)
    closed = pyqtSignal()

    HANDLE_SIZE = 8

    def __init__(self, settings: AppSettings, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.bg_pixmap, self.virtual_rect = capture_virtual_desktop()
        self.dpr = self.bg_pixmap.devicePixelRatio() if not self.bg_pixmap.isNull() else 1.0
        self.bg_image = self.bg_pixmap.toImage()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMouseTracking(True)
        self.setGeometry(self.virtual_rect)

        # Selection state
        self.selection = QRect()
        self.has_selection = False
        self._drag_mode: Optional[str] = None  # "new", "move", "resize_<dir>", "draw"
        self._drag_origin = QPoint()
        self._orig_selection = QRect()
        self._cursor_pos = QCursor.pos() - self.virtual_rect.topLeft()

        # Annotation state
        self.current_tool = "select"
        self.current_color = QColor(settings.default_pen_color)
        self.current_width = max(1, min(20, settings.default_pen_width))
        self.annotations: List[Annotation] = []
        self.redo_stack: List[Annotation] = []
        self._active_ann: Optional[Annotation] = None
        self._number_counter = 1

        # Inline text editor
        self._text_input = QLineEdit(self)
        self._text_input.hide()
        self._text_input.setStyleSheet(
            "QLineEdit { background: rgba(18,21,28,0.88); color: #FFFFFF; "
            "border: 1.5px solid #3B82F6; border-radius: 5px; padding: 3px 6px; "
            "font-weight: bold; }"
        )
        self._text_input.returnPressed.connect(self._commit_text_input)
        self._text_anchor = QPointF()

        # Floating Lightshot-style toolbars
        self._build_toolbars()
        self._update_toolbar_visibility()

    def _build_toolbars(self) -> None:
        panel_css = (
            "QFrame { background-color: rgba(24, 28, 38, 240); "
            "border: 1px solid rgba(255, 255, 255, 0.14); border-radius: 10px; }"
        )

        # Vertical drawing toolbar (Lightshot right-side bar)
        self.draw_bar = QFrame(self)
        self.draw_bar.setStyleSheet(panel_css)
        vlay = QVBoxLayout(self.draw_bar)
        vlay.setContentsMargins(5, 6, 5, 6)
        vlay.setSpacing(3)

        self._tool_buttons: dict[str, _ToolButton] = {}
        tools = [
            ("select", "cursor", "영역 조절 / 이동 (V)"),
            ("pen", "pen", "펜 (1)"),
            ("highlighter", "highlighter", "형광펜 (2)"),
            ("line", "line", "직선 (3)"),
            ("arrow", "arrow", "화살표 (4)"),
            ("rect", "rect", "사각형 (5)"),
            ("ellipse", "ellipse", "원 / 타원 (6)"),
            ("text", "text", "텍스트 입력 (7)"),
            ("number", "number", "번호 스탬프 ①②③ (8)"),
            ("mosaic", "mosaic", "모자이크 / 픽셀 가리기 (9)"),
            ("blur", "blur", "부드러운 블러 / 흐림 가리기 (0)"),
        ]
        for key, ic, tip in tools:
            btn = _ToolButton(ic, tip, checkable=True, parent=self.draw_bar)
            btn.clicked.connect(lambda checked, k=key: self._select_tool(k))
            vlay.addWidget(btn)
            self._tool_buttons[key] = btn

        self._tool_buttons["select"].setChecked(True)

        # Separator
        sep = QFrame(self.draw_bar)
        sep.setFixedHeight(1)
        sep.setStyleSheet("background: rgba(255,255,255,0.14); border: none;")
        vlay.addWidget(sep)

        # Color picker button
        self.color_btn = QPushButton(self.draw_bar)
        self.color_btn.setFixedSize(32, 28)
        self.color_btn.setToolTip("색상 변경 (클릭)")
        self.color_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.color_btn.clicked.connect(self._open_color_menu)
        self._refresh_color_btn()
        vlay.addWidget(self.color_btn)

        # Width indicator button (scroll wheel or click cycles)
        self.width_lbl = QPushButton(f"{self.current_width}px", self.draw_bar)
        self.width_lbl.setFixedSize(32, 24)
        self.width_lbl.setToolTip("굵기 조절 (마우스 휠 또는 클릭)")
        self.width_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self.width_lbl.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.08); color: #CBD5E1; "
            "border: none; border-radius: 5px; font-size: 10px; padding: 0; }"
            "QPushButton:hover { background: rgba(255,255,255,0.18); }"
        )
        self.width_lbl.clicked.connect(self._cycle_width)
        vlay.addWidget(self.width_lbl)

        # Undo / Redo
        self.undo_btn = _ToolButton("undo", "실행취소 (Ctrl+Z)", parent=self.draw_bar)
        self.undo_btn.clicked.connect(self.undo)
        vlay.addWidget(self.undo_btn)

        self.redo_btn = _ToolButton("redo", "다시실행 (Ctrl+Y)", parent=self.draw_bar)
        self.redo_btn.clicked.connect(self.redo)
        vlay.addWidget(self.redo_btn)

        self.clear_btn = _ToolButton("clear", "그린 주석 모두 지우기", parent=self.draw_bar)
        self.clear_btn.clicked.connect(self.clear_annotations)
        vlay.addWidget(self.clear_btn)

        self.draw_bar.adjustSize()

        # Horizontal action toolbar (Lightshot bottom bar + inline quick color dots)
        self.action_bar = QFrame(self)
        self.action_bar.setStyleSheet(panel_css)
        hlay = QHBoxLayout(self.action_bar)
        hlay.setContentsMargins(8, 5, 6, 5)
        hlay.setSpacing(4)

        # Inline 1-click color dots
        self._quick_color_btns: List[Tuple[str, QPushButton]] = []
        for hex_c in ["#FF3B30", "#FF9500", "#FFCC00", "#34C759", "#3B82F6", "#FFFFFF"]:
            cb = QPushButton(self.action_bar)
            cb.setFixedSize(18, 18)
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.setToolTip(f"색상 선택 ({hex_c})")
            cb.clicked.connect(lambda checked=False, hc=hex_c: self._set_color(QColor(hc)))
            hlay.addWidget(cb)
            self._quick_color_btns.append((hex_c, cb))
        self._refresh_quick_color_dots()

        vsep = QFrame(self.action_bar)
        vsep.setFixedSize(1, 20)
        vsep.setStyleSheet("background: rgba(255,255,255,0.16); border: none; margin: 0 3px;")
        hlay.addWidget(vsep)

        btn_copy = _ToolButton("copy", "클립보드 복사 (Ctrl+C)", parent=self.action_bar)
        btn_copy.clicked.connect(self.copy_to_clipboard)
        hlay.addWidget(btn_copy)

        btn_save = _ToolButton("save", "빠른 저장 (Ctrl+S)", parent=self.action_bar)
        btn_save.clicked.connect(lambda: self.save_image(save_as=False))
        hlay.addWidget(btn_save)

        btn_save_as = QPushButton("저장...", self.action_bar)
        btn_save_as.setFixedHeight(32)
        btn_save_as.setToolTip("다른 이름으로 저장 (Ctrl+Shift+S)")
        btn_save_as.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save_as.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.08); color: #F1F5F9; "
            "border: none; border-radius: 6px; padding: 0 9px; font-size: 12px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.18); }"
        )
        btn_save_as.clicked.connect(lambda: self.save_image(save_as=True))
        hlay.addWidget(btn_save_as)

        btn_pin = _ToolButton("pin", "화면에 고정 (P)", parent=self.action_bar)
        btn_pin.clicked.connect(self.pin_selection)
        hlay.addWidget(btn_pin)

        btn_all = _ToolButton("select_all", "전체 화면 선택 (Ctrl+A)", parent=self.action_bar)
        btn_all.clicked.connect(self.select_full_screen)
        hlay.addWidget(btn_all)

        btn_close = _ToolButton("close", "닫기 (ESC)", parent=self.action_bar)
        btn_close.setIcon(icon("close", "#FF6B76", 17))
        btn_close.clicked.connect(self.close)
        hlay.addWidget(btn_close)

        self.action_bar.adjustSize()

    def _refresh_color_btn(self) -> None:
        c = self.current_color.name()
        self.color_btn.setStyleSheet(
            f"QPushButton {{ background: {c}; border: 2px solid #FFFFFF; "
            f"border-radius: 6px; margin: 3px 5px; }}"
        )
        if hasattr(self, "_quick_color_btns"):
            self._refresh_quick_color_dots()

    def _refresh_quick_color_dots(self) -> None:
        cur = self.current_color.name().upper()
        for hex_c, btn in self._quick_color_btns:
            selected = hex_c.upper() == cur
            border = "2px solid #FFFFFF" if selected else "1px solid rgba(255,255,255,0.28)"
            btn.setStyleSheet(
                f"QPushButton {{ background: {hex_c}; border: {border}; border-radius: 9px; padding: 0; }}"
            )

    def _open_color_menu(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background: {BG_CARD}; border: 1px solid {BORDER_LIGHT}; border-radius: 8px; padding: 6px; }}"
            "QMenu::item { padding: 5px 12px; border-radius: 4px; color: #F1F5F9; }"
            "QMenu::item:selected { background: #3B82F6; }"
        )
        names = ["빨강", "주황", "노랑", "초록", "민트", "파랑", "보라", "흰색", "검정"]
        for hex_c, label in zip(PRESET_COLORS, names):
            pm = QPixmap(14, 14)
            pm.fill(QColor(hex_c))
            act = menu.addAction(QIcon(pm), f"  {label}")
            act.triggered.connect(lambda checked=False, hc=hex_c: self._set_color(QColor(hc)))
        menu.addSeparator()
        act_custom = menu.addAction("사용자 지정 색상...")
        act_custom.triggered.connect(self._pick_custom_color)
        menu.exec(self.color_btn.mapToGlobal(QPoint(self.color_btn.width() + 4, 0)))

    def _pick_custom_color(self) -> None:
        col = QColorDialog.getColor(self.current_color, self, "색상 선택")
        if col.isValid():
            self._set_color(col)

    def _set_color(self, color: QColor) -> None:
        self.current_color = color
        self.settings.default_pen_color = color.name()
        self.settings.save()
        self._refresh_color_btn()

    def _cycle_width(self) -> None:
        steps = [2, 3, 5, 8, 12]
        nxt = next((s for s in steps if s > self.current_width), steps[0])
        self._set_width(nxt)

    def _set_width(self, w: int) -> None:
        self.current_width = max(1, min(20, w))
        self.width_lbl.setText(f"{self.current_width}px")
        self.settings.default_pen_width = self.current_width
        self.settings.save()

    def _select_tool(self, tool_name: str) -> None:
        self._commit_text_input()
        self.current_tool = tool_name
        for k, btn in self._tool_buttons.items():
            btn.setChecked(k == tool_name)
        if tool_name == "select":
            self.setCursor(Qt.CursorShape.ArrowCursor)
        elif tool_name == "text":
            self.setCursor(Qt.CursorShape.IBeamCursor)
        else:
            self.setCursor(Qt.CursorShape.CrossCursor)

    def _update_toolbar_visibility(self) -> None:
        visible = self.has_selection and self.selection.width() >= 10 and self.selection.height() >= 10 and self._drag_mode is None
        self.draw_bar.setVisible(visible)
        self.action_bar.setVisible(visible)
        if visible:
            self._position_toolbars()

    def _position_toolbars(self) -> None:
        r = self.selection.normalized()
        gap = 8
        W, H = self.width(), self.height()

        # Action bar: prefer below selection right-aligned
        ab_w, ab_h = self.action_bar.width(), self.action_bar.height()
        ab_x = max(gap, min(r.right() - ab_w + 1, W - ab_w - gap))
        ab_y = r.bottom() + gap
        if ab_y + ab_h > H - gap:
            ab_y = r.top() - ab_h - gap
        if ab_y < gap:
            ab_y = H - ab_h - gap
        self.action_bar.move(ab_x, ab_y)

        # Draw bar: prefer right side of selection
        db_w, db_h = self.draw_bar.width(), self.draw_bar.height()
        db_x = r.right() + gap
        if db_x + db_w > W - gap:
            db_x = r.left() - db_w - gap
        if db_x < gap:
            db_x = W - db_w - gap
        db_y = max(gap, min(r.bottom() - db_h + 1, H - db_h - gap))
        if db_y < r.top() and r.top() + db_h <= H - gap:
            db_y = r.top()
        self.draw_bar.move(db_x, db_y)

    # --- Hit testing for 8 resize handles ---
    def _handle_rects(self) -> dict[str, QRect]:
        r = self.selection.normalized()
        s = self.HANDLE_SIZE
        hs = s // 2
        cx = r.center().x()
        cy = r.center().y()
        return {
            "tl": QRect(r.left() - hs, r.top() - hs, s, s),
            "t": QRect(cx - hs, r.top() - hs, s, s),
            "tr": QRect(r.right() - hs, r.top() - hs, s, s),
            "r": QRect(r.right() - hs, cy - hs, s, s),
            "br": QRect(r.right() - hs, r.bottom() - hs, s, s),
            "b": QRect(cx - hs, r.bottom() - hs, s, s),
            "bl": QRect(r.left() - hs, r.bottom() - hs, s, s),
            "l": QRect(r.left() - hs, cy - hs, s, s),
        }

    def _hit_handle(self, pos: QPoint) -> Optional[str]:
        if not self.has_selection:
            return None
        for name, hr in self._handle_rects().items():
            if hr.adjusted(-3, -3, 3, 3).contains(pos):
                return name
        return None

    # --- Painting ---
    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.drawPixmap(0, 0, self.bg_pixmap)

        # Dimmed mask outside selection
        dim_color = QColor(0, 0, 0, 115)
        if not self.has_selection or self.selection.isEmpty():
            p.fillRect(self.rect(), dim_color)
            self._draw_preselect_guides(p)
        else:
            r = self.selection.normalized()
            # Draw dimmed outer 4 regions
            p.fillRect(0, 0, self.width(), r.top(), dim_color)
            p.fillRect(0, r.bottom() + 1, self.width(), self.height() - r.bottom() - 1, dim_color)
            p.fillRect(0, r.top(), r.left(), r.height(), dim_color)
            p.fillRect(r.right() + 1, r.top(), self.width() - r.right() - 1, r.height(), dim_color)

            # Clip annotations to selection rect
            p.save()
            p.setClipRect(r)
            for ann in self.annotations:
                draw_annotation(p, ann, self.bg_image, self.dpr)
            if self._active_ann is not None:
                draw_annotation(p, self._active_ann, self.bg_image, self.dpr)
            p.restore()

            # Selection border (crisp dashed + accent)
            p.setPen(QPen(QColor("#FFFFFF"), 1.5, Qt.PenStyle.SolidLine))
            p.drawRect(r)
            p.setPen(QPen(QColor(ACCENT_BLUE), 1.5, Qt.PenStyle.DashLine))
            p.drawRect(r)

            # 8 resize handles
            if self.current_tool == "select" or self._drag_mode in ("new", "move") or (self._drag_mode and self._drag_mode.startswith("resize_")):
                p.setPen(QPen(QColor("#111827"), 1.2))
                p.setBrush(QColor("#FFFFFF"))
                for hr in self._handle_rects().values():
                    p.drawRect(hr)

            # Size badge (W x H)
            self._draw_size_badge(p, r)

        p.end()

    def _draw_preselect_guides(self, p: QPainter) -> None:
        pt = self._cursor_pos
        # Subtle crosshair
        p.setPen(QPen(QColor(255, 255, 255, 95), 1, Qt.PenStyle.DashLine))
        p.drawLine(pt.x(), 0, pt.x(), self.height())
        p.drawLine(0, pt.y(), self.width(), pt.y())

        # Helper hint banner at top center
        hint = "드래그하여 캡처 영역 선택  |  Ctrl+A 전체 선택  |  C 색상코드 복사  |  ESC 취소"
        font = QFont("Malgun Gothic", 10)
        p.setFont(font)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(hint) + 28
        th = 32
        bx = (self.width() - tw) // 2
        by = 22
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(QColor(20, 24, 34, 220))
        p.drawRoundedRect(bx, by, tw, th, 8, 8)
        p.setPen(QColor("#F1F5F9"))
        p.drawText(QRect(bx, by, tw, th), Qt.AlignmentFlag.AlignCenter, hint)

        # Magnifier + pixel color picker (Lightshot/Snipaste bonus!)
        if self.settings.show_magnifier and not self.bg_image.isNull():
            self._draw_magnifier(p, pt)

    def _draw_magnifier(self, p: QPainter, pt: QPoint) -> None:
        ix = max(0, min(self.bg_image.width() - 1, int(pt.x() * self.dpr)))
        iy = max(0, min(self.bg_image.height() - 1, int(pt.y() * self.dpr)))
        pixel_col = QColor(self.bg_image.pixel(ix, iy))
        hex_str = pixel_col.name().upper()

        mag_w, mag_h = 132, 132
        info_h = 44
        box_x = pt.x() + 20
        box_y = pt.y() + 20
        if box_x + mag_w > self.width() - 10:
            box_x = pt.x() - mag_w - 20
        if box_y + mag_h + info_h > self.height() - 10:
            box_y = pt.y() - mag_h - info_h - 20

        # Background frame
        p.setPen(QPen(QColor(255, 255, 255, 70), 1.5))
        p.setBrush(QColor(20, 24, 34, 235))
        p.drawRoundedRect(box_x, box_y, mag_w, mag_h + info_h, 8, 8)

        # Zoomed patch (11x11 pixels)
        half = 5
        src = QRect(ix - half, iy - half, half * 2 + 1, half * 2 + 1)
        patch = QImage(src.width(), src.height(), QImage.Format.Format_ARGB32)
        patch.fill(QColor("#000000"))
        pp = QPainter(patch)
        valid = src.intersected(self.bg_image.rect())
        if not valid.isEmpty():
            pp.drawImage(valid.x() - src.x(), valid.y() - src.y(), self.bg_image, valid.x(), valid.y(), valid.width(), valid.height())
        pp.end()

        zoom_rect = QRect(box_x + 4, box_y + 4, mag_w - 8, mag_h - 8)
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.drawImage(zoom_rect, patch)
        # Center pixel reticle
        cell_w = zoom_rect.width() / 11.0
        cell_h = zoom_rect.height() / 11.0
        cx = zoom_rect.x() + 5 * cell_w
        cy = zoom_rect.y() + 5 * cell_h
        p.setPen(QPen(QColor(ACCENT_BLUE), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(cx, cy, cell_w, cell_h))
        p.restore()

        # Info bar (coords + color swatch + HEX)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(pixel_col)
        p.drawRoundedRect(box_x + 8, box_y + mag_h + 6, 14, 14, 3, 3)

        p.setFont(QFont("Consolas", 9))
        p.setPen(QColor("#F1F5F9"))
        p.drawText(box_x + 28, box_y + mag_h + 17, hex_str)
        p.setPen(QColor("#94A3B8"))
        p.drawText(box_x + 8, box_y + mag_h + 35, f"X:{pt.x()}  Y:{pt.y()}")

    def _draw_size_badge(self, p: QPainter, r: QRect) -> None:
        w_px = int(round(r.width() * self.dpr))
        h_px = int(round(r.height() * self.dpr))
        label = f"{w_px} × {h_px}"
        font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        p.setFont(font)
        fm = QFontMetrics(font)
        bw = fm.horizontalAdvance(label) + 16
        bh = 22
        bx = r.left()
        by = r.top() - bh - 6
        if by < 4:
            by = r.top() + 6
            bx = r.left() + 6
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 24, 34, 220))
        p.drawRoundedRect(bx, by, bw, bh, 5, 5)
        p.setPen(QColor("#F1F5F9"))
        p.drawText(QRect(bx, by, bw, bh), Qt.AlignmentFlag.AlignCenter, label)

    # --- Mouse Events ---
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            if self.has_selection:
                # Right-click resets selection quickly
                self._commit_text_input()
                self.has_selection = False
                self.selection = QRect()
                self.annotations.clear()
                self.redo_stack.clear()
                self._number_counter = 1
                self._select_tool("select")
                self._update_toolbar_visibility()
                self.update()
            else:
                self.close()
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        pos = event.position().toPoint()
        self._cursor_pos = pos

        if self._text_input.isVisible():
            self._commit_text_input()

        if not self.has_selection:
            self._drag_mode = "new"
            self._drag_origin = pos
            self.selection = QRect(pos, pos)
            self.has_selection = True
            self._update_toolbar_visibility()
            self.update()
            return

        # Resize handle check (always active in select mode)
        if self.current_tool == "select":
            handle = self._hit_handle(pos)
            if handle:
                self._drag_mode = f"resize_{handle}"
                self._drag_origin = pos
                self._orig_selection = QRect(self.selection.normalized())
                self._update_toolbar_visibility()
                return
            if self.selection.normalized().contains(pos):
                self._drag_mode = "move"
                self._drag_origin = pos
                self._orig_selection = QRect(self.selection.normalized())
                self._update_toolbar_visibility()
                return
            # Clicked outside selection -> start new selection
            self._drag_mode = "new"
            self._drag_origin = pos
            self.selection = QRect(pos, pos)
            self.annotations.clear()
            self.redo_stack.clear()
            self._number_counter = 1
            self._update_toolbar_visibility()
            self.update()
            return

        # Annotation drawing inside selection
        if self.selection.normalized().contains(pos):
            ptf = QPointF(pos)
            if self.current_tool == "text":
                self._start_text_input(pos)
                return
            if self.current_tool == "number":
                ann = Annotation(
                    kind="number",
                    color=QColor(self.current_color),
                    width=self.current_width,
                    start=ptf,
                    number=self._number_counter,
                )
                self._number_counter += 1
                self.annotations.append(ann)
                self.redo_stack.clear()
                self.update()
                return

            self._drag_mode = "draw"
            self._active_ann = Annotation(
                kind=self.current_tool,
                color=QColor(self.current_color),
                width=self.current_width,
                points=[ptf],
                start=ptf,
                end=ptf,
            )
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position().toPoint()
        self._cursor_pos = pos

        if self._drag_mode == "new":
            self.selection = QRect(self._drag_origin, pos).normalized()
            self.update()
            return

        if self._drag_mode == "move":
            delta = pos - self._drag_origin
            moved = self._orig_selection.translated(delta)
            # Clamp inside screen
            if moved.left() < 0:
                moved.moveLeft(0)
            if moved.top() < 0:
                moved.moveTop(0)
            if moved.right() >= self.width():
                moved.moveRight(self.width() - 1)
            if moved.bottom() >= self.height():
                moved.moveBottom(self.height() - 1)
            self.selection = moved
            self.update()
            return

        if self._drag_mode and self._drag_mode.startswith("resize_"):
            edge = self._drag_mode.split("_", 1)[1]
            r = QRect(self._orig_selection)
            if "l" in edge:
                r.setLeft(pos.x())
            if "r" in edge:
                r.setRight(pos.x())
            if "t" in edge:
                r.setTop(pos.y())
            if "b" in edge:
                r.setBottom(pos.y())
            self.selection = r.normalized()
            self.update()
            return

        if self._drag_mode == "draw" and self._active_ann is not None:
            ptf = QPointF(pos)
            if self._active_ann.kind in ("pen", "highlighter"):
                self._active_ann.points.append(ptf)
            else:
                # Hold Shift for crisp squares, circles, or 45-degree straight lines/arrows
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    sx, sy = self._active_ann.start.x(), self._active_ann.start.y()
                    dx, dy = ptf.x() - sx, ptf.y() - sy
                    if self._active_ann.kind in ("rect", "ellipse", "mosaic", "blur"):
                        side = max(abs(dx), abs(dy))
                        ptf = QPointF(sx + (side if dx >= 0 else -side), sy + (side if dy >= 0 else -side))
                    elif self._active_ann.kind in ("line", "arrow"):
                        angle = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
                        dist = math.hypot(dx, dy)
                        ptf = QPointF(sx + math.cos(angle) * dist, sy + math.sin(angle) * dist)
                self._active_ann.end = ptf
            self.update()
            return

        # Hover cursor update
        if self.has_selection and self.current_tool == "select":
            handle = self._hit_handle(pos)
            cursor_map = {
                "tl": Qt.CursorShape.SizeFDiagCursor,
                "br": Qt.CursorShape.SizeFDiagCursor,
                "tr": Qt.CursorShape.SizeBDiagCursor,
                "bl": Qt.CursorShape.SizeBDiagCursor,
                "t": Qt.CursorShape.SizeVerCursor,
                "b": Qt.CursorShape.SizeVerCursor,
                "l": Qt.CursorShape.SizeHorCursor,
                "r": Qt.CursorShape.SizeHorCursor,
            }
            if handle:
                self.setCursor(cursor_map[handle])
            elif self.selection.normalized().contains(pos):
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            else:
                self.setCursor(Qt.CursorShape.CrossCursor)
        elif not self.has_selection:
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return

        if self._drag_mode == "draw" and self._active_ann is not None:
            self.annotations.append(self._active_ann)
            self.redo_stack.clear()
            self._active_ann = None
        elif self._drag_mode == "new":
            if self.selection.width() < 8 or self.selection.height() < 8:
                self.has_selection = False
                self.selection = QRect()

        self._drag_mode = None
        self._update_toolbar_visibility()
        self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if self.has_selection and self.current_tool == "select" and self.selection.normalized().contains(event.position().toPoint()):
            self.copy_to_clipboard()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self.has_selection:
            delta = 1 if event.angleDelta().y() > 0 else -1
            self._set_width(self.current_width + delta)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()

        if key == Qt.Key.Key_Escape:
            if self._text_input.isVisible():
                self._text_input.hide()
                return
            self.close()
            return

        if mods & Qt.KeyboardModifier.ControlModifier:
            if key == Qt.Key.Key_Z:
                self.undo()
                return
            if key == Qt.Key.Key_Y:
                self.redo()
                return
            if key == Qt.Key.Key_C and self.has_selection:
                self.copy_to_clipboard()
                return
            if key == Qt.Key.Key_S and self.has_selection:
                save_as = bool(mods & Qt.KeyboardModifier.ShiftModifier)
                self.save_image(save_as=save_as)
                return
            if key == Qt.Key.Key_A:
                self.select_full_screen()
                return

        # Quick shortcuts when not typing text
        if not self._text_input.isVisible():
            if not self.has_selection and key == Qt.Key.Key_C and not self.bg_image.isNull():
                ix = max(0, min(self.bg_image.width() - 1, int(self._cursor_pos.x() * self.dpr)))
                iy = max(0, min(self.bg_image.height() - 1, int(self._cursor_pos.y() * self.dpr)))
                hex_str = QColor(self.bg_image.pixel(ix, iy)).name().upper()
                QApplication.clipboard().setText(hex_str)
                self.color_copied.emit(hex_str)
                self.close()
                return

            shortcut_map = {
                Qt.Key.Key_V: "select",
                Qt.Key.Key_1: "pen",
                Qt.Key.Key_2: "highlighter",
                Qt.Key.Key_3: "line",
                Qt.Key.Key_4: "arrow",
                Qt.Key.Key_5: "rect",
                Qt.Key.Key_6: "ellipse",
                Qt.Key.Key_7: "text",
                Qt.Key.Key_8: "number",
                Qt.Key.Key_9: "mosaic",
                Qt.Key.Key_0: "blur",
            }
            if key in shortcut_map and self.has_selection:
                self._select_tool(shortcut_map[key])
                return
            if key == Qt.Key.Key_P and self.has_selection:
                self.pin_selection()
                return

    # --- Inline text ---
    def _start_text_input(self, pos: QPoint) -> None:
        self._text_anchor = QPointF(pos.x(), pos.y() + 18)
        self._text_input.clear()
        self._text_input.setFixedWidth(220)
        self._text_input.move(pos.x(), pos.y() - 4)
        self._text_input.show()
        self._text_input.setFocus()

    def _commit_text_input(self) -> None:
        if not self._text_input.isVisible():
            return
        txt = self._text_input.text().strip()
        self._text_input.hide()
        if txt:
            ann = Annotation(
                kind="text",
                color=QColor(self.current_color),
                width=self.current_width,
                start=self._text_anchor,
                text=txt,
            )
            self.annotations.append(ann)
            self.redo_stack.clear()
            self.update()

    # --- Actions ---
    def undo(self) -> None:
        if self.annotations:
            item = self.annotations.pop()
            if item.kind == "number":
                self._number_counter = max(1, self._number_counter - 1)
            self.redo_stack.append(item)
            self.update()

    def redo(self) -> None:
        if self.redo_stack:
            item = self.redo_stack.pop()
            if item.kind == "number":
                self._number_counter += 1
            self.annotations.append(item)
            self.update()

    def clear_annotations(self) -> None:
        if self.annotations:
            self.annotations.clear()
            self.redo_stack.clear()
            self._number_counter = 1
            self.update()

    def select_full_screen(self) -> None:
        self.selection = QRect(0, 0, self.width(), self.height())
        self.has_selection = True
        self._drag_mode = None
        self._update_toolbar_visibility()
        self.update()

    def render_final_pixmap(self) -> QPixmap:
        """Render the selected area + annotations at native resolution."""
        self._commit_text_input()
        r = self.selection.normalized()
        out_w = max(1, int(round(r.width() * self.dpr)))
        out_h = max(1, int(round(r.height() * self.dpr)))
        out = QPixmap(out_w, out_h)
        out.setDevicePixelRatio(self.dpr)
        out.fill(Qt.GlobalColor.transparent)

        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.drawPixmap(
            QRect(0, 0, r.width(), r.height()),
            self.bg_pixmap,
            QRect(
                int(round(r.x() * self.dpr)),
                int(round(r.y() * self.dpr)),
                out_w,
                out_h,
            ),
        )
        p.translate(-r.x(), -r.y())
        for ann in self.annotations:
            draw_annotation(p, ann, self.bg_image, self.dpr)
        p.end()
        return out

    def copy_to_clipboard(self) -> None:
        if not self.has_selection:
            return
        pm = self.render_final_pixmap()
        QApplication.clipboard().setPixmap(pm)
        self.copied.emit()
        self.close()

    def save_image(self, save_as: bool = False) -> None:
        if not self.has_selection:
            return
        pm = self.render_final_pixmap()
        save_dir = self.settings.ensure_dirs()
        ext = self.settings.image_format.lower()
        default_path = str(save_dir / timestamp_filename("SnapCam_Shot", ext))

        if save_as:
            self.hide()
            path, _ = QFileDialog.getSaveFileName(
                None,
                "스크린샷 저장",
                default_path,
                "PNG 이미지 (*.png);;JPEG 이미지 (*.jpg *.jpeg)",
            )
            if not path:
                self.show()
                return
        else:
            path = default_path

        fmt = "JPEG" if path.lower().endswith((".jpg", ".jpeg")) else "PNG"
        quality = self.settings.jpg_quality if fmt == "JPEG" else -1
        pm.save(path, fmt, quality)
        if self.settings.auto_copy_on_save:
            QApplication.clipboard().setPixmap(pm)
        self.saved.emit(path)
        self.close()

    def pin_selection(self) -> None:
        if not self.has_selection:
            return
        pm = self.render_final_pixmap()
        global_pos = self.selection.normalized().topLeft() + self.virtual_rect.topLeft()
        self.pinned.emit(pm, global_pos)
        self.close()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.closed.emit()
        super().closeEvent(event)
