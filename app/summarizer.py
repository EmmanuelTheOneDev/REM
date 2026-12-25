from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

from . import reports, store
from .config import load_config

PROMPT_VERSION = "rem-summary-v1"

SCHEMA_HINT = """
Return ONLY valid JSON (no markdown, no commentary) with this shape:
{
  "headline": "one-line summary of the day",
  "narrative": "2-5 sentence detailed, friendly but factual recap of the day",
  "what_you_did": ["concrete thing done", "..."],
  "people_you_spoke_to": [{"name": "person or group name if evident", "context": "meeting/chat context", "evidence": "window/app evidence"}],
  "research_and_reading": ["topic/page/book researched or read"],
  "likely_unfinished": ["task/thread that looks unfinished and why"],
  "suggested_next_steps": ["practical next step for tomorrow"]
}
Rules:
- Base everything ONLY on the provided activity data. Do not guess.
- If something is not supported by evidence, use an empty list [] or "Unknown from recorded activity."
- For people, only include names/people that clearly appear in titles/notes; otherwise return [].
- "likely_unfinished" should be cautious and evidence-based (open notes, last active threads, abrupt context switches).
- Keep items short and specific.
""".strip()


def _candidate_commands(config: dict[str, Any]) -> list[str]:
    ai = config.get("ai", {}) or {}
    raw = str(ai.get("command") or "opencode").strip() or "opencode"
    candidates: list[str] = []

    def add(value: str | None) -> None:
        if not value:
            return
        # keep order, avoid duplicates (case-insensitive on Windows)
        key = value.lower() if os.name == "nt" else value
        if key not in seen:
            seen.add(key)
            candidates.append(value)

    seen: set[str] = set()

    # Explicit path/config value first.
    add(raw)
    # Resolve from PATH (works when npm bin is on PATH).
    add(shutil.which(raw))
    if os.name == "nt" and not raw.lower().endswith((".cmd", ".exe", ".bat")):
        add(shutil.which(raw + ".cmd"))
        add(shutil.which(raw + ".exe"))

    # Common Windows npm/global install locations (tray/startup may have a reduced PATH).
    if os.name == "nt":
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        localappdata = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        for base in [appdata, localappdata]:
            add(str(Path(base) / "npm" / "opencode.cmd"))
            add(str(Path(base) / "npm" / "opencode.exe"))
        # Native install locations
        add(str(Path.home() / ".local" / "bin" / "opencode.exe"))
        add(str(Path.home() / ".opencode" / "bin" / "opencode.exe"))

    # Also try plain names as last resort (lets subprocess search PATH itself).
    add("opencode.cmd")
    add("opencode")
    return candidates


def _command(config: dict[str, Any]) -> str:
    # Back-compat name; returns the best candidate.
    for candidate in _candidate_commands(config):
        p = Path(candidate)
        if p.is_file() or shutil.which(candidate):
            return candidate
    candidates = _candidate_commands(config)
    return candidates[0] if candidates else "opencode"


def _model(config: dict[str, Any]) -> str:
    ai = config.get("ai", {}) or {}
    return str(ai.get("model") or "opencode-go/kimi-k3.2-flash").strip()


def build_payload(day: str) -> dict[str, Any]:
    report = reports.daily_report(day)
    sessions = store.get_sessions_for_day(day)
    # Compact session view for the prompt (avoid huge/noisy payloads).
    compact_sessions: list[dict[str, Any]] = []
    for s in sessions:
        compact_sessions.append(
            {
                "start": _clock(s.get("start_ts")),
                "end": _clock(s.get("end_ts") or s.get("last_seen_ts") or s.get("start_ts")),
                "minutes": round(int(s.get("duration_seconds") or 0) / 60, 1),
                "app": s.get("app_name"),
                "title": (s.get("window_title") or "")[:160],
                "subject": (s.get("subject") or "")[:160],
                "detail": (s.get("detail") or "")[:120],
                "type": s.get("activity_type"),
                "label": s.get("category_label"),
            }
        )
    # Limit to keep prompt reasonable; prioritize longest/most recent by including all but trimmed fields.
    # If very large, keep first 120 and last 120.
    if len(compact_sessions) > 240:
        compact_sessions = compact_sessions[:120] + [{"note": f"... {len(compact_sessions)-240} middle sessions omitted ..."}] + compact_sessions[-120:]

    return {
        "day": report.get("day"),
        "day_label": report.get("day_label"),
        "total_tracked": report.get("total_label"),
        "span": (report.get("span") or {}).get("label"),
        "narrative_hint": report.get("narrative"),
        "by_type": report.get("by_type", [])[:8],
        "top_activities": report.get("by_subject", [])[:12],
        "top_apps": report.get("top_apps", [])[:8],
        "resume_threads": (reports.morning_briefing(day).get("resume_threads") or [])[:8],
        "open_notes": [n.get("note") for n in (report.get("notes") or []) if not n.get("done")][:20],
        "all_notes": [{"note": n.get("note"), "done": bool(n.get("done")), "type": n.get("activity_type")} for n in (report.get("notes") or [])][:30],
        "sessions": compact_sessions,
    }


