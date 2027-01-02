"""the weather, the time of day and the multiplier as entered; dry laps and wet laps kept apart;
race settings kept under a name."""

import asyncio
import json
import re
import sqlite3
from importlib.resources import files

import pytest

from gt7endurance import catalog
from gt7endurance.storage.store import SCHEMA_VERSION, Store
from gt7endurance.tools import catalog_build
from gt7endurance.tracking import practice, weather
from gt7endurance.tracking.settings import describe, parse
from test_lap_to_beat import Drive, beat, driven
from test_game_modes import rig

PAGE = files("gt7endurance.web").joinpath("dashboard.html").read_text(encoding="utf-8")


def test_the_lists_are_the_games():
    assert (len(weather.SUNNY), len(weather.CLOUDY), len(weather.RAIN)) == (18, 6, 8)
    assert list(weather.WEATHER)[::31] == ["S01", "R08"]
    assert weather.label("R04") == "R04 Cloudy with Rain"
    # three pairs share their words, which is why the code is always shown
    words = list(weather.WEATHER.values())
    assert sorted(code for code, said in weather.WEATHER.items() if words.count(said) > 1) == [
        "R04", "R05", "S12", "S14", "S17", "S18"]
    assert (weather.surface("S05"), weather.surface("C06"), weather.surface("R01")) == (
        "dry", "dry", "wet")
    assert (weather.TIMES[0], weather.TIMES[-1], len(weather.TIMES)) == ("Early Dawn", "Midnight", 11)
    assert (weather.MULTIPLIERS[0], weather.MULTIPLIERS[-1]) == (1, 30)


def test_weather_settings_come_back_as_entered():
    preset = parse({"weather": "C03", "equal_conditions": True, "time_of_day": "Sunset",
                    "time_multiplier": 12})
    # a value with no method said is a preset
    assert (preset.weather_method, preset.weather, preset.weather_blocks) == ("preset", "C03", ())
    assert (preset.equal_conditions, preset.time_of_day, preset.time_multiplier) == (True, "Sunset", 12)
    custom = parse({"weather_blocks": ["S01", "R03", "R03", "C05"]})
    assert (custom.weather_method, custom.weather_blocks) == ("custom", ("S01", "R03", "R03", "C05"))
    for settings in (preset, custom):
        assert parse(json.loads(json.dumps(settings.as_dict()))) == settings
    # a method may be said before any value is
    assert parse({"weather_method": "custom"}).weather_blocks == ()
    # what was stored before there was weather reads as nothing said
    assert parse({"tyre_wear": 5}).weather is None


@pytest.mark.parametrize("entered, message", [
    ({"weather": "S19"}, "S19 is not a weather value"),
    ({"weather_blocks": ["S01", "X1"]}, "X1 is not a weather value"),
    ({"weather": "S01", "weather_blocks": ["S02"]}, "not both"),
    ({"weather_method": "preset", "weather_blocks": ["S02"]}, "belong to custom weather"),
    ({"weather_method": "custom", "weather": "S02"}, "block by block"),
    ({"weather_method": "random"}, "one of preset, custom"),
    ({"weather_blocks": ["S01"], "equal_conditions": True}, "preset weather only"),
    ({"equal_conditions": "yes"}, "on or off"),
    ({"weather_blocks": ["S01"] * 289}, "288 blocks at most"),
    ({"time_of_day": "Noon"}, "the time of day is one of Early Dawn"),
    ({"time_multiplier": 31}, "from 1 to 30"),
    ({"time_multiplier": 0}, "from 1 to 30"),
    ({"time_multiplier": 2.5}, "whole number"),
])
def test_weather_that_cannot_be_right_is_refused(entered, message):
    with pytest.raises(ValueError, match=message):
        parse(entered)


