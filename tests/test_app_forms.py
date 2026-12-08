"""Web app form checks: sign-up, shelter profile, volunteer profile."""

from hungercue.app.forms import parse_shelter_profile, parse_signup, parse_volunteer_profile

SIGNUP = {"phone": "(212) 555-0100", "role": "restaurant", "name": "Sunrise  Bagels",
          "password": "bagels on 112th", "password2": "bagels on 112th"}


def test_signup_ok() -> None:
    s, errors = parse_signup(SIGNUP)
    assert errors == {} and s is not None
    assert s.phone == "+12125550100" and s.role == "restaurant" and s.name == "Sunrise Bagels"


def test_signup_problems() -> None:
    _, errors = parse_signup({"phone": "12", "role": "admin", "name": " ", "password": "short", "password2": ""})
    assert set(errors) == {"phone", "role", "name", "password"}
    _, errors = parse_signup({**SIGNUP, "password2": "something else"})
    assert set(errors) == {"password2"}


SHELTER = {"name": "Harlem Hope", "contact_name": "Rosa", "address": "120 W 125th St", "capacity": "60",
           "receiving_start": "9:00", "receiving_end": "17:30", "active": "on"}


def test_shelter_profile_ok_and_unknown_options_dropped() -> None:
    fields, errors = parse_shelter_profile(SHELTER, ["produce", "caviar"], ["halal", "made up"])
    assert errors == {} and fields is not None
    assert fields["capacity"] == 60 and fields["needs"] == ["produce"] and fields["dietary_restrictions"] == ["halal"]
    assert fields["receiving_start"] == "09:00" and fields["receiving_end"] == "17:30" and fields["active"] is True
    fields, _ = parse_shelter_profile({**SHELTER, "active": ""}, [], [])
    assert fields is not None and fields["active"] is False


def test_shelter_profile_problems() -> None:
    _, errors = parse_shelter_profile({"capacity": "-5", "receiving_start": "17:00", "receiving_end": "09:00"}, [], [])
    assert set(errors) == {"name", "address", "capacity", "receiving_start"}
    _, errors = parse_shelter_profile({**SHELTER, "capacity": "999999", "receiving_end": "soon"}, [], [])
    assert set(errors) == {"capacity", "receiving_start"}


VOLUNTEER = {"name": "Dev", "neighborhoods": "Harlem, park slope", "has_car": "on", "active": "on",
             "start_mon": "17:00", "end_mon": "20:00", "start_sat": "10:00", "end_sat": "14:00"}


def test_volunteer_profile_ok() -> None:
    fields, errors = parse_volunteer_profile(VOLUNTEER, ["mon", "sat"])
    assert errors == {} and fields is not None
    assert fields["has_car"] is True and fields["active"] is True
    assert fields["neighborhoods"][0] == "Harlem"
    assert fields["availability"] == [{"day": "mon", "start": "17:00", "end": "20:00"},
                                      {"day": "sat", "start": "10:00", "end": "14:00"}]
    fields, _ = parse_volunteer_profile(VOLUNTEER, [])  # no days ticked: saved with no availability
    assert fields is not None and fields["availability"] == []


def test_volunteer_profile_problems() -> None:
    _, errors = parse_volunteer_profile({"name": "", "neighborhoods": "Jersey City", "start_mon": "20:00",
                                         "end_mon": "17:00"}, ["mon"])
    assert set(errors) == {"name", "neighborhoods", "day_mon"}
    assert "outside New York City" in errors["neighborhoods"]
    _, errors = parse_volunteer_profile({**VOLUNTEER, "neighborhoods": " , "}, [])
    assert set(errors) == {"neighborhoods"}
