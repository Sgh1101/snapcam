"""Always-on-top pinned screenshot window (sticky note style)."""
from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QContextMenuEvent, QKeyEvent, QMouseEvent, QPainter, QPen, QPixmap, QWheelEvent
from PyQt6.QtWidgets import QApplication, QFileDialog, QMenu, QWidget

from config import AppSettings
from ui_theme import ACCENT_BLUE, BG_CARD, BORDER_LIGHT, timestamp_filename


class PinWindow(QWidget):
    """Floating frameless always-on-top window for pinned screenshots."""

    saved = pyqtSignal(str)
    copied = pyqtSignal()

    def __init__(self, pixmap: QPixmap, pos: QPoint, settings: AppSettings, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._orig_pixmap = pixmap
        self._scale = 1.0
        self._opacity = 1.0
        self._drag_offset: Optional[QPoint] = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setToolTip("드래그: 이동 | 휠: 크기 | Ctrl+휠: 투명도 | 우클릭: 메뉴 | ESC/더블클릭: 닫기")

        dpr = pixmap.devicePixelRatio() if pixmap.devicePixelRatio() > 0 else 1.0
        self._base_w = max(40, int(pixmap.width() / dpr))
        self._base_h = max(40, int(pixmap.height() / dpr))
        self.resize(self._base_w + 4, self._base_h + 4)
        self.move(pos.x() - 2, pos.y() - 2)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.fillRect(self.rect(), QColor("#12151C"))
        target = self.rect().adjusted(2, 2, -2, -2)
        p.drawPixmap(target, self._orig_pixmap)
        p.setPen(QPen(QColor(ACCENT_BLUE), 2))
        p.drawRect(self.rect().adjusted(1, 1, -1, -1))
        p.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.close()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._opacity = max(0.25, min(1.0, self._opacity + (0.08 if delta > 0 else -0.08)))
            self.setWindowOpacity(self._opacity)
        else:
            factor = 1.1 if delta > 0 else 1 / 1.1
            self._scale = max(0.2, min(4.0, self._scale * factor))
            new_w = max(40, int(self._base_w * self._scale)) + 4
            new_h = max(40, int(self._base_h * self._scale)) + 4
            self.resize(new_w, new_h)
            self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        elif (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and event.key() == Qt.Key.Key_C:
            self._copy()
        elif (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and event.key() == Qt.Key.Key_S:
            self._save()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background: {BG_CARD}; border: 1px solid {BORDER_LIGHT}; border-radius: 8px; padding: 5px; }}"
            "QMenu::item { padding: 6px 14px; border-radius: 4px; color: #F1F5F9; }"
            "QMenu::item:selected { background: #3B82F6; }"
        )
        menu.addAction("클립보드 복사 (Ctrl+C)", self._copy)
        menu.addAction("이미지 저장 (Ctrl+S)", self._save)
        menu.addAction("원본 크기 (100%)", self._reset_scale)
        menu.addSeparator()
        menu.addAction("닫기 (ESC)", self.close)
        menu.exec(event.globalPos())

    def _copy(self) -> None:
        QApplication.clipboard().setPixmap(self._orig_pixmap)
        self.copied.emit()

    def _save(self) -> None:
        save_dir = self.settings.ensure_dirs()
        default_path = str(save_dir / timestamp_filename("SnapCam_Pin", self.settings.image_format))
        path, _ = QFileDialog.getSaveFileName(self, "고정 이미지 저장", default_path, "PNG (*.png);;JPEG (*.jpg)")
        if path:
            fmt = "JPEG" if path.lower().endswith((".jpg", ".jpeg")) else "PNG"
            self._orig_pixmap.save(path, fmt)
            self.saved.emit(path)

    def _reset_scale(self) -> None:
        self._scale = 1.0
        self._opacity = 1.0
        self.setWindowOpacity(1.0)
        self.resize(self._base_w + 4, self._base_h + 4)
        self.update()
