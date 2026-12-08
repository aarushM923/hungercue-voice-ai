"""The phone web app at /app: the same work as the phone line, done from a phone browser.

Who uses it, and for what:
- Restaurants post a donation and watch its status (finding a match, volunteer
  confirmed, delivered).
- Shelters keep their capacity, needs, diet rules and receiving hours current,
  and see what's coming to them.
- Volunteers set where and when they can help, and accept or pass on the
  pickup they've been offered. This also makes offers usable while texting is
  waiting on toll-free verification: the offer shows up here instead.

Everything goes through the same code as a phone call: book_donation(), the
same matching engine, and the same FollowUp (accept, offer_next). The app only
adds sign-in on top.

Pages (GET)                    Actions (POST, all need a form token)
/app            start page      /app/signup, /app/login, /app/logout
/app/home       first tab       /app/donate              restaurant: post a donation
/app/donate     restaurant form /app/profile             shelter or volunteer details
/app/profile    details form    /app/pickups/{id}/accept|decline|done   volunteer
/app/signup, /app/login

Who may see which records: an account is tied to the restaurant, shelter or
volunteer record with the same phone number. Anyone can type any phone number
into a sign-up form, so if a record for that number ALREADY exists (made by a
phone call, or by a coordinator) the account waits for a coordinator to approve
it on the dashboard before it can see or change anything. A brand-new number
has nothing to see yet, so it can start straight away. Once texting is
approved, sign-up can send a one-time code to the number instead.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.exc import IntegrityError

from hungercue.app import display, forms
from hungercue.app.security import DUMMY_HASH, SessionSigner, hash_password, verify_password
from hungercue.booking import book_donation, safe_geocode
from hungercue.config import Settings
from hungercue.db.models import AppAccount, Pickup
from hungercue.phone import normalize_phone
from hungercue.timeutil import DEFAULT_TZ, now_local
from hungercue.web.donation_form import FOOD_TAGS, MAX_DAYS_AHEAD, RateLimiter, parse_donation
from hungercue.web.routes import client_key, display_phone

log = logging.getLogger(__name__)
HERE = Path(__file__).parent
TEMPLATES = Jinja2Templates(directory=str(HERE / "templates"))
# Helpers the templates can call, e.g. {{ number|phone }} shows +12125550100 as (212) 555-0100.
TEMPLATES.env.filters["phone"] = display_phone
TEMPLATES.env.filters["first_name"] = display.first_name
TEMPLATES.env.filters["hhmm"] = display.hhmm_label
TEMPLATES.env.globals["window_label"] = display.window_label
TEMPLATES.env.globals["icon"] = display.icon
TEMPLATES.env.globals["role_icons"] = display.ROLE_ICONS
STATIC_DIR = HERE / "static"
COOKIE = "hc_app"

# Pickup status as each kind of user should read it. Always words plus an
# icon, never colour alone.
STATUS = {
    "pending_match": ("Finding a volunteer", "○"),
    "offered": ("Volunteer asked, waiting for a yes", "◔"),
    "accepted": ("Volunteer confirmed", "✓"),
    "completed": ("Delivered", "✓"),
    "unmatched": ("A coordinator will call you", "!"),
    "cancelled": ("Cancelled", "×"),
}
# The two tabs at the bottom of the screen for each role: (label, path, icon name).
TABS = {
    "restaurant": [("Donations", "/app/home", "list"), ("New donation", "/app/donate", "plus")],
    "shelter": [("Deliveries", "/app/home", "box"), ("Shelter details", "/app/profile", "home")],
    "volunteer": [("Pickups", "/app/home", "route"), ("Availability", "/app/profile", "calendar")],
}
# Short confirmations after an action. Looked up by key so the page never shows
# text taken from the address bar (which anyone could put in a link).
MESSAGES = {
    "posted": "Donation posted. We're finding a shelter and a volunteer now.",
    "saved": "Saved. Thank you!",
    "accepted": "You're confirmed for this pickup. Thank you!",
    "declined": "No problem. We'll ask someone else.",
    "done": "Marked as delivered. Thank you!",
    "welcome": "Welcome to HungerCue!",
}
# Browser security headers for every app page:
# - CSP: only run scripts and styles from our own files (no inline code), so if
#   a bug ever let someone inject HTML, their script still wouldn't run.
# - frame-ancestors / X-Frame-Options: no other site can show our pages in a
#   hidden frame and trick a tap onto a button (clickjacking).
# - no-store: a shared phone's back button can't bring up someone's private page after sign-out.
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
        "frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    ),
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}


def same_origin(request: Request) -> bool:
    """True if a form POST came from one of our own pages (Origin or Referer header)."""
    source = request.headers.get("origin") or request.headers.get("referer") or ""
    return urlparse(source).netloc == request.url.netloc


def build_app_router(
    settings: Settings,
    login_limiter: RateLimiter | None = None,
    signup_limiter: RateLimiter | None = None,
    donate_limiter: RateLimiter | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/app")
    signer = SessionSigner(settings.secret_key) if settings.secret_key else None
    # Limits on guessing passwords and on mass sign-ups/postings, per connection
    # (and for sign-in also per phone number, so a spread-out attack on one
    # account is slowed too).
    login_limiter = login_limiter or RateLimiter(limit=10, window_s=15 * 60)
    signup_limiter = signup_limiter or RateLimiter(limit=5, window_s=3600)
    donate_limiter = donate_limiter or RateLimiter(limit=20, window_s=3600)

    def container(request: Request) -> Any:
        return request.app.state.container

    def enabled() -> SessionSigner:
        if signer is None:
            raise HTTPException(status_code=404)  # no SECRET_KEY: the app doesn't exist
        return signer

    def now() -> datetime:
        return now_local(settings.timezone)

    # ---------- sessions ----------

    async def current_account(request: Request) -> AppAccount | None:
        session = enabled().read_session(request.cookies.get(COOKIE))
        if session is None:
            return None
        account_id, issued = session
        # The account may have been removed (a coordinator rejected it) since
        # the cookie was issued; then the cookie is worthless.
        account = await container(request).repo.get_account(account_id)
        if account is None:
            return None
        # Account numbers can be reused once an account is deleted. A cookie
        # issued before this account existed belonged to the old one, so refuse
        # it. created_at is stored as New York wall-clock time, so attach the
        # time zone before turning it into Unix seconds to compare.
        created = account.created_at.replace(tzinfo=ZoneInfo(DEFAULT_TZ)).timestamp()
        if issued < int(created):
            return None
        return account

    def signed_in_response(request: Request, account_id: int, to: str) -> Response:
        response = RedirectResponse(to, status_code=303)
        response.set_cookie(
            COOKIE,
            enabled().make(account_id),
            max_age=enabled().max_age_s,
            path="/app",
            httponly=True,  # page scripts can't read it
            samesite="lax",  # not sent on form posts that start on other sites
            # Only over https when we're served over https (always, once deployed).
            secure=request.url.scheme == "https" or settings.public_base_url.startswith("https://"),
        )
        return response

    async def member_post(request: Request, role: str | None = None) -> tuple[AppAccount, dict[str, str], Any]:
        """Common checks for every signed-in action. Returns (account, form fields, raw form)."""
        enabled()
        raw = await request.form()
        form = {k: str(v) for k, v in raw.items()}
        if not same_origin(request) or not enabled().csrf_ok(request.cookies.get(COOKIE), form.get("csrf")):
            raise HTTPException(status_code=403, detail="This form has expired. Go back, reload the page and try again.")
        account = await current_account(request)
        if account is None:
            raise HTTPException(status_code=303, headers={"Location": "/app/login"})
        if role is not None and (account.role != role or not account.approved):
            raise HTTPException(status_code=403, detail="Your account can't do that.")
        return account, form, raw

    # ---------- rendering ----------

    def page(request: Request, name: str, account: AppAccount | None = None, status: int = 200, **ctx: Any) -> Response:
        token = request.cookies.get(COOKIE)
        base = {
            "account": account,
            "csrf": enabled().csrf_token(token) if token and account else "",
            "roles": forms.ROLES,
            "phone": settings.twilio_phone_number,
            "phone_display": display_phone(settings.twilio_phone_number),
            "sms_enabled": settings.sms_enabled,
            "status": STATUS,
            "form": {},
            "errors": {},
        }
        response = TEMPLATES.TemplateResponse(request, name, {**base, **ctx}, status_code=status)
        response.headers.update(SECURITY_HEADERS)
        return response

    async def role_page(
        request: Request, account: AppAccount, view: str = "home", status: int = 200, **override: Any
    ) -> Response:
        """Build a signed-in screen for this account's role.

        Each role has two tabs: view="home" (what's happening) and view="form"
        (a restaurant's new-donation form, or a shelter's or volunteer's details).
        Also used to show a form again with its error messages (`override`).
        """
        if not account.approved:
            return page(request, "pending.html", account, status=status)
        repo = container(request).repo
        right_now = now()
        today = right_now.replace(hour=0, minute=0, second=0, microsecond=0)
        ctx: dict[str, Any] = {
            "message": MESSAGES.get(request.query_params.get("m", ""), ""),
            "today": today.date(),
            "tabs": TABS[account.role],
            "active_tab": "/app/home" if view == "home" else TABS[account.role][1][1],
        }
        if account.role == "restaurant":
            r = await repo.restaurant_by_phone(account.phone)
            pickups = await repo.pickups_for("restaurant_id", r.id, today - timedelta(days=7)) if r else []
            open_ = [p for p in pickups if p.pickup_end >= right_now and p.status not in ("completed", "cancelled")]
            ctx |= {
                "open_pickups": open_,
                "past_pickups": sorted((p for p in pickups if p not in open_), key=lambda p: p.pickup_start, reverse=True),
                "week_count": len(pickups),
                "week_servings": sum(p.servings for p in pickups),
                "form": {"business_name": r.name if r else account.name, "contact_name": r.contact_name if r else "",
                         "address": r.address if r else "", "date": right_now.date().isoformat()},
                "tags": [], "food_tags": FOOD_TAGS, "min_date": right_now.date().isoformat(),
                "max_date": (right_now.date() + timedelta(days=MAX_DAYS_AHEAD)).isoformat(),
                "has_address": bool(r and r.address),
            }
            template = "restaurant.html" if view == "home" else "restaurant_new.html"
        elif account.role == "shelter":
            s = await repo.shelter_by_phone(account.phone)
            ctx |= {
                "shelter": s,
                "pickups": await repo.pickups_for("shelter_id", s.id, today) if s else [],
                "form": {"name": s.name if s else account.name, "contact_name": s.contact_name if s else "",
                         "address": s.address if s else "", "capacity": s.capacity if s else "",
                         "receiving_start": s.receiving_start if s else "09:00",
                         "receiving_end": s.receiving_end if s else "17:00", "active": s.active if s else True},
                "needs": s.needs if s else [], "rules": s.dietary_restrictions if s else [],
                "need_options": forms.SHELTER_NEEDS, "rule_options": forms.DIET_RULES,
            }
            template = "shelter.html" if view == "home" else "shelter_profile.html"
        else:
            v = await repo.volunteer_by_phone(account.phone)
            offered = await repo.offered_pickup_for_volunteer(v.id) if v else None
            mine = await repo.pickups_for("volunteer_id", v.id, today) if v else []
            ctx |= {
                "volunteer": v,
                "availability": display.availability_summary(v.availability) if v else "",
                "offered": await repo.get_pickup(offered.id) if offered else None,  # with restaurant and shelter loaded
                "upcoming": [p for p in mine if p.status == "accepted"],
                "delivered": [p for p in mine if p.status == "completed"],
                "form": {"name": v.name if v else account.name, "neighborhoods": ", ".join(v.neighborhoods) if v else "",
                         "has_car": v.has_car if v else False, "active": v.active if v else True},
                "slots": {slot["day"]: slot for slot in (v.availability if v else [])}, "days": forms.DAYS,
            }
            template = "volunteer.html" if view == "home" else "volunteer_profile.html"
        return page(request, template, account, status=status, **{**ctx, **override})

    # ---------- public pages ----------

    @router.get("", response_class=HTMLResponse)
    async def start(request: Request) -> Response:
        if await current_account(request):
            return RedirectResponse("/app/home", status_code=303)
        return page(request, "start.html")

    @router.get("/signup", response_class=HTMLResponse)
    async def signup_page(request: Request, role: str = "") -> Response:
        enabled()
        return page(request, "signup.html", form={"role": role if role in forms.ROLES else ""})

    @router.post("/signup")
    async def signup(request: Request) -> Response:
        enabled()
        if not same_origin(request):
            raise HTTPException(status_code=403, detail="cross-site form post rejected")
        form = {k: str(v) for k, v in (await request.form()).items()}
        shown = {k: v for k, v in form.items() if not k.startswith("password")}  # never echo a password back
        if not signup_limiter.allow(client_key(request)):
            return page(request, "signup.html", status=429, form=shown,
                        errors={"form": "Too many sign-ups from this connection. Try again in an hour."})
        data, errors = forms.parse_signup(form)
        if data is None:
            return page(request, "signup.html", status=422, form=shown, errors=errors)
        repo = container(request).repo
        if await repo.account_by_phone(data.phone):
            return page(request, "signup.html", status=422, form=shown,
                        errors={"phone": "This number already has an account. Sign in instead."})
        lookup = {"restaurant": repo.restaurant_by_phone, "shelter": repo.shelter_by_phone,
                  "volunteer": repo.volunteer_by_phone}[data.role]
        # Records already exist for this number (e.g. from a phone call): a coordinator
        # must confirm this person is really them before the account can see them.
        needs_approval = await lookup(data.phone) is not None
        # scrypt takes ~50 ms of CPU; run it on a worker thread so other requests
        # (and live phone calls on the same server) aren't held up meanwhile.
        hashed = await asyncio.to_thread(hash_password, data.password)
        try:
            account = await repo.create_account(data.phone, data.role, data.name, hashed, approved=not needs_approval)
        except IntegrityError:  # two sign-ups for the same number at the same moment
            return page(request, "signup.html", status=422, form=shown,
                        errors={"phone": "This number already has an account. Sign in instead."})
        log.info("app account %s created (%s, approved=%s)", account.id, data.role, account.approved)
        return signed_in_response(request, account.id, "/app/home?m=welcome")

    @router.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request) -> Response:
        enabled()
        return page(request, "login.html")

    @router.post("/login")
    async def login(request: Request) -> Response:
        enabled()
        if not same_origin(request):
            raise HTTPException(status_code=403, detail="cross-site form post rejected")
        form = {k: str(v) for k, v in (await request.form()).items()}
        phone = normalize_phone(form.get("phone", ""))
        shown = {"phone": form.get("phone", "")}
        if not (login_limiter.allow(client_key(request)) and login_limiter.allow("phone:" + phone)):
            return page(request, "login.html", status=429, form=shown,
                        errors={"form": "Too many tries. Wait 15 minutes and try again."})
        account = await container(request).repo.account_by_phone(phone) if phone else None
        # Check a password even when the number is unknown, so both mistakes take
        # the same time and the page can't be used to find out who has an account.
        ok = await asyncio.to_thread(verify_password, form.get("password", ""),
                                     account.password_hash if account else DUMMY_HASH)
        if account is None or not ok:
            return page(request, "login.html", status=401, form=shown,
                        errors={"form": "That phone number and password don't match."})
        await container(request).repo.update_account(account.id, last_login_at=now())
        return signed_in_response(request, account.id, "/app/home")

    @router.post("/logout")
    async def logout(request: Request) -> Response:
        await member_post(request)
        response = RedirectResponse("/app", status_code=303)
        response.delete_cookie(COOKIE, path="/app")
        return response

    # ---------- signed-in screens ----------

    async def signed_in_get(request: Request, view: str, roles: tuple[str, ...]) -> Response:
        account = await current_account(request)
        if account is None:
            return RedirectResponse("/app/login", status_code=303)
        if account.role not in roles:
            return RedirectResponse("/app/home", status_code=303)
        return await role_page(request, account, view)

    @router.get("/home", response_class=HTMLResponse)
    async def home(request: Request) -> Response:
        return await signed_in_get(request, "home", tuple(forms.ROLES))

    @router.get("/donate", response_class=HTMLResponse)
    async def donate_page(request: Request) -> Response:
        return await signed_in_get(request, "form", ("restaurant",))

    @router.get("/profile", response_class=HTMLResponse)
    async def profile_page(request: Request) -> Response:
        return await signed_in_get(request, "form", ("shelter", "volunteer"))

    @router.post("/donate")
    async def donate(request: Request) -> Response:
        account, form, raw = await member_post(request, "restaurant")
        tags = [str(t) for t in raw.getlist("tags")]
        if not donate_limiter.allow(f"account:{account.id}"):
            return await role_page(request, account, "form", status=429, form=form, tags=tags,
                                   errors={"form": "That's a lot of donations in one hour. Please call us instead."})
        form["phone"] = account.phone  # always the signed-in number, whatever the form says
        donation, errors = parse_donation(form, tags, now())
        if donation is None:
            return await role_page(request, account, "form", status=422, form=form, tags=tags, errors=errors)
        c = container(request)
        pickup = await book_donation(
            c.repo, c.geocoder, account.phone,
            source_id=f"app-{uuid.uuid4().hex[:12]}", language="en",
            business_name=donation.business_name, contact_name=donation.contact_name,
            items=donation.items, quantity=donation.quantity, servings=donation.servings,
            food_tags=donation.food_tags, start=donation.start, end=donation.end,
            address=donation.address, notes=("[app] " + donation.notes).strip(),
        )
        c.followup.donation_logged_background(pickup.id)  # match + offer, same as a phone booking
        if c.sheets is not None:
            try:
                await c.sheets.log_contact("Restaurant", donation.business_name, account.phone,
                                           f"[app] {donation.items}, {donation.quantity}")
            except Exception:  # the spreadsheet is a convenience; never fail a booking over it
                log.warning("Sheets log failed for app booking", exc_info=True)
        return RedirectResponse("/app/home?m=posted", status_code=303)

    @router.post("/profile")
    async def save_profile(request: Request) -> Response:
        """Save a shelter's or a volunteer's details (whichever this account is)."""
        account, form, raw = await member_post(request)
        if not account.approved or account.role not in ("shelter", "volunteer"):
            raise HTTPException(status_code=403, detail="Your account can't do that.")
        c = container(request)
        if account.role == "shelter":
            needs, rules = [str(x) for x in raw.getlist("needs")], [str(x) for x in raw.getlist("rules")]
            fields, errors = forms.parse_shelter_profile(form, needs, rules)
            if fields is None:
                return await role_page(request, account, "form", status=422, form=form, needs=needs, rules=rules,
                                       errors=errors)
            existing = await c.repo.shelter_by_phone(account.phone)
            if existing is None or existing.address != fields["address"] or existing.lat is None:
                # Only look the address up when it changed: the free geocoder allows one request a second.
                fields["lat"], fields["lon"] = await safe_geocode(c.geocoder, fields["address"])
            await c.repo.upsert_shelter(account.phone, **fields)
        else:
            days = [str(d) for d in raw.getlist("days")]
            fields, errors = forms.parse_volunteer_profile(form, days)
            if fields is None:
                slots = {d: {"start": form.get(f"start_{d}", ""), "end": form.get(f"end_{d}", "")} for d in days}
                return await role_page(request, account, "form", status=422, form=form, slots=slots, errors=errors)
            # Same as the phone agent: the volunteer's location is the centre of their first neighbourhood.
            fields["lat"], fields["lon"] = await safe_geocode(c.geocoder, f"{fields['neighborhoods'][0]}, New York, NY")
            await c.repo.upsert_volunteer(account.phone, **fields)
        return RedirectResponse("/app/home?m=saved", status_code=303)

    async def volunteer_pickup(request: Request, pickup_id: int, status: str) -> tuple[Any, Pickup]:
        """The pickup, if it's assigned to this volunteer and in the expected state."""
        account, _form, _raw = await member_post(request, "volunteer")
        c = container(request)
        volunteer = await c.repo.volunteer_by_phone(account.phone)
        pickup = await c.repo.get_pickup(pickup_id)
        # Same answer for "not yours" and "doesn't exist", so ids can't be probed.
        if volunteer is None or pickup is None or pickup.volunteer_id != volunteer.id:
            raise HTTPException(status_code=404)
        if pickup.status != status:
            # Already handled: e.g. the 15-minute timeout passed it to someone else.
            raise HTTPException(status_code=409, detail="This pickup has changed. Go back and reload the page.")
        return c, pickup

    @router.post("/pickups/{pickup_id}/accept")
    async def accept(request: Request, pickup_id: int) -> Response:
        c, pickup = await volunteer_pickup(request, pickup_id, "offered")
        await c.followup.accept(pickup.id)
        return RedirectResponse("/app/home?m=accepted", status_code=303)

    @router.post("/pickups/{pickup_id}/decline")
    async def decline(request: Request, pickup_id: int) -> Response:
        c, pickup = await volunteer_pickup(request, pickup_id, "offered")
        await c.followup.offer_next(pickup.id)  # same as replying NO by text
        return RedirectResponse("/app/home?m=declined", status_code=303)

    @router.post("/pickups/{pickup_id}/done")
    async def done(request: Request, pickup_id: int) -> Response:
        c, pickup = await volunteer_pickup(request, pickup_id, "accepted")
        await c.followup.complete(pickup.id)
        return RedirectResponse("/app/home?m=done", status_code=303)

    # ---------- installable app (PWA) files ----------

    @router.get("/manifest.webmanifest")
    async def manifest() -> Response:
        enabled()
        return FileResponse(STATIC_DIR / "manifest.webmanifest", media_type="application/manifest+json")

    @router.get("/sw.js")
    async def service_worker() -> Response:
        # Served from /app/ (not /app/static/) because a service worker can only
        # control pages at or below its own folder.
        enabled()
        return FileResponse(STATIC_DIR / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})

    @router.get("/offline", response_class=HTMLResponse)
    async def offline(request: Request) -> Response:
        return page(request, "offline.html")

    return router
