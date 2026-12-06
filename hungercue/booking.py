"""Saving a donation: shared by the phone agent's log_donation tool and the web form.

Both entry points end in the same place (a restaurant row, a pickup row,
then matching), so the saving lives here once instead of twice. Each caller
does its own input checking first: the phone tool checks what the LLM
filled in, the web form checks what a person typed.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime

from hungercue.db.models import Pickup
from hungercue.db.repo import Repo

log = logging.getLogger(__name__)

# Turns an address into (latitude, longitude), or None if it can't be found.
Geocoder = Callable[[str], Awaitable[tuple[float, float] | None]]


async def safe_geocode(geocode: Geocoder | None, text: str | None) -> tuple[float | None, float | None]:
    """Look up an address, but never let a failed lookup block a booking."""
    if not text or geocode is None:
        return None, None
    try:
        point = await geocode(text)
    except Exception as e:  # geocoding is a nice-to-have; matching falls back without it
        log.warning("geocode failed for %r: %s", text, e)
        return None, None
    return point if point else (None, None)


async def book_donation(
    repo: Repo,
    geocode: Geocoder | None,
    phone: str,
    *,
    source_id: str,
    language: str,
    business_name: str | None,
    contact_name: str | None,
    items: str,
    quantity: str,
    servings: int,
    food_tags: list[str],
    start: datetime,
    end: datetime,
    address: str,
    notes: str,
) -> Pickup:
    """Create or update the restaurant (keyed by phone) and add one pickup for it.

    source_id is the Twilio call SID for phone bookings, or "web-..." for the form,
    so a coordinator can always tell where a pickup came from.
    """
    lat, lon = await safe_geocode(geocode, address)
    restaurant = await repo.upsert_restaurant(
        phone,
        name=business_name or None,
        contact_name=contact_name or None,
        address=address,
        lat=lat,
        lon=lon,
        language=language,
    )
    return await repo.create_pickup(
        restaurant.id,
        items=items,
        quantity=quantity,
        servings=max(0, servings),
        food_tags=[t.lower() for t in food_tags],
        pickup_start=start,
        pickup_end=end,
        address=address,
        lat=lat,
        lon=lon,
        notes=notes,
        call_sid=source_id,
    )
