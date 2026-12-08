"""Tool handler tests against a temporary database."""

import json
from datetime import datetime

from hungercue.db.repo import Repo
from hungercue.llm.tools import TOOL_SCHEMAS, ToolContext, run_tool
from hungercue.state.session_store import CallState

# Tests run "on" Nov 3 2026 at 10 AM, so their Nov 4 pickups are in the future.
TEST_NOW = datetime(2026, 11, 3, 10, 0)



BASE = {
    "business_name": "Deli", "contact_name": "Sam", "items": "soup", "quantity": "2 pots", "servings_estimate": 30,
    "food_tags": [], "pickup_date": "2026-11-04", "pickup_start": "15:00", "pickup_end": "16:00",
    "address": "1 Main St", "notes": "", "confirmed_by_caller": True,
}


def ctx_for(repo: Repo, phone: str = "+12125550100", **kw) -> ToolContext:
    kw.setdefault("now", lambda: TEST_NOW)
    return ToolContext(repo=repo, state=CallState(call_sid="CA1", from_number=phone), **kw)


async def call(ctx: ToolContext, name: str, args: dict) -> dict:
    return json.loads(await run_tool(ctx, name, json.dumps(args)))


def test_schemas_are_strict_and_complete() -> None:
    for t in TOOL_SCHEMAS:
        params = t["function"]["parameters"]
        assert t["function"]["strict"] and params["additionalProperties"] is False
        assert set(params["required"]) == set(params["properties"])


async def test_donation_requires_confirmation_and_valid_times(repo: Repo) -> None:
    ctx = ctx_for(repo)
    assert "Read the details back" in (await call(ctx, "log_donation", {**BASE, "confirmed_by_caller": False}))["error"]
    assert "after the start" in (await call(ctx, "log_donation", {**BASE, "pickup_end": "14:00"}))["error"]
    assert "unclear" in (await call(ctx, "log_donation", {**BASE, "pickup_date": "tomorrow"}))["error"]
    assert "address" in (await call(ctx, "log_donation", {**BASE, "address": ""}))["error"]
    assert ctx.state.pickup_id is None


async def test_donation_geocodes_and_hooks(repo: Repo) -> None:
    async def geocode(text: str):
        return (40.8, -73.96)

    ctx = ctx_for(repo, geocode=geocode)
    out = await call(ctx, "log_donation", BASE)
    p = await repo.get_pickup(out["pickup_id"])
    assert (p.lat, p.lon) == (40.8, -73.96) and p.restaurant.contact_name == "Sam"


async def test_geocode_failure_does_not_block_booking(repo: Repo) -> None:
    async def broken(text: str):
        raise RuntimeError("down")

    out = await call(ctx_for(repo, geocode=broken), "log_donation", BASE)
    assert out["ok"]


async def test_update_shelter_and_hook(repo: Repo) -> None:
    seen = []

    async def hook(kind, data):
        seen.append((kind, data["capacity"]))

    ctx = ctx_for(repo, "+12125550111", on_directory_update=hook)
    args = {"name": "Hope House", "contact_name": None, "address": "5 Elm St", "capacity": 60, "needs": ["Produce"],
            "dietary_restrictions": ["Halal"], "receiving_start": "10:00", "receiving_end": "18:00"}
    assert (await call(ctx, "update_shelter", args))["ok"]
    s = (await repo.active_shelters())[0]
    assert s.needs == ["produce"] and s.dietary_restrictions == ["halal"] and s.receiving_end == "18:00"
    assert seen == [("shelter", 60)] and ctx.state.outcome == "shelter_updated"
    # A successful save settles the caller type, which the background guess can't override.
    assert ctx.state.caller_type == "shelter" and ctx.state.caller_type_confirmed
    assert not (await call(ctx, "update_shelter", {**args, "receiving_start": "10am"}))["ok"]


async def test_new_restaurant_must_give_its_name(repo: Repo) -> None:
    ctx = ctx_for(repo, "+12125550144")
    r = await call(ctx, "log_donation", {**BASE, "business_name": ""})
    assert not r["ok"] and "name" in r["error"]
    assert r["error"].startswith("NOT SAVED") and "call log_donation again" in r["error"]  # S091, Dec 7 2026
    await repo.upsert_restaurant("+12125550144", name="Sunrise Bagels")
    assert (await call(ctx, "log_donation", {**BASE, "business_name": ""}))["ok"]  # name already on file