def _clock(ts: Any) -> str:
    try:
        import datetime as _dt

        return _dt.datetime.fromtimestamp(float(ts)).strftime("%H:%M")
    except Exception:
        return ""


def _hash_payload(payload: dict[str, Any], model: str) -> str:
    raw = json.dumps({"v": PROMPT_VERSION, "model": model, "payload": payload}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _extract_text(stdout: str) -> str:
    # opencode --format json emits JSON lines; collect text parts.
    parts: list[str] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict) and obj.get("type") == "text":
            part = obj.get("part") or {}
            text = part.get("text")
            if isinstance(text, str):
                parts.append(text)
    if parts:
        return "".join(parts).strip()
    # Fallback: maybe plain text output
    return stdout.strip()


def _parse_summary(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    # Strip markdown fences if model wrapped them.
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        # remove possible language tag
        lines = cleaned.splitlines()
        if lines and lines[0].strip().lower() in {"json", ""}:
            lines = lines[1:]
        cleaned = "\n".join(lines).strip()
    # Try direct parse, then try to locate JSON object.
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        obj = json.loads(cleaned[start : end + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError("Model did not return valid JSON summary")


def _normalize(summary: dict[str, Any]) -> dict[str, Any]:
    def _list(v: Any) -> list:
        return v if isinstance(v, list) else ([] if v in (None, "", "Unknown") else [str(v)])

    def _people(v: Any) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        if not isinstance(v, list):
            return out
        for item in v:
            if isinstance(item, dict):
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                out.append(
                    {
                        "name": name,
                        "context": str(item.get("context") or "").strip(),
                        "evidence": str(item.get("evidence") or "").strip(),
                    }
                )
            elif isinstance(item, str) and item.strip():
                out.append({"name": item.strip(), "context": "", "evidence": ""})
        return out

    return {
        "headline": str(summary.get("headline") or "Daily recap").strip(),
        "narrative": str(summary.get("narrative") or "").strip(),
        "what_you_did": [str(x).strip() for x in _list(summary.get("what_you_did")) if str(x).strip()],
        "people_you_spoke_to": _people(summary.get("people_you_spoke_to")),
        "research_and_reading": [str(x).strip() for x in _list(summary.get("research_and_reading")) if str(x).strip()],
        "likely_unfinished": [str(x).strip() for x in _list(summary.get("likely_unfinished")) if str(x).strip()],
        "suggested_next_steps": [str(x).strip() for x in _list(summary.get("suggested_next_steps")) if str(x).strip()],
    }


def _run_opencode(cmd: str, model: str, prompt: str, timeout: int) -> subprocess.CompletedProcess[str]:
    """Run the OpenCode CLI, hiding any Windows console window and avoiding command-line length limits."""
    env = os.environ.copy()
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            npm_bin = str(Path(appdata) / "npm")
            if npm_bin.lower() not in env.get("PATH", "").lower():
                env["PATH"] = npm_bin + os.pathsep + env.get("PATH", "")

    kwargs: dict[str, Any] = {"env": env}
    if os.name == "nt":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0  # SW_HIDE
        kwargs["startupinfo"] = startupinfo
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    # Write the (potentially large) prompt to a temp file and attach it with --file.
    # Windows command lines are limited to ~8K chars, and cmd.exe /c mangles quotes in JSON.
    import tempfile

    fd, prompt_path = tempfile.mkstemp(prefix="rem-prompt-", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(prompt)
        args = [
            cmd,
            "run",
            "--model", model,
            "--format", "json",
            "--archived",
            "--file", prompt_path,
            "Follow the instructions in the attached file and return only the requested JSON.",
        ]
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
            **kwargs,
        )
    finally:
        try:
            os.remove(prompt_path)
        except OSError:
            pass


def generate_summary(day: str | None = None, force: bool = False) -> dict[str, Any]:
    config = load_config()
    ai = config.get("ai", {}) or {}
    if not ai.get("enabled", False):
        return {"ok": False, "error": "AI summary is disabled in config (ai.enabled).", "day": day}

    day = day or date.today().isoformat()
    model = _model(config)
    payload = build_payload(day)
    input_hash = _hash_payload(payload, model)

    if not force:
        cached = store.get_summary(day)
        if cached and cached.get("input_hash") == input_hash:
            try:
                summary = _normalize(json.loads(cached["summary_json"]))
                return {
                    "ok": True,
                    "day": day,
                    "model": cached.get("model") or model,
                    "generated_at": cached.get("generated_ts"),
                    "cached": True,
                    "summary": summary,
                }
            except Exception:
                pass

    # Don't call model for empty days.
    if not payload.get("sessions") and not payload.get("all_notes"):
        summary = {
            "headline": "No recorded activity",
            "narrative": "There was no recorded activity for this day, so there is nothing to summarize yet.",
            "what_you_did": [],
            "people_you_spoke_to": [],
            "research_and_reading": [],
            "likely_unfinished": [],
            "suggested_next_steps": [],
        }
        store.upsert_summary(day, time.time(), model, input_hash, json.dumps(summary, ensure_ascii=False))
        return {"ok": True, "day": day, "model": model, "generated_at": time.time(), "cached": False, "summary": summary}

    prompt = (
        "You are REM, a local personal activity-review assistant. "
        "Create a detailed end-of-day recap from the activity data below.\n\n"
        + SCHEMA_HINT
        + "\n\nACTIVITY DATA (JSON):\n"
        + json.dumps(payload, ensure_ascii=False)
    )

    timeout = int(ai.get("timeout_seconds") or 120)
    candidates = _candidate_commands(config)
    proc = None
    last_missing = None
    for cmd in candidates:
        try:
            proc = _run_opencode(cmd, model, prompt, timeout)
            break
        except FileNotFoundError as e:
            last_missing = str(e)
            continue
        except OSError as e:
            # e.g. permission/invalid exec; try next candidate
            last_missing = str(e)
            continue
        except subprocess.TimeoutExpired:
            return {"ok": False, "day": day, "error": f"Summary generation timed out after {timeout}s."}

    if proc is None:
        tried = ", ".join(candidates[:5])
        return {
            "ok": False,
            "day": day,
            "error": f"Could not run OpenCode CLI. Tried: {tried}. Install it or set ai.command to its full path. ({last_missing or 'not found'})",
        }

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        err = err[-500:] if len(err) > 500 else err
        return {"ok": False, "day": day, "error": f"OpenCode CLI failed (exit {proc.returncode}). {err}".strip()}

    try:
        text = _extract_text(proc.stdout)
        summary = _normalize(_parse_summary(text))
    except Exception as e:
        return {"ok": False, "day": day, "error": f"Could not parse AI summary: {e}"}

    generated_ts = time.time()
    store.upsert_summary(day, generated_ts, model, input_hash, json.dumps(summary, ensure_ascii=False))
    return {"ok": True, "day": day, "model": model, "generated_at": generated_ts, "cached": False, "summary": summary}


def summary_is_fresh(day: str, config: dict[str, Any] | None = None) -> bool:
    """True when a cached recap exists and matches the current day's evidence/model."""
    cfg = config or load_config()
    cached = store.get_summary(day)
    if not cached or not cached.get("summary_json"):
        return False
    model = _model(cfg)
    if cached.get("model") and cached["model"] != model:
        return False
    try:
        current_hash = _hash_payload(build_payload(day), model)
    except Exception:
        return False
    return cached.get("input_hash") == current_hash


def get_or_status(day: str | None = None) -> dict[str, Any]:
    config = load_config()
    ai = config.get("ai", {}) or {}
    day = day or date.today().isoformat()
    enabled = bool(ai.get("enabled", False))
    cached = store.get_summary(day)
    if cached:
        try:
            summary = _normalize(json.loads(cached["summary_json"]))
            return {
                "ok": True,
                "enabled": enabled,
                "day": day,
                "model": cached.get("model") or _model(config),
                "generated_at": cached.get("generated_ts"),
                "cached": True,
                "summary": summary,
            }
        except Exception:
            pass
    return {
        "ok": True,
        "enabled": enabled,
        "day": day,
        "model": _model(config),
        "generated_at": None,
        "cached": False,
        "summary": None,
        "message": "No AI recap generated for this day yet." if enabled else "AI recap is disabled in config.",
    }
