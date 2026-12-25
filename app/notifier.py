from __future__ import annotations

import subprocess
import sys


def notify(title: str, message: str, url: str | None = None) -> bool:
    """Best-effort Windows toast notification via winotify, with PowerShell fallback."""
    try:
        from winotify import Notification

        toast = Notification(app_id="REM", title=title, msg=message, duration="long")
        if url:
            toast.add_actions(label="Open dashboard", launch=url)
        toast.show()
        return True
    except Exception:
        pass

    if sys.platform != "win32":
        print(f"[NOTIFY] {title}: {message}")
        return False

    safe_title = title.replace("'", "''")
    safe_msg = message.replace("'", "''").replace("\n", " ")
    ps = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType=WindowsRuntime] > $null; "
        "$template = [Windows.UI.Notifications.ToastTemplateType]::ToastText02; "
        "$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent($template); "
        f"$xml.GetElementsByTagName('text')[0].AppendChild($xml.CreateTextNode('{safe_title}')) > $null; "
        f"$xml.GetElementsByTagName('text')[1].AppendChild($xml.CreateTextNode('{safe_msg}')) > $null; "
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml); "
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('REM').Show($toast)"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True,
            check=False,
            timeout=10,
        )
        return True
    except Exception:
        print(f"[NOTIFY] {title}: {message}")
        return False