def test_every_layout_says_whether_it_rains_and_when_its_day_begins_and_ends():
    tracks = catalog.tracks()
    assert all(t.rain in (True, False) and t.earliest in weather.TIMES and t.latest in weather.TIMES
               and weather.TIMES.index(t.earliest) < weather.TIMES.index(t.latest)
               for t in tracks.values())
    assert sum(t.rain for t in tracks.values()) == 28
    spa, monza, sugo = tracks[462], tracks[469], tracks[90001]
    assert (spa.rain, spa.earliest, spa.latest) == (True, "Early Morning", "Evening")
    assert (monza.rain, monza.earliest, monza.latest) == (False, "Early Morning", "Sunset")
    # a layout the source does not have takes its rain from the sheet
    assert (sugo.rain, sugo.earliest, sugo.latest) == (True, "Early Morning", "Sunset")
    # the sheet has a row for every layout and no other, and none but one without its sectors
    sheet = catalog_build.every_track()
    assert sheet.keys() == tracks.keys()
    assert [row["name"] for row in sheet.values() if not row["sectors"]] == [
        "Special Stage Route X, 400"]
    assert [t.name for t in tracks.values() if t.sectors is None] == ["Special Stage Route X 400"]


def test_the_sheet_is_checked_as_it_is_read(tmp_path):
    head = "id,track,layout,rain,earliest,latest,sectors\n"
    for row, message in (("1,A,B,Maybe,Dawn,Night,3", "rain is Yes or No"),
                         ("1,A,B,No,Noon,Night,3", "'Noon' is not a time of day"),
                         ("1,A,B,No,Dawn,Night,3\n1,A,C,No,Dawn,Night,3", "in the sheet twice")):
        path = tmp_path / "sheet.csv"
        path.write_text(head + row + "\n", "utf-8")
        with pytest.raises(ValueError, match=message):
            catalog_build.every_track(path)


def test_the_build_says_where_the_sheet_and_the_source_disagree():
    course = [{"ID": "7", "NoRain": "1"}, {"ID": "8", "NoRain": "0"}, {"ID": "9", "NoRain": "?"}]
    body = {"tracks": [{"id": 7, "name": "Seven", "sectors": 4, "sectors_from": "calibrated"},
                       {"id": 8, "name": "Eight"}, {"id": 9, "name": "Nine"}, {"id": 10, "name": "Ten"}]}
    row = {"earliest": "Dawn", "latest": "Night", "name": "x"}
    said = catalog_build.conditions(body, {"course": course}, {
        7: {**row, "rain": True, "sectors": 3}, 8: {**row, "rain": True, "sectors": 5},
        9: {**row, "rain": True, "sectors": None}, 11: {**row, "rain": False, "sectors": 3}})
    seven, eight, nine, ten = body["tracks"]
    # the source's own flag stands, and a calibration lap's count does
    assert (seven["rain"], seven["sectors"], seven["sectors_from"]) == (False, 4, "calibrated")
    assert (eight["rain"], eight["sectors"], eight["sectors_from"]) == (True, 5, "listed")
    assert (nine["rain"], nine["earliest"], "sectors" in nine) == (True, "Dawn", False)
    assert "rain" not in ten and "earliest" not in ten
    assert said == ["rain at Seven: the sheet says yes, the source the opposite",
                    "sectors at Seven: the sheet says 3, calibrated says 4",
                    "not in the sheet: Ten (id 10)", "in the sheet and not in the database: x"]


def test_a_layout_offers_its_own_weather_and_times():
    tracks = catalog.tracks()
    dry = weather.offered(tracks[469])
    assert dry["rain"] is False and len(dry["weather"]) == 24 and "R01" not in dry["weather"]
    assert dry["times"] == ["Early Morning", "Late Morning", "Afternoon", "Evening", "Sunset"]
    wet = weather.offered(tracks[348])
    assert wet["rain"] is True and len(wet["weather"]) == 32 and wet["times"] == list(weather.TIMES)
    # with no layout known everything is offered and nothing is said about rain
    unknown = weather.offered(None)
    assert (unknown["rain"], len(unknown["weather"]), len(unknown["times"])) == (None, 32, 11)
    assert weather.against(parse({"weather": "R03", "time_of_day": "Night"}), tracks[469]) == [
        "Autodromo Nazionale Monza is listed as having no rain, and R03 is rain",
        "Autodromo Nazionale Monza is listed from Early Morning to Sunset, and Night is outside that"]
    assert weather.against(parse({"weather": "R03", "time_of_day": "Night"}), tracks[348]) == []
    assert weather.against(parse({"weather": "R03"}), None) == []


