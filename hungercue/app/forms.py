"""Checking what people type into the web app's forms.

Like web/donation_form.py, these are plain functions with no web framework in
them: each takes the submitted fields and returns either clean values or a
message for every problem, keyed by field name so the page can show each
message next to its box.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from hungercue.app.security import password_problem
from hungercue.matching.geo import canonical_neighborhood, is_outside_nyc
from hungercue.phone import normalize_phone
from hungercue.timeutil import parse_hhmm

ROLES = {"restaurant": "Restaurant or food business", "shelter": "Shelter or food pantry", "volunteer": "Volunteer driver or walker"}

# Values the matching engine understands (matching/scoring.py), so a profile
# saved here is matched by exactly the same rules as one saved over the phone.
SHELTER_NEEDS = [
    ("prepared meals", "Prepared meals"),
    ("bread", "Bread or baked goods"),
    ("produce", "Fruit or vegetables"),
    ("dairy", "Dairy"),
]
DIET_RULES = [
    ("no pork", "No pork"),
    ("halal", "Halal only"),
    ("kosher", "Kosher only"),
    ("vegetarian", "Vegetarian only"),
    ("nut free", "Nut free"),
]
DAYS = [("mon", "Monday"), ("tue", "Tuesday"), ("wed", "Wednesday"), ("thu", "Thursday"),
        ("fri", "Friday"), ("sat", "Saturday"), ("sun", "Sunday")]
MAX_CAPACITY = 5000


@dataclass
class Signup:
    phone: str
    role: str
    name: str
    password: str


def _text(form: Mapping[str, str], key: str, limit: int) -> str:
    return " ".join(form.get(key, "").split())[:limit]  # collapse runs of spaces, cap the length


def _minutes(value: str) -> int | None:
    """'14:30' -> 870, or None if it isn't a time."""
    try:
        h, m = parse_hhmm(value)
    except ValueError:
        return None
    return h * 60 + m


def parse_signup(form: Mapping[str, str]) -> tuple[Signup | None, dict[str, str]]:
    errors: dict[str, str] = {}
    phone = normalize_phone(form.get("phone", ""))
    if not phone:
        errors["phone"] = "Enter a 10-digit phone number."
    role = form.get("role", "")
    if role not in ROLES:
        errors["role"] = "Choose who you are."
    name = _text(form, "name", 120)
    if not name:
        errors["name"] = "Enter your name or your organization's name."
    password = form.get("password", "")
    problem = password_problem(password)
    if problem:
        errors["password"] = problem
    elif password != form.get("password2", ""):
        errors["password2"] = "The two passwords don't match."
    if errors:
        return None, errors
    return Signup(phone, role, name, password), {}


def parse_shelter_profile(form: Mapping[str, str], needs: list[str], rules: list[str]) -> tuple[dict[str, Any] | None, dict[str, str]]:
    """Fields for repo.upsert_shelter, or the problems with them."""
    errors: dict[str, str] = {}
    name, address = _text(form, "name", 200), _text(form, "address", 300)
    if not name:
        errors["name"] = "Enter the shelter's name."
    if not address:
        errors["address"] = "Enter the street address where food is dropped off."
    raw_cap = form.get("capacity", "").strip() or "0"
    capacity = int(raw_cap) if raw_cap.isdigit() else -1
    if not 0 <= capacity <= MAX_CAPACITY:
        errors["capacity"] = f"Enter a number of meals from 0 to {MAX_CAPACITY}."
    start, end = form.get("receiving_start", ""), form.get("receiving_end", "")
    s_min, e_min = _minutes(start), _minutes(end)
    if s_min is None or e_min is None:
        errors["receiving_start"] = "Enter both times."
    elif e_min <= s_min:
        errors["receiving_start"] = "The closing time must be after the opening time."
    if errors:
        return None, errors
    allowed_needs = {v for v, _ in SHELTER_NEEDS}
    allowed_rules = {v for v, _ in DIET_RULES}
    return {
        "name": name,
        "contact_name": _text(form, "contact_name", 200),
        "address": address,
        "capacity": capacity,
        "needs": [n for n in needs if n in allowed_needs],
        "dietary_restrictions": [r for r in rules if r in allowed_rules],
        "receiving_start": f"{s_min // 60:02d}:{s_min % 60:02d}",  # type: ignore[operator]
        "receiving_end": f"{e_min // 60:02d}:{e_min % 60:02d}",  # type: ignore[operator]
        "active": form.get("active") == "on",
    }, {}


def parse_volunteer_profile(form: Mapping[str, str], days: list[str]) -> tuple[dict[str, Any] | None, dict[str, str]]:
    """Fields for repo.upsert_volunteer, or the problems with them.

    Availability arrives as one checkbox per day plus that day's start and end
    times (start_mon, end_mon, ...), and becomes the same
    [{"day", "start", "end"}] list the phone agent saves.
    """
    errors: dict[str, str] = {}
    name = _text(form, "name", 200)
    if not name:
        errors["name"] = "Enter your name."
    hoods = [h.strip() for h in form.get("neighborhoods", "").split(",") if h.strip()][:6]
    if not hoods:
        errors["neighborhoods"] = "Enter at least one New York City neighborhood."
    outside = [h for h in hoods if is_outside_nyc(h)]
    if outside:
        errors["neighborhoods"] = f"{', '.join(outside)} is outside New York City. HungerCue only serves NYC."
    slots: list[dict[str, str]] = []
    for day, label in DAYS:
        if day not in days:
            continue
        start, end = form.get(f"start_{day}", ""), form.get(f"end_{day}", "")
        s_min, e_min = _minutes(start), _minutes(end)
        if s_min is None or e_min is None or e_min <= s_min:
            errors[f"day_{day}"] = f"{label}: enter a start time before the end time."
            continue
        slots.append({"day": day, "start": f"{s_min // 60:02d}:{s_min % 60:02d}", "end": f"{e_min // 60:02d}:{e_min % 60:02d}"})
    if errors:
        return None, errors
    return {
        "name": name,
        "neighborhoods": [canonical_neighborhood(h)[:60] for h in hoods],
        "has_car": form.get("has_car") == "on",
        "availability": slots,
        "active": form.get("active") == "on",
    }, {}
