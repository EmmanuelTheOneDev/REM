from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = {
    "poll_seconds": 5,
    "idle_seconds": 120,
    "end_of_day_report": "18:30",
    "morning_briefing": "08:00",
    "morning_catch_up_after": "07:00",
    "open_window_on_report": True,
    "server": {"host": "127.0.0.1", "port": 8787},
    "ai": {
        "enabled": False,
        "provider": "opencode",
        "command": "opencode",
        "model": "opencode-go/kimi-k3.2-flash",
        "auto_generate": False,
        "auto_generate_morning": True,
        "timeout_seconds": 120,
    },
    "rules": [],
}


def load_config() -> dict[str, Any]:
    path = ROOT / "config.json"
    if not path.exists():
        return DEFAULT_CONFIG.copy()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return DEFAULT_CONFIG.copy()
    merged = DEFAULT_CONFIG.copy()
    merged.update(data)
    return merged