async def test_new_shelter_must_give_name_and_address(repo: Repo) -> None:
    ctx = ctx_for(repo, "+12125550133")
    args = {"name": "Hope House", "contact_name": None, "address": "", "capacity": 60, "needs": ["produce"],
            "dietary_restrictions": [], "receiving_start": "10:00", "receiving_end": "18:00"}
    r = await call(ctx, "update_shelter", args)
    assert not r["ok"] and "street address" in r["error"] and "name" not in r["error"]
    assert r["error"].startswith("NOT SAVED") and "call update_shelter again" in r["error"]
    assert await repo.shelter_by_phone("+12125550133") is None  # nothing half-saved
    assert (await call(ctx, "update_shelter", {**args, "address": "5 Elm St"}))["ok"]
    # Once on file, a later update doesn't need to repeat them.
    assert (await call(ctx, "update_shelter", {**args, "name": None, "address": None, "capacity": 40}))["ok"]
    s = await repo.shelter_by_phone("+12125550133")
    assert s.address == "5 Elm St" and s.name == "Hope House" and s.capacity == 40


async def test_update_volunteer_drops_bad_slots(repo: Repo) -> None:
    ctx = ctx_for(repo, "+12125550122")
    args = {"name": "Ana", "availability": [{"day": "mon", "start": "09:00", "end": "12:00"},
                                            {"day": "tue", "start": "nine", "end": "12:00"}],
            "neighborhoods": ["Harlem"], "has_car": True, "confirmed_by_caller": True}
    assert (await call(ctx, "update_volunteer", args))["ok"]
    v = (await repo.active_volunteers())[0]
    assert v.availability == [{"day": "mon", "start": "09:00", "end": "12:00"}] and v.has_car


async def test_actions_and_errors(repo: Repo) -> None:
    ctx = ctx_for(repo)
    await call(ctx, "transfer_to_human", {"reason": "asked"})
    assert ctx.pending_action == "transferred" and ctx.state.outcome == "transferred"
    await call(ctx, "end_call", {"reason": "done"})
    assert ctx.pending_action == "end_call" and ctx.state.outcome == "transferred"
    assert "unknown tool" in (await call(ctx, "nope", {}))["error"]
    assert "internal error" in (await call(ctx, "transfer_to_human", {"wrong_arg": 1}))["error"]
    assert ctx.calls == ["transfer_to_human", "end_call", "nope", "transfer_to_human"]


async def test_pickup_window_that_already_ended_is_not_saved(repo: Repo) -> None:
    # Live test call 1 (Dec 7 2026, 9:15 PM): "between four and six" was booked for
    # 4 to 6 PM the same day, already over, so it could never be matched.
    evening = datetime(2026, 11, 4, 21, 15)
    ctx = ctx_for(repo, now=lambda: evening)
    r = await call(ctx, "log_donation", BASE)  # Nov 4, 15:00 to 16:00
    assert not r["ok"] and r["error"].startswith("NOT SAVED") and "already ended" in r["error"]
    assert "21:15" in r["error"]  # the model is told the time, so it can ask "tomorrow?"
    assert (await call(ctx, "log_donation", {**BASE, "pickup_date": "2026-11-05"}))["ok"]


VOLUNTEER = {"name": "Preeti", "availability": [{"day": "sat", "start": "09:00", "end": "17:00"}],
             "neighborhoods": ["Park Slope"], "has_car": True, "confirmed_by_caller": True}


async def test_volunteer_is_not_saved_before_the_read_back(repo: Repo) -> None:
    # Live test call 6 (Dec 7 2026) saved a volunteer without reading anything back.
    ctx = ctx_for(repo, "+12125550133")
    r = await call(ctx, "update_volunteer", {**VOLUNTEER, "confirmed_by_caller": False})
    assert not r["ok"] and r["error"].startswith("NOT SAVED") and "read the details back" in r["error"].lower()
    assert await repo.active_volunteers() == []
    assert (await call(ctx, "update_volunteer", VOLUNTEER))["ok"]


async def test_volunteer_outside_new_york_city_is_not_saved(repo: Repo) -> None:
    # Live test calls 5 and 6 (Dec 7 2026) saved volunteers for "New Jersey City" and "New Jersey".
    ctx = ctx_for(repo, "+12125550134")
    r = await call(ctx, "update_volunteer", {**VOLUNTEER, "neighborhoods": ["New Jersey City"]})
    assert not r["ok"] and "outside New York City" in r["error"]
    assert await repo.active_volunteers() == []
    # Long Island City is in Queens, so it is fine.
    assert (await call(ctx, "update_volunteer", {**VOLUNTEER, "neighborhoods": ["Long Island City"]}))["ok"]
