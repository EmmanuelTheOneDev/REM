from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.requests import Request

from . import reports, store, summarizer
from .config import ROOT, load_config

app = FastAPI(title="REM Dashboard")
templates = Jinja2Templates(directory=str(ROOT / "app" / "web" / "templates"))


def _timefmt(ts: float) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%H:%M")
    except (TypeError, ValueError, OSError):
        return ""


templates.env.filters["timefmt"] = _timefmt

static_dir = ROOT / "app" / "web" / "static"
static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.on_event("startup")
def startup() -> None:
    store.init_db()


@app.get("/", response_class=HTMLResponse)
def index(request: Request, day: str | None = Query(default=None)) -> Any:
    today = date.today()
    day = day or today.isoformat()
    # Recent 7-day picker (today + previous 6)
    recent_days = []
    for i in range(0, 7):
        d = today - timedelta(days=i)
        recent_days.append(
            {
                "iso": d.isoformat(),
                "label": "Today" if i == 0 else ("Yesterday" if i == 1 else d.strftime("%a %d")),
                "weekday": d.strftime("%A"),
            }
        )
    config = load_config()
    ai_cfg = (config.get("ai") or {})
    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "day": day,
            "today": today.isoformat(),
            "recent_days": recent_days,
            "report": reports.daily_report(day),
            "brief": reports.morning_briefing(day),
            "days": store.available_days(),
            "ai_enabled": bool(ai_cfg.get("enabled", False)),
            "ai_model": str(ai_cfg.get("model") or ""),
            "summary": summarizer.get_or_status(day),
        },
    )


@app.get("/api/report")
def api_report(day: str | None = Query(default=None)) -> dict[str, Any]:
    return reports.daily_report(day)


@app.get("/api/morning")
def api_morning(day: str | None = Query(default=None)) -> dict[str, Any]:
    return reports.morning_briefing(day)


@app.get("/api/sessions")
def api_sessions(day: str | None = Query(default=None)) -> dict[str, Any]:
    day = day or date.today().isoformat()
    return {"day": day, "sessions": store.get_sessions_for_day(day)}


@app.get("/api/summary")
def api_summary(day: str | None = Query(default=None)) -> dict[str, Any]:
    return summarizer.get_or_status(day)


@app.post("/api/summary/generate")
async def api_summary_generate(payload: dict[str, Any] | None = None) -> JSONResponse:
    payload = payload or {}
    day = payload.get("day") or date.today().isoformat()
    force = bool(payload.get("force", True))
    result = summarizer.generate_summary(day=day, force=force)
    status = 200 if result.get("ok") else 400
    return JSONResponse(result, status_code=status)


@app.post("/api/notes")
async def api_add_note(payload: dict[str, Any]) -> JSONResponse:
    note = str(payload.get("note", "")).strip()
    if not note:
        raise HTTPException(status_code=400, detail="note is required")
    note_id = store.add_note(note, payload.get("activity_type"), payload.get("day"))
    return JSONResponse({"id": note_id, "note": note}, status_code=201)


@app.post("/api/notes/{note_id}/toggle")
def api_toggle_note(note_id: int) -> dict[str, str]:
    store.toggle_note(note_id)
    return {"status": "ok"}
