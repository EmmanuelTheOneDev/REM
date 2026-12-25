from __future__ import annotations

import time
from typing import Callable

import psutil

from . import store
from .classifier import classify
from .config import load_config
from .context import extract


try:
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    def _foreground_window() -> int:
        return int(_user32.GetForegroundWindow())

    def _window_title(hwnd: int) -> str:
        length = _user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    def _window_pid(hwnd: int) -> int:
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    def _idle_seconds() -> float:
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not _user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        millis = _kernel32.GetTickCount() - lii.dwTime
        return max(0.0, millis / 1000.0)

    WINDOWS = True
except Exception:  # pragma: no cover - non-Windows fallback
    WINDOWS = False

    def _foreground_window() -> int:
        return 0

    def _window_title(hwnd: int) -> str:
        return ""

    def _window_pid(hwnd: int) -> int:
        return 0

    def _idle_seconds() -> float:
        return 0.0


def current_activity() -> tuple[str, str]:
    """Return (app_name, window_title) for the foreground window."""
    if not WINDOWS:
        return ("unknown", "")
    hwnd = _foreground_window()
    if not hwnd:
        return ("unknown", "")
    title = _window_title(hwnd)
    pid = _window_pid(hwnd)
    app_name = "unknown"
    if pid:
        try:
            app_name = psutil.Process(pid).name()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            app_name = "unknown"
    return (app_name, title)


class ActivityTracker:
    """Samples the foreground window and persists activity sessions."""

    def __init__(self, on_event: Callable[[str], None] | None = None) -> None:
        self.config = load_config()
        self.poll_seconds = max(1, int(self.config.get("poll_seconds", 5)))
        self.idle_seconds = max(10, int(self.config.get("idle_seconds", 120)))
        self.rules = self.config.get("rules", [])
        self.on_event = on_event
        self.paused = False
        self._running = False
        self._active_session: int | None = None
        self._active_key: tuple[str, str, str] | None = None

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self._log("tracking paused" if paused else "tracking resumed")

    def start(self) -> None:
        store.init_db()
        store.close_stale_sessions()
        self._running = True
        while self._running:
            try:
                self._sample()
            except Exception as exc:  # keep the tracker alive
                self._log(f"tracker error: {exc}")
            time.sleep(self.poll_seconds)

    def stop(self) -> None:
        self._running = False
        self._end_session(time.time())

    def _sample(self) -> None:
        now = time.time()
        if self.paused:
            self._end_session(now)
            return

        idle = _idle_seconds()
        if idle >= self.idle_seconds:
            self._end_session(now)
            return

        app_name, title = current_activity()
        if not app_name or (app_name.lower() == "explorer" and not title):
            self._end_session(now)
            return
        if title.startswith("REM - Daily Review"):
            # Don't record our own report window as user activity.
            self._end_session(now)
            return

        info = classify(app_name, title, self.rules)
        ctx = extract(app_name, title, self.rules)
        key = (app_name, title, info["activity_type"])
        if self._active_session is None or key != self._active_key:
            self._end_session(now)
            self._active_session = store.open_session(
                now,
                app_name,
                title,
                info["activity_type"],
                info["category_label"],
                subject=ctx["subject"],
                detail=ctx["detail"],
            )
            self._active_key = key
            self._log(f"activity: {info['category_label']} - {ctx['subject']} [{ctx['app']}]")

        if self._active_session is not None:
            store.touch_session(self._active_session, now)

    def _end_session(self, now: float) -> None:
        if self._active_session is not None:
            store.close_session(self._active_session, now)
            self._active_session = None
            self._active_key = None

    def _log(self, message: str) -> None:
        if self.on_event:
            self.on_event(message)
