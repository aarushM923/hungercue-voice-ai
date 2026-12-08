"""Add a few made-up shelters and volunteers so a demo call has something to match.

  .venv/bin/python -m scripts.seed_demo

A fresh database has no shelters or volunteers, so a donation booked on a demo
call stays "unmatched". This adds three shelters and three volunteers in
Brooklyn. Every phone number is a 555-01xx number, a range reserved for fiction,
so no real person is ever texted. Running it twice changes nothing (it updates
by phone number). It uses DATABASE_URL from .env, like the server.
"""

from __future__ import annotations

import asyncio

from hungercue.config import Settings
from hungercue.db.repo import Repo
from hungercue.db.session import Database

ALL_WEEK = [{"day": d, "start": "08:00", "end": "22:00"} for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")]

# Coordinates are approximate, so the demo doesn't depend on a geocoding service.
SHELTERS = [
    {"phone": "+12125550101", "name": "Demo Shelter: Williamsburg Community Pantry", "contact_name": "Dana",
     "address": "200 Grand Street, Brooklyn", "lat": 40.7142, "lon": -73.9614, "capacity": 80,
     "needs": ["prepared meals", "produce", "bread"], "dietary_restrictions": [],
     "receiving_start": "08:00", "receiving_end": "22:00"},
    {"phone": "+12125550102", "name": "Demo Shelter: Bushwick Family Center", "contact_name": "Luis",
     "address": "1000 Broadway, Brooklyn", "lat": 40.6955, "lon": -73.9338, "capacity": 50,
     "needs": ["prepared meals", "dairy"], "dietary_restrictions": ["halal"],
     "receiving_start": "10:00", "receiving_end": "20:00"},
    {"phone": "+12125550103", "name": "Demo Shelter: Greenpoint Youth House", "contact_name": "Mia",
     "address": "100 Manhattan Avenue, Brooklyn", "lat": 40.7290, "lon": -73.9513, "capacity": 40,
     "needs": ["bread", "produce"], "dietary_restrictions": ["nut free"],
     "receiving_start": "09:00", "receiving_end": "21:00"},
]

VOLUNTEERS = [
    {"phone": "+12125550111", "name": "Demo Volunteer Alex", "neighborhoods": ["Williamsburg"],
     "lat": 40.7081, "lon": -73.9571, "has_car": True, "availability": ALL_WEEK},
    {"phone": "+12125550112", "name": "Demo Volunteer Priya", "neighborhoods": ["Bushwick"],
     "lat": 40.6944, "lon": -73.9213, "has_car": False, "availability": ALL_WEEK},
    {"phone": "+12125550113", "name": "Demo Volunteer Jordan", "neighborhoods": ["Greenpoint"],
     "lat": 40.7304, "lon": -73.9515, "has_car": True, "availability": ALL_WEEK},
]


async def seed(repo: Repo) -> tuple[int, int]:
    """Insert or update the demo rows. Returns (shelters, volunteers) written."""
    for s in SHELTERS:
        await repo.upsert_shelter(s["phone"], **{k: v for k, v in s.items() if k != "phone"})
    for v in VOLUNTEERS:
        await repo.upsert_volunteer(v["phone"], **{k: val for k, val in v.items() if k != "phone"})
    return len(SHELTERS), len(VOLUNTEERS)


async def main() -> None:
    db = Database(Settings().database_url)
    await db.create_tables()
    try:
        shelters, volunteers = await seed(Repo(db))
        print(f"Demo data ready: {shelters} shelters, {volunteers} volunteers.")
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
