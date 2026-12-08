"""The phone web app end to end: sign-up, sign-in, each role's screen, and the security checks."""

import re
from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from hungercue.config import Settings
from hungercue.main import create_app
from hungercue.timeutil import now_local

ORIGIN = {"origin": "http://testserver"}  # what a browser sends when the form is on our own page
AUTH = ("coordinator", "pw")


def client(tmp_path: Path, **kw) -> TestClient:
    s = Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 'a.db'}",
                 recordings_dir=str(tmp_path / "rec"), secret_key="test-secret-" + "x" * 20,
                 dashboard_password="pw", **kw)
    return TestClient(create_app(s))


def wire_fakes(c: TestClient) -> dict[str, list[int]]:
    """No network: fake geocoding, and record matching calls instead of running them."""
    container = c.app.state.container
    calls: dict[str, list[int]] = {"matched": [], "offer_next": []}

    class FakeGeocoder:
        async def __call__(self, address: str):
            return (40.80, -73.96)

        async def aclose(self) -> None:
            pass

    async def offer_next(pickup_id: int, now=None) -> bool:
        calls["offer_next"].append(pickup_id)
        return True

    container.geocoder = FakeGeocoder()
    container.followup.donation_logged_background = calls["matched"].append
    container.followup.offer_next = offer_next
    return calls


def csrf(html: str) -> str:
    m = re.search(r'name="csrf" value="([^"]+)"', html)
    assert m, "page has no form token"
    return m.group(1)


def signup(c: TestClient, phone: str, role: str, name: str = "Test Name", **extra) -> object:
    data = {"phone": phone, "role": role, "name": name, "password": "a long password", "password2": "a long password"}
    return c.post("/app/signup", data={**data, **extra}, headers=ORIGIN, follow_redirects=False)


def run(c: TestClient, fn):
    """Run an async function against the app's repo, inside the app's event loop."""
    return c.portal.call(fn, c.app.state.container.repo)


def window_today() -> tuple:
    now = now_local()
    start = (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    if start.date() != now.date():  # late at night: use tomorrow morning
        start = start.replace(hour=9)
    return start, start + timedelta(minutes=59)


# ---------------------------------------------------------------- basics

def test_app_off_without_secret_key(tmp_path: Path) -> None:
    s = Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 'a.db'}",
                 recordings_dir=str(tmp_path / "rec"))
    with TestClient(create_app(s)) as c:
        assert c.get("/app").status_code == 404
        assert c.get("/app/login").status_code == 404
        assert c.post("/app/login", data={}, headers=ORIGIN).status_code == 404


