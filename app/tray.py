from __future__ import annotations

from typing import Callable

import pystray
from PIL import Image, ImageDraw, ImageFont


def _icon_image(size: int = 64) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((2, 2, size - 2, size - 2), fill=(124, 140, 255, 255))
    try:
        font = ImageFont.truetype("arialbd.ttf", int(size * 0.55))
    except OSError:
        font = ImageFont.load_default()
    draw.text((size / 2, size / 2 - 1), "R", font=font, fill=(15, 17, 21, 255), anchor="mm")
    return img


def run_tray(
    *,
    on_open_dashboard: Callable[[], None],
    on_morning: Callable[[], None],
    on_eod: Callable[[], None],
    on_toggle_pause: Callable[[], None],
    is_paused: Callable[[], bool],
    on_quit: Callable[[], None],
) -> None:
    def pause_text(item: pystray.MenuItem) -> str:
        return "Resume tracking" if is_paused() else "Pause tracking"

    def quit_app(icon: pystray.Icon) -> None:
        icon.stop()
        on_quit()

    icon = pystray.Icon(
        "REM",
        _icon_image(),
        "REM - activity recorder",
        pystray.Menu(
            pystray.MenuItem("Open dashboard", lambda: on_open_dashboard(), default=True),
            pystray.MenuItem("Morning briefing", lambda: on_morning()),
            pystray.MenuItem("End-of-day review", lambda: on_eod()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(pause_text, lambda: on_toggle_pause()),
            pystray.MenuItem("Quit REM", quit_app),
        ),
    )
    icon.run()
