"""Friendly time and availability labels for the web app."""

from datetime import date, datetime

from hungercue.app.display import availability_summary, clock, first_name, hhmm_label, time_range, window_label

TODAY = date(2026, 12, 7)


def test_clock_and_ranges() -> None:
    assert clock(datetime(2026, 1, 1, 15, 0)) == "3 PM"
    assert clock(datetime(2026, 1, 1, 0, 30)) == "12:30 AM"
    assert clock(datetime(2026, 1, 1, 12, 0)) == "12 PM"
    assert time_range(datetime(2026, 1, 1, 15), datetime(2026, 1, 1, 17)) == "3 – 5 PM"
    assert time_range(datetime(2026, 1, 1, 11), datetime(2026, 1, 1, 13, 30)) == "11 AM – 1:30 PM"
    assert hhmm_label("17:30") == "5:30 PM"


def test_window_labels() -> None:
    def label(day: int) -> str:
        return window_label(datetime(2026, 12, day, 15), datetime(2026, 12, day, 17), TODAY)

    assert label(7) == "Today · 3 – 5 PM"
    assert label(8) == "Tomorrow · 3 – 5 PM"
    assert label(6) == "Yesterday · 3 – 5 PM"
    assert label(10) == "Thu, Dec 10 · 3 – 5 PM"


def test_availability_summary_groups_same_hours() -> None:
    slots = [{"day": "sat", "start": "10:00", "end": "14:00"},
             {"day": "mon", "start": "17:00", "end": "20:00"},
             {"day": "tue", "start": "17:00", "end": "20:00"}]
    assert availability_summary(slots) == "Mon, Tue 5 – 8 PM · Sat 10 AM – 2 PM"
    week = [{"day": d, "start": "08:00", "end": "22:00"} for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")]
    assert availability_summary(week) == "Every day 8 AM – 10 PM"
    assert availability_summary([]) == ""


def test_first_name() -> None:
    assert first_name("Dev Patel") == "Dev" and first_name("") == ""


def test_icons_are_inline_svg_hidden_from_screen_readers() -> None:
    from hungercue.app.display import ICON_SHAPES, icon

    for name in ICON_SHAPES:
        svg = str(icon(name))
        assert svg.startswith("<svg") and 'aria-hidden="true"' in svg and "currentColor" in svg
