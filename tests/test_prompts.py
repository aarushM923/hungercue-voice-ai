from datetime import datetime

from hungercue.db.repo import CallerProfile
from hungercue.llm.prompts import CALL_SECTION_MARKER, build_system_prompt, greeting, short_street


def test_system_prompt_includes_date_and_caller() -> None:
    p = build_system_prompt(datetime(2026, 11, 3, 14, 5), CallerProfile("restaurant", 1, "Bagel Shop", "", "Restaurant 'Bagel Shop'."), "es", "+1212")
    assert "2026-11-03 14:05 (Tuesday)" in p and "RETURNING RESTAURANT" in p and "Spanish" in p
    assert "Unknown caller" in build_system_prompt(datetime(2026, 1, 1), CallerProfile(""), "en", "")


def test_greetings() -> None:
    bagel = CallerProfile("restaurant", 1, "the bagel shop", "200 W 112th St, New York")
    assert greeting(bagel) == "Hi, this is HungerCue. Is this another pickup from the bagel shop on 112th?"
    assert "donate food" in greeting(CallerProfile(""))
    assert greeting(CallerProfile("volunteer", 2, "Ana")).startswith("Hi Ana")
    assert greeting(CallerProfile(""), "es").startswith("Hola")
    assert "the bagel shop" in greeting(bagel, "es")
    assert short_street("Main Street") == "Main Street"


def test_per_call_details_come_last_so_the_prefix_is_cacheable() -> None:
    a = build_system_prompt(datetime(2026, 11, 3, 14, 5), CallerProfile("restaurant", 1, "Bagel Shop", "", "x"), "es", "+1212")
    b = build_system_prompt(datetime(2026, 12, 25, 9, 0), CallerProfile(""), "en", "+1999")
    head_a, tail_a = a.split(CALL_SECTION_MARKER)
    head_b, _ = b.split(CALL_SECTION_MARKER)
    assert head_a == head_b  # identical opening on every call: OpenAI can reuse its cached work
    assert "Spanish" in tail_a and "2026-11-03 14:05" in tail_a and "Bagel Shop" not in head_a


def test_prompt_asks_new_shelters_for_name_first_and_caps_corrections() -> None:
    # Full eval Dec 7 2026: S058 confirmed every detail except the shelter name, then
    # the caller hung up before it could be asked; S048 read back a misheard name five
    # times and saved nothing. The prompt now covers both.
    p = build_system_prompt(datetime(2026, 12, 7), CallerProfile(""), "es", "")
    shelter = p[p.index("SHELTER:"):p.index("VOLUNTEER:")]
    assert shelter.index("name and street address") < shelter.index("capacity")
    assert "NAME UNCONFIRMED" in p and "three times in total" in p
    # S091: the model said "I have updated your details" after a rejected save.
    assert "only say something is saved" in p and "NOT SAVED" in p


def test_volunteers_must_confirm_and_be_in_new_york_city() -> None:
    p = build_system_prompt(datetime(2026, 12, 7), CallerProfile(""), "en", "")
    volunteer = p[p.index("VOLUNTEER:"):p.index("CHECKLIST RULE:")]
    assert "confirmed_by_caller=true" in volunteer and "only serve New York City" in volunteer
