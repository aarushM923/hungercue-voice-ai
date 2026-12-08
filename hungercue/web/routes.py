"""Public pages: the home page (tap to call) and the online donation form.

GET  /            home page: the number, how it works for each kind of caller, the form
POST /donate      book a pickup from the form, then redirect to /thanks
GET  /thanks      confirmation

A web booking goes through the same book_donation() as a phone booking and
then the same matching and follow-up, so coordinators see it on the
dashboard like any other pickup (its source id starts with "web-").
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from hungercue.booking import book_donation
from hungercue.config import Settings
from hungercue.timeutil import now_local
from hungercue.web.donation_form import FOOD_TAGS, MAX_DAYS_AHEAD, RateLimiter, parse_donation

log = logging.getLogger(__name__)
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
HONEYPOT = "website"  # hidden field: people never see it, simple spam bots fill it in


def display_phone(e164: str) -> str:
    """'+18889583920' -> '(888) 958-3920' for showing on the page."""
    d = e164[-10:]
    return f"({d[:3]}) {d[3:6]}-{d[6:]}" if len(d) == 10 and d.isdigit() else e164


def client_key(request: Request) -> str:
    """Who is submitting, for the rate limit.

    On Fly.io every request arrives from Fly's proxy, so the real visitor's
    address is in the Fly-Client-IP header (which Fly sets itself, overwriting
    anything the visitor sent). Locally there's no proxy, so use the socket.
    """
    return request.headers.get("fly-client-ip") or (request.client.host if request.client else "unknown")


def build_public_router(settings: Settings, limiter: RateLimiter | None = None) -> APIRouter:
    router = APIRouter()
    limiter = limiter or RateLimiter()

    def page(request: Request, name: str, status: int = 200, **ctx: Any) -> Response:
        now = now_local(settings.timezone)
        base = {
            "phone": settings.twilio_phone_number,
            "phone_display": display_phone(settings.twilio_phone_number),
            "sms_enabled": settings.sms_enabled,
            "food_tags": FOOD_TAGS,
            "today": now.date().isoformat(),
            "max_date": (now.date() + timedelta(days=MAX_DAYS_AHEAD)).isoformat(),
            "honeypot": HONEYPOT,
        }
        return TEMPLATES.TemplateResponse(request, name, {**base, **ctx}, status_code=status)

    @router.get("/", response_class=HTMLResponse)
    async def home(request: Request) -> Response:
        return page(request, "home.html", form={}, errors={}, tags=[])

    @router.post("/donate")
    async def donate(request: Request) -> Response:
        raw = await request.form()
        form = {k: str(v) for k, v in raw.items() if k != "tags"}
        tags = [str(t) for t in raw.getlist("tags")]
        if form.get(HONEYPOT):
            # A bot filled the invisible field. Act as if it worked so it learns nothing.
            return RedirectResponse("/thanks", status_code=303)
        if not limiter.allow(client_key(request)):
            return page(request, "home.html", status=429, form=form, tags=tags,
                        errors={"form": "Too many bookings from this connection. Please call us instead."})

        donation, errors = parse_donation(form, tags, now_local(settings.timezone))
        if donation is None:
            # 422 = "I understood the request but the data is wrong". The page is shown
            # again with what they typed still filled in and a message next to each problem.
            return page(request, "home.html", status=422, form=form, errors=errors, tags=tags)

        container = request.app.state.container
        pickup = await book_donation(
            container.repo,
            container.geocoder,
            donation.phone,
            source_id=f"web-{uuid.uuid4().hex[:12]}",
            language="en",
            business_name=donation.business_name,
            contact_name=donation.contact_name,
            items=donation.items,
            quantity=donation.quantity,
            servings=donation.servings,
            food_tags=donation.food_tags,
            start=donation.start,
            end=donation.end,
            address=donation.address,
            notes=("[web form] " + donation.notes).strip(),
        )
        # Same as a phone booking: match a shelter and volunteer in the background.
        container.followup.donation_logged_background(pickup.id)
        if container.sheets is not None:
            note = f"[web form] {donation.items}, {donation.quantity}"
            try:
                await container.sheets.log_contact("Restaurant", donation.business_name, donation.phone, note)
            except Exception:  # the spreadsheet is a convenience; never fail a booking over it
                log.warning("Sheets log failed for web booking", exc_info=True)
        # Post/Redirect/Get: refreshing the thank-you page can't submit the form twice.
        return RedirectResponse("/thanks", status_code=303)

    @router.get("/thanks", response_class=HTMLResponse)
    async def thanks(request: Request) -> Response:
        return page(request, "thanks.html")

    return router
