"""Checking the online donation form, and a simple limit on how often it can be sent.

These are plain functions with no web framework in them, so they are easy to
test and to explain. The routes in routes.py only glue them to HTTP.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from hungercue.phone import normalize_phone
from hungercue.timeutil import parse_hhmm

# Checkboxes on the form. The values are the exact tags the matching engine
# understands (see matching/scoring.py: dietary_conflict), so a web booking is
# matched with the same rules as a phone booking.
FOOD_TAGS: list[tuple[str, str]] = [
    ("prepared meals", "Prepared meals"),
    ("bread", "Bread or baked goods"),
    ("produce", "Fruit or vegetables"),
    ("dairy", "Dairy"),
    ("contains meat", "Contains meat"),
    ("contains pork", "Contains pork"),
    ("contains nuts", "Contains nuts"),
    ("vegetarian", "Vegetarian"),
    ("halal", "Halal"),
    ("kosher", "Kosher"),
]
ALLOWED_TAGS = {value for value, _ in FOOD_TAGS}
MAX_DAYS_AHEAD = 14  # further out than this, a coordinator should arrange it by phone
MAX_LEN = {"business_name": 120, "contact_name": 80, "items": 300, "quantity": 120, "address": 200, "notes": 1000}
REQUIRED = {
    "business_name": "Enter the restaurant or business name.",
    "contact_name": "Enter a contact name.",
    "items": "Say what food it is.",
    "quantity": "Say roughly how much there is.",
    "address": "Enter the pickup address.",
}


@dataclass
class Donation:
    """A form that passed every check, ready to book."""

    business_name: str
    contact_name: str
    phone: str  # normalized, e.g. +12125550100
    items: str
    quantity: str
    servings: int
    start: datetime
    end: datetime
    address: str
    notes: str
    food_tags: list[str] = field(default_factory=list)


def parse_donation(form: Mapping[str, str], tags: list[str], now: datetime) -> tuple[Donation | None, dict[str, str]]:
    """Check the form. Returns (donation, {}) if it's valid, or (None, {field: message}).

    `now` is passed in (not read from the clock) so tests can pin the date.
    Every message tells the person how to fix the problem.
    """
    errors: dict[str, str] = {}
    text = {k: (form.get(k) or "").strip() for k in (*MAX_LEN, "phone", "date", "start", "end", "servings")}

    for key, message in REQUIRED.items():
        if not text[key]:
            errors[key] = message
    for key, limit in MAX_LEN.items():
        if len(text[key]) > limit:
            errors[key] = f"Keep this under {limit} characters."

    phone = normalize_phone(text["phone"])
    if not phone:
        errors["phone"] = "Enter a phone number we can reach you at, like 212 555 0100."

    servings = 0
    if text["servings"]:
        if not text["servings"].isdigit() or not 0 < int(text["servings"]) <= 5000:
            errors["servings"] = "Enter a whole number of servings, or leave it blank."
        else:
            servings = int(text["servings"])

    start = end = None
    try:
        day = date.fromisoformat(text["date"])
    except ValueError:
        errors["date"] = "Pick the pickup date."
        day = None
    if day is not None and not now.date() <= day <= now.date() + timedelta(days=MAX_DAYS_AHEAD):
        errors["date"] = f"Pick a date from today to {MAX_DAYS_AHEAD} days ahead."
    try:
        sh, sm = parse_hhmm(text["start"])
        eh, em = parse_hhmm(text["end"])
    except ValueError:
        errors["start"] = "Enter a pickup window, like 3:00 PM to 5:00 PM."
    else:
        if day is not None and "date" not in errors:
            start = datetime.combine(day, datetime.min.time()).replace(hour=sh, minute=sm)
            end = datetime.combine(day, datetime.min.time()).replace(hour=eh, minute=em)
            if end <= start:
                errors["start"] = "The window has to end after it starts."
            elif end <= now.replace(tzinfo=None):
                errors["start"] = "That window has already passed. Pick a later time."

    picked = [t for t in tags if t in ALLOWED_TAGS]  # ignore anything not on the form

    if errors or start is None or end is None:
        return None, errors
    return Donation(
        business_name=text["business_name"],
        contact_name=text["contact_name"],
        phone=phone,
        items=text["items"],
        quantity=text["quantity"],
        servings=servings,
        start=start,
        end=end,
        address=text["address"],
        notes=text["notes"],
        food_tags=picked,
    ), {}


class RateLimiter:
    """At most `limit` submissions per key (an IP address) in a rolling window.

    A public form with no login can be abused: every booking can start matching
    and, once SMS is on, text a volunteer. This caps how fast one address can
    send. It lives in memory, which is fine for one server; with several
    servers it would move to Redis.
    """

    def __init__(self, limit: int = 5, window_s: float = 3600, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = limit
        self.window_s = window_s
        self.clock = clock
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = self.clock()
        q = self.hits[key]
        while q and now - q[0] > self.window_s:
            q.popleft()  # forget submissions older than the window
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True
