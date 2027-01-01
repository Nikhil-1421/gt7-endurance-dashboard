import pytest

from gt7endurance.tracking.settings import RaceSettings, parse


def test_nothing_entered_is_no_rules():
    assert parse(None) == parse({}) == RaceSettings()
    assert RaceSettings().as_dict() == {
        "usable_tyres": [], "required_tyres": [], "min_pit_stops": 0, "refuel_lps": None,
        "stop_loss_ms": None, "tyre_wear": None, "fuel_use": None, "start": None,
        "weather_method": None, "weather": None, "weather_blocks": [], "equal_conditions": None,
        "time_of_day": None, "time_multiplier": None}


def test_settings_round_trip_through_what_is_stored():
    entered = {"usable_tyres": ["RS", "RH", "RM", "IM", "W"], "required_tyres": ["RM", "RH"],
               "min_pit_stops": 2, "refuel_lps": 3, "stop_loss_ms": 31_000, "tyre_wear": 8,
               "fuel_use": 0, "start": "rolling"}
    settings = parse(entered)
    # compounds come back in the game's order
    assert settings.usable_tyres == ("RH", "RM", "RS", "IM", "W")
    assert settings.required_tyres == ("RH", "RM")
    assert (settings.min_pit_stops, settings.refuel_lps, settings.stop_loss_ms) == (2, 3.0, 31_000)
    assert (settings.tyre_wear, settings.fuel_use, settings.start) == (8, 0, "rolling")
    assert parse(settings.as_dict()) == settings
    assert parse({"start": "grid"}).start == "grid" and parse({"start": ""}).start is None


def test_blank_fields_are_not_given():
    settings = parse({"refuel_lps": "", "stop_loss_ms": None, "min_pit_stops": "",
                      "tyre_wear": "", "required_tyres": None})
    assert settings == RaceSettings()


def test_repeats_are_dropped():
    assert parse({"required_tyres": ["RM", "RM", "RS"]}).required_tyres == ("RM", "RS")


@pytest.mark.parametrize("entered, message", [
    ({"required_tyres": ["soft"]}, "is not one of"),
    ({"usable_tyres": ["RM"], "required_tyres": ["RM", "RH"]}, "not among the usable tyres"),
    ({"min_pit_stops": -1}, "from 0 to 99"),
    ({"min_pit_stops": 1.5}, "whole number"),
    ({"min_pit_stops": "two"}, "must be a number"),
    ({"refuel_lps": 0}, "from 0.1 to 100"),
    ({"refuel_lps": 500}, "from 0.1 to 100"),
    ({"stop_loss_ms": 30}, "from 1000 to 600000"),
    ({"tyre_wear": 51}, "from 0 to 50"),
    ({"fuel_use": True}, "from 0 to 50"),
    ({"start": "flying"}, "the start must be one of grid, rolling"),
    ({"initial_fuel": 50}, "unknown race setting: initial_fuel"),
])
def test_what_cannot_be_right_is_refused(entered, message):
    with pytest.raises(ValueError, match=message):
        parse(entered)


def test_required_tyres_need_not_be_listed_as_usable_when_no_usable_list_is_given():
    assert parse({"required_tyres": ["RH"]}).required_tyres == ("RH",)
