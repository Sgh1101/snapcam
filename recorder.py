"""FFmpeg-based screen recorder engine with region capture, audio, and pause/resume."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import List, Optional, Tuple

from PyQt6.QtCore import QObject, QRect, QTimer, pyqtSignal

from config import AppSettings
from ui_theme import timestamp_filename


CREATE_NO_WINDOW = 0x08000000


def find_ffmpeg() -> Optional[str]:
    # 1. Bundled alongside exe or inside PyInstaller _MEIPASS
    candidates: List[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "ffmpeg.exe")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "ffmpeg.exe")
    else:
        candidates.append(Path(__file__).resolve().parent / "ffmpeg.exe")

    for c in candidates:
        if c.exists():
            return str(c)

    # 2. System PATH
    found = shutil.which("ffmpeg")
    if found:
        return found

    # 3. Fallback search in WinGet packages
    winget_root = Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Packages"
    if winget_root.exists():
        for exe in winget_root.rglob("ffmpeg.exe"):
            return str(exe)
    return None


def list_dshow_audio_devices() -> List[str]:
    """Return DirectShow audio input device names detected by FFmpeg."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return []
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
            timeout=6,
        )
        output = proc.stderr or ""
        devices: List[str] = []
        for line in output.splitlines():
            # e.g. [in#0 @ ...] "마이크(Realtek(R) Audio)" (audio)
            m = re.search(r'"([^"]+)"\s*\(audio\)', line)
            if m:
                name = m.group(1)
                if name not in devices:
                    devices.append(name)
        return devices
    except Exception:
        return []


