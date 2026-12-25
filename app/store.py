from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from .config import ROOT

DB_PATH = ROOT / "data" / "rem.db"


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                day TEXT NOT NULL,
                start_ts REAL NOT NULL,
                end_ts REAL,
                duration_seconds INTEGER DEFAULT 0,
                app_name TEXT NOT NULL,
                window_title TEXT NOT NULL,
                activity_type TEXT NOT NULL,
                category_label TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'automatic',
                last_seen_ts REAL,
                subject TEXT,
                detail TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_day ON sessions(day);
            CREATE INDEX IF NOT EXISTS idx_sessions_start ON sessions(start_ts);

            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                day TEXT NOT NULL,
                created_ts REAL NOT NULL,
                note TEXT NOT NULL,
                activity_type TEXT,
                done INTEGER DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_notes_day ON notes(day);

            CREATE TABLE IF NOT EXISTS daily_summaries (
                day TEXT PRIMARY KEY,
                generated_ts REAL NOT NULL,
                model TEXT,
                input_hash TEXT,
                summary_json TEXT NOT NULL
            );
            """
        )
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)")}
        if "last_seen_ts" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN last_seen_ts REAL")
        if "subject" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN subject TEXT")
        if "detail" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN detail TEXT")


def open_session(
    start_ts: float,
    app_name: str,
    window_title: str,
    activity_type: str,
    category_label: str,
    source: str = "automatic",
    subject: str = "",
    detail: str = "",
) -> int:
    day = datetime.fromtimestamp(start_ts).date().isoformat()
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO sessions
               (day, start_ts, end_ts, duration_seconds, app_name, window_title, activity_type, category_label, source, last_seen_ts, subject, detail)
               VALUES (?, ?, NULL, 0, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (day, start_ts, app_name, window_title, activity_type, category_label, source, start_ts, subject, detail),
        )
        return int(cur.lastrowid)


def touch_session(session_id: int, ts: float) -> None:
    """Heartbeat so a crash never inflates an open session."""
    with db() as conn:
        conn.execute("UPDATE sessions SET last_seen_ts = ? WHERE id = ?", (ts, session_id))


def close_session(session_id: int, end_ts: float) -> None:
    with db() as conn:
        row = conn.execute("SELECT start_ts FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            return
        duration = max(0, int(end_ts - float(row["start_ts"])))
        conn.execute(
            "UPDATE sessions SET end_ts = ?, duration_seconds = ?, last_seen_ts = ? WHERE id = ?",
            (end_ts, duration, end_ts, session_id),
        )


def close_stale_sessions() -> None:
    """Close sessions left open by a crash, using the last heartbeat as the end."""
    with db() as conn:
        conn.execute(
            """UPDATE sessions
               SET end_ts = COALESCE(last_seen_ts, start_ts),
                   duration_seconds = CAST(MAX(0, COALESCE(last_seen_ts, start_ts) - start_ts) AS INTEGER)
               WHERE end_ts IS NULL"""
        )


def add_note(note: str, activity_type: str | None = None, day: str | None = None) -> int:
    now = time.time()
    day = day or datetime.fromtimestamp(now).date().isoformat()
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO notes (day, created_ts, note, activity_type, done) VALUES (?, ?, ?, ?, 0)",
            (day, now, note.strip(), activity_type),
        )
        return int(cur.lastrowid)


def toggle_note(note_id: int) -> None:
    with db() as conn:
        conn.execute("UPDATE notes SET done = CASE done WHEN 1 THEN 0 ELSE 1 END WHERE id = ?", (note_id,))


def get_sessions_for_day(day: str) -> list[dict]:
    with db() as conn:
        rows = conn.execute(
            """SELECT id, day, start_ts, end_ts, app_name, window_title, activity_type,
                      category_label, source, subject, detail,
                      CASE WHEN end_ts IS NULL AND last_seen_ts IS NOT NULL
                           THEN CAST(MAX(0, last_seen_ts - start_ts) AS INTEGER)
                           ELSE duration_seconds END AS duration_seconds
               FROM sessions WHERE day = ? ORDER BY start_ts""",
            (day,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_notes_for_day(day: str) -> list[dict]:
    with db() as conn:
        rows = conn.execute("SELECT * FROM notes WHERE day = ? ORDER BY created_ts", (day,)).fetchall()
    return [dict(r) for r in rows]


def aggregate_by_type(sessions: list[dict]) -> list[dict]:
    totals: dict[str, int] = {}
    labels: dict[str, str] = {}
    for s in sessions:
        key = s["activity_type"] or "other"
        totals[key] = totals.get(key, 0) + int(s["duration_seconds"] or 0)
        labels[key] = labels.get(key, s["category_label"] or key.title())
    return [
        {"type": k, "label": labels[k], "seconds": v}
        for k, v in sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    ]


def aggregate_by_subject(sessions: list[dict], limit: int | None = None) -> list[dict]:
    """Group time by what the user was doing (project, book, meeting, page...)."""
    entries: dict[str, dict] = {}
    for s in sessions:
        subject = (s.get("subject") or "").strip() or (s.get("window_title") or "").strip() or (s.get("app_name") or "Other")
        key = subject.lower()
        e = entries.setdefault(
            key,
            {"subject": subject, "seconds": 0, "type_seconds": {}, "app_seconds": {}, "labels": {}},
        )
        secs = int(s.get("duration_seconds") or 0)
        e["seconds"] += secs
        t = s.get("activity_type") or "other"
        e["type_seconds"][t] = e["type_seconds"].get(t, 0) + secs
        e["labels"].setdefault(t, s.get("category_label") or t.title())
        a = s.get("app_name") or "unknown"
        e["app_seconds"][a] = e["app_seconds"].get(a, 0) + secs

    out = []
    for e in entries.values():
        t = max(e["type_seconds"], key=e["type_seconds"].get) if e["type_seconds"] else "other"
        a = max(e["app_seconds"], key=e["app_seconds"].get) if e["app_seconds"] else "unknown"
        out.append(
            {
                "subject": e["subject"][:120],
                "seconds": e["seconds"],
                "type": t,
                "label": e["labels"].get(t, t.title()),
                "app": a,
            }
        )
    out.sort(key=lambda x: x["seconds"], reverse=True)
    return out[:limit] if limit else out


def available_days() -> list[str]:
    with db() as conn:
        rows = conn.execute(
            "SELECT DISTINCT day FROM sessions UNION SELECT DISTINCT day FROM notes ORDER BY day DESC"
        ).fetchall()
    return [r["day"] for r in rows]


def get_summary(day: str) -> dict | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM daily_summaries WHERE day = ?", (day,)).fetchone()
    return dict(row) if row else None


def upsert_summary(day: str, generated_ts: float, model: str, input_hash: str, summary_json: str) -> None:
    with db() as conn:
        conn.execute(
            """INSERT INTO daily_summaries (day, generated_ts, model, input_hash, summary_json)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(day) DO UPDATE SET
                 generated_ts=excluded.generated_ts,
                 model=excluded.model,
                 input_hash=excluded.input_hash,
                 summary_json=excluded.summary_json""",
            (day, generated_ts, model, input_hash, summary_json),
        )
