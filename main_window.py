"""SnapCam main dashboard window, library, settings, toast notifications, and tray integration."""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from PyQt6.QtCore import QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QGuiApplication, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from config import APP_NAME, APP_VERSION, AppSettings
from hotkeys import GlobalHotkeyManager
from pin_window import PinWindow
from recorder import ScreenRecorder, find_ffmpeg, list_dshow_audio_devices
from recording_overlay import (
    CountdownOverlay,
    FloatingRecBar,
    RecordingBorderOverlay,
    RegionSelectorOverlay,
    logical_to_physical_rect,
)
from screenshot_overlay import ScreenshotOverlay, capture_virtual_desktop
from ui_theme import (
    ACCENT_AMBER,
    ACCENT_BLUE,
    ACCENT_GREEN,
    ACCENT_PURPLE,
    ACCENT_RED,
    BG_BASE,
    BG_CARD,
    BG_CARD_HOVER,
    BG_SURFACE,
    BORDER,
    BORDER_LIGHT,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    format_size,
    icon,
    make_app_icon,
    timestamp_filename,
)


class ToastNotification(QWidget):
    """Non-intrusive bottom-right toast popup."""

    def __init__(self, title: str, message: str, accent: str = ACCENT_BLUE, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        frame = QFrame(self)
        frame.setStyleSheet(
            f"QFrame {{ background: rgba(24, 29, 41, 245); border: 1px solid {BORDER_LIGHT}; "
            f"border-left: 4px solid {accent}; border-radius: 10px; }}"
        )
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(frame)

        lay = QVBoxLayout(frame)
        lay.setContentsMargins(14, 10, 16, 10)
        lay.setSpacing(2)

        t = QLabel(title, frame)
        t.setStyleSheet("color: #F8FAFC; font-weight: 700; font-size: 13px; background: transparent; border: none;")
        lay.addWidget(t)

        m = QLabel(message, frame)
        m.setStyleSheet("color: #94A3B8; font-size: 12px; background: transparent; border: none;")
        m.setWordWrap(True)
        m.setMaximumWidth(300)
        lay.addWidget(m)

        self.adjustSize()
        primary = QGuiApplication.primaryScreen()
        if primary:
            geo = primary.availableGeometry()
            self.move(geo.right() - self.width() - 20, geo.bottom() - self.height() - 20)

        QTimer.singleShot(2600, self.close)


class ActionCard(QPushButton):
    """Big clean clickable card for primary capture/record actions."""

    def __init__(
        self,
        title: str,
        subtitle: str,
        shortcut: str,
        icon_name: str,
        accent_color: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(118)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {BG_CARD};
                border: 1px solid {BORDER};
                border-radius: 14px;
                text-align: left;
                padding: 16px;
            }}
            QPushButton:hover {{
                background-color: {BG_CARD_HOVER};
                border-color: {accent_color};
            }}
            """
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(10)

        ic_box = QLabel(self)
        ic_box.setFixedSize(36, 36)
        ic_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ic_box.setPixmap(icon(icon_name, "#FFFFFF", 19).pixmap(19, 19))
        ic_box.setStyleSheet(f"background: {accent_color}; border-radius: 10px; border: none;")
        top.addWidget(ic_box)

        top.addStretch()

        if shortcut:
            kbd = QLabel(shortcut, self)
            kbd.setStyleSheet(
                f"background: {BG_SURFACE}; color: {TEXT_SECONDARY}; border: 1px solid {BORDER}; "
                f"border-radius: 6px; padding: 3px 8px; font-size: 11px; font-weight: 600;"
            )
            top.addWidget(kbd)

        lay.addLayout(top)

        t_lbl = QLabel(title, self)
        t_lbl.setStyleSheet("color: #F8FAFC; font-size: 15px; font-weight: 700; background: transparent; border: none;")
        lay.addWidget(t_lbl)

        s_lbl = QLabel(subtitle, self)
        s_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px; background: transparent; border: none;")
        lay.addWidget(s_lbl)


class SnapCamMainWindow(QMainWindow):
    """Main modern dashboard + orchestrator for recording, screenshots, pins, and tray."""

    def __init__(self, settings: AppSettings) -> None:
        super().__init__()
        self.settings = settings
        self.app_icon = make_app_icon(64)
        self.setWindowTitle(f"{APP_NAME} — 화면 녹화 & 스크린샷")
        self.setWindowIcon(self.app_icon)
        self.resize(900, 620)
        self.setMinimumSize(780, 540)

        # Core controllers
        self.recorder = ScreenRecorder(self.settings, self)
        self.recorder.state_changed.connect(self._on_rec_state_changed)
        self.recorder.tick.connect(self._on_rec_tick)
        self.recorder.finished.connect(self._on_rec_finished)
        self.recorder.error_occurred.connect(self._on_rec_error)

        # Active overlays & pinned windows
        self._screenshot_overlay: Optional[ScreenshotOverlay] = None
        self._region_selector: Optional[RegionSelectorOverlay] = None
        self._rec_border: Optional[RecordingBorderOverlay] = None
        self._rec_bar: Optional[FloatingRecBar] = None
        self._countdown: Optional[CountdownOverlay] = None
        self._rec_logical_rect: Optional[QRect] = None
        self._pin_windows: List[PinWindow] = []
        self._toasts: List[ToastNotification] = []
        self._quitting = False

        # Build UI
        self._build_ui()
        self._build_tray()
        self._register_hotkeys()

    # =========================================================================
    # UI Layout
    # =========================================================================
    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- Sidebar ---
        sidebar = QFrame(central)
        sidebar.setFixedWidth(196)
        sidebar.setStyleSheet(
            f"QFrame {{ background-color: {BG_SURFACE}; border-right: 1px solid {BORDER}; }}"
        )
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(14, 18, 14, 16)
        sb_lay.setSpacing(6)

        # Brand header
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo_lbl = QLabel(sidebar)
        logo_lbl.setPixmap(self.app_icon.pixmap(30, 30))
        logo_lbl.setStyleSheet("background: transparent; border: none;")
        brand_row.addWidget(logo_lbl)

        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        b_name = QLabel(APP_NAME, sidebar)
        b_name.setStyleSheet("color: #F8FAFC; font-size: 16px; font-weight: 800; background: transparent; border: none;")
        b_ver = QLabel(f"v{APP_VERSION}", sidebar)
        b_ver.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; background: transparent; border: none;")
        brand_col.addWidget(b_name)
        brand_col.addWidget(b_ver)
        brand_row.addLayout(brand_col)
        brand_row.addStretch()
        sb_lay.addLayout(brand_row)
        sb_lay.addSpacing(14)

        self._nav_buttons: List[QPushButton] = []
        nav_items = [
            ("홈", "home"),
            ("라이브러리", "gallery"),
            ("녹화 설정", "video"),
            ("캡처 · 일반", "settings"),
        ]
        for idx, (label, ic_name) in enumerate(nav_items):
            btn = QPushButton(f"  {label}", sidebar)
            btn.setIcon(icon(ic_name, "#CBD5E1", 17))
            btn.setIconSize(QSize(17, 17))
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(40)
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background: transparent;
                    border: none;
                    border-radius: 9px;
                    text-align: left;
                    padding-left: 12px;
                    color: {TEXT_SECONDARY};
                    font-size: 13px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background: rgba(255, 255, 255, 0.06);
                    color: {TEXT_PRIMARY};
                }}
                QPushButton:checked {{
                    background: rgba(59, 130, 246, 0.18);
                    color: #FFFFFF;
                }}
                """
            )
            btn.clicked.connect(lambda checked=False, i=idx: self._switch_page(i))
            sb_lay.addWidget(btn)
            self._nav_buttons.append(btn)

        sb_lay.addStretch()

        # Quick status badge (FFmpeg check)
        ffmpeg_ok = find_ffmpeg() is not None
        status_pill = QLabel("● FFmpeg 준비됨" if ffmpeg_ok else "● FFmpeg 미설치", sidebar)
        status_pill.setStyleSheet(
            f"color: {ACCENT_GREEN if ffmpeg_ok else ACCENT_RED}; background: {BG_BASE}; "
            f"border: 1px solid {BORDER}; border-radius: 8px; padding: 6px 10px; font-size: 11px; font-weight: 600;"
        )
        sb_lay.addWidget(status_pill)

        open_dir_btn = QPushButton("  저장 폴더 열기", sidebar)
        open_dir_btn.setIcon(icon("folder", "#CBD5E1", 16))
        open_dir_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_dir_btn.clicked.connect(self._open_save_dir)
        sb_lay.addWidget(open_dir_btn)

        root.addWidget(sidebar)

        # --- Pages ---
        self.pages = QStackedWidget(central)
        self.pages.addWidget(self._build_home_page())
        self.pages.addWidget(self._build_library_page())
        self.pages.addWidget(self._build_rec_settings_page())
        self.pages.addWidget(self._build_general_settings_page())
        root.addWidget(self.pages, 1)

        self._switch_page(0)

    def _switch_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        for i, b in enumerate(self._nav_buttons):
            b.setChecked(i == index)
        if index == 1:
            self._refresh_library()
        elif index == 0:
            self._refresh_home_summary()

    # --- Page 0: Home ---
    def _build_home_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(18)

        # Title
        title_row = QHBoxLayout()
        t_col = QVBoxLayout()
        t_col.setSpacing(3)
        h1 = QLabel("무엇을 캡처하거나 녹화할까요?", page)
        h1.setStyleSheet("font-size: 21px; font-weight: 800; color: #F8FAFC;")
        sub = QLabel("반디캠 스타일 화면 녹화와 Lightshot 스타일 즉시 편집 스크린샷을 한곳에서", page)
        sub.setStyleSheet(f"font-size: 12px; color: {TEXT_SECONDARY};")
        t_col.addWidget(h1)
        t_col.addWidget(sub)
        title_row.addLayout(t_col)
        title_row.addStretch()

        self.rec_status_badge = QLabel("대기 중", page)
        self.rec_status_badge.setStyleSheet(
            f"background: {BG_CARD}; color: {TEXT_SECONDARY}; border: 1px solid {BORDER}; "
            f"border-radius: 14px; padding: 6px 14px; font-size: 12px; font-weight: 600;"
        )
        title_row.addWidget(self.rec_status_badge)
        lay.addLayout(title_row)

        # 2x2 Quick Action Cards
        grid = QGridLayout()
        grid.setSpacing(14)

        card_rec_area = ActionCard(
            "영역 지정 녹화",
            "원하는 사각형 영역만 깔끔하게 MP4 녹화",
            "드래그 선택",
            "crop",
            ACCENT_RED,
            page,
        )
        card_rec_area.clicked.connect(self.start_region_recording)

        card_rec_full = ActionCard(
            "전체 화면 녹화",
            "모니터 전체 화면을 고화질로 즉시 녹화",
            self.settings.hk_record_toggle,
            "monitor",
            "#E11D48",
            page,
        )
        card_rec_full.clicked.connect(self.toggle_fullscreen_recording)

        card_shot_area = ActionCard(
            "영역 스크린샷 (Lightshot)",
            "드래그 캡처 후 화살표·형광펜·모자이크·고정 편집",
            self.settings.hk_capture_area,
            "camera",
            ACCENT_BLUE,
            page,
        )
        card_shot_area.clicked.connect(self.start_area_screenshot)

        card_shot_full = ActionCard(
            "전체 화면 즉시 캡처",
            "현재 화면 전체를 즉시 저장하고 클립보드 복사",
            self.settings.hk_capture_full,
            "gallery",
            ACCENT_PURPLE,
            page,
        )
        card_shot_full.clicked.connect(self.capture_fullscreen_instant)

        grid.addWidget(card_rec_area, 0, 0)
        grid.addWidget(card_rec_full, 0, 1)
        grid.addWidget(card_shot_area, 1, 0)
        grid.addWidget(card_shot_full, 1, 1)
        lay.addLayout(grid)

        # Current preset strip
        info_card = QFrame(page)
        info_card.setStyleSheet(
            f"QFrame {{ background: {BG_CARD}; border: 1px solid {BORDER}; border-radius: 12px; }}"
        )
        info_lay = QHBoxLayout(info_card)
        info_lay.setContentsMargins(16, 12, 16, 12)
        info_lay.setSpacing(16)

        self.home_summary_lbl = QLabel("", info_card)
        self.home_summary_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px; background: transparent; border: none;")
        info_lay.addWidget(self.home_summary_lbl, 1)

        quick_lib_btn = QPushButton("최근 파일 보기 →", info_card)
        quick_lib_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quick_lib_btn.clicked.connect(lambda: self._switch_page(1))
        info_lay.addWidget(quick_lib_btn)
        lay.addWidget(info_card)

        # Tips card
        tip_card = QFrame(page)
        tip_card.setStyleSheet(
            f"QFrame {{ background: {BG_SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}"
        )
        tip_lay = QVBoxLayout(tip_card)
        tip_lay.setContentsMargins(16, 12, 16, 12)
        tip_lay.setSpacing(5)
        tip_title = QLabel("꿀팁 · 단축키 안내", tip_card)
        tip_title.setStyleSheet("color: #E2E8F0; font-weight: 700; font-size: 13px; background: transparent; border: none;")
        tip_lay.addWidget(tip_title)
        tips = QLabel(
            f"• <b>{self.settings.hk_capture_area}</b>: 영역 스크린샷  |  "
            f"<b>{self.settings.hk_capture_full}</b>: 전체 캡처  |  "
            f"<b>{self.settings.hk_record_toggle}</b>: 녹화 시작/중지  |  "
            f"<b>{self.settings.hk_record_pause}</b>: 일시정지/재개\n"
            "• 스크린샷 편집 중 <b>마우스 휠</b>로 선 굵기 조절, <b>1~9</b> 키로 도구 전환, "
            "<b>P</b> 키로 화면 고정(포스트잇), 선택 전 <b>C</b> 키로 픽셀 HEX 색상 복사!",
            tip_card,
        )
        tips.setWordWrap(True)
        tips.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px; line-height: 1.5; background: transparent; border: none;")
        tip_lay.addWidget(tips)
        lay.addWidget(tip_card)

        lay.addStretch()
        self._refresh_home_summary()
        return page

    def _refresh_home_summary(self) -> None:
        q_map = {"ultra": "최고 화질", "high": "고화질", "medium": "보통 화질"}
        mic_txt = self.settings.audio_device if (self.settings.audio_enabled and self.settings.audio_device) else "마이크 꺼짐"
        self.home_summary_lbl.setText(
            f"녹화: {self.settings.fps} FPS · {q_map.get(self.settings.quality, '고화질')} · {mic_txt}   |   "
            f"캡처: {self.settings.image_format.upper()} · 저장 위치: {self.settings.save_dir}"
        )

    # --- Page 1: Library ---
    def _build_library_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)

        header = QHBoxLayout()
        h1 = QLabel("라이브러리", page)
        h1.setStyleSheet("font-size: 20px; font-weight: 800;")
        header.addWidget(h1)
        header.addStretch()

        self._lib_filter = "all"
        self._filter_btns: dict[str, QPushButton] = {}
        for key, label in [("all", "전체"), ("video", "녹화 영상"), ("image", "스크린샷")]:
            b = QPushButton(label, page)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setChecked(key == "all")
            b.clicked.connect(lambda checked=False, k=key: self._set_lib_filter(k))
            header.addWidget(b)
            self._filter_btns[key] = b

        btn_ref = QPushButton(page)
        btn_ref.setIcon(icon("refresh", "#CBD5E1", 15))
        btn_ref.setToolTip("새로고침")
        btn_ref.setFixedSize(34, 34)
        btn_ref.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ref.clicked.connect(self._refresh_library)
        header.addWidget(btn_ref)
        lay.addLayout(header)

        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        self._lib_container = QWidget()
        self._lib_layout = QVBoxLayout(self._lib_container)
        self._lib_layout.setContentsMargins(0, 0, 6, 0)
        self._lib_layout.setSpacing(8)
        scroll.setWidget(self._lib_container)
        lay.addWidget(scroll, 1)
        return page

    def _set_lib_filter(self, key: str) -> None:
        self._lib_filter = key
        for k, b in self._filter_btns.items():
            b.setChecked(k == key)
        self._refresh_library()

    def _refresh_library(self) -> None:
        while self._lib_layout.count():
            item = self._lib_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        save_dir = self.settings.ensure_dirs()
        exts_vid = {".mp4", ".mkv", ".webm", ".avi"}
        exts_img = {".png", ".jpg", ".jpeg", ".bmp"}

        files: List[Path] = []
        for p in save_dir.iterdir():
            if not p.is_file():
                continue
            ext = p.suffix.lower()
            if self._lib_filter == "video" and ext not in exts_vid:
                continue
            if self._lib_filter == "image" and ext not in exts_img:
                continue
            if ext in exts_vid or ext in exts_img:
                files.append(p)

        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)

        if not files:
            empty = QLabel("저장된 녹화 영상이나 스크린샷이 아직 없습니다.\n홈 화면이나 단축키로 첫 캡처를 시작해보세요!", self._lib_container)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(f"color: {TEXT_MUTED}; padding: 60px; font-size: 13px;")
            self._lib_layout.addWidget(empty)
            self._lib_layout.addStretch()
            return

        for p in files[:60]:
            self._lib_layout.addWidget(self._make_file_row(p))
        self._lib_layout.addStretch()

    def _make_file_row(self, path: Path) -> QWidget:
        is_vid = path.suffix.lower() in {".mp4", ".mkv", ".webm", ".avi"}
        row = QFrame(self._lib_container)
        row.setStyleSheet(
            f"QFrame {{ background: {BG_CARD}; border: 1px solid {BORDER}; border-radius: 10px; }}"
            f"QFrame:hover {{ border-color: {BORDER_LIGHT}; }}"
        )
        lay = QHBoxLayout(row)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(12)

        # Thumbnail
        thumb = QLabel(row)
        thumb.setFixedSize(64, 42)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb.setStyleSheet(f"background: {BG_BASE}; border-radius: 6px; border: none;")
        if is_vid:
            thumb.setPixmap(icon("video", ACCENT_RED, 22).pixmap(22, 22))
        else:
            pm = QPixmap(str(path))
            if not pm.isNull():
                thumb.setPixmap(pm.scaled(64, 42, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            else:
                thumb.setPixmap(icon("gallery", ACCENT_BLUE, 22).pixmap(22, 22))
        lay.addWidget(thumb)

        # Metadata
        meta = QVBoxLayout()
        meta.setSpacing(2)
        name_lbl = QLabel(path.name, row)
        name_lbl.setStyleSheet("color: #F1F5F9; font-weight: 600; font-size: 13px; background: transparent; border: none;")
        stat = path.stat()
        dt_str = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
        sub_lbl = QLabel(f"{'동영상' if is_vid else '이미지'} · {format_size(stat.st_size)} · {dt_str}", row)
        sub_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 11px; background: transparent; border: none;")
        meta.addWidget(name_lbl)
        meta.addWidget(sub_lbl)
        lay.addLayout(meta, 1)

        # Actions
        btn_open = QPushButton("열기", row)
        btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open.clicked.connect(lambda checked=False, f=path: os.startfile(str(f)))
        lay.addWidget(btn_open)

        if not is_vid:
            btn_copy = QPushButton(row)
            btn_copy.setIcon(icon("copy", "#CBD5E1", 15))
            btn_copy.setToolTip("클립보드 복사")
            btn_copy.setFixedSize(32, 32)
            btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_copy.clicked.connect(lambda checked=False, f=path: self._copy_file_image(f))
            lay.addWidget(btn_copy)

        btn_folder = QPushButton(row)
        btn_folder.setIcon(icon("folder", "#CBD5E1", 15))
        btn_folder.setToolTip("탐색기에서 위치 열기")
        btn_folder.setFixedSize(32, 32)
        btn_folder.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_folder.clicked.connect(lambda checked=False, f=path: subprocess.Popen(["explorer", "/select,", str(f)]))
        lay.addWidget(btn_folder)

        btn_del = QPushButton(row)
        btn_del.setIcon(icon("trash", "#FF6B76", 15))
        btn_del.setToolTip("파일 삭제")
        btn_del.setFixedSize(32, 32)
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.clicked.connect(lambda checked=False, f=path: self._delete_file(f))
        lay.addWidget(btn_del)

        return row

    def _copy_file_image(self, path: Path) -> None:
        pm = QPixmap(str(path))
        if not pm.isNull():
            QApplication.clipboard().setPixmap(pm)
            self._show_toast("클립보드 복사 완료", path.name, ACCENT_BLUE)

    def _delete_file(self, path: Path) -> None:
        ans = QMessageBox.question(
            self,
            "파일 삭제",
            f"'{path.name}' 파일을 삭제할까요?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            try:
                path.unlink(missing_ok=True)
                self._refresh_library()
            except Exception as exc:
                QMessageBox.warning(self, "삭제 실패", str(exc))

    # --- Page 2: Recording Settings ---
    def _build_rec_settings_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(16)

        h1 = QLabel("녹화 설정", page)
        h1.setStyleSheet("font-size: 20px; font-weight: 800;")
        lay.addWidget(h1)

        card = QFrame(page)
        card.setStyleSheet(f"QFrame {{ background: {BG_CARD}; border: 1px solid {BORDER}; border-radius: 12px; }}")
        grid = QGridLayout(card)
        grid.setContentsMargins(20, 18, 20, 18)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(14)

        def _lbl(text: str) -> QLabel:
            l = QLabel(text, card)
            l.setStyleSheet("color: #E2E8F0; font-weight: 600; background: transparent; border: none;")
            return l

        # FPS
        grid.addWidget(_lbl("프레임 속도 (FPS)"), 0, 0)
        self.cb_fps = QComboBox(card)
        self.cb_fps.addItems(["24 FPS (저용량)", "30 FPS (표준 권장)", "60 FPS (부드러움)"])
        fps_idx = {24: 0, 30: 1, 60: 2}.get(self.settings.fps, 1)
        self.cb_fps.setCurrentIndex(fps_idx)
        self.cb_fps.currentIndexChanged.connect(self._save_rec_settings)
        grid.addWidget(self.cb_fps, 0, 1)

        # Quality
        grid.addWidget(_lbl("영상 화질"), 1, 0)
        self.cb_quality = QComboBox(card)
        self.cb_quality.addItems(["최고 화질 (CRF 18)", "고화질 권장 (CRF 22)", "보통 화질 / 저용량 (CRF 26)"])
        q_idx = {"ultra": 0, "high": 1, "medium": 2}.get(self.settings.quality, 1)
        self.cb_quality.setCurrentIndex(q_idx)
        self.cb_quality.currentIndexChanged.connect(self._save_rec_settings)
        grid.addWidget(self.cb_quality, 1, 1)

        # Countdown
        grid.addWidget(_lbl("녹화 시작 카운트다운"), 2, 0)
        self.cb_countdown = QComboBox(card)
        self.cb_countdown.addItems(["바로 시작 (0초)", "3초 카운트다운"])
        self.cb_countdown.setCurrentIndex(1 if self.settings.countdown_seconds >= 3 else 0)
        self.cb_countdown.currentIndexChanged.connect(self._save_rec_settings)
        grid.addWidget(self.cb_countdown, 2, 1)

        # Mouse cursor
        self.chk_mouse = QCheckBox("녹화 영상에 마우스 커서 표시", card)
        self.chk_mouse.setChecked(self.settings.draw_mouse)
        self.chk_mouse.toggled.connect(self._save_rec_settings)
        grid.addWidget(self.chk_mouse, 3, 0, 1, 2)

        # Hide window on record
        self.chk_hide_rec = QCheckBox("녹화 시작 시 메인 창 자동으로 최소화", card)
        self.chk_hide_rec.setChecked(self.settings.hide_main_on_record)
        self.chk_hide_rec.toggled.connect(self._save_rec_settings)
        grid.addWidget(self.chk_hide_rec, 4, 0, 1, 2)

        # Audio section
        self.chk_audio = QCheckBox("마이크 소리 함께 녹음", card)
        self.chk_audio.setChecked(self.settings.audio_enabled)
        self.chk_audio.toggled.connect(self._save_rec_settings)
        grid.addWidget(self.chk_audio, 5, 0, 1, 2)

        grid.addWidget(_lbl("마이크 장치"), 6, 0)
        mic_row = QHBoxLayout()
        self.cb_audio_dev = QComboBox(card)
        self._populate_audio_devices()
        self.cb_audio_dev.currentIndexChanged.connect(self._save_rec_settings)
        mic_row.addWidget(self.cb_audio_dev, 1)

        btn_mic_ref = QPushButton(card)
        btn_mic_ref.setIcon(icon("refresh", "#CBD5E1", 15))
        btn_mic_ref.setFixedSize(36, 36)
        btn_mic_ref.setToolTip("오디오 장치 다시 검색")
        btn_mic_ref.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_mic_ref.clicked.connect(self._populate_audio_devices)
        mic_row.addWidget(btn_mic_ref)
        grid.addLayout(mic_row, 6, 1)

        grid.setColumnStretch(1, 1)
        lay.addWidget(card)
        lay.addStretch()
        return page

    def _populate_audio_devices(self) -> None:
        self.cb_audio_dev.blockSignals(True)
        self.cb_audio_dev.clear()
        devices = list_dshow_audio_devices()
        if not devices:
            self.cb_audio_dev.addItem("(감지된 마이크 없음)")
        else:
            self.cb_audio_dev.addItems(devices)
            if self.settings.audio_device in devices:
                self.cb_audio_dev.setCurrentText(self.settings.audio_device)
            elif not self.settings.audio_device:
                self.settings.audio_device = devices[0]
        self.cb_audio_dev.blockSignals(False)

    def _save_rec_settings(self) -> None:
        self.settings.fps = [24, 30, 60][self.cb_fps.currentIndex()]
        self.settings.quality = ["ultra", "high", "medium"][self.cb_quality.currentIndex()]
        self.settings.countdown_seconds = 3 if self.cb_countdown.currentIndex() == 1 else 0
        self.settings.draw_mouse = self.chk_mouse.isChecked()
        self.settings.hide_main_on_record = self.chk_hide_rec.isChecked()
        self.settings.audio_enabled = self.chk_audio.isChecked()
        dev = self.cb_audio_dev.currentText()
        self.settings.audio_device = "" if dev.startswith("(") else dev
        self.settings.save()
        self._refresh_home_summary()

    # --- Page 3: Capture & General Settings ---
    def _build_general_settings_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(16)

        h1 = QLabel("캡처 · 일반 설정", page)
        h1.setStyleSheet("font-size: 20px; font-weight: 800;")
        lay.addWidget(h1)

        card = QFrame(page)
        card.setStyleSheet(f"QFrame {{ background: {BG_CARD}; border: 1px solid {BORDER}; border-radius: 12px; }}")
        grid = QGridLayout(card)
        grid.setContentsMargins(20, 18, 20, 18)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(14)

        def _lbl(text: str) -> QLabel:
            l = QLabel(text, card)
            l.setStyleSheet("color: #E2E8F0; font-weight: 600; background: transparent; border: none;")
            return l

        # Save dir
        grid.addWidget(_lbl("저장 폴더"), 0, 0)
        dir_row = QHBoxLayout()
        self.le_save_dir = QLineEdit(self.settings.save_dir, card)
        self.le_save_dir.setReadOnly(True)
        dir_row.addWidget(self.le_save_dir, 1)
        btn_browse = QPushButton("변경...", card)
        btn_browse.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_browse.clicked.connect(self._choose_save_dir)
        dir_row.addWidget(btn_browse)
        grid.addLayout(dir_row, 0, 1)

        # Image format
        grid.addWidget(_lbl("스크린샷 포맷"), 1, 0)
        self.cb_img_fmt = QComboBox(card)
        self.cb_img_fmt.addItems(["PNG (무손실 선명함)", "JPG (가벼운 용량)"])
        self.cb_img_fmt.setCurrentIndex(1 if self.settings.image_format == "jpg" else 0)
        self.cb_img_fmt.currentIndexChanged.connect(self._save_general_settings)
        grid.addWidget(self.cb_img_fmt, 1, 1)

        # Auto copy
        self.chk_auto_copy = QCheckBox("스크린샷 저장 시 클립보드에도 자동 복사", card)
        self.chk_auto_copy.setChecked(self.settings.auto_copy_on_save)
        self.chk_auto_copy.toggled.connect(self._save_general_settings)
        grid.addWidget(self.chk_auto_copy, 2, 0, 1, 2)

        # Magnifier
        self.chk_magnifier = QCheckBox("캡처 영역 선택 시 픽셀 돋보기 & HEX 색상 표시", card)
        self.chk_magnifier.setChecked(self.settings.show_magnifier)
        self.chk_magnifier.toggled.connect(self._save_general_settings)
        grid.addWidget(self.chk_magnifier, 3, 0, 1, 2)

        # Tray
        self.chk_tray = QCheckBox("창을 닫을 때 시스템 트레이로 숨기기 (전역 단축키 유지)", card)
        self.chk_tray.setChecked(self.settings.minimize_to_tray)
        self.chk_tray.toggled.connect(self._save_general_settings)
        grid.addWidget(self.chk_tray, 4, 0, 1, 2)

        # Desktop shortcut button
        grid.addWidget(_lbl("바로가기"), 5, 0)
        sc_row = QHBoxLayout()
        btn_shortcut = QPushButton("  바탕화면에 바로가기 만들기", card)
        btn_shortcut.setIcon(icon("monitor", "#FFFFFF", 15))
        btn_shortcut.setProperty("accent", "blue")
        btn_shortcut.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_shortcut.clicked.connect(self._create_desktop_shortcut)
        sc_row.addWidget(btn_shortcut)
        sc_row.addStretch()
        grid.addLayout(sc_row, 5, 1)

        grid.setColumnStretch(1, 1)
        lay.addWidget(card)
        lay.addStretch()
        return page

    def _choose_save_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "저장 폴더 선택", self.settings.save_dir)
        if chosen:
            self.settings.save_dir = chosen
            self.settings.ensure_dirs()
            self.settings.save()
            self.le_save_dir.setText(chosen)
            self._refresh_home_summary()

    def _save_general_settings(self) -> None:
        self.settings.image_format = "jpg" if self.cb_img_fmt.currentIndex() == 1 else "png"
        self.settings.auto_copy_on_save = self.chk_auto_copy.isChecked()
        self.settings.show_magnifier = self.chk_magnifier.isChecked()
        self.settings.minimize_to_tray = self.chk_tray.isChecked()
        self.settings.save()
        self._refresh_home_summary()

    # =========================================================================
    # System Tray & Global Hotkeys
    # =========================================================================
    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(self.app_icon, self)
        self.tray.setToolTip(f"{APP_NAME} — 화면 녹화 & 스크린샷")

        menu = QMenu()
        menu.setStyleSheet(
            f"QMenu {{ background: {BG_CARD}; border: 1px solid {BORDER_LIGHT}; padding: 5px; }}"
            "QMenu::item { padding: 6px 16px; color: #F1F5F9; border-radius: 4px; }"
            "QMenu::item:selected { background: #3B82F6; }"
        )
        menu.addAction(f"영역 스크린샷 ({self.settings.hk_capture_area})", self.start_area_screenshot)
        menu.addAction(f"전체 화면 캡처 ({self.settings.hk_capture_full})", self.capture_fullscreen_instant)
        menu.addSeparator()
        menu.addAction("영역 지정 녹화", self.start_region_recording)
        menu.addAction(f"전체 화면 녹화 시작/중지 ({self.settings.hk_record_toggle})", self.toggle_fullscreen_recording)
        menu.addSeparator()
        menu.addAction("SnapCam 열기", self._restore_from_tray)
        menu.addAction("저장 폴더 열기", self._open_save_dir)
        menu.addSeparator()
        menu.addAction("완전 종료", self.quit_app)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.DoubleClick, QSystemTrayIcon.ActivationReason.Trigger):
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _register_hotkeys(self) -> None:
        self.hotkey_mgr = GlobalHotkeyManager()
        app = QApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self.hotkey_mgr)
        self.hotkey_mgr.register(self.settings.hk_capture_area, self.start_area_screenshot)
        self.hotkey_mgr.register(self.settings.hk_capture_full, self.capture_fullscreen_instant)
        self.hotkey_mgr.register(self.settings.hk_record_toggle, self.toggle_fullscreen_recording)
        self.hotkey_mgr.register(self.settings.hk_record_pause, self.toggle_pause_recording)

    # =========================================================================
    # Screenshot Flows (Lightshot-style)
    # =========================================================================
    def start_area_screenshot(self) -> None:
        if self._screenshot_overlay is not None:
            return
        was_visible = self.isVisible() and not self.isMinimized()
        if was_visible:
            self.hide()
            QApplication.processEvents()
        # Small delay so main window disappears cleanly before grabbing screen
        QTimer.singleShot(160 if was_visible else 10, self._open_screenshot_overlay)

    def _open_screenshot_overlay(self) -> None:
        overlay = ScreenshotOverlay(self.settings)
        overlay.saved.connect(self._on_shot_saved)
        overlay.copied.connect(lambda: self._show_toast("클립보드 복사 완료", "스크린샷이 클립보드에 복사되었습니다.", ACCENT_BLUE))
        overlay.pinned.connect(self._on_shot_pinned)
        overlay.color_copied.connect(lambda hx: self._show_toast("색상 코드 복사됨", f"{hx} 가 클립보드에 복사되었습니다.", ACCENT_GREEN))
        overlay.closed.connect(self._on_shot_overlay_closed)
        self._screenshot_overlay = overlay
        overlay.show()
        overlay.activateWindow()
        overlay.raise_()

    def _on_shot_overlay_closed(self) -> None:
        self._screenshot_overlay = None

    def _on_shot_saved(self, path: str) -> None:
        p = Path(path)
        extra = " (클립보드 복사됨)" if self.settings.auto_copy_on_save else ""
        self._show_toast("스크린샷 저장 완료", f"{p.name}{extra}", ACCENT_GREEN)
        if self.pages.currentIndex() == 1:
            self._refresh_library()

    def _on_shot_pinned(self, pm: QPixmap, pos: QPoint) -> None:
        pin = PinWindow(pm, pos, self.settings)
        pin.saved.connect(lambda p: self._show_toast("고정 이미지 저장됨", Path(p).name, ACCENT_GREEN))
        pin.copied.connect(lambda: self._show_toast("클립보드 복사됨", "고정 이미지가 복사되었습니다.", ACCENT_BLUE))
        pin.destroyed.connect(lambda: self._cleanup_pins())
        self._pin_windows.append(pin)
        pin.show()

    def _cleanup_pins(self) -> None:
        self._pin_windows = [w for w in self._pin_windows if w is not None]

    def capture_fullscreen_instant(self) -> None:
        was_visible = self.isVisible() and not self.isMinimized()
        if was_visible:
            self.hide()
            QApplication.processEvents()

        def _do_grab() -> None:
            pm, _ = capture_virtual_desktop()
            if pm.isNull():
                return
            save_dir = self.settings.ensure_dirs()
            ext = self.settings.image_format.lower()
            out_path = save_dir / timestamp_filename("SnapCam_Full", ext)
            fmt = "JPEG" if ext in ("jpg", "jpeg") else "PNG"
            pm.save(str(out_path), fmt, self.settings.jpg_quality if fmt == "JPEG" else -1)
            if self.settings.auto_copy_on_save:
                QApplication.clipboard().setPixmap(pm)
            self._show_toast("전체 화면 캡처 완료", out_path.name, ACCENT_PURPLE)
            if was_visible:
                self.show()
            if self.pages.currentIndex() == 1:
                self._refresh_library()

        QTimer.singleShot(160 if was_visible else 10, _do_grab)

    # =========================================================================
    # Recording Flows (Bandicam-style)
    # =========================================================================
    def start_region_recording(self) -> None:
        if self.recorder.is_active:
            self.recorder.stop()
            return
        if self._region_selector is not None:
            return
        if self.isVisible():
            self.hide()
            QApplication.processEvents()

        sel = RegionSelectorOverlay()
        sel.region_confirmed.connect(self._on_region_confirmed)
        sel.cancelled.connect(self._on_region_cancelled)
        self._region_selector = sel
        sel.show()
        sel.activateWindow()
        sel.raise_()

    def _on_region_confirmed(self, logical_rect: QRect) -> None:
        self._region_selector = None
        self._begin_recording_with_optional_countdown(logical_rect)

    def _on_region_cancelled(self) -> None:
        self._region_selector = None
        self._restore_from_tray()

    def toggle_fullscreen_recording(self) -> None:
        if self.recorder.is_active:
            self.recorder.stop()
        else:
            if self.settings.hide_main_on_record and self.isVisible():
                self.showMinimized()
            self._begin_recording_with_optional_countdown(None)

    def toggle_pause_recording(self) -> None:
        if self.recorder.state == "recording":
            self.recorder.pause()
        elif self.recorder.state == "paused":
            self.recorder.resume()

    def _begin_recording_with_optional_countdown(self, logical_rect: Optional[QRect]) -> None:
        self._rec_logical_rect = logical_rect
        if self.settings.countdown_seconds > 0:
            cd = CountdownOverlay(self.settings.countdown_seconds)
            cd.finished.connect(lambda: self._start_recorder_now(logical_rect))
            self._countdown = cd
            cd.show()
        else:
            self._start_recorder_now(logical_rect)

    def _start_recorder_now(self, logical_rect: Optional[QRect]) -> None:
        self._countdown = None
        phys_rect = logical_to_physical_rect(logical_rect) if logical_rect is not None else None
        if not self.recorder.start(phys_rect):
            return

        if logical_rect is not None:
            self._rec_border = RecordingBorderOverlay(logical_rect)
            self._rec_border.show()

        self._rec_bar = FloatingRecBar()
        self._rec_bar.pause_resume_clicked.connect(self.toggle_pause_recording)
        self._rec_bar.stop_clicked.connect(self.recorder.stop)
        self._rec_bar.snapshot_clicked.connect(self._capture_recording_snapshot)
        self._rec_bar.show()

    def _capture_recording_snapshot(self) -> None:
        pm, vrect = capture_virtual_desktop()
        if pm.isNull():
            return
        if self._rec_logical_rect is not None:
            dpr = pm.devicePixelRatio()
            rel = self._rec_logical_rect.translated(-vrect.topLeft())
            crop = QRect(
                int(round(rel.x() * dpr)),
                int(round(rel.y() * dpr)),
                int(round(rel.width() * dpr)),
                int(round(rel.height() * dpr)),
            )
            pm = pm.copy(crop)
        save_dir = self.settings.ensure_dirs()
        out = save_dir / timestamp_filename("SnapCam_Snap", "png")
        pm.save(str(out), "PNG")
        self._show_toast("녹화 중 스냅샷 저장", out.name, ACCENT_BLUE)

    def _on_rec_state_changed(self, state: str) -> None:
        labels = {
            "idle": ("대기 중", TEXT_SECONDARY),
            "recording": ("● 녹화 중", ACCENT_RED),
            "paused": ("❚❚ 일시정지", ACCENT_AMBER),
            "finalizing": ("저장 중...", ACCENT_BLUE),
        }
        txt, col = labels.get(state, ("대기 중", TEXT_SECONDARY))
        self.rec_status_badge.setText(txt)
        self.rec_status_badge.setStyleSheet(
            f"background: {BG_CARD}; color: {col}; border: 1px solid {col if state != 'idle' else BORDER}; "
            f"border-radius: 14px; padding: 6px 14px; font-size: 12px; font-weight: 700;"
        )
        if self._rec_bar:
            self._rec_bar.set_state(state)
        if self._rec_border:
            self._rec_border.set_paused(state == "paused")

        if state == "idle":
            if self._rec_border:
                self._rec_border.close()
                self._rec_border = None
            if self._rec_bar:
                self._rec_bar.close()
                self._rec_bar = None

    def _on_rec_tick(self, elapsed: float, total_bytes: int) -> None:
        if self._rec_bar:
            self._rec_bar.update_stats(elapsed, total_bytes)

    def _on_rec_finished(self, path: str) -> None:
        p = Path(path)
        self._show_toast("녹화 저장 완료!", p.name, ACCENT_GREEN)
        if self.pages.currentIndex() == 1:
            self._refresh_library()

    def _on_rec_error(self, msg: str) -> None:
        self._show_toast("녹화 오류", msg, ACCENT_RED)

    # =========================================================================
    # Utilities & Lifecycle
    # =========================================================================
    def _open_save_dir(self) -> None:
        os.startfile(str(self.settings.ensure_dirs()))

    def _create_desktop_shortcut(self) -> None:
        """Create a Windows Desktop shortcut (.lnk) pointing to SnapCam with custom icon."""
        try:
            app_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
            ico_path = app_dir / "snapcam.ico"

            # Generate .ico from app icon if not present
            if not ico_path.exists():
                try:
                    from PIL import Image
                    pm = self.app_icon.pixmap(128, 128)
                    tmp_png = app_dir / "_tmp_icon.png"
                    pm.save(str(tmp_png), "PNG")
                    img = Image.open(tmp_png)
                    img.save(str(ico_path), format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128)])
                    tmp_png.unlink(missing_ok=True)
                except Exception:
                    pass

            if getattr(sys, "frozen", False):
                target = str(Path(sys.executable).resolve())
                args = ""
            else:
                vbs = app_dir / "SnapCam.vbs"
                if vbs.exists():
                    target = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "wscript.exe")
                    args = f'"{vbs}"'
                else:
                    target = sys.executable
                    args = f'"{app_dir / "main.py"}"'

            icon_loc = str(ico_path) if ico_path.exists() else target

            # Create shortcut via WScript.Shell COM (handles OneDrive & localized Desktop paths)
            import win32com.client  # type: ignore[import-untyped]
            shell = win32com.client.Dispatch("WScript.Shell")
            desktop = Path(shell.SpecialFolders("Desktop"))
            lnk_path = desktop / f"{APP_NAME}.lnk"
            sc = shell.CreateShortcut(str(lnk_path))
            sc.TargetPath = target
            sc.Arguments = args
            sc.WorkingDirectory = str(app_dir)
            sc.Description = f"{APP_NAME} — 화면 녹화 & 스크린샷"
            sc.IconLocation = icon_loc
            sc.Save()

            self._show_toast("바로가기 생성 완료", f"바탕화면에 '{APP_NAME}' 바로가기를 만들었습니다.", ACCENT_GREEN)
        except Exception as exc:
            QMessageBox.warning(self, "바로가기 생성 실패", f"바로가기를 만들지 못했습니다:\n{exc}")

    def _show_toast(self, title: str, msg: str, accent: str = ACCENT_BLUE) -> None:
        if not self.settings.show_notifications:
            return
        toast = ToastNotification(title, msg, accent)
        self._toasts.append(toast)
        toast.destroyed.connect(lambda: self._toasts.remove(toast) if toast in self._toasts else None)
        toast.show()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if not self._quitting and self.settings.minimize_to_tray:
            event.ignore()
            self.hide()
            self._show_toast(
                f"{APP_NAME} 백그라운드 실행 중",
                f"{self.settings.hk_capture_area} 로 언제든 캡처할 수 있습니다.",
                ACCENT_BLUE,
            )
            return
        self.quit_app()
        event.accept()

    def quit_app(self) -> None:
        self._quitting = True
        if self.recorder.is_active:
            self.recorder.stop()
        try:
            self.hotkey_mgr.unregister_all()
        except Exception:
            pass
        self.tray.hide()
        for w in list(self._pin_windows):
            try:
                w.close()
            except Exception:
                pass
        QApplication.quit()
