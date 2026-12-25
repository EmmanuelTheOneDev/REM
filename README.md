# REM — Daily Activity Recorder & Review

REM is a local-first Windows desktop app that records what you do on your PC, organizes it into meaningful activities (projects, meetings, reading, and more), and gives you:

- an **end-of-day review** at **22:00**, and
- a **morning “where I left off” briefing** at **08:00** — or immediately when you open your laptop after **07:00**.

It runs in the system tray, starts automatically with Windows, and shows your report in a native app window (no browser).

Activity tracking and storage are local. An optional AI recap (off by default for new installs; enabled in the included `config.json`) can send that day's activity titles/notes to your configured OpenCode model.

## What it records

- Active application and window title, with durations
- Idle/away time
- What you were doing inside each app: project, file, book, web page, meeting, folder (inferred from window titles)
- Activities grouped into clear categories (project work, meetings, reading, browsing, writing, communication…)
- Manual activity notes/tags you add from the app

> Browser history, keystrokes, screenshots, and file contents are **not** recorded by default. These are privacy-sensitive and can be added later if you explicitly opt in.

## Daily flow

1. REM starts at login and tracks quietly in the background (tray icon).
2. At **22:00** you get an end-of-day review: totals by activity, top apps, timeline, and notes.
3. At **08:00** (or the first time you start your PC after **07:00**) you get a morning briefing: yesterday’s summary, where you left off, and unfinished notes.
4. Anytime: open the REM window from the tray icon or the desktop shortcut.

## Setup

Requirements: Windows 10/11 and Python 3.10+.

```powershell
cd C:\Users\HP\Desktop\Projects\REM
python -m pip install -r requirements.txt
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

The installer adds:

- `REM.lnk` in your **Startup** folder → REM starts automatically at login (hidden, tray only)
- `REM.lnk` on your **Desktop** → opens the REM app window

To remove the shortcuts and auto-start:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall.ps1
```

## Running manually

```powershell
python -m app.main --show        # app window (starts tracking if not already running)
python -m app.main               # background service only (tray)
python -m app.main --report-now  # show the end-of-day review now
python -m app.main --morning-now # show the morning briefing now
```

## Configuration

Edit `config.json`:

| Key | Meaning | Default |
|-----|---------|---------|
| `poll_seconds` | How often the active window is sampled | `5` |
| `idle_seconds` | Idle threshold before tracking pauses | `120` |
| `end_of_day_report` | Time of the daily review | `22:00` |
| `morning_briefing` | Time of the morning briefing | `08:00` |
| `morning_catch_up_after` | Show the briefing on startup after this time | `07:00` |
| `open_window_on_report` | Open the report window when a report fires | `true` |
| `ai.enabled` | Enable the AI day recap (uses OpenCode CLI) | `true` |
| `ai.command` | OpenCode CLI command/path | `opencode` |
| `ai.model` | Model used for recaps (e.g. an `opencode-go/*` model) | `opencode-go/kimi-k3.2-flash` |
| `ai.auto_generate` | Auto-generate recap at end-of-day (otherwise click “Generate recap”) | `false` |
| `ai.auto_generate_morning` | Prepare yesterday's AI recap every morning (retries while REM runs) | `true` |
| `ai.timeout_seconds` | Max time to wait for a recap | `120` |
| `rules` | Ordered pattern rules used to classify activities | see file |

### AI recap (OpenCode)

REM can generate a detailed daily recap (what you did, people you spoke to, research/reading, likely unfinished tasks, suggested next steps) using your OpenCode model.

- The CLI must be installed and connected (`opencode auth list` should show OpenCode). Test with:
  ```powershell
  opencode run --model opencode-go/kimi-k3.2-flash "Reply with exactly: OK"
  ```
- Switch/test models any time: `opencode models` (list) or `opencode run --model opencode-go/<model-id> "..."` (one-off). In the TUI use `/models`.
- The recap for the current day is generated on demand (`ai.auto_generate: false`) and cached locally in `data/rem.db`.
- Every morning (after `morning_catch_up_after`, i.e. 07:00), REM also prepares **yesterday's** AI recap when `ai.auto_generate_morning: true`. If the PC is offline or the CLI fails, it retries automatically every 15 minutes while REM is running until the recap is ready and up to date.
- REM looks for the CLI on your PATH and in the usual Windows npm install locations (`%APPDATA%\npm\opencode.cmd`), and passes the prompt via a temporary file so long days never hit Windows command-line limits.
- Privacy note: the recap prompt contains your day’s activity (window titles/notes). If you use a hosted model (e.g. OpenCode Go), that data is sent to that provider. Set `ai.enabled: false` to keep everything fully local.

## Architecture

- `app/tracker.py` — Windows foreground-window sampler, idle detection, heartbeats
- `app/store.py` — SQLite persistence and aggregation queries
- `app/classifier.py` — maps window/app titles to activity types
- `app/context.py` — extracts what you were doing inside an app (project, file, book, page, meeting)
- `app/reports.py` — daily report and morning resume generation
- `app/summarizer.py` — AI day recap via the OpenCode CLI, with local SQLite caching
- `app/state.py` — persisted state (reports already shown, pause flag)
- `app/notifier.py` — Windows toast notifications
- `app/tray.py` — system tray icon and menu
- `app/window.py` — native app window (WebView2 via pywebview)
- `app/server.py` — local FastAPI UI/API backing the window
- `app/main.py` — orchestration: single instance, tracker, server, report checks, tray, window
- `scripts/install.ps1` / `scripts/uninstall.ps1` — shortcuts and auto-start

## Data

All data is stored in `data/rem.db` (SQLite) and `data/state.json` (including cached AI recaps in `daily_summaries`). Logs are in `data/rem.log`. Delete them at any time to reset.

## Privacy

REM records window titles and app names so it can describe your activity. Avoid putting sensitive information in window titles. All tracking and storage stay on your PC; only the optional AI recap sends activity text to the configured OpenCode model.
