from __future__ import annotations

import socket
import time


def wait_for_server(host: str, port: int, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.5)
            if sock.connect_ex((host, port)) == 0:
                return True
        time.sleep(0.25)
    return False


def open_window(
    url: str,
    title: str = "REM - Daily Review",
    width: int = 1200,
    height: int = 860,
) -> bool:
    """Open the dashboard in a native Windows window. Returns False if unavailable."""
    try:
        import webview
    except Exception:
        return False
    webview.create_window(title, url, width=width, height=height, background_color="#0f1115")
    webview.start()
    return True