def test_a_block_of_custom_weather_is_five_minutes_of_the_race():
    blocks = ("S01", "R03", "C01")
    assert [weather.block_at(blocks, ms) for ms in (0, 299_999, 300_000, 899_999, 900_000, 9_000_000)] \
        == [0, 0, 1, 2, 2, 2]
    assert weather.block_at((), 1000) is None and weather.block_at(blocks, -5) == 0


def surface_of(server, lap=None):
    state = server.state()
    return state["weather"]["surface"] if lap is None else \
        next(l["surface"] for l in state["laps"] if l["number"] == lap)


def test_dry_laps_and_wet_laps_are_kept_apart(tmp_path):
    async def scenario(server, drive, time):
        seen = {"nothing said": (surface_of(server), server.state()["weather"]["now"])}
        await drive.laps(600, 610)
        seen["before"] = beat(server), server.state()["laps"][0]["surface"]
        # rain is entered on lap 3: the track is wet from that lap, and no dry lap is its lap to beat
        await server.cmd_settings({"settings": {"weather": "R03"}})
        seen["rain"] = surface_of(server), beat(server), server.state()["weather"]["now"]
        await drive.laps(700, 660, 630)
        seen["wet laps"] = beat(server), surface_of(server, 2), surface_of(server, 3)
        projection = server.state()["projection"]
        seen["pace"] = projection["surface"], projection["pace_on_surface"], projection["pace_ms"]
        # one sunny value for another changes nothing; from rain to sun the track is dry again
        await server.cmd_settings({"settings": {"weather": "C02"}})
        seen["dry again"] = surface_of(server), beat(server)
        # the driver says it is still wet, whatever the weather entered makes it
        await server.cmd_surface({"surface": "wet"})
        seen["said wet"] = surface_of(server), beat(server)
        await server.cmd_settings({"settings": {"weather": "S01"}})
        seen["another dry value"] = surface_of(server)
        with pytest.raises(ValueError, match="one of dry, wet"):
            await server.cmd_surface({"surface": "damp"})
        return seen, [(e.run, e.from_lap, e.settings) for e in
                      server.store.conditions(server.session.session_id) if e.kind == "track"]

    seen, entries = driven(tmp_path, scenario, compound="RM")
    assert seen["nothing said"] == (None, None)
    assert seen["before"] == ((2, "RM"), None)
    assert seen["rain"] == ("wet", (None, {"compound": "RM", "elsewhere": True, "surface": "wet"}),
                            {"code": "R03", "words": "Light Rain", "surface": "wet"})
    # laps 1 and 2 were driven before anything was said: lap 3, in progress then, is the first wet one
    assert seen["wet laps"] == ((5, "RM"), None, "wet")
    # the pace is of the three wet laps, less the one in which the weather changed nothing
    assert seen["pace"][:2] == ("wet", True) and seen["pace"][2] > 10_500
    assert seen["dry again"][0] == "dry"
    assert seen["dry again"][1] == (None, {"compound": "RM", "elsewhere": True, "surface": "dry"})
    assert seen["said wet"] == ("wet", (5, "RM"))
    assert seen["another dry value"] == "wet"
    assert entries == [(1, 3, {"surface": "wet"}), (1, 6, {"surface": "wet"})]


