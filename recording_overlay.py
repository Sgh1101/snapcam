"""Bandicam-style recording region selector, border frame, countdown, and floating control bar."""
from __future__ import annotations

from typing import Optional, Tuple

from PyQt6.QtCore import QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QKeyEvent, QMouseEvent, QPainter, QPen
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from ui_theme import (
    ACCENT_AMBER,
    ACCENT_BLUE,
    ACCENT_RED,
    ACCENT_RED_HOVER,
    BG_CARD,
    BORDER_LIGHT,
    format_duration,
    format_size,
    icon,
)


def logical_to_physical_rect(logical_global_rect: QRect) -> Tuple[int, int, int, int]:
    """Convert a global logical QRect to physical desktop pixel coordinates for FFmpeg gdigrab."""
    screen = QGuiApplication.screenAt(logical_global_rect.center()) or QGuiApplication.primaryScreen()
    dpr = screen.devicePixelRatio() if screen else 1.0
    x = int(round(logical_global_rect.x() * dpr))
    y = int(round(logical_global_rect.y() * dpr))
    w = max(16, int(round(logical_global_rect.width() * dpr)))
    h = max(16, int(round(logical_global_rect.height() * dpr)))
    w -= w % 2
    h -= h % 2
    return (x, y, w, h)


class RegionSelectorOverlay(QWidget):
    """Bandicam-style interactive drag selector for choosing a screen recording area."""

    region_confirmed = pyqtSignal(QRect)  # global logical QRect
    cancelled = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        screens = QGuiApplication.screens()
        vrect = screens[0].geometry() if screens else QRect(0, 0, 1920, 1080)
        for s in screens[1:]:
            vrect = vrect.united(s.geometry())
        self.virtual_rect = vrect

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setGeometry(self.virtual_rect)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)

        self.selection = QRect()
        self.has_selection = False
        self._dragging = False
        self._origin = QPoint()

        self._build_confirm_bar()

    def _build_confirm_bar(self) -> None:
        self.bar = QFrame(self)
        self.bar.setStyleSheet(
            "QFrame { background: rgba(20, 24, 34, 240); border: 1px solid rgba(255,255,255,0.16); border-radius: 10px; }"
        )
        lay = QHBoxLayout(self.bar)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(6)

        self.size_label = QLabel("0 × 0", self.bar)
        self.size_label.setStyleSheet("color: #CBD5E1; font-weight: 600; background: transparent; border: none; padding: 0 6px;")
        lay.addWidget(self.size_label)

        for label, (pw, ph) in [("720p", (1280, 720)), ("1080p", (1920, 1080))]:
            btn = QPushButton(label, self.bar)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.08); color: #E2E8F0; border: none; border-radius: 6px; padding: 5px 9px; font-size: 12px; }"
                "QPushButton:hover { background: rgba(255,255,255,0.18); }"
            )
            btn.clicked.connect(lambda checked=False, w=pw, h=ph: self._apply_preset(w, h))
            lay.addWidget(btn)

        btn_rec = QPushButton("  녹화 시작", self.bar)
        btn_rec.setIcon(icon("video", "#FFFFFF", 15))
        btn_rec.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_rec.setStyleSheet(
            f"QPushButton {{ background: {ACCENT_RED}; color: white; border: none; border-radius: 6px; padding: 6px 14px; font-weight: 700; }}"
            f"QPushButton:hover {{ background: {ACCENT_RED_HOVER}; }}"
        )
        btn_rec.clicked.connect(self._confirm)
        lay.addWidget(btn_rec)

        btn_cancel = QPushButton("취소", self.bar)
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.08); color: #CBD5E1; border: none; border-radius: 6px; padding: 6px 10px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.18); }"
        )
        btn_cancel.clicked.connect(self._cancel)
        lay.addWidget(btn_cancel)

        self.bar.adjustSize()
        self.bar.hide()

    def _apply_preset(self, phys_w: int, phys_h: int) -> None:
        primary = QGuiApplication.primaryScreen()
        dpr = primary.devicePixelRatio() if primary else 1.0
        lw = min(self.width() - 20, int(round(phys_w / dpr)))
        lh = min(self.height() - 20, int(round(phys_h / dpr)))
        cx = self.width() // 2
        cy = self.height() // 2
        self.selection = QRect(cx - lw // 2, cy - lh // 2, lw, lh)
        self.has_selection = True
        self._position_bar()
        self.update()

    def _position_bar(self) -> None:
        if not self.has_selection or self.selection.width() < 20 or self.selection.height() < 20:
            self.bar.hide()
            return
        r = self.selection.normalized()
        global_r = r.translated(self.virtual_rect.topLeft())
        _, _, pw, ph = logical_to_physical_rect(global_r)
        self.size_label.setText(f"{pw} × {ph}")
        self.bar.adjustSize()
        bx = max(10, min(r.center().x() - self.bar.width() // 2, self.width() - self.bar.width() - 10))
        by = r.bottom() + 10
        if by + self.bar.height() > self.height() - 10:
            by = r.top() - self.bar.height() - 10
        if by < 10:
            by = 10
        self.bar.move(bx, by)
        self.bar.show()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        dim = QColor(0, 0, 0, 105)
        if not self.has_selection or self.selection.isEmpty():
            p.fillRect(self.rect(), dim)
            hint = "드래그하여 녹화할 영역을 지정하세요  |  Enter 녹화 시작  |  ESC 취소"
            font = QFont("Malgun Gothic", 11, QFont.Weight.DemiBold)
            p.setFont(font)
            fm = QFontMetrics(font)
            tw = fm.horizontalAdvance(hint) + 32
            th = 36
            bx = (self.width() - tw) // 2
            by = 28
            p.setPen(QPen(QColor(255, 77, 90, 180), 1.5))
            p.setBrush(QColor(20, 24, 34, 230))
            p.drawRoundedRect(bx, by, tw, th, 9, 9)
            p.setPen(QColor("#F1F5F9"))
            p.drawText(QRect(bx, by, tw, th), Qt.AlignmentFlag.AlignCenter, hint)
        else:
            r = self.selection.normalized()
            p.fillRect(0, 0, self.width(), r.top(), dim)
            p.fillRect(0, r.bottom() + 1, self.width(), self.height() - r.bottom() - 1, dim)
            p.fillRect(0, r.top(), r.left(), r.height(), dim)
            p.fillRect(r.right() + 1, r.top(), self.width() - r.right() - 1, r.height(), dim)

            # Crisp Bandicam-style red border
            p.setPen(QPen(QColor(ACCENT_RED), 2.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)
        p.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self._cancel()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._origin = event.position().toPoint()
            self.selection = QRect(self._origin, self._origin)
            self.has_selection = True
            self.bar.hide()
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self.selection = QRect(self._origin, event.position().toPoint()).normalized()
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            if self.selection.width() < 24 or self.selection.height() < 24:
                self.has_selection = False
                self.selection = QRect()
                self.bar.hide()
            else:
                self._position_bar()
            self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.has_selection:
            self._confirm()

    def _confirm(self) -> None:
        if self.has_selection and self.selection.width() >= 24 and self.selection.height() >= 24:
            global_r = self.selection.normalized().translated(self.virtual_rect.topLeft())
            self.close()
            self.region_confirmed.emit(global_r)

    def _cancel(self) -> None:
        self.close()
        self.cancelled.emit()


class RecordingBorderOverlay(QWidget):
    """Click-through red/amber frame drawn OUTSIDE the recording region so it never gets captured."""

    BORDER_W = 3

    def __init__(self, global_rect: QRect, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._paused = False
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        pad = self.BORDER_W + 1
        self.setGeometry(global_rect.adjusted(-pad, -pad, pad, pad))

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        col = QColor(ACCENT_AMBER) if self._paused else QColor(ACCENT_RED)
        pen = QPen(col, self.BORDER_W, Qt.PenStyle.DashLine if self._paused else Qt.PenStyle.SolidLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        m = self.BORDER_W // 2 + 1
        p.drawRect(self.rect().adjusted(m, m, -m, -m))
        p.end()


class CountdownOverlay(QWidget):
    """Big clean 3..2..1 countdown centered on screen."""

    finished = pyqtSignal()

    def __init__(self, seconds: int = 3, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._remaining = max(1, seconds)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFixedSize(160, 160)

        primary = QGuiApplication.primaryScreen()
        if primary:
            c = primary.availableGeometry().center()
            self.move(c.x() - 80, c.y() - 80)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._step)
        self._timer.start()

    def _step(self) -> None:
        self._remaining -= 1
        if self._remaining <= 0:
            self._timer.stop()
            self.close()
            self.finished.emit()
        else:
            self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(ACCENT_RED), 4))
        p.setBrush(QColor(18, 21, 28, 225))
        p.drawEllipse(8, 8, 144, 144)
        p.setPen(QColor("#FFFFFF"))
        p.setFont(QFont("Segoe UI", 56, QFont.Weight.Bold))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, str(self._remaining))
        p.end()


class FloatingRecBar(QWidget):
    """Compact draggable Bandicam-style floating recording HUD."""

    pause_resume_clicked = pyqtSignal()
    stop_clicked = pyqtSignal()
    snapshot_clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._drag_offset: Optional[QPoint] = None
        self._blink_on = True
        self._is_paused = False

        frame = QFrame(self)
        frame.setStyleSheet(
            "QFrame { background-color: rgba(20, 24, 34, 238); "
            "border: 1px solid rgba(255, 255, 255, 0.16); border-radius: 22px; }"
        )
        root_lay = QHBoxLayout(self)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.addWidget(frame)

        lay = QHBoxLayout(frame)
        lay.setContentsMargins(14, 7, 10, 7)
        lay.setSpacing(10)

        self.led = QLabel("●", frame)
        self.led.setStyleSheet(f"color: {ACCENT_RED}; font-size: 15px; background: transparent; border: none;")
        lay.addWidget(self.led)

        self.time_lbl = QLabel("00:00:00", frame)
        self.time_lbl.setStyleSheet(
            "color: #F8FAFC; font-family: Consolas; font-size: 14px; font-weight: bold; background: transparent; border: none;"
        )
        lay.addWidget(self.time_lbl)

        self.size_lbl = QLabel("0.0 MB", frame)
        self.size_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; background: transparent; border: none;")
        lay.addWidget(self.size_lbl)

        btn_css = (
            "QPushButton { background: rgba(255,255,255,0.09); border: none; border-radius: 14px; padding: 0; }"
            "QPushButton:hover { background: rgba(255,255,255,0.2); }"
        )

        self.btn_pause = QPushButton(frame)
        self.btn_pause.setFixedSize(28, 28)
        self.btn_pause.setIcon(icon("pause", "#F1F5F9", 14))
        self.btn_pause.setToolTip("일시정지 / 재개 (F10)")
        self.btn_pause.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pause.setStyleSheet(btn_css)
        self.btn_pause.clicked.connect(self.pause_resume_clicked.emit)
        lay.addWidget(self.btn_pause)

        self.btn_snap = QPushButton(frame)
        self.btn_snap.setFixedSize(28, 28)
        self.btn_snap.setIcon(icon("camera", "#F1F5F9", 14))
        self.btn_snap.setToolTip("녹화 중 스냅샷 저장")
        self.btn_snap.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_snap.setStyleSheet(btn_css)
        self.btn_snap.clicked.connect(self.snapshot_clicked.emit)
        lay.addWidget(self.btn_snap)

        self.btn_stop = QPushButton(frame)
        self.btn_stop.setFixedSize(28, 28)
        self.btn_stop.setIcon(icon("stop", "#FFFFFF", 13))
        self.btn_stop.setToolTip("녹화 중지 (F9)")
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.setStyleSheet(
            f"QPushButton {{ background: {ACCENT_RED}; border: none; border-radius: 14px; padding: 0; }}"
            f"QPushButton:hover {{ background: {ACCENT_RED_HOVER}; }}"
        )
        self.btn_stop.clicked.connect(self.stop_clicked.emit)
        lay.addWidget(self.btn_stop)

        self.adjustSize()
        self._place_top_center()

        self._blink_timer = QTimer(self)
        self._blink_timer.setInterval(600)
        self._blink_timer.timeout.connect(self._blink)
        self._blink_timer.start()

    def _place_top_center(self) -> None:
        primary = QGuiApplication.primaryScreen()
        if primary:
            geo = primary.availableGeometry()
            self.move(geo.center().x() - self.width() // 2, geo.top() + 14)

    def update_stats(self, elapsed: float, total_bytes: int) -> None:
        self.time_lbl.setText(format_duration(elapsed))
        self.size_lbl.setText(format_size(total_bytes))

    def set_state(self, state: str) -> None:
        self._is_paused = state == "paused"
        if self._is_paused:
            self.btn_pause.setIcon(icon("play", "#FBBF24", 14))
            self.led.setStyleSheet(f"color: {ACCENT_AMBER}; font-size: 15px; background: transparent; border: none;")
        else:
            self.btn_pause.setIcon(icon("pause", "#F1F5F9", 14))
            self.led.setStyleSheet(f"color: {ACCENT_RED}; font-size: 15px; background: transparent; border: none;")

    def _blink(self) -> None:
        if self._is_paused:
            return
        self._blink_on = not self._blink_on
        col = ACCENT_RED if self._blink_on else "#552228"
        self.led.setStyleSheet(f"color: {col}; font-size: 15px; background: transparent; border: none;")

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
