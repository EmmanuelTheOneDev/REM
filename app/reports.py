from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from . import context, store


def _hms(seconds: int) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, _ = divmod(rem, 60)
    if h:
        return f"{h}h {m}m"
    if m:
        return f"{m}m"
    return f"{seconds}s"


def _clock(ts: float) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%H:%M")
    except (TypeError, ValueError, OSError):
        return ""


def _day_label(day: str) -> str:
    try:
        return date.fromisoformat(day).strftime("%A, %B %d")
    except ValueError:
        return day


def _effective_end(s: dict) -> float:
    if s.get("end_ts"):
        return float(s["end_ts"])
    return float(s["start_ts"]) + int(s.get("duration_seconds") or 0)


def _span(sessions: list[dict]) -> dict[str, Any]:
    if not sessions:
        return {"label": "", "seconds": 0, "away_seconds": 0, "away_label": "0m"}
    first = float(sessions[0]["start_ts"])
    last = max(_effective_end(s) for s in sessions)
    span = max(0, int(last - first))
    total = sum(int(s.get("duration_seconds") or 0) for s in sessions)
    away = max(0, span - total)
    return {
        "label": f"{_clock(first)} - {_clock(last)}",
        "seconds": span,
        "away_seconds": away,
        "away_label": _hms(away),
    }


def _decorate(by_type: list[dict], by_subject: list[dict], total: int) -> None:
    for item in by_type:
        item["duration"] = _hms(item["seconds"])
        item["percent"] = round(item["seconds"] / total * 100) if total else 0
    for item in by_subject:
        item["app_label"] = context.friendly_app_name(item["app"])
        item["duration"] = _hms(item["seconds"])
        item["percent"] = round(item["seconds"] / total * 100) if total else 0


def _narrative(by_type: list[dict], by_subject: list[dict], total: int, span: dict) -> str:
    if total <= 0:
        return "Nothing recorded for this day yet. As you work, REM fills this in."
    sentences = []
    top = by_type[0]
    pct = round(top["seconds"] / total * 100)
    lead = f"Most of your day went to {top['label'].lower()} ({_hms(top['seconds'])}, {pct}%)"
    if by_subject and by_subject[0]["type"] == top["type"]:
        lead += f", mostly on \u201c{by_subject[0]['subject']}\u201d"
    sentences.append(lead + ".")
    rest = by_type[1:3]
    if rest:
        sentences.append(
            "After that: "
            + " and ".join(f"{t['label'].lower()} ({_hms(t['seconds'])})" for t in rest)
            + "."
        )
    if span.get("away_seconds", 0) > 600:
        sentences.append(f"You were away or idle for about {span['away_label']}.")
    return " ".join(sentences)


def _app_breakdown(sessions: list[dict], limit: int = 5) -> list[dict[str, Any]]:
    totals: dict[str, int] = {}
    subjects: dict[str, dict[str, int]] = {}
    for s in sessions:
        app = s.get("app_name") or "unknown"
        secs = int(s.get("duration_seconds") or 0)
        totals[app] = totals.get(app, 0) + secs
        subj = (s.get("subject") or "").strip()
        if subj:
            subjects.setdefault(app, {})
            subjects[app][subj] = subjects[app].get(subj, 0) + secs
    out = []
    for app, secs in sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:limit]:
        top = sorted(subjects.get(app, {}).items(), key=lambda kv: kv[1], reverse=True)[:2]
        out.append(
            {
                "app": app,
                "app_label": context.friendly_app_name(app),
                "seconds": secs,
                "duration": _hms(secs),
                "subjects": [subject for subject, _ in top],
            }
        )
    return out


def _timeline(sessions: list[dict], gap_seconds: int = 300) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for s in sessions:
        start = float(s["start_ts"])
        end = _effective_end(s)
        subject = (
            (s.get("subject") or "").strip()
            or (s.get("window_title") or "").strip()
            or (s.get("app_name") or "Other")
        )
        app = s.get("app_name") or "unknown"
        secs = int(s.get("duration_seconds") or 0)
        last = blocks[-1] if blocks else None
        if last and last["subject"].lower() == subject.lower() and start - last["end"] <= gap_seconds:
            last["end"] = max(last["end"], end)
            last["seconds"] += secs
            last["apps"].add(app)
        else:
            blocks.append(
                {
                    "subject": subject,
                    "start": start,
                    "end": end,
                    "seconds": secs,
                    "type": s.get("activity_type") or "other",
                    "label": s.get("category_label") or "",
                    "apps": {app},
                }
            )
    out = []
    for b in blocks:
        out.append(
            {
                "subject": b["subject"],
                "range": f"{_clock(b['start'])} - {_clock(b['end'])}",
                "seconds": b["seconds"],
                "duration": _hms(b["seconds"]),
                "type": b["type"],
                "label": b["label"],
                "apps": ", ".join(context.friendly_app_name(a) for a in sorted(b["apps"])),
            }
        )
    return out