def test_start_page_install_files_and_headers(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        r = c.get("/app")
        assert r.status_code == 200 and "I have food to give" in r.text
        assert 'rel="manifest"' in r.text and "<script>" not in r.text  # no inline script (the CSP forbids it)
        assert "script-src 'self'" in r.headers["content-security-policy"]
        assert r.headers["x-frame-options"] == "DENY" and r.headers["cache-control"] == "no-store"
        manifest = c.get("/app/manifest.webmanifest")
        assert manifest.status_code == 200 and manifest.json()["start_url"] == "/app/home"
        sw = c.get("/app/sw.js")
        assert sw.status_code == 200 and "javascript" in sw.headers["content-type"]
        assert c.get("/app/static/icon-192.png").content[:4] == b"\x89PNG"
        assert c.get("/app/offline").status_code == 200
        assert c.get("/app/home", follow_redirects=False).headers["location"] == "/app/login"


# ---------------------------------------------------------------- sign-up and sign-in

def test_signup_sets_a_safe_cookie_and_rejects_duplicates(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        r = signup(c, "212 555 0100", "restaurant", "Sunrise Bagels")
        assert r.status_code == 303 and r.headers["location"] == "/app/home?m=welcome"
        cookie = r.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=lax" in cookie and "path=/app" in cookie
        home = c.get("/app/home?m=welcome")
        assert "Welcome to HungerCue" in home.text and "Post a donation" in home.text
        c.cookies.clear()
        again = signup(c, "(212) 555-0100", "volunteer")
        assert again.status_code == 422 and "already has an account" in again.text
        assert "a long password" not in again.text  # passwords are never echoed back

        async def stored(repo):
            return await repo.account_by_phone("+12125550100")

        account = run(c, stored)
        assert account.approved and "a long password" not in account.password_hash


def test_signup_needs_same_origin_and_is_rate_limited(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        bad = c.post("/app/signup", data={"phone": "2125550100"}, headers={"origin": "https://evil.example"})
        assert bad.status_code == 403
        codes = [signup(c, f"21255501{i:02d}", "volunteer").status_code for i in range(6)]
    assert codes == [303] * 5 + [429]


def test_login_logout_and_wrong_password(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        signup(c, "2125550100", "volunteer", "Dev Patel")
        home = c.get("/app/home")
        out = c.post("/app/logout", data={"csrf": csrf(home.text)}, headers=ORIGIN, follow_redirects=False)
        assert out.status_code == 303 and 'hc_app=""' in out.headers["set-cookie"]
        c.cookies.clear()
        wrong = c.post("/app/login", data={"phone": "2125550100", "password": "nope nope"}, headers=ORIGIN)
        unknown = c.post("/app/login", data={"phone": "2125559999", "password": "nope nope"}, headers=ORIGIN)
        # Same message either way, so the page can't be used to find out who has an account.
        assert wrong.status_code == unknown.status_code == 401
        assert "don&#39;t match" in wrong.text and "don&#39;t match" in unknown.text
        ok = c.post("/app/login", data={"phone": "212-555-0100", "password": "a long password"},
                    headers=ORIGIN, follow_redirects=False)
        assert ok.status_code == 303 and ok.headers["location"] == "/app/home"
        assert "Hi, Dev" in c.get("/app/home").text


def test_login_rate_limit(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        codes = [c.post("/app/login", data={"phone": "2125550100", "password": "guess"}, headers=ORIGIN).status_code
                 for _ in range(11)]
    assert codes == [401] * 10 + [429]


def test_existing_records_need_coordinator_approval(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        async def phoned_in(repo):  # this shelter called the phone line earlier
            await repo.upsert_shelter("+12125550100", name="Harlem Hope", address="120 W 125th St", capacity=40)

        run(c, phoned_in)
        signup(c, "2125550100", "shelter", "Someone")
        home = c.get("/app/home")
        assert "a coordinator will confirm" in home.text and "Harlem Hope" not in home.text
        # Can't save anything while waiting.
        r = c.post("/app/profile", data={"csrf": csrf(home.text), "name": "Mine now", "address": "x",
                                         "receiving_start": "09:00", "receiving_end": "10:00"}, headers=ORIGIN)
        assert r.status_code == 403

        dash = c.get("/dashboard", auth=AUTH)
        assert "waiting for approval" in dash.text and "+12125550100" in dash.text

        async def account_id(repo):
            return (await repo.account_by_phone("+12125550100")).id

        aid = run(c, account_id)
        assert c.post(f"/dashboard/accounts/{aid}/approve", auth=AUTH).status_code == 403  # dashboard's own origin check
        assert c.post(f"/dashboard/accounts/{aid}/approve", auth=AUTH, headers=ORIGIN).status_code == 200
        assert "Harlem Hope" in c.get("/app/home").text


def test_rejected_account_cookie_stops_working(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        async def phoned_in(repo):
            await repo.upsert_volunteer("+12125550100", name="Dev")

        run(c, phoned_in)
        signup(c, "2125550100", "volunteer")

        async def account_id(repo):
            return (await repo.account_by_phone("+12125550100")).id

        aid = run(c, account_id)
        c.post(f"/dashboard/accounts/{aid}/reject", auth=AUTH, headers=ORIGIN)
        assert c.get("/app/home", follow_redirects=False).headers["location"] == "/app/login"


def test_old_cookie_cannot_open_a_new_account_with_the_same_number(tmp_path: Path) -> None:
    # SQLite can hand a deleted account's number to the next new account. A
    # cookie from the deleted account must not sign the browser in as the new one.
    with client(tmp_path) as c:
        signup(c, "2125550140", "restaurant", "First Kitchen")
        assert c.get("/app/home").status_code == 200

        async def replace_account(repo):
            old = await repo.account_by_phone("+12125550140")
            await repo.delete_account(old.id)
            new = await repo.create_account("+12125550141", "restaurant", "Second Kitchen", "x", True)
            # Pretend the new account was made a minute after the old cookie was issued.
            await repo.update_account(new.id, created_at=now_local() + timedelta(minutes=1))
            return old.id, new.id

        old_id, new_id = run(c, replace_account)
        assert old_id == new_id  # the number really was reused
        assert c.get("/app/home", follow_redirects=False).headers["location"] == "/app/login"


# ---------------------------------------------------------------- restaurant

def test_restaurant_posts_a_donation(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        calls = wire_fakes(c)
        signup(c, "2125550100", "restaurant", "Sunrise Bagels")
        token = csrf(c.get("/app/home").text)
        start, end = window_today()
        form = {"csrf": token, "business_name": "Sunrise Bagels", "contact_name": "Ana", "address": "200 W 112th St",
                "items": "bagels", "quantity": "2 bags", "servings": "40", "date": start.date().isoformat(),
                "start": f"{start:%H:%M}", "end": f"{end:%H:%M}", "notes": "side door",
                "phone": "+19995550000",  # ignored: the signed-in number is always used
                "tags": ["bread"]}
        r = c.post("/app/donate", data=form, headers=ORIGIN, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/app/home?m=posted"

        async def pickups(repo):
            r = await repo.restaurant_by_phone("+12125550100")
            return await repo.pickups_for("restaurant_id", r.id, start - timedelta(days=1))

        [p] = run(c, pickups)
        assert p.call_sid.startswith("app-") and p.notes == "[app] side door" and p.food_tags == ["bread"]
        assert calls["matched"] == [p.id]
        home = c.get("/app/home?m=posted").text
        assert "Donation posted" in home and "2 bags bagels" in home and "Finding a volunteer" in home

        bad = c.post("/app/donate", data={**form, "items": ""}, headers=ORIGIN)
        assert bad.status_code == 422 and "Say what food it is" in bad.text


def test_forms_need_a_valid_token_and_the_right_role(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        wire_fakes(c)
        signup(c, "2125550100", "shelter", "Harlem Hope")
        token = csrf(c.get("/app/home").text)
        assert c.post("/app/profile", data={}, headers=ORIGIN).status_code == 403  # no token
        assert c.post("/app/profile", data={"csrf": "forged"}, headers=ORIGIN).status_code == 403
        assert c.post("/app/profile", data={"csrf": token}, headers={"origin": "https://evil.example"}).status_code == 403
        assert c.post("/app/donate", data={"csrf": token}, headers=ORIGIN).status_code == 403  # shelters can't donate
        c.cookies.clear()
        r = c.post("/app/profile", data={"csrf": token}, headers=ORIGIN, follow_redirects=False)
        assert r.status_code == 403  # the token alone is useless without the cookie it belongs to


# ---------------------------------------------------------------- shelter

def test_shelter_saves_profile_and_sees_incoming(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        wire_fakes(c)
        signup(c, "2125550100", "shelter", "Harlem Hope")
        home = c.get("/app/home")
        assert "Set up your shelter" in home.text
        assert "Set up your shelter" in c.get("/app/profile").text
        form = {"csrf": csrf(home.text), "name": "Harlem Hope", "contact_name": "Rosa", "address": "120 W 125th St",
                "capacity": "60", "receiving_start": "09:00", "receiving_end": "18:00", "active": "on",
                "needs": ["produce"], "rules": ["halal"]}
        assert c.post("/app/profile", data={**form, "capacity": "lots"}, headers=ORIGIN).status_code == 422
        r = c.post("/app/profile", data=form, headers=ORIGIN, follow_redirects=False)
        assert r.headers["location"] == "/app/home?m=saved"
        start, end = window_today()

        async def check(repo):
            s = await repo.shelter_by_phone("+12125550100")
            r = await repo.upsert_restaurant("+12125550111", name="Sunrise Bagels", address="200 W 112th St")
            await repo.create_pickup(r.id, items="bagels", quantity="2 bags", pickup_start=start, pickup_end=end,
                                     address="200 W 112th St", shelter_id=s.id, status="accepted")
            return s

        s = run(c, check)
        assert s.capacity == 60 and s.needs == ["produce"] and s.dietary_restrictions == ["halal"] and s.lat == 40.80
        home = c.get("/app/home").text
        assert "Accepting food" in home and "Halal only" in home and "Fruit or vegetables" in home
        assert "Sunrise Bagels" in home and "Volunteer confirmed" in home
        assert "Today's needs" in c.get("/app/profile").text


# ---------------------------------------------------------------- volunteer

def seed_offer(c: TestClient, volunteer_phone: str) -> int:
    start, end = window_today()

    async def seed(repo):
        v = await repo.upsert_volunteer(volunteer_phone, name="Dev Patel", neighborhoods=["Harlem"])
        r = await repo.upsert_restaurant("+12125550111", name="Sunrise Bagels", address="200 W 112th St")
        s = await repo.upsert_shelter("+12125550122", name="Harlem Hope", address="120 W 125th St")
        p = await repo.create_pickup(r.id, items="bagels", quantity="2 bags", pickup_start=start, pickup_end=end,
                                     address="200 W 112th St", shelter_id=s.id, volunteer_id=v.id,
                                     status="offered", offered_at=now_local())
        return p.id

    return run(c, seed)


def test_volunteer_profile(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        wire_fakes(c)
        signup(c, "2125550100", "volunteer", "Dev Patel")
        token = csrf(c.get("/app/home").text)
        form = {"csrf": token, "name": "Dev Patel", "neighborhoods": "Harlem, Jersey City", "has_car": "on",
                "active": "on", "days": ["mon"], "start_mon": "17:00", "end_mon": "20:00"}
        bad = c.post("/app/profile", data=form, headers=ORIGIN)
        assert bad.status_code == 422 and "outside New York City" in bad.text
        ok = c.post("/app/profile", data={**form, "neighborhoods": "Harlem"}, headers=ORIGIN, follow_redirects=False)
        assert ok.status_code == 303

        async def check(repo):
            return await repo.volunteer_by_phone("+12125550100")

        v = run(c, check)
        assert v.neighborhoods == ["Harlem"] and v.has_car and v.availability == [
            {"day": "mon", "start": "17:00", "end": "20:00"}]


def test_volunteer_accepts_then_delivers(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        wire_fakes(c)
        sent: list[str] = []
        texter = c.app.state.container.followup.texter

        async def fake_send(phone, body, kind="", pickup_id=None):
            sent.append(kind)

        texter.send = fake_send
        pid = seed_offer(c, "+12125550100")
        signup(c, "2125550100", "volunteer")  # records exist, so approve first
        c.portal.call(lambda repo: repo.update_account(1, approved=True), c.app.state.container.repo)
        home = c.get("/app/home").text
        assert "Can you take this pickup?" in home and "Harlem Hope" in home and "120 W 125th St" in home
        token = csrf(home)
        r = c.post(f"/app/pickups/{pid}/accept", data={"csrf": token}, headers=ORIGIN, follow_redirects=False)
        assert r.headers["location"] == "/app/home?m=accepted"
        assert sent == ["confirmation"]  # the restaurant is told, same as a YES by text
        again = c.post(f"/app/pickups/{pid}/accept", data={"csrf": token}, headers=ORIGIN)
        assert again.status_code == 409  # already accepted
        home = c.get("/app/home").text
        assert "Can you take this pickup?" not in home and "Mark delivered" in home
        c.post(f"/app/pickups/{pid}/done", data={"csrf": token}, headers=ORIGIN)

        async def status(repo):
            return (await repo.get_pickup(pid)).status

        assert run(c, status) == "completed"


def test_volunteer_declines_and_cant_touch_others_pickups(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        calls = wire_fakes(c)
        theirs = seed_offer(c, "+12125550199")  # offered to a different volunteer
        signup(c, "2125550100", "volunteer", "Me")
        token = csrf(c.get("/app/home").text)
        c.post("/app/profile", data={"csrf": token, "name": "Me", "neighborhoods": "Harlem", "active": "on"},
               headers=ORIGIN)
        assert c.post(f"/app/pickups/{theirs}/accept", data={"csrf": token}, headers=ORIGIN).status_code == 404
        assert c.post("/app/pickups/9999/decline", data={"csrf": token}, headers=ORIGIN).status_code == 404

        async def give_it_to_me(repo):
            me = await repo.volunteer_by_phone("+12125550100")
            await repo.update_pickup(theirs, volunteer_id=me.id)

        run(c, give_it_to_me)
        r = c.post(f"/app/pickups/{theirs}/decline", data={"csrf": token}, headers=ORIGIN, follow_redirects=False)
        assert r.headers["location"] == "/app/home?m=declined" and calls["offer_next"] == [theirs]


def test_each_role_gets_two_tabs_and_other_roles_pages_redirect(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        signup(c, "2125550100", "restaurant", "Sunrise Bagels")
        home = c.get("/app/home").text
        assert 'href="/app/home" aria-current="page"' in home and 'href="/app/donate"' in home
        form = c.get("/app/donate").text
        assert 'href="/app/donate" aria-current="page"' in form and 'action="/app/donate"' in form
        assert c.get("/app/profile", follow_redirects=False).headers["location"] == "/app/home"
        c.cookies.clear()
        signup(c, "2125550101", "volunteer", "Dev")
        assert c.get("/app/donate", follow_redirects=False).headers["location"] == "/app/home"
        page = c.get("/app/profile").text
        assert "Availability" in page and 'name="days"' in page