class ScreenRecorder(QObject):
    """Manages FFmpeg recording process with pause/resume segment stitching."""

    state_changed = pyqtSignal(str)  # "idle" | "recording" | "paused" | "finalizing"
    tick = pyqtSignal(float, int)  # elapsed_seconds, total_bytes
    finished = pyqtSignal(str)  # final output file path
    error_occurred = pyqtSignal(str)

    def __init__(self, settings: AppSettings, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.state: str = "idle"
        self._proc: Optional[subprocess.Popen] = None
        self._region: Optional[Tuple[int, int, int, int]] = None  # physical x, y, w, h
        self._tmp_dir: Optional[Path] = None
        self._segments: List[Path] = []
        self._current_seg: Optional[Path] = None
        self._final_path: Optional[Path] = None
        self._accumulated_sec: float = 0.0
        self._seg_start_ts: float = 0.0

        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._on_tick)

    @property
    def is_active(self) -> bool:
        return self.state in ("recording", "paused")

    def start(self, physical_rect: Optional[Tuple[int, int, int, int]] = None) -> bool:
        """Start recording full screen (None) or physical (x, y, w, h) region."""
        if self.state != "idle":
            return False

        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            self.error_occurred.emit("FFmpeg를 찾을 수 없습니다. FFmpeg가 설치되어 있는지 확인해주세요.")
            return False

        save_dir = self.settings.ensure_dirs()
        self._is_gif = self.settings.record_format.lower() == "gif"
        if self._is_gif:
            self._final_path = save_dir / timestamp_filename("SnapCam_Gif", "gif")
        else:
            self._final_path = save_dir / timestamp_filename("SnapCam_Rec", "mp4")
        self._tmp_dir = Path(tempfile.mkdtemp(prefix="snapcam_rec_", dir=str(save_dir)))
        self._segments = []
        self._accumulated_sec = 0.0

        if physical_rect is not None:
            x, y, w, h = physical_rect
            # Ensure even dimensions for yuv420p H.264
            w = max(16, w - (w % 2))
            h = max(16, h - (h % 2))
            self._region = (x, y, w, h)
        else:
            self._region = None

        ok = self._launch_segment(ffmpeg)
        if not ok:
            self._cleanup_tmp()
            self._set_state("idle")
            return False

        self._set_state("recording")
        self._timer.start()
        return True

    def pause(self) -> None:
        if self.state != "recording":
            return
        self._accumulated_sec += max(0.0, time.monotonic() - self._seg_start_ts)
        self._stop_current_proc()
        self._set_state("paused")

    def resume(self) -> None:
        if self.state != "paused":
            return
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            self.error_occurred.emit("FFmpeg를 찾을 수 없습니다.")
            return
        if self._launch_segment(ffmpeg):
            self._set_state("recording")

    def stop(self) -> None:
        if self.state not in ("recording", "paused"):
            return
        self._timer.stop()
        if self.state == "recording":
            self._accumulated_sec += max(0.0, time.monotonic() - self._seg_start_ts)
        self._set_state("finalizing")
        self._stop_current_proc()

        valid_segments = [s for s in self._segments if s.exists() and s.stat().st_size > 0]
        final_path = self._final_path

        try:
            if not valid_segments or final_path is None:
                self.error_occurred.emit("녹화된 영상 데이터가 없습니다.")
                self._cleanup_tmp()
                self._set_state("idle")
                return

            if len(valid_segments) == 1:
                merged_mp4 = valid_segments[0]
            else:
                ffmpeg = find_ffmpeg()
                assert ffmpeg is not None
                assert self._tmp_dir is not None
                concat_file = self._tmp_dir / "concat.txt"
                lines = [
                    "file '{}'".format(str(s).replace("'", "'\\''"))
                    for s in valid_segments
                ]
                concat_file.write_text("\n".join(lines), encoding="utf-8")
                merged_mp4 = self._tmp_dir / "merged.mp4"
                res = subprocess.run(
                    [
                        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "concat", "-safe", "0", "-i", str(concat_file),
                        "-c", "copy", str(merged_mp4),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=CREATE_NO_WINDOW,
                    timeout=60,
                )
                if res.returncode != 0 or not merged_mp4.exists():
                    merged_mp4 = valid_segments[0]

            if getattr(self, "_is_gif", False):
                ffmpeg = find_ffmpeg()
                assert ffmpeg is not None
                gif_fps = max(5, min(20, self.settings.gif_fps))
                # High-quality 2-pass palette GIF conversion
                vf = f"fps={gif_fps},scale='min(960,iw)':-1:flags=lanczos,split[s0][s1];[s0]palettegen=stats_mode=diff[p];[s1][p]paletteuse=dither=bayer:bayer_scale=3"
                res_gif = subprocess.run(
                    [
                        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-i", str(merged_mp4),
                        "-vf", vf,
                        "-loop", "0",
                        str(final_path),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=CREATE_NO_WINDOW,
                    timeout=120,
                )
                if res_gif.returncode != 0 or not final_path.exists():
                    raise RuntimeError(res_gif.stderr.strip() or "GIF 변환에 실패했습니다.")
            else:
                shutil.move(str(merged_mp4), str(final_path))

            self._cleanup_tmp()
            self._set_state("idle")
            self.finished.emit(str(final_path))
        except Exception as exc:
            self._cleanup_tmp()
            self._set_state("idle")
            self.error_occurred.emit(f"녹화 저장 중 오류: {exc}")

    def _launch_segment(self, ffmpeg: str) -> bool:
        assert self._tmp_dir is not None
        seg_path = self._tmp_dir / f"seg_{len(self._segments):03d}.mp4"
        cmd: List[str] = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "gdigrab",
            "-framerate", str(self.settings.fps),
            "-draw_mouse", "1" if self.settings.draw_mouse else "0",
        ]

        if self._region is not None:
            x, y, w, h = self._region
            cmd += [
                "-offset_x", str(x),
                "-offset_y", str(y),
                "-video_size", f"{w}x{h}",
            ]
        cmd += ["-i", "desktop"]

        has_audio = bool(self.settings.audio_enabled and self.settings.audio_device and not getattr(self, "_is_gif", False))
        if has_audio:
            cmd += ["-f", "dshow", "-i", f"audio={self.settings.audio_device}"]

        cmd += [
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-tune", "zerolatency",
            "-crf", str(self.settings.crf_value()),
            "-pix_fmt", "yuv420p",
            "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
        ]

        if has_audio:
            cmd += ["-c:a", "aac", "-b:a", "128k"]

        cmd += ["-movflags", "+faststart", str(seg_path)]

        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                creationflags=CREATE_NO_WINDOW,
            )
            self._current_seg = seg_path
            self._segments.append(seg_path)
            self._seg_start_ts = time.monotonic()
            return True
        except Exception as exc:
            self.error_occurred.emit(f"FFmpeg 실행 실패: {exc}")
            return False

    def _stop_current_proc(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                if proc.stdin:
                    try:
                        proc.stdin.write(b"q\n")
                        proc.stdin.flush()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
        except Exception:
            pass

    def _on_tick(self) -> None:
        if self.state == "recording":
            # Check if ffmpeg exited unexpectedly
            if self._proc is not None and self._proc.poll() is not None:
                err_txt = ""
                try:
                    if self._proc.stderr:
                        err_txt = self._proc.stderr.read().decode("utf-8", errors="replace").strip()
                except Exception:
                    pass
                self._timer.stop()
                self._proc = None
                self._cleanup_tmp()
                self._set_state("idle")
                self.error_occurred.emit(f"녹화가 예기치 않게 중단되었습니다.\n{err_txt[:300]}")
                return

            elapsed = self._accumulated_sec + max(0.0, time.monotonic() - self._seg_start_ts)
        else:
            elapsed = self._accumulated_sec

        total_bytes = 0
        for s in self._segments:
            try:
                if s.exists():
                    total_bytes += s.stat().st_size
            except OSError:
                pass
        self.tick.emit(elapsed, total_bytes)

    def _set_state(self, state: str) -> None:
        self.state = state
        self.state_changed.emit(state)

    def _cleanup_tmp(self) -> None:
        if self._tmp_dir and self._tmp_dir.exists():
            shutil.rmtree(self._tmp_dir, ignore_errors=True)
        self._tmp_dir = None
