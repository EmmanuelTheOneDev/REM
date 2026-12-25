from __future__ import annotations

import json
import threading
from typing import Any

from .config import ROOT

STATE_PATH = ROOT / "data" / "state.json"
_lock = threading.Lock()


def _read() -> dict[str, Any]:
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def load_state() -> dict[str, Any]:
    with _lock:
        return _read()


def save_state(updates: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        current = _read()
        current.update(updates)
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps(current, indent=2), encoding="utf-8")
        return current
