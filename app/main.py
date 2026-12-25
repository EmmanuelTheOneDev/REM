from __future__ import annotations

import argparse
import ctypes
import logging
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

from . import notifier, reports, state, store
from .config import ROOT, load_config
from .tracker import ActivityTracker
from .window import open_window, wait_for_server

LOG_PATH = ROOT / "data" / "rem.log"
_mutex_handle = None


def _setup_logging() -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=str(LOG_PATH),
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(process)d %(message)s",
    )


def _acquire_single_instance() -> bool:
    global _mutex_handle
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.CreateMutexW(None, False, "Local\\REM_Activity_Recorder")
    if not handle:
        return True
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return False
    _mutex_handle = handle
    return True


def _parse_hm(value: str, fallback: dtime) -> dtime:
    try:
        h, m = str(value).split(":")[:2]
        return dtime(int(h), int(m))
    except (ValueError, AttributeError):
        return fallback


def _server_address(config: dict) -> tuple[str, int]:
    server = config.get("server", {})
    host = str(server.get("host", "127.0.0.1"))
    if host in {"0.0.0.0", ""}:
        host = "127.0.0.1"
    return host, int(server.get("port", 8787))


def _dashboard_url(config: dict) -> str:
    host, port = _server_address(config)
    return f"http://{host}:{port}"


def _pythonw() -> str:
    exe = sys.executable or "python"
    candidate = Path(exe).with_name("pythonw.exe")
    return str(candidate) if candidate.exists() else exe


def _spawn_viewer() -> None:
    """Open the dashboard window in its own process so it never blocks the tracker."""
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    try:
        subprocess.Popen(
            [_pythonw(), "-m", "app.main", "--viewer"],
            cwd=str(ROOT),
            creationflags=flags,
            close_fds=True,
        )
    except OSError:
        logging.exception("failed to open dashboard window")


def _open_viewer(config: dict) -> None:
    host, port = _server_address(config)
    if wait_for_server(host, port):
        open_window(_dashboard_url(config))
    else:
        logging.warning("REM server not reachable; cannot open window")


_summary_attempts: dict[str, float] = {}
_summary_inflight: set[str] = set()


def _maybe_generate_summary(day: str, config: dict, *, force: bool = False, reason: str = "") -> None:
    """Generate an AI recap in a background thread (best-effort, never blocks UI)."""
    ai = config.get("ai", {}) or {}
    if not ai.get("enabled"):
        return

    now = time.time()
    last = _summary_attempts.get(day, 0.0)
    # Rate-limit automatic retries (manual force still respects a short guard).
    cooldown = 60 if force else 15 * 60
    if now - last < cooldown:
        return
    if day in _summary_inflight:
        return

    _summary_attempts[day] = now
    _summary_inflight.add(day)

    def _run() -> None:
        try:
            from . import summarizer

            result = summarizer.generate_summary(day, force=force)
            if result.get("ok"):
                logging.info("AI summary ready for %s%s", day, f" ({reason})" if reason else "")
            else:
                logging.warning("AI summary not ready for %s: %s", day, result.get("error", "unknown error"))
        except Exception:
            logging.exception("AI summary generation failed for %s", day)
        finally:
            _summary_inflight.discard(day)

    threading.Thread(target=_run, daemon=True, name=f"rem-summary-{day}").start()


def _has_fresh_summary(day: str, config: dict) -> bool:
    try:
        from . import summarizer

        return summarizer.summary_is_fresh(day, config)
    except Exception:
        return False


def _maybe_schedule_morning_summary(config: dict, *, reason: str) -> None:
    """Ensure yesterday's AI recap is ready each morning (retries if offline/failing)."""
    ai = config.get("ai", {}) or {}
    if not ai.get("enabled") or not ai.get("auto_generate_morning", True):
        return
    now = datetime.now()
    morning_at = _parse_hm(config.get("morning_briefing", "08:00"), dtime(8, 0))
    catch_up = _parse_hm(config.get("morning_catch_up_after", "07:00"), dtime(7, 0))
    # Only attempt during the morning window (after catch-up) so we don't generate too early.
    if now.time() < catch_up:
        return
    # Target yesterday (the day the morning briefing is about). Before morning_at on a new day,
    # this still means "yesterday" relative to today.
    target_day = (now.date() - timedelta(days=1)).isoformat()
    if _has_fresh_summary(target_day, config):
        return
    _maybe_generate_summary(target_day, config, force=False, reason=reason)


def show_morning(config: dict, open_window_on_report: bool = True) -> None:
    brief = reports.morning_briefing()
    notifier.notify("REM - Good morning", reports.format_morning_text(brief))
    logging.info("morning briefing shown")
    ai = config.get("ai", {}) or {}
    if ai.get("enabled") and ai.get("auto_generate_morning", True):
        # Make yesterday's recap ready in the morning (best-effort; retries happen in report loop).
        prev_day = (datetime.now().date() - timedelta(days=1)).isoformat()
        _maybe_generate_summary(prev_day, config, force=False, reason="morning")
    if open_window_on_report:
        _spawn_viewer()


