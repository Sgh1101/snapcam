"""SnapCam main dashboard window, 3-column gallery, settings, toast notifications, and tray integration."""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from PyQt6.QtCore import QPoint, QRect, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QGuiApplication, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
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
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_PURPLE,
    ACCENT_RED,
    ACCENT_RED_HOVER,
    BG_BASE,
    BG_CARD,
    BG_CARD_HOVER,
    BG_INPUT,
    BG_SURFACE,
    BORDER,
    BORDER_LIGHT,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    ToggleSwitch,
    format_duration,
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
            f"QFrame {{ background: rgba(22, 27, 38, 248); border: 1px solid {BORDER_LIGHT}; "
            f"border-left: 4px solid {accent}; border-radius: 11px; }}"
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
        m.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px; background: transparent; border: none;")
        m.setWordWrap(True)
        m.setMaximumWidth(310)
        lay.addWidget(m)

        self.adjustSize()
        primary = QGuiApplication.primaryScreen()
        if primary:
            geo = primary.availableGeometry()
            self.move(geo.right() - self.width() - 20, geo.bottom() - self.height() - 20)

        QTimer.singleShot(2600, self.close)


class ActionCard(QPushButton):
    """Clean modern clickable card for primary capture/record actions."""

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
        self.setMinimumHeight(112)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {BG_CARD};
                border: 1px solid {BORDER};
                border-radius: 14px;
                text-align: left;
                padding: 0px;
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
        ic_box.setPixmap(icon(icon_name, "#FFFFFF", 18).pixmap(18, 18))
        ic_box.setStyleSheet(f"background: {accent_color}; border-radius: 10px; border: none;")
        top.addWidget(ic_box)

        top.addStretch()

        self.kbd_lbl = QLabel(shortcut, self)
        self.kbd_lbl.setStyleSheet(
            f"background: {BG_INPUT}; color: {TEXT_SECONDARY}; border: 1px solid {BORDER}; "
            f"border-radius: 6px; padding: 3px 8px; font-size: 11px; font-weight: 600;"
        )
        self.kbd_lbl.setVisible(bool(shortcut))
        top.addWidget(self.kbd_lbl)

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
        self.resize(960, 660)
        self.setMinimumSize(820, 560)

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
        sidebar.setFixedWidth(204)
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
        logo_lbl.setPixmap(self.app_icon.pixmap(34, 34))
        logo_lbl.setStyleSheet("background: transparent; border: none;")
        brand_row.addWidget(logo_lbl)

        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        b_name = QLabel(APP_NAME, sidebar)
        b_name.setStyleSheet("color: #F8FAFC; font-size: 16px; font-weight: 800; background: transparent; border: none;")
        b_ver = QLabel(f"v{APP_VERSION} · Pro", sidebar)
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
            btn.setFixedHeight(42)
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background: transparent;
                    border: none;
                    border-left: 3px solid transparent;
                    border-radius: 9px;
                    text-align: left;
                    padding-left: 11px;
                    color: {TEXT_SECONDARY};
                    font-size: 13px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background: rgba(255, 255, 255, 0.05);
                    color: {TEXT_PRIMARY};
                }}
                QPushButton:checked {{
                    background: rgba(59, 130, 246, 0.16);
                    border-left: 3px solid {ACCENT_BLUE};
                    color: #FFFFFF;
                }}
                """
            )
            btn.clicked.connect(lambda checked=False, i=idx: self._switch_page(i))
            sb_lay.addWidget(btn)
            self._nav_buttons.append(btn)

        sb_lay.addStretch()

        # Quick status badge
        ffmpeg_ok = find_ffmpeg() is not None
        status_pill = QLabel("● FFmpeg 엔진 준비됨" if ffmpeg_ok else "● FFmpeg 미설치", sidebar)
        status_pill.setStyleSheet(
            f"color: {ACCENT_GREEN if ffmpeg_ok else ACCENT_RED}; background: {BG_BASE}; "
            f"border: 1px solid {BORDER}; border-radius: 9px; padding: 7px 10px; font-size: 11px; font-weight: 600;"
        )
        sb_lay.addWidget(status_pill)

        open_dir_btn = QPushButton("  저장 폴더 열기", sidebar)
        open_dir_btn.setIcon(icon("folder", "#CBD5E1", 15))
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
            self._refresh_home_recent()

    # =========================================================================
    # Page 0: Home
    # =========================================================================
    def _build_home_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        scroll.setWidget(page)

        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 22, 28, 24)
        lay.setSpacing(16)

        # Header
        title_row = QHBoxLayout()
        t_col = QVBoxLayout()
        t_col.setSpacing(3)
        h1 = QLabel("무엇을 캡처하거나 녹화할까요?", page)
        h1.setStyleSheet("font-size: 21px; font-weight: 800; color: #F8FAFC;")
        sub = QLabel("반디캠 스타일 MP4·GIF 녹화와 Lightshot 스타일 즉시 편집 스크린샷", page)
        sub.setStyleSheet(f"font-size: 12px; color: {TEXT_SECONDARY};")
        t_col.addWidget(h1)
        t_col.addWidget(sub)
        title_row.addLayout(t_col)
        title_row.addStretch()

        self.rec_status_badge = QLabel("● 대기 중", page)
        self.rec_status_badge.setStyleSheet(
            f"background: {BG_CARD}; color: {TEXT_SECONDARY}; border: 1px solid {BORDER}; "
            f"border-radius: 14px; padding: 6px 14px; font-size: 12px; font-weight: 600;"
        )
        title_row.addWidget(self.rec_status_badge)
        lay.addLayout(title_row)

        # Live recording banner (visible only while recording/paused)
        self.live_banner = QFrame(page)
        self.live_banner.setStyleSheet(
            f"QFrame {{ background: rgba(255, 77, 90, 0.12); border: 1px solid {ACCENT_RED}; border-radius: 12px; }}"
        )
        lb_lay = QHBoxLayout(self.live_banner)
        lb_lay.setContentsMargins(16, 10, 14, 10)
        lb_lay.setSpacing(12)
        self.live_time_lbl = QLabel("● 녹화 중  00:00:00  (0.0 MB)", self.live_banner)
        self.live_time_lbl.setStyleSheet("color: #FFE4E6; font-weight: 700; font-size: 13px; background: transparent; border: none;")
        lb_lay.addWidget(self.live_time_lbl, 1)

        btn_lb_pause = QPushButton("일시정지/재개", self.live_banner)
        btn_lb_pause.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_lb_pause.clicked.connect(self.toggle_pause_recording)
        lb_lay.addWidget(btn_lb_pause)

        btn_lb_stop = QPushButton("녹화 중지", self.live_banner)
        btn_lb_stop.setProperty("accent", "red")
        btn_lb_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_lb_stop.clicked.connect(self.recorder.stop)
        lb_lay.addWidget(btn_lb_stop)
        self.live_banner.hide()
        lay.addWidget(self.live_banner)

        # 2x2 Primary Action Cards
        grid = QGridLayout()
        grid.setSpacing(12)

        self.card_rec_area = ActionCard(
            "영역 지정 녹화",
            "원하는 영역만 드래그해 MP4 또는 GIF 움짤 녹화",
            "드래그 선택",
            "crop",
            ACCENT_RED,
            page,
        )
        self.card_rec_area.clicked.connect(self.start_region_recording)

        self.card_rec_full = ActionCard(
            "전체 화면 녹화",
            "모니터 전체 화면을 고화질로 즉시 녹화",
            self.settings.hk_record_toggle,
            "monitor",
            "#E11D48",
            page,
        )
        self.card_rec_full.clicked.connect(self.toggle_fullscreen_recording)

        self.card_shot_area = ActionCard(
            "영역 스크린샷 (Lightshot)",
            "화살표 · 형광펜 · 모자이크 · 블러 · 화면 고정",
            self.settings.hk_capture_area,
            "camera",
            ACCENT_BLUE,
            page,
        )
        self.card_shot_area.clicked.connect(self.start_area_screenshot)

        self.card_shot_full = ActionCard(
            "전체 화면 즉시 캡처",
            "현재 화면 전체를 즉시 저장하고 클립보드 복사",
            self.settings.hk_capture_full,
            "gallery",
            ACCENT_PURPLE,
            page,
        )
        self.card_shot_full.clicked.connect(self.capture_fullscreen_instant)

        grid.addWidget(self.card_rec_area, 0, 0)
        grid.addWidget(self.card_rec_full, 0, 1)
        grid.addWidget(self.card_shot_area, 1, 0)
        grid.addWidget(self.card_shot_full, 1, 1)
        lay.addLayout(grid)

        # Quick power-tools strip (GIF toggle, Last region, 3s delayed capture)
        quick_bar = QFrame(page)
        quick_bar.setStyleSheet(
            f"QFrame {{ background: {BG_SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}"
        )
        qb_lay = QHBoxLayout(quick_bar)
        qb_lay.setContentsMargins(12, 9, 12, 9)
        qb_lay.setSpacing(8)

        self.btn_fmt_toggle = QPushButton(quick_bar)
        self.btn_fmt_toggle.setIcon(icon("gif", "#FFFFFF", 15))
        self.btn_fmt_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_fmt_toggle.setToolTip("클릭하여 MP4 영상 / GIF 움짤 녹화 모드 전환")
        self.btn_fmt_toggle.clicked.connect(self._toggle_record_format_quick)
        qb_lay.addWidget(self.btn_fmt_toggle)

        self.btn_last_region = QPushButton("  마지막 영역 바로 녹화", quick_bar)
        self.btn_last_region.setIcon(icon("repeat", "#CBD5E1", 14))
        self.btn_last_region.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_last_region.setToolTip("직전에 선택했던 영역으로 바로 녹화 시작")
        self.btn_last_region.clicked.connect(self.start_last_region_recording)
        qb_lay.addWidget(self.btn_last_region)

        btn_delay_shot = QPushButton("  3초 뒤 영역 캡처", quick_bar)
        btn_delay_shot.setIcon(icon("timer", "#38BDF8", 14))
        btn_delay_shot.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_delay_shot.setToolTip("메뉴나 마우스 호버 팝업을 캡처할 때 3초 카운트다운 후 화면 얼리기")
        btn_delay_shot.clicked.connect(lambda: self.start_delayed_screenshot(3))
        qb_lay.addWidget(btn_delay_shot)

        qb_lay.addStretch()

        self.home_summary_lbl = QLabel("", quick_bar)
        self.home_summary_lbl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; background: transparent; border: none;")
        qb_lay.addWidget(self.home_summary_lbl)
        lay.addWidget(quick_bar)

        # Recent captures preview strip
        rec_hdr = QHBoxLayout()
        rh_lbl = QLabel("최근 녹화 · 스크린샷", page)
        rh_lbl.setStyleSheet("font-size: 14px; font-weight: 700; color: #E2E8F0;")
        rec_hdr.addWidget(rh_lbl)
        rec_hdr.addStretch()
        btn_all_lib = QPushButton("전체 보기 →", page)
        btn_all_lib.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_all_lib.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {ACCENT_BLUE}; font-weight: 600; padding: 2px 6px; }}"
            f"QPushButton:hover {{ color: #60A5FA; }}"
        )
        btn_all_lib.clicked.connect(lambda: self._switch_page(1))
        rec_hdr.addWidget(btn_all_lib)
        lay.addLayout(rec_hdr)

        self._home_recent_box = QWidget(page)
        self._home_recent_lay = QHBoxLayout(self._home_recent_box)
        self._home_recent_lay.setContentsMargins(0, 0, 0, 0)
        self._home_recent_lay.setSpacing(10)
        lay.addWidget(self._home_recent_box)

        lay.addStretch()
        self._refresh_home_summary()
        self._refresh_home_recent()
        return scroll

    def _toggle_record_format_quick(self) -> None:
        self.settings.record_format = "gif" if self.settings.record_format == "mp4" else "mp4"
        self.settings.save()
        if hasattr(self, "cb_rec_fmt"):
            self.cb_rec_fmt.blockSignals(True)
            self.cb_rec_fmt.setCurrentIndex(1 if self.settings.record_format == "gif" else 0)
            self.cb_rec_fmt.blockSignals(False)
        self._refresh_home_summary()
        mode_name = "GIF 움짤 모드" if self.settings.record_format == "gif" else "MP4 고화질 영상 모드"
        self._show_toast("녹화 포맷 전환", f"{mode_name}로 설정되었습니다.", ACCENT_CYAN if self.settings.record_format == "gif" else ACCENT_RED)

    def _refresh_home_summary(self) -> None:
        is_gif = self.settings.record_format == "gif"
        if is_gif:
            self.btn_fmt_toggle.setText("  녹화 포맷: GIF 움짤")
            self.btn_fmt_toggle.setStyleSheet(
                f"QPushButton {{ background: rgba(6, 182, 212, 0.22); border: 1px solid {ACCENT_CYAN}; "
                f"color: #CFFAFE; border-radius: 9px; padding: 6px 12px; font-weight: 700; font-size: 12px; }}"
            )
        else:
            self.btn_fmt_toggle.setText("  녹화 포맷: MP4 영상")
            self.btn_fmt_toggle.setStyleSheet(
                f"QPushButton {{ background: {BG_CARD}; border: 1px solid {BORDER}; "
                f"color: {TEXT_PRIMARY}; border-radius: 9px; padding: 6px 12px; font-weight: 600; font-size: 12px; }}"
                f"QPushButton:hover {{ border-color: {BORDER_LIGHT}; }}"
            )

        has_last = len(self.settings.last_region) == 4
        self.btn_last_region.setEnabled(has_last)
        if has_last:
            _, _, lw, lh = self.settings.last_region
            self.btn_last_region.setText(f"  마지막 영역 ({lw}×{lh})")
        else:
            self.btn_last_region.setText("  마지막 영역 없음")

        self.card_rec_full.kbd_lbl.setText(self.settings.hk_record_toggle)
        self.card_shot_area.kbd_lbl.setText(self.settings.hk_capture_area)
        self.card_shot_full.kbd_lbl.setText(self.settings.hk_capture_full)

        mic_txt = "마이크 ON" if (self.settings.audio_enabled and self.settings.audio_device) else "음소거"
        fps_txt = f"{self.settings.gif_fps} FPS" if is_gif else f"{self.settings.fps} FPS"
        self.home_summary_lbl.setText(f"{fps_txt} · {mic_txt} · {self.settings.image_format.upper()}")

    def _refresh_home_recent(self) -> None:
        while self._home_recent_lay.count():
            item = self._home_recent_lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        files = self._scan_saved_files("all")[:4]
        if not files:
            empty = QLabel("아직 저장된 파일이 없습니다. 위 카드나 단축키로 첫 캡처를 시작해 보세요!", self._home_recent_box)
            empty.setStyleSheet(
                f"color: {TEXT_MUTED}; background: {BG_SURFACE}; border: 1px dashed {BORDER}; "
                f"border-radius: 12px; padding: 24px; font-size: 12px;"
            )
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._home_recent_lay.addWidget(empty, 1)
            return

        for p in files:
            self._home_recent_lay.addWidget(self._make_media_card(p, compact=True), 1)
        if len(files) < 4:
            self._home_recent_lay.addStretch(4 - len(files))

    # =========================================================================
    # Page 1: Library (3-column thumbnail card grid)
    # =========================================================================
    def _build_library_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(14)

        header = QHBoxLayout()
        h1 = QLabel("라이브러리", page)
        h1.setStyleSheet("font-size: 20px; font-weight: 800;")
        header.addWidget(h1)
        header.addStretch()

        self._lib_filter = "all"
        self._filter_btns: dict[str, QPushButton] = {}
        for key, label in [("all", "전체"), ("video", "MP4 영상"), ("gif", "GIF 움짤"), ("image", "스크린샷")]:
            b = QPushButton(label, page)
            b.setProperty("pill", "true")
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
        self._lib_grid = QGridLayout(self._lib_container)
        self._lib_grid.setContentsMargins(0, 0, 6, 0)
        self._lib_grid.setSpacing(12)
        scroll.setWidget(self._lib_container)
        lay.addWidget(scroll, 1)
        return page

    def _set_lib_filter(self, key: str) -> None:
        self._lib_filter = key
        for k, b in self._filter_btns.items():
            b.setChecked(k == key)
        self._refresh_library()

    def _scan_saved_files(self, kind: str) -> List[Path]:
        save_dir = self.settings.ensure_dirs()
        exts_vid = {".mp4", ".mkv", ".webm", ".avi"}
        exts_gif = {".gif"}
        exts_img = {".png", ".jpg", ".jpeg", ".bmp"}
        files: List[Path] = []
        for p in save_dir.iterdir():
            if not p.is_file():
                continue
            ext = p.suffix.lower()
            if kind == "video" and ext not in exts_vid:
                continue
            if kind == "gif" and ext not in exts_gif:
                continue
            if kind == "image" and ext not in exts_img:
                continue
            if ext in (exts_vid | exts_gif | exts_img):
                files.append(p)
        files.sort(key=lambda x: x.stat().st_mtime, reverse=True)
        return files

    def _refresh_library(self) -> None:
        while self._lib_grid.count():
            item = self._lib_grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        files = self._scan_saved_files(self._lib_filter)
        if not files:
            empty = QLabel("저장된 파일이 없습니다.\n홈 화면이나 단축키로 녹화·캡처를 시작해 보세요!", self._lib_container)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(f"color: {TEXT_MUTED}; padding: 70px; font-size: 13px;")
            self._lib_grid.addWidget(empty, 0, 0, 1, 3)
            return

        cols = 3
        for idx, p in enumerate(files[:48]):
            r, c = divmod(idx, cols)
            self._lib_grid.addWidget(self._make_media_card(p, compact=False), r, c)
        self._lib_grid.setRowStretch((len(files[:48]) // cols) + 1, 1)

    def _make_media_card(self, path: Path, compact: bool = False) -> QWidget:
        ext = path.suffix.lower()
        is_vid = ext in {".mp4", ".mkv", ".webm", ".avi"}
        is_gif = ext == ".gif"
        is_img = not is_vid and not is_gif

        card = QFrame()
        card.setStyleSheet(
            f"QFrame {{ background: {BG_CARD}; border: 1px solid {BORDER}; border-radius: 12px; }}"
            f"QFrame:hover {{ border-color: {BORDER_LIGHT}; }}"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(7)

        # Thumbnail preview button (clickable to open)
        thumb_h = 84 if compact else 112
        thumb = QPushButton(card)
        thumb.setFixedHeight(thumb_h)
        thumb.setCursor(Qt.CursorShape.PointingHandCursor)
        thumb.setStyleSheet(
            f"QPushButton {{ background: {BG_INPUT}; border: none; border-radius: 8px; padding: 0; }}"
            f"QPushButton:hover {{ background: #1A2030; }}"
        )
        thumb.clicked.connect(lambda checked=False, f=path: os.startfile(str(f)))

        if is_vid:
            thumb.setIcon(icon("video", ACCENT_RED, 30))
            thumb.setIconSize(QSize(30, 30))
        else:
            pm = QPixmap(str(path))
            if not pm.isNull():
                scaled = pm.scaled(220, thumb_h - 6, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                thumb.setIcon(QIcon_from_pm(scaled))
                thumb.setIconSize(scaled.size())
            else:
                thumb.setIcon(icon("gif" if is_gif else "gallery", ACCENT_CYAN if is_gif else ACCENT_BLUE, 28))
                thumb.setIconSize(QSize(28, 28))
        lay.addWidget(thumb)

        # Title + badge
        stat = path.stat()
        badge_txt, badge_col = ("MP4", ACCENT_RED) if is_vid else (("GIF", ACCENT_CYAN) if is_gif else ("IMG", ACCENT_BLUE))
        title_row = QHBoxLayout()
        title_row.setSpacing(6)
        b_lbl = QLabel(badge_txt, card)
        b_lbl.setStyleSheet(
            f"background: {badge_col}; color: #FFFFFF; border-radius: 4px; "
            f"padding: 1px 5px; font-size: 10px; font-weight: 700; border: none;"
        )
        title_row.addWidget(b_lbl)
        name_lbl = QLabel(path.name, card)
        name_lbl.setStyleSheet("color: #F1F5F9; font-weight: 600; font-size: 12px; background: transparent; border: none;")
        name_lbl.setMaximumWidth(145 if compact else 185)
        title_row.addWidget(name_lbl, 1)
        lay.addLayout(title_row)

        dt_str = datetime.fromtimestamp(stat.st_mtime).strftime("%m/%d %H:%M")
        meta = QLabel(f"{format_size(stat.st_size)} · {dt_str}", card)
        meta.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; background: transparent; border: none;")
        lay.addWidget(meta)

        # Action buttons row
        act_row = QHBoxLayout()
        act_row.setSpacing(4)
        mini_css = (
            f"QPushButton {{ background: {BG_SURFACE}; border: 1px solid {BORDER}; border-radius: 6px; padding: 4px; }}"
            f"QPushButton:hover {{ background: {BG_CARD_HOVER}; border-color: {BORDER_LIGHT}; }}"
        )

        btn_open = QPushButton("열기", card)
        btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open.setStyleSheet(
            f"QPushButton {{ background: {BG_SURFACE}; border: 1px solid {BORDER}; border-radius: 6px; "
            f"padding: 4px 8px; font-size: 11px; color: {TEXT_PRIMARY}; }}"
            f"QPushButton:hover {{ background: {BG_CARD_HOVER}; }}"
        )
        btn_open.clicked.connect(lambda checked=False, f=path: os.startfile(str(f)))
        act_row.addWidget(btn_open, 1)

        if is_img:
            btn_cp = QPushButton(card)
            btn_cp.setIcon(icon("copy", "#CBD5E1", 13))
            btn_cp.setToolTip("클립보드 복사")
            btn_cp.setFixedSize(26, 26)
            btn_cp.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_cp.setStyleSheet(mini_css)
            btn_cp.clicked.connect(lambda checked=False, f=path: self._copy_file_image(f))
            act_row.addWidget(btn_cp)

            btn_pin = QPushButton(card)
            btn_pin.setIcon(icon("pin", "#38BDF8", 13))
            btn_pin.setToolTip("화면에 고정 (포스트잇)")
            btn_pin.setFixedSize(26, 26)
            btn_pin.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_pin.setStyleSheet(mini_css)
            btn_pin.clicked.connect(lambda checked=False, f=path: self._pin_file_image(f))
            act_row.addWidget(btn_pin)

        if not compact:
            btn_dir = QPushButton(card)
            btn_dir.setIcon(icon("folder", "#CBD5E1", 13))
            btn_dir.setToolTip("탐색기에서 위치 열기")
            btn_dir.setFixedSize(26, 26)
            btn_dir.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_dir.setStyleSheet(mini_css)
            btn_dir.clicked.connect(lambda checked=False, f=path: subprocess.Popen(["explorer", "/select,", str(f)]))
            act_row.addWidget(btn_dir)

            btn_del = QPushButton(card)
            btn_del.setIcon(icon("trash", "#FF6B76", 13))
            btn_del.setToolTip("삭제")
            btn_del.setFixedSize(26, 26)
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.setStyleSheet(mini_css)
            btn_del.clicked.connect(lambda checked=False, f=path: self._delete_file(f))
            act_row.addWidget(btn_del)

        lay.addLayout(act_row)
        return card

    def _copy_file_image(self, path: Path) -> None:
        pm = QPixmap(str(path))
        if not pm.isNull():
            QApplication.clipboard().setPixmap(pm)
            self._show_toast("클립보드 복사 완료", path.name, ACCENT_BLUE)

    def _pin_file_image(self, path: Path) -> None:
        pm = QPixmap(str(path))
        if not pm.isNull():
            primary = QGuiApplication.primaryScreen()
            pos = primary.availableGeometry().center() - QPoint(pm.width() // 4, pm.height() // 4) if primary else QPoint(200, 200)
            self._on_shot_pinned(pm, pos)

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
                self._refresh_home_recent()
            except Exception as exc:
                QMessageBox.warning(self, "삭제 실패", str(exc))

    # =========================================================================
    # Page 2: Recording Settings
    # =========================================================================
    def _build_rec_settings_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        scroll.setWidget(page)

        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 22, 28, 24)
        lay.setSpacing(16)

        h1 = QLabel("녹화 설정", page)
        h1.setStyleSheet("font-size: 20px; font-weight: 800;")
        lay.addWidget(h1)

        # Card 1: Video & Format
        card1 = self._section_card("영상 · 포맷", page)
        g1 = QGridLayout()
        g1.setHorizontalSpacing(18)
        g1.setVerticalSpacing(12)
        card1.layout().addLayout(g1)

        g1.addWidget(self._field_lbl("녹화 출력 포맷"), 0, 0)
        self.cb_rec_fmt = QComboBox()
        self.cb_rec_fmt.addItems(["MP4 고화질 영상 (H.264)", "GIF 움짤 애니메이션 (자동 팔레트 최적화)"])
        self.cb_rec_fmt.setCurrentIndex(1 if self.settings.record_format == "gif" else 0)
        self.cb_rec_fmt.currentIndexChanged.connect(self._save_rec_settings)
        g1.addWidget(self.cb_rec_fmt, 0, 1)

        g1.addWidget(self._field_lbl("MP4 프레임 속도"), 1, 0)
        self.cb_fps = QComboBox()
        self.cb_fps.addItems(["24 FPS (저용량)", "30 FPS (표준 권장)", "60 FPS (부드러움)"])
        self.cb_fps.setCurrentIndex({24: 0, 30: 1, 60: 2}.get(self.settings.fps, 1))
        self.cb_fps.currentIndexChanged.connect(self._save_rec_settings)
        g1.addWidget(self.cb_fps, 1, 1)

        g1.addWidget(self._field_lbl("GIF 프레임 속도"), 2, 0)
        self.cb_gif_fps = QComboBox()
        self.cb_gif_fps.addItems(["10 FPS (초경량)", "12 FPS (권장)", "15 FPS (부드러운 움짤)"])
        self.cb_gif_fps.setCurrentIndex({10: 0, 12: 1, 15: 2}.get(self.settings.gif_fps, 1))
        self.cb_gif_fps.currentIndexChanged.connect(self._save_rec_settings)
        g1.addWidget(self.cb_gif_fps, 2, 1)

        g1.addWidget(self._field_lbl("MP4 영상 화질"), 3, 0)
        self.cb_quality = QComboBox()
        self.cb_quality.addItems(["최고 화질 (CRF 18)", "고화질 권장 (CRF 22)", "보통 화질 / 저용량 (CRF 26)"])
        self.cb_quality.setCurrentIndex({"ultra": 0, "high": 1, "medium": 2}.get(self.settings.quality, 1))
        self.cb_quality.currentIndexChanged.connect(self._save_rec_settings)
        g1.addWidget(self.cb_quality, 3, 1)

        g1.addWidget(self._field_lbl("녹화 시작 카운트다운"), 4, 0)
        self.cb_countdown = QComboBox()
        self.cb_countdown.addItems(["바로 시작 (0초)", "3초 카운트다운"])
        self.cb_countdown.setCurrentIndex(1 if self.settings.countdown_seconds >= 3 else 0)
        self.cb_countdown.currentIndexChanged.connect(self._save_rec_settings)
        g1.addWidget(self.cb_countdown, 4, 1)
        g1.setColumnStretch(1, 1)
        lay.addWidget(card1)

        # Card 2: Audio & Convenience
        card2 = self._section_card("오디오 · 편의 옵션", page)
        c2_lay = card2.layout()

        self.chk_mouse = ToggleSwitch("녹화 영상에 마우스 커서 표시")
        self.chk_mouse.setChecked(self.settings.draw_mouse)
        self.chk_mouse.toggled.connect(self._save_rec_settings)
        c2_lay.addWidget(self.chk_mouse)

        self.chk_hide_rec = ToggleSwitch("녹화 시작 시 메인 창 자동으로 최소화")
        self.chk_hide_rec.setChecked(self.settings.hide_main_on_record)
        self.chk_hide_rec.toggled.connect(self._save_rec_settings)
        c2_lay.addWidget(self.chk_hide_rec)

        self.chk_audio = ToggleSwitch("마이크 소리 함께 녹음 (MP4 모드)")
        self.chk_audio.setChecked(self.settings.audio_enabled)
        self.chk_audio.toggled.connect(self._save_rec_settings)
        c2_lay.addWidget(self.chk_audio)

        mic_row = QHBoxLayout()
        mic_row.addWidget(self._field_lbl("마이크 장치"))
        self.cb_audio_dev = QComboBox()
        self._populate_audio_devices()
        self.cb_audio_dev.currentIndexChanged.connect(self._save_rec_settings)
        mic_row.addWidget(self.cb_audio_dev, 1)

        btn_mic_ref = QPushButton()
        btn_mic_ref.setIcon(icon("refresh", "#CBD5E1", 15))
        btn_mic_ref.setFixedSize(36, 36)
        btn_mic_ref.setToolTip("오디오 장치 다시 검색")
        btn_mic_ref.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_mic_ref.clicked.connect(self._populate_audio_devices)
        mic_row.addWidget(btn_mic_ref)
        c2_lay.addLayout(mic_row)

        lay.addWidget(card2)
        lay.addStretch()
        return scroll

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
        self.settings.record_format = "gif" if self.cb_rec_fmt.currentIndex() == 1 else "mp4"
        self.settings.fps = [24, 30, 60][self.cb_fps.currentIndex()]
        self.settings.gif_fps = [10, 12, 15][self.cb_gif_fps.currentIndex()]
        self.settings.quality = ["ultra", "high", "medium"][self.cb_quality.currentIndex()]
        self.settings.countdown_seconds = 3 if self.cb_countdown.currentIndex() == 1 else 0
        self.settings.draw_mouse = self.chk_mouse.isChecked()
        self.settings.hide_main_on_record = self.chk_hide_rec.isChecked()
        self.settings.audio_enabled = self.chk_audio.isChecked()
        dev = self.cb_audio_dev.currentText()
        self.settings.audio_device = "" if dev.startswith("(") else dev
        self.settings.save()
        self._refresh_home_summary()

    # =========================================================================
    # Page 3: Capture, Hotkeys & General Settings
    # =========================================================================
    def _build_general_settings_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        scroll.setWidget(page)

        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 22, 28, 24)
        lay.setSpacing(16)

        h1 = QLabel("캡처 · 일반 설정", page)
        h1.setStyleSheet("font-size: 20px; font-weight: 800;")
        lay.addWidget(h1)

        # Card 1: Screenshot & App Behavior
        card1 = self._section_card("스크린샷 · 저장", page)
        g1 = QGridLayout()
        g1.setHorizontalSpacing(18)
        g1.setVerticalSpacing(12)
        card1.layout().addLayout(g1)

        g1.addWidget(self._field_lbl("저장 폴더"), 0, 0)
        dir_row = QHBoxLayout()
        self.le_save_dir = QLineEdit(self.settings.save_dir)
        self.le_save_dir.setReadOnly(True)
        dir_row.addWidget(self.le_save_dir, 1)
        btn_browse = QPushButton("변경...")
        btn_browse.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_browse.clicked.connect(self._choose_save_dir)
        dir_row.addWidget(btn_browse)
        g1.addLayout(dir_row, 0, 1)

        g1.addWidget(self._field_lbl("스크린샷 포맷"), 1, 0)
        self.cb_img_fmt = QComboBox()
        self.cb_img_fmt.addItems(["PNG (무손실 선명함)", "JPG (가벼운 용량)"])
        self.cb_img_fmt.setCurrentIndex(1 if self.settings.image_format == "jpg" else 0)
        self.cb_img_fmt.currentIndexChanged.connect(self._save_general_settings)
        g1.addWidget(self.cb_img_fmt, 1, 1)
        g1.setColumnStretch(1, 1)

        self.chk_auto_copy = ToggleSwitch("스크린샷 저장 시 클립보드에도 자동 복사")
        self.chk_auto_copy.setChecked(self.settings.auto_copy_on_save)
        self.chk_auto_copy.toggled.connect(self._save_general_settings)
        card1.layout().addWidget(self.chk_auto_copy)

        self.chk_magnifier = ToggleSwitch("영역 선택 시 픽셀 돋보기 & HEX 색상 표시")
        self.chk_magnifier.setChecked(self.settings.show_magnifier)
        self.chk_magnifier.toggled.connect(self._save_general_settings)
        card1.layout().addWidget(self.chk_magnifier)

        self.chk_tray = ToggleSwitch("창을 닫을 때 시스템 트레이로 숨기기 (전역 단축키 유지)")
        self.chk_tray.setChecked(self.settings.minimize_to_tray)
        self.chk_tray.toggled.connect(self._save_general_settings)
        card1.layout().addWidget(self.chk_tray)
        lay.addWidget(card1)

        # Card 2: Customizable Global Hotkeys
        card2 = self._section_card("전역 단축키 설정", page)
        g2 = QGridLayout()
        g2.setHorizontalSpacing(14)
        g2.setVerticalSpacing(10)
        card2.layout().addLayout(g2)

        self.le_hk_area = QLineEdit(self.settings.hk_capture_area)
        self.le_hk_full = QLineEdit(self.settings.hk_capture_full)
        self.le_hk_rec = QLineEdit(self.settings.hk_record_toggle)
        self.le_hk_pause = QLineEdit(self.settings.hk_record_pause)

        for idx, (label, edit) in enumerate([
            ("영역 스크린샷", self.le_hk_area),
            ("전체 화면 캡처", self.le_hk_full),
            ("녹화 시작 / 중지", self.le_hk_rec),
            ("녹화 일시정지 / 재개", self.le_hk_pause),
        ]):
            r, c = divmod(idx, 2)
            g2.addWidget(self._field_lbl(label), r, c * 2)
            edit.setPlaceholderText("예: Ctrl+Shift+S 또는 F9")
            g2.addWidget(edit, r, c * 2 + 1)

        hk_btn_row = QHBoxLayout()
        hk_hint = QLabel("예: Ctrl+Shift+S, Alt+1, F8, F9, PrintScreen", card2)
        hk_hint.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; background: transparent; border: none;")
        hk_btn_row.addWidget(hk_hint)
        hk_btn_row.addStretch()
        btn_apply_hk = QPushButton("  단축키 저장 및 적용")
        btn_apply_hk.setIcon(icon("keyboard", "#FFFFFF", 14))
        btn_apply_hk.setProperty("accent", "blue")
        btn_apply_hk.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_apply_hk.clicked.connect(self._apply_hotkeys)
        hk_btn_row.addWidget(btn_apply_hk)
        card2.layout().addLayout(hk_btn_row)
        lay.addWidget(card2)

        # Card 3: Desktop Shortcut
        card3 = self._section_card("바로가기", page)
        sc_row = QHBoxLayout()
        sc_desc = QLabel("바탕화면에 새 SnapCam 아이콘이 적용된 바로가기를 생성합니다.", card3)
        sc_desc.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px; background: transparent; border: none;")
        sc_row.addWidget(sc_desc, 1)
        btn_shortcut = QPushButton("  바탕화면에 바로가기 만들기")
        btn_shortcut.setIcon(icon("monitor", "#FFFFFF", 15))
        btn_shortcut.setProperty("accent", "blue")
        btn_shortcut.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_shortcut.clicked.connect(self._create_desktop_shortcut)
        sc_row.addWidget(btn_shortcut)
        card3.layout().addLayout(sc_row)
        lay.addWidget(card3)

        lay.addStretch()
        return scroll

    def _section_card(self, title: str, parent: QWidget) -> QFrame:
        card = QFrame(parent)
        card.setStyleSheet(f"QFrame {{ background: {BG_CARD}; border: 1px solid {BORDER}; border-radius: 13px; }}")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 15, 18, 16)
        lay.setSpacing(12)
        t = QLabel(title, card)
        t.setStyleSheet("color: #F8FAFC; font-size: 14px; font-weight: 700; background: transparent; border: none;")
        lay.addWidget(t)
        return card

    def _field_lbl(self, text: str) -> QLabel:
        l = QLabel(text)
        l.setStyleSheet(f"color: {TEXT_SECONDARY}; font-weight: 600; font-size: 12px; background: transparent; border: none;")
        return l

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

    def _apply_hotkeys(self) -> None:
        self.settings.hk_capture_area = self.le_hk_area.text().strip() or "Ctrl+Shift+S"
        self.settings.hk_capture_full = self.le_hk_full.text().strip() or "Ctrl+Shift+F"
        self.settings.hk_record_toggle = self.le_hk_rec.text().strip() or "F9"
        self.settings.hk_record_pause = self.le_hk_pause.text().strip() or "F10"
        self.settings.save()
        self.hotkey_mgr.unregister_all()
        self._bind_all_hotkeys()
        self._refresh_home_summary()
        self._show_toast("단축키 적용 완료", "새 전역 단축키가 즉시 적용되었습니다.", ACCENT_GREEN)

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
        menu.addAction("3초 뒤 영역 스크린샷", lambda: self.start_delayed_screenshot(3))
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
        self._bind_all_hotkeys()

    def _bind_all_hotkeys(self) -> None:
        self.hotkey_mgr.register(self.settings.hk_capture_area, self.start_area_screenshot)
        self.hotkey_mgr.register(self.settings.hk_capture_full, self.capture_fullscreen_instant)
        self.hotkey_mgr.register(self.settings.hk_record_toggle, self.toggle_fullscreen_recording)
        self.hotkey_mgr.register(self.settings.hk_record_pause, self.toggle_pause_recording)

    # =========================================================================
    # Screenshot Flows (Lightshot-style)
    # =========================================================================
    def start_delayed_screenshot(self, seconds: int = 3) -> None:
        if self._screenshot_overlay is not None or self._countdown is not None:
            return
        if self.isVisible():
            self.hide()
            QApplication.processEvents()
        cd = CountdownOverlay(seconds)
        cd.finished.connect(self._open_screenshot_overlay)
        self._countdown = cd
        cd.show()

    def start_area_screenshot(self) -> None:
        if self._screenshot_overlay is not None:
            return
        was_visible = self.isVisible() and not self.isMinimized()
        if was_visible:
            self.hide()
            QApplication.processEvents()
        QTimer.singleShot(160 if was_visible else 10, self._open_screenshot_overlay)

    def _open_screenshot_overlay(self) -> None:
        self._countdown = None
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
        self._refresh_home_recent()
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
            self._refresh_home_recent()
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

    def start_last_region_recording(self) -> None:
        if self.recorder.is_active:
            self.recorder.stop()
            return
        if len(self.settings.last_region) != 4:
            self.start_region_recording()
            return
        x, y, w, h = self.settings.last_region
        if self.settings.hide_main_on_record and self.isVisible():
            self.showMinimized()
        self._begin_recording_with_optional_countdown(QRect(x, y, w, h))

    def _on_region_confirmed(self, logical_rect: QRect) -> None:
        self._region_selector = None
        self.settings.last_region = [logical_rect.x(), logical_rect.y(), logical_rect.width(), logical_rect.height()]
        self.settings.save()
        self._refresh_home_summary()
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
        self._refresh_home_recent()

    def _on_rec_state_changed(self, state: str) -> None:
        labels = {
            "idle": ("● 대기 중", TEXT_SECONDARY),
            "recording": ("● 녹화 중", ACCENT_RED),
            "paused": ("❚❚ 일시정지", ACCENT_AMBER),
            "finalizing": ("변환 · 저장 중...", ACCENT_CYAN),
        }
        txt, col = labels.get(state, ("● 대기 중", TEXT_SECONDARY))
        self.rec_status_badge.setText(txt)
        self.rec_status_badge.setStyleSheet(
            f"background: {BG_CARD}; color: {col}; border: 1px solid {col if state != 'idle' else BORDER}; "
            f"border-radius: 14px; padding: 6px 14px; font-size: 12px; font-weight: 700;"
        )
        self.live_banner.setVisible(state in ("recording", "paused"))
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
        prefix = "❚❚ 일시정지" if self.recorder.state == "paused" else "● 녹화 중"
        self.live_time_lbl.setText(f"{prefix}  {format_duration(elapsed)}  ({format_size(total_bytes)})")

    def _on_rec_finished(self, path: str) -> None:
        p = Path(path)
        title = "GIF 움짤 저장 완료!" if p.suffix.lower() == ".gif" else "녹화 저장 완료!"
        self._show_toast(title, p.name, ACCENT_GREEN)
        self._refresh_home_recent()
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
            ico_path = next((app_dir / n for n in ("snapcam_v3.ico", "snapcam.ico") if (app_dir / n).exists()), app_dir / "snapcam.ico")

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

            icon_loc = f"{ico_path},0" if ico_path.exists() else target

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


def QIcon_from_pm(pm: QPixmap):
    from PyQt6.QtGui import QIcon
    return QIcon(pm)
