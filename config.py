"""SnapCam application configuration management."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, List


APP_NAME = "SnapCam"
APP_VERSION = "1.2.0"

DEFAULT_SAVE_DIR = str(Path.home() / "Videos" / "SnapCam")
CONFIG_DIR = Path.home() / ".snapcam"
CONFIG_FILE = CONFIG_DIR / "settings.json"


@dataclass
class AppSettings:
    # General
    save_dir: str = DEFAULT_SAVE_DIR
    minimize_to_tray: bool = True
    show_notifications: bool = True
    countdown_seconds: int = 0  # 0 or 3

    # Recording (Bandicam-like)
    record_format: str = "mp4"  # "mp4" or "gif"
    fps: int = 30  # 24, 30, 60
    gif_fps: int = 12  # 10, 12, 15
    quality: str = "high"  # ultra (18), high (22), medium (26)
    draw_mouse: bool = True
    audio_enabled: bool = False
    audio_device: str = ""
    hide_main_on_record: bool = True
    last_region: List[int] = field(default_factory=list)  # [x, y, w, h] logical global rect

    # Screenshot (Lightshot-like)
    image_format: str = "png"  # png, jpg
    jpg_quality: int = 92
    auto_copy_on_save: bool = True
    show_magnifier: bool = True
    capture_delay: int = 0  # 0, 3, 5 seconds
    default_pen_color: str = "#FF3B30"
    default_pen_width: int = 3

    # Hotkeys (customizable)
    hk_capture_area: str = "Ctrl+Shift+S"
    hk_capture_full: str = "Ctrl+Shift+F"
    hk_record_toggle: str = "F9"
    hk_record_pause: str = "F10"

    def ensure_dirs(self) -> Path:
        p = Path(self.save_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def crf_value(self) -> int:
        return {"ultra": 18, "high": 22, "medium": 26}.get(self.quality, 22)

    def save(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def load(cls) -> "AppSettings":
        if CONFIG_FILE.exists():
            try:
                data: dict[str, Any] = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
                filtered = {k: v for k, v in data.items() if k in valid_fields}
                settings = cls(**filtered)
                settings.ensure_dirs()
                return settings
            except Exception:
                pass
        settings = cls()
        settings.ensure_dirs()
        return settings
