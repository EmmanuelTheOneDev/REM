from __future__ import annotations

from typing import Any


def classify(app_name: str, window_title: str, rules: list[dict[str, Any]]) -> dict[str, str]:
    """Return activity_type and category_label for a foreground window."""
    app = (app_name or "").lower()
    title = (window_title or "").lower()

    for rule in rules:
        app_terms = [t.lower() for t in rule.get("app_contains", [])]
        title_terms = [t.lower() for t in rule.get("title_contains", [])]
        if app_terms and not any(t in app for t in app_terms):
            continue
        if title_terms and not any(t in title for t in title_terms):
            continue
        return {
            "activity_type": rule.get("type", "other"),
            "category_label": rule.get("label") or str(rule.get("type", "other")).title(),
        }

    return {
        "activity_type": "other",
        "category_label": "Other",
    }
