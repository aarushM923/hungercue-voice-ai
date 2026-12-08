"""Public website tests: form checking, the rate limit, and the pages end to end."""

from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from hungercue.config import Settings
from hungercue.main import create_app
from hungercue.timeutil import now_local
from hungercue.web.donation_form import RateLimiter, parse_donation
from hungercue.web.routes import display_phone

NOW = datetime(2026, 12, 5, 13, 0)
GOOD = {
    "business_name": "Sunrise Bagels", "contact_name": "Ana", "phone": "(212) 555-0100",
    "items": "40 bagels", "quantity": "2 bags", "servings": "40", "address": "200 W 112th St",
    "date": "2026-12-05", "start": "15:00", "end": "17:00", "notes": "side door",
}


# ---------------------------------------------------------------- form checks

def test_valid_form_becomes_a_donation() -> None:
    d, errors = parse_donation(GOOD, ["bread", "made up tag"], NOW)
    assert errors == {} and d is not None
    assert d.phone == "+12125550100" and d.servings == 40
    assert d.start == datetime(2026, 12, 5, 15, 0) and d.end == datetime(2026, 12, 5, 17, 0)
    assert d.food_tags == ["bread"]  # tags not on the form are dropped


def test_every_problem_gets_a_message() -> None:
    d, errors = parse_donation({"phone": "123", "servings": "lots", "date": "", "start": "", "end": ""}, [], NOW)
    assert d is None
    assert set(errors) >= {"business_name", "contact_name", "items", "quantity", "address", "phone",
                           "servings", "date", "start"}


def test_time_window_rules() -> None:
    def err(**changes) -> dict:
        return parse_donation({**GOOD, **changes}, [], NOW)[1]

    assert "start" in err(start="17:00", end="15:00")  # ends before it starts
    assert "start" in err(start="09:00", end="11:00")  # already over today
    assert "date" in err(date="2026-12-04")  # yesterday
    assert "date" in err(date="2026-12-30")  # more than 14 days out
    assert err(date="2026-12-19", start="09:00", end="11:00") == {}  # mornings are fine on later days
    assert "notes" in err(notes="x" * 1001)


def test_rate_limiter_window() -> None:
    t = [0.0]
    rl = RateLimiter(limit=2, window_s=60, clock=lambda: t[0])
    assert rl.allow("a") and rl.allow("a") and not rl.allow("a")
    assert rl.allow("b")  # a different address has its own count
    t[0] = 61
    assert rl.allow("a")  # old submissions expire


def test_display_phone() -> None:
    assert display_phone("+18889583920") == "(888) 958-3920"


# ---------------------------------------------------------------- pages

def client(tmp_path: Path, **kw) -> TestClient:
    s = Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 'w.db'}",
                 recordings_dir=str(tmp_path / "rec"), **kw)
    return TestClient(create_app(s))


def wire_fakes(c: TestClient) -> list[int]:
    """Swap out geocoding (network) and matching; return the list of pickups sent to matching."""
    container = c.app.state.container
    matched: list[int] = []

    class FakeGeocoder:
        async def __call__(self, address: str):
            return (40.80, -73.96)

        async def aclose(self) -> None:
            pass

    container.geocoder = FakeGeocoder()
    container.followup.donation_logged_background = matched.append
    return matched


def form_for_today(**changes) -> dict:
    now = now_local()
    start = (now + timedelta(hours=1)).replace(minute=0)
    if start.date() != now.date():  # late at night: book tomorrow instead
        start = start.replace(hour=9)
    end = start + timedelta(minutes=59)
    return {**GOOD, "date": start.date().isoformat(), "start": f"{start:%H:%M}", "end": f"{end:%H:%M}", **changes}


def test_home_page_shows_number_and_form(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        html = c.get("/").text
    assert 'href="tel:+18889583920"' in html and "(888) 958-3920" in html
    assert 'action="/donate#donate"' in html and 'name="website"' in html
    assert "A coordinator confirms the pickup" in html  # SMS is off, so the page doesn't promise a text


def test_web_booking_creates_pickup_and_starts_matching(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        matched = wire_fakes(c)
        r = c.post("/donate", data={**form_for_today(), "tags": ["bread", "contains nuts"]}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/thanks"
        repo = c.app.state.container.repo

        async def check():
            restaurant = await repo.restaurant_by_phone("+12125550100")
            pickups = await repo.pickups_between(datetime(2000, 1, 1), datetime(2100, 1, 1))
            return restaurant, pickups

        restaurant, pickups = c.portal.call(check)
        assert c.get("/thanks").status_code == 200
    assert restaurant.name == "Sunrise Bagels" and restaurant.lat == 40.80
    assert len(pickups) == 1 and matched == [pickups[0].id]
    p = pickups[0]
    assert p.call_sid.startswith("web-") and p.notes == "[web form] side door"
    assert p.food_tags == ["bread", "contains nuts"] and p.servings == 40


def test_bad_form_is_shown_again_with_messages(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        matched = wire_fakes(c)
        r = c.post("/donate", data=form_for_today(phone="12", business_name="<b>Bad</b>"))
    assert r.status_code == 422 and matched == []
    assert "Enter a phone number we can reach you at" in r.text
    assert "&lt;b&gt;Bad&lt;/b&gt;" in r.text  # what they typed comes back, escaped


def test_honeypot_and_rate_limit(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        matched = wire_fakes(c)
        r = c.post("/donate", data={**form_for_today(), "website": "spam.example"}, follow_redirects=False)
        assert r.status_code == 303 and matched == []  # the bot thinks it worked; nothing was booked
        codes = [c.post("/donate", data=form_for_today(), follow_redirects=False).status_code for _ in range(6)]
    assert codes == [303] * 5 + [429]
    assert len(matched) == 5