def test_custom_weather_moves_the_track_on_with_the_race(tmp_path):
    async def scenario(server, drive, time):
        await server.cmd_settings({"settings": {"weather_blocks": ["S01", "R06", "S02"]}})
        first = server.state()["weather"]
        # twenty-nine laps of ten seconds: the race is short of five minutes
        await drive.laps(*[600] * 29)
        before = server.state()["weather"]
        await server.cmd_surface({"surface": "wet"})
        await drive.laps(600)
        # lap 31 begins in the second block
        second = server.state()["weather"]
        await drive.laps(*[600] * 30)
        third = server.state()["weather"]
        return first, before, second, third, [
            (e.from_lap, e.settings["surface"]) for e in
            server.store.conditions(server.session.session_id) if e.kind == "track"]

    first, before, second, third, entries = driven(tmp_path, scenario, compound="RM")
    assert (first["now"]["code"], first["block"], first["blocks"], first["surface"]) == ("S01", 0, 3, "dry")
    assert first["next"] == {"code": "R06", "words": "Thick Cloud with Rain", "in_ms": None}
    assert (before["block"], before["surface"]) == (0, "dry") and 0 < before["next"]["in_ms"] < 10_000
    assert (second["now"]["code"], second["block"], second["surface"]) == ("R06", 1, "wet")
    assert (third["now"]["code"], third["block"], third["next"], third["surface"]) == ("S02", 2, None, "dry")
    # what the driver said on lap 30 stood; the third block made the track dry from lap 61
    assert entries == [(1, "dry"), (30, "wet"), (61, "dry")]


def test_practice_keeps_a_row_for_the_dry_and_a_row_for_the_wet(tmp_path):
    async def scenario(server, drive, time):
        await server.cmd_settings({"settings": {"weather": "S03", "tyre_wear": 5}})
        await drive.laps(600, 600, 600, 600)
        # a new set from the lap in progress, and rain from it: a stint the weather changed in
        # would count towards neither
        server.session.set_tyres("RM", 5)
        await server.cmd_settings({"settings": {"weather": "R01", "tyre_wear": 5}})
        await drive.laps(660, 660, 660, 660)
        found = server.state()["practice"]
        # a race is offered the stints from a track like its own; with nothing said of its
        # track, those under what practice ended on
        read = practice.findings(server.session)
        offers = {surface: practice.starting_figures(read, "RM", {"tyre_wear": 5, "surface": surface})
                  for surface in ("dry", "wet", None)}
        return [(c["compound"], c["conditions"], c["current"]) for c in found["compounds"]], \
            found["conditions_text"], {said: (offer["expected_lap_ms"], offer["conditions"])
                                       for said, offer in offers.items()}

    async def run():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "mode": "practice", "compound": "RM"})
        drive = Drive(server, send)
        await drive.grid()
        return await scenario(server, drive, time)

    rows, now, offers = asyncio.run(run())
    assert offers["dry"] == (10_010, "dry, wear 5x")
    assert offers["wet"] == offers[None] == (11_011, "wet, wear 5x")
    assert now == "wet, wear 5x"
    assert ("RM", "wet, wear 5x", True) in rows and ("RM", "dry, wear 5x", False) in rows
    assert describe({"surface": "dry", "fuel_use": 0}) == "dry, fuel off"