def _threads(sessions: list[dict], limit: int = 5) -> list[dict[str, Any]]:
    latest: dict[str, dict] = {}
    for s in sessions:
        subject = (
            (s.get("subject") or "").strip()
            or (s.get("window_title") or "").strip()
            or (s.get("app_name") or "Other")
        )
        latest[subject] = s
    ordered = sorted(latest.items(), key=lambda kv: _effective_end(kv[1]), reverse=True)
    out = []
    for subject, s in ordered[:limit]:
        out.append(
            {
                "subject": subject,
                "app_label": context.friendly_app_name(s.get("app_name") or ""),
                "type": s.get("activity_type") or "other",
                "label": s.get("category_label") or "",
                "at": _clock(_effective_end(s)),
            }
        )
    return out


def daily_report(day: str | None = None) -> dict[str, Any]:
    day = day or date.today().isoformat()
    sessions = store.get_sessions_for_day(day)
    notes = store.get_notes_for_day(day)
    by_type = store.aggregate_by_type(sessions)
    subjects = store.aggregate_by_subject(sessions)
    total = sum(int(s.get("duration_seconds") or 0) for s in sessions)
    span = _span(sessions)
    _decorate(by_type, subjects, total)
    return {
        "day": day,
        "day_label": _day_label(day),
        "total_seconds": total,
        "total_label": _hms(total),
        "session_count": len(sessions),
        "by_type": by_type,
        "by_subject": subjects[:12],
        "subject_count": len(subjects),
        "top_apps": _app_breakdown(sessions),
        "timeline": _timeline(sessions),
        "span": span,
        "narrative": _narrative(by_type, subjects, total, span),
        "notes": notes,
    }


def morning_briefing(day: str | None = None) -> dict[str, Any]:
    """Summarize the previous day and surface unfinished threads to resume."""
    day = day or date.today().isoformat()
    prev = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    sessions = store.get_sessions_for_day(prev)
    notes = store.get_notes_for_day(prev)
    by_type = store.aggregate_by_type(sessions)
    subjects = store.aggregate_by_subject(sessions)
    total = sum(int(s.get("duration_seconds") or 0) for s in sessions)
    span = _span(sessions)
    _decorate(by_type, subjects, total)

    open_notes = [n for n in notes if not n.get("done")]
    threads = _threads(sessions)

    if total > 0:
        narrative = f"Yesterday you recorded {_hms(total)} across {len(subjects)} activities"
        if subjects:
            narrative += f", mostly \u201c{subjects[0]['subject']}\u201d ({subjects[0]['duration']})"
        narrative += "."
        if threads:
            narrative += f" You left off at {threads[0]['at']} on \u201c{threads[0]['subject']}\u201d in {threads[0]['app_label']}."
    else:
        narrative = "No activity was recorded yesterday, so there is nothing to resume."

    return {
        "day": day,
        "previous_day": prev,
        "previous_day_label": _day_label(prev),
        "previous_total_label": _hms(total),
        "previous_activity_count": len(subjects),
        "previous_span_label": span["label"],
        "previous_by_type": by_type,
        "previous_by_subject": subjects[:5],
        "open_notes": open_notes,
        "resume_threads": threads,
        "narrative": narrative,
    }


def format_daily_text(report: dict[str, Any]) -> str:
    lines = [f"Your day: {report['total_label']} recorded"]
    for item in report["by_subject"][:3]:
        lines.append(f"- {item['subject']} ({item['label'].lower()}): {item['duration']}")
    if report["notes"]:
        lines.append(f"{len(report['notes'])} note(s) captured")
    return "\n".join(lines)


def format_morning_text(brief: dict[str, Any]) -> str:
    lines = [f"Yesterday: {brief['previous_total_label']} recorded"]
    if brief["previous_by_subject"]:
        top = brief["previous_by_subject"][0]
        lines.append(f"Mostly: {top['subject']} ({top['duration']})")
    if brief["resume_threads"]:
        t = brief["resume_threads"][0]
        lines.append(f"Left off: {t['subject']} in {t['app_label']} at {t['at']}")
    if brief["open_notes"]:
        lines.append(f"{len(brief['open_notes'])} unfinished note(s) waiting")
    return "\n".join(lines)