def show_eod(config: dict, open_window_on_report: bool = True) -> None:
    report = reports.daily_report()
    notifier.notify("REM - End of day review", reports.format_daily_text(report))
    logging.info("end-of-day review shown")
    # Optional: auto-generate AI recap in background (does not block the report).
    ai = config.get("ai", {}) or {}
    if ai.get("enabled") and ai.get("auto_generate"):
        _maybe_generate_summary(report.get("day") or datetime.now().date().isoformat(), config, reason="eod")
    if open_window_on_report:
        _spawn_viewer()


def _check_reports(config: dict, *, startup: bool, open_window_on_report: bool) -> None:
    now = datetime.now()
    today = now.date().isoformat()
    current = now.time()
    st = state.load_state()

    morning_at = _parse_hm(config.get("morning_briefing", "08:00"), dtime(8, 0))
    catch_up = _parse_hm(config.get("morning_catch_up_after", "07:00"), dtime(7, 0))
    eod_at = _parse_hm(config.get("end_of_day_report", "22:00"), dtime(22, 0))

    if st.get("last_morning_shown") != today and current < eod_at:
        due = (startup and current >= catch_up) or (morning_at <= current < dtime(12, 0))
        if due:
            show_morning(config, open_window_on_report=open_window_on_report)
            state.save_state({"last_morning_shown": today})

    if st.get("last_eod_shown") != today and current >= eod_at:
        show_eod(config, open_window_on_report=open_window_on_report)
        state.save_state({"last_eod_shown": today})


def _report_loop(config: dict, open_window_on_report: bool) -> None:
    startup = True
    while True:
        try:
            _check_reports(config, startup=startup, open_window_on_report=open_window_on_report)
            _maybe_schedule_morning_summary(config, reason="morning-auto")
        except Exception:
            logging.exception("report check failed")
        startup = False
        time.sleep(30)


def _run_server(config: dict) -> None:
    import uvicorn

    host, port = _server_address(config)
    uvicorn.run("app.server:app", host=host, port=port, log_level="warning")


def _start_tray(config: dict, tracker: ActivityTracker, stop_event: threading.Event) -> None:
    from .tray import run_tray

    def toggle_pause() -> None:
        paused = not tracker.paused
        tracker.set_paused(paused)
        state.save_state({"paused": paused})

    def quit_app() -> None:
        stop_event.set()
        tracker.stop()
        logging.info("REM stopped")

    try:
        run_tray(
            on_open_dashboard=_spawn_viewer,
            on_morning=lambda: show_morning(config, open_window_on_report=True),
            on_eod=lambda: show_eod(config, open_window_on_report=True),
            on_toggle_pause=toggle_pause,
            is_paused=lambda: tracker.paused,
            on_quit=quit_app,
        )
    except Exception:
        logging.exception("tray icon failed")


def main() -> None:
    # pythonw gives us no console: make sure stray writes don't crash the app.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")

    parser = argparse.ArgumentParser(description="REM daily activity recorder")
    parser.add_argument("--show", action="store_true", help="Open the dashboard window")
    parser.add_argument("--viewer", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--no-tray", action="store_true", help="Run without the tray icon")
    parser.add_argument("--no-tracker", action="store_true", help="Run only the dashboard + reports")
    parser.add_argument("--no-server", action="store_true", help="Run only the tracker + reports")
    parser.add_argument("--report-now", action="store_true", help="Show the daily review immediately and exit")
    parser.add_argument("--morning-now", action="store_true", help="Show the morning briefing immediately and exit")
    args = parser.parse_args()

    _setup_logging()
    config = load_config()
    url = _dashboard_url(config)

    if args.viewer:
        _open_viewer(config)
        return

    is_host = _acquire_single_instance()

    if args.show and not is_host:
        _open_viewer(config)
        return

    if not is_host:
        logging.info("REM is already running")
        return

    store.init_db()

    if args.report_now:
        show_eod(config, open_window_on_report=False)
        return
    if args.morning_now:
        show_morning(config, open_window_on_report=False)
        return

    tracker = ActivityTracker(on_event=lambda msg: logging.info(msg))
    tracker.set_paused(bool(state.load_state().get("paused", False)))

    if not args.no_server:
        threading.Thread(target=_run_server, args=(config,), daemon=True).start()
    if not args.no_tracker:
        threading.Thread(target=tracker.start, daemon=True).start()

    open_on_report = not args.no_server and bool(config.get("open_window_on_report", True))
    threading.Thread(target=_report_loop, args=(config, open_on_report), daemon=True).start()

    stop_event = threading.Event()

    if not args.no_tray:
        threading.Thread(target=_start_tray, args=(config, tracker, stop_event), daemon=True).start()

    logging.info("REM started (dashboard %s)", url)

    if args.show:
        open_window(url)
        logging.info("dashboard window closed")

    try:
        while not stop_event.wait(1):
            pass
    except KeyboardInterrupt:
        tracker.stop()
        logging.info("REM stopped")


if __name__ == "__main__":
    main()