def test_race_settings_are_kept_under_a_name_and_picked_again(tmp_path):
    rules = {"usable_tyres": ["RM", "RS"], "refuel_lps": 5, "weather": "S04",
             "time_of_day": "Afternoon", "time_multiplier": 6}

    async def run():
        server, said, send, time = rig(tmp_path)
        kept = lambda: [m for m in said if m["type"] == "saved"][-1]["saved"]
        assert server.hello()["saved"] == []
        with pytest.raises(ValueError, match="no settings to keep"):
            await server.cmd_save_as({"name": "Friday"})
        with pytest.raises(ValueError, match="a name of up to 60"):
            await server.cmd_save_as({"name": "  ", "settings": rules})
        with pytest.raises(ValueError, match="refuelling speed"):
            await server.cmd_save_as({"name": "Friday", "settings": {"refuel_lps": 0}})
        await server.cmd_save_as({"name": " Friday  sprint ", "settings": rules, "minutes": 40,
                                  "tyre_life": {"RM": 18, "RS": None}})
        first = kept()
        # the same name, whatever its capitals, is the same settings: the later ones stand
        await server.cmd_save_as({"name": "friday sprint", "settings": {**rules, "weather": "C01"},
                                  "laps": 12})
        second = kept()
        with pytest.raises(ValueError, match="no settings are kept as 'Sunday'"):
            await server.cmd_saved_use({"name": "Sunday"}) if server.session else \
                await server.cmd_saved_drop({"name": "Sunday"})

        # a session that was given nothing takes them, with the race's length
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await server.cmd_saved_use({"name": "FRIDAY SPRINT"})
        used = server.state()
        # and what a session has can be kept under another name, with its track and car
        drive = Drive(server, send)
        await drive.grid()
        await drive.laps(600)
        await server.cmd_save_as({"name": "As driven"})
        third = kept()
        await server.cmd_saved_drop({"name": "friday sprint"})
        return first, second, used, third, kept(), server.hello()["saved"]

    first, second, used, third, last, hello = asyncio.run(run())
    assert [(k["name"], k["duration_ms"], k["race_laps"], k["tyre_life"], k["track"], k["car"])
            for k in first] == [("Friday sprint", 2_400_000, None, {"RM": 18}, None, None)]
    assert first[0]["settings"] == parse(rules).as_dict()
    assert [(k["name"], k["race_laps"], k["duration_ms"], k["settings"]["weather"]) for k in second] \
        == [("friday sprint", 12, None, "C01")]
    assert used["settings"]["weather"] == "C01" and used["settings"]["time_multiplier"] == 6
    assert (used["session"]["race_laps"], used["weather"]["surface"]) == (12, "dry")
    assert [k["name"] for k in third] == ["As driven", "friday sprint"]
    assert (third[0]["race_laps"], third[0]["car"], third[0]["settings"]["weather"]) == (
        12, catalog.cars()[3221], "C01")
    assert [k["name"] for k in last] == ["As driven"] and hello == last


def test_saved_settings_do_not_make_a_warm_up_the_race(tmp_path):
    async def run():
        server, said, send, time = rig(tmp_path)
        await server.cmd_save_as({"name": "League", "settings": {"tyre_wear": 4}, "minutes": 30})
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        drive = Drive(server, send)
        await drive.grid()
        await drive.laps(600)
        server.session.take_as_laps()
        await server.cmd_saved_use({"name": "League"})
        return server.session.warm_up, server.session.config.duration_ms, \
            server.session.settings.tyre_wear, server.state()["session"]["warm_up"]

    assert asyncio.run(run()) == (True, 1_800_000, 4, True)


def test_a_database_from_before_saved_settings_gains_the_table(tmp_path):
    path = tmp_path / "sessions.db"
    Store(path).close()
    raw = sqlite3.connect(path)
    raw.executescript("drop table saved_settings; pragma user_version = 17;")
    raw.close()
    store = Store(path)
    store.keep_settings("One", {"tyre_wear": 3}, {"RM": 20}, 60_000, None, 4, 3221)
    store.keep_settings("one", {"tyre_wear": 4})
    kept = store.kept_settings()
    assert [(k.name, k.settings, k.tyre_life, k.duration_ms, k.track_id) for k in kept] == [
        ("one", {"tyre_wear": 4}, {}, None, None)]
    assert store.drop_settings("ONE") and not store.drop_settings("one")
    store.close()
    assert sqlite3.connect(path).execute("pragma user_version").fetchone()[0] == SCHEMA_VERSION == 20


def test_the_page_offers_the_lists_the_tracker_checks_against():
    in_page = dict(re.findall(r'\["([SCR]\d\d)", "([^"]+)"\]', PAGE))
    assert in_page == weather.WEATHER
    times = re.search(r"const TIMES_OF_DAY = \[(.+?)\];", PAGE)[1]
    assert tuple(re.findall(r'"([^"]+)"', times)) == weather.TIMES
    assert f"const MAX_MULTIPLIER = {weather.MULTIPLIERS[-1]};" in PAGE
    assert f"const BLOCK_MINUTES = {weather.BLOCK_MS // 60_000};" in PAGE
