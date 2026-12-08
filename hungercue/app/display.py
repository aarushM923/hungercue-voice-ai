"""Small helpers that turn stored values into friendly text for the app's pages.

Kept apart from the templates so they can be tested directly.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from markupsafe import Markup

from hungercue.app.forms import DAYS


def clock(t: datetime, with_period: bool = True) -> str:
    """15:00 -> '3 PM', 15:30 -> '3:30 PM' (minutes only when they aren't zero)."""
    hour = t.hour % 12 or 12
    text = f"{hour}:{t.minute:02d}" if t.minute else str(hour)
    return f"{text} {'AM' if t.hour < 12 else 'PM'}" if with_period else text


def time_range(start: datetime, end: datetime) -> str:
    """'3 – 5 PM' when both are afternoon, '11 AM – 1 PM' when they differ."""
    same_half = (start.hour < 12) == (end.hour < 12)
    return f"{clock(start, with_period=not same_half)} – {clock(end)}"


def day_label(d: date, today: date) -> str:
    if d == today:
        return "Today"
    if d == today + timedelta(days=1):
        return "Tomorrow"
    if d == today - timedelta(days=1):
        return "Yesterday"
    return f"{d:%a}, {d:%b} {d.day}"


def window_label(start: datetime, end: datetime, today: date) -> str:
    """'Today · 3 – 5 PM' for a pickup window."""
    return f"{day_label(start.date(), today)} · {time_range(start, end)}"


def hhmm_label(value: str) -> str:
    """'17:30' (as stored for shelters and volunteers) -> '5:30 PM'."""
    h, m = (int(x) for x in value.split(":"))
    return clock(datetime(2000, 1, 1, h, m))


def availability_summary(slots: list[dict[str, str]]) -> str:
    """[{'day': 'mon', 'start': '17:00', 'end': '20:00'}, ...] -> 'Mon 5 – 8 PM · Sat 10 AM – 2 PM'.

    Days with the same hours are joined: 'Mon, Tue, Wed 5 – 8 PM'.
    """
    order = [d for d, _ in DAYS]
    groups: dict[tuple[str, str], list[str]] = {}
    for slot in sorted(slots, key=lambda s: order.index(s["day"]) if s.get("day") in order else 99):
        groups.setdefault((slot["start"], slot["end"]), []).append(slot["day"][:3].title())
    parts = []
    for (start, end), days in groups.items():
        s = datetime(2000, 1, 1, *map(int, start.split(":")))
        e = datetime(2000, 1, 1, *map(int, end.split(":")))
        label = "Every day" if len(days) == 7 else ", ".join(days)
        parts.append(f"{label} {time_range(s, e)}")
    return " · ".join(parts)


def first_name(name: str) -> str:
    return name.split()[0] if name.split() else name


# Simple line icons on a 24x24 grid, drawn with the text colour (currentColor),
# so they follow light and dark mode. Inline SVG, so no extra downloads.
ICON_SHAPES: dict[str, str] = {
    "list": '<path d="M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "box": '<path d="M3.5 8 12 4l8.5 4v8L12 20l-8.5-4zM3.5 8 12 12l8.5-4M12 12v8"/>',
    "home": '<path d="M4 11 12 4l8 7M6 9.5V20h12V9.5M10 20v-5h4v5"/>',
    "route": '<circle cx="6" cy="19" r="2"/><circle cx="18" cy="5" r="2"/>'
             '<path d="M8 19h7.5a3.5 3.5 0 0 0 0-7h-7a3.5 3.5 0 0 1 0-7H16"/>',
    "calendar": '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/>',
    "store": '<path d="M4 10h16M5.5 10 7 5h10l1.5 5M6 10v9h12v-9M10 19v-5h4v5"/>',
    "pin": '<path d="M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "check": '<path d="M5 12.5 9.5 17 19 7"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 20c1.5-3.5 4.5-5 8-5s6.5 1.5 8 5"/>',
    "heart": '<path d="M12 20s-7.5-4.6-7.5-10.2A4.3 4.3 0 0 1 12 7a4.3 4.3 0 0 1 7.5 2.8C19.5 15.4 12 20 12 20z"/>',
    "logout": '<path d="M9 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h3M16 17l5-5-5-5M21 12H9"/>',
    "phone": '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2z"/>',
    "chevron": '<path d="m9 6 6 6-6 6"/>',
    "pause": '<path d="M9 6v12M15 6v12"/>',
    "car": '<path d="M3 13l2-6h14l2 6v4H3zM3 13h18"/><circle cx="7.5" cy="17" r="1.5"/><circle cx="16.5" cy="17" r="1.5"/>',
}


def icon(name: str, cls: str = "icon") -> Markup:
    """An inline SVG icon, hidden from screen readers (the text next to it says the same thing)."""
    return Markup(
        f'<svg class="{cls}" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" '
        f'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f"{ICON_SHAPES[name]}</svg>"
    )


ROLE_ICONS = {"restaurant": "store", "shelter": "home", "volunteer": "heart"}
