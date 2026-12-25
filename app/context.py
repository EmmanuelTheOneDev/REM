from __future__ import annotations

import re

from .classifier import classify

DISPLAY_NAMES: dict[str, str] = {
    "code.exe": "Visual Studio Code",
    "code - insiders.exe": "VS Code Insiders",
    "cursor.exe": "Cursor",
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Mozilla Firefox",
    "brave.exe": "Brave",
    "opera.exe": "Opera",
    "vivaldi.exe": "Vivaldi",
    "explorer.exe": "File Explorer",
    "pdfcraft.exe": "PdfCraft",
    "acrobat.exe": "Adobe Acrobat",
    "acrord32.exe": "Adobe Reader",
    "sumatrapdf.exe": "SumatraPDF",
    "foxitpdfreader.exe": "Foxit Reader",
    "foxitreader.exe": "Foxit Reader",
    "calibre.exe": "Calibre",
    "kindle.exe": "Kindle",
    "teams.exe": "Microsoft Teams",
    "ms-teams.exe": "Microsoft Teams",
    "zoom.exe": "Zoom",
    "webex.exe": "Webex",
    "webexmta.exe": "Webex",
    "skype.exe": "Skype",
    "winword.exe": "Microsoft Word",
    "excel.exe": "Microsoft Excel",
    "powerpnt.exe": "PowerPoint",
    "notepad.exe": "Notepad",
    "notepad++.exe": "Notepad++",
    "sublime_text.exe": "Sublime Text",
    "obsidian.exe": "Obsidian",
    "notion.exe": "Notion",
    "onenote.exe": "OneNote",
    "slack.exe": "Slack",
    "discord.exe": "Discord",
    "telegram.exe": "Telegram",
    "whatsapp.exe": "WhatsApp",
    "outlook.exe": "Outlook",
    "windowsterminal.exe": "Windows Terminal",
    "wt.exe": "Windows Terminal",
    "powershell.exe": "Windows PowerShell",
    "cmd.exe": "Command Prompt",
    "idea64.exe": "IntelliJ IDEA",
    "pycharm64.exe": "PyCharm",
    "webstorm64.exe": "WebStorm",
    "goland64.exe": "GoLand",
    "devenv.exe": "Visual Studio",
    "postman.exe": "Postman",
    "spotify.exe": "Spotify",
    "vlc.exe": "VLC",
    "mpv.exe": "mpv",
}

EDITOR_APPS = {
    "code.exe", "code - insiders.exe", "cursor.exe", "devenv.exe",
    "idea64.exe", "pycharm64.exe", "webstorm64.exe", "goland64.exe",
    "sublime_text.exe", "notepad++.exe", "vim.exe", "nvim.exe",
}
BROWSER_APPS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"}
READER_APPS = {
    "pdfcraft.exe", "acrobat.exe", "acrord32.exe", "sumatrapdf.exe",
    "foxitpdfreader.exe", "foxitreader.exe", "calibre.exe", "kindle.exe",
}
MEETING_APPS = {"teams.exe", "ms-teams.exe", "zoom.exe", "webex.exe", "webexmta.exe", "skype.exe"}
TERMINAL_APPS = {"windowsterminal.exe", "wt.exe", "powershell.exe", "cmd.exe", "conhost.exe", "alacritty.exe"}

_SUFFIX_SEPS = (" - ", " | ", " \u2013 ", " \u2014 ", " \u00b7 ")
_NOISE = re.compile(
    r"\((?:z-library|1lib|z-lib|libgen|welib|annas-archive|anna's archive)[^)]*\)",
    re.IGNORECASE,
)
_DOC_EXT = re.compile(
    r"\.(pdf|epub|mobi|azw3?|djvu|txt|md|docx?|pptx?|xlsx?|csv)$",
    re.IGNORECASE,
)
_PROFILE_SUFFIX = re.compile(r"\s+-\s+(?:Profile \d+|Person \d+)$", re.IGNORECASE)
_MARKERS = "\u25cf\u2022*\u00b7 \t"


def friendly_app_name(app_name: str) -> str:
    key = (app_name or "").strip().lower()
    if key in DISPLAY_NAMES:
        return DISPLAY_NAMES[key]
    stem = key[:-4] if key.endswith(".exe") else key
    return stem.replace("_", " ").title() or "Unknown"


def _suffix_candidates(app_name: str) -> set[str]:
    display = friendly_app_name(app_name).lower()
    stem = (app_name or "").lower()
    if stem.endswith(".exe"):
        stem = stem[:-4]
    candidates = {display, stem}
    words = display.split()
    if len(words) > 1:
        candidates.add(words[-1])
    return {c for c in candidates if c}


def _strip_app_suffix(title: str, app_name: str) -> str:
    out = title.strip()
    candidates = _suffix_candidates(app_name)
    changed = True
    while changed and out:
        changed = False
        out = _PROFILE_SUFFIX.sub("", out).strip()
        low = out.lower()
        for cand in candidates:
            if low == cand:
                return ""
            for sep in _SUFFIX_SEPS:
                tail = sep + cand
                if low.endswith(tail.lower()):
                    out = out[: -len(tail)].strip()
                    changed = True
                    break
            if changed:
                break
    return out


def _strip_markers(text: str) -> str:
    return text.strip().lstrip(_MARKERS).strip()


def _pretty_document(name: str) -> str:
    name = _NOISE.sub("", name)
    name = _DOC_EXT.sub("", name.strip())
    name = name.replace("_", " ")
    name = re.sub(r"\s{2,}", " ", name).strip(" .-")
    return name[:110]


def _split_parts(content: str) -> list[str]:
    return [p.strip() for p in re.split(r" [-\u2013\u2014] ", content) if p.strip()]


def _subject_for(app_name: str, content: str) -> tuple[str, str]:
    app = (app_name or "").lower()
    if not content:
        return friendly_app_name(app_name), ""

    if app in EDITOR_APPS:
        parts = _split_parts(content)
        if len(parts) >= 2:
            return parts[-1], parts[0]
        return content, "editor"

    if app in BROWSER_APPS:
        return content, "web page"

    if app in READER_APPS:
        return _pretty_document(content), "document"

    if app in MEETING_APPS:
        return content, "meeting"

    if app in TERMINAL_APPS:
        parts = _split_parts(content)
        if len(parts) >= 2:
            return parts[0], parts[-1]
        return content, "terminal"

    if app == "explorer.exe":
        parts = _split_parts(content)
        if len(parts) >= 2:
            return parts[-1], parts[0]
        return content, "folder"

    return content, ""


def extract(app_name: str, window_title: str, rules: list[dict]) -> dict[str, str]:
    """Turn an app + window title into what the user was actually doing."""
    base = classify(app_name, window_title, rules)
    kind = base["activity_type"]
    label = base["category_label"]

    title = _strip_markers(window_title or "")
    content = _strip_app_suffix(title, app_name)
    content = _strip_markers(content)

    subject, detail = _subject_for(app_name, content)
    if not subject:
        subject = friendly_app_name(app_name)

    return {
        "type": kind,
        "label": label,
        "subject": subject[:120],
        "detail": detail,
        "app": friendly_app_name(app_name),
    }
