"""the car and track database: what is in it, how it is built, and how a newer one arrives."""

import asyncio
import copy
import json
from pathlib import Path

import pytest

from gt7endurance import catalog, updates
from gt7endurance.sectors.map import SectorMap
from gt7endurance.tools import catalog_build, sector_capture
from gt7endurance.tools.serve import Server

# the revision of the database that ships with the program
SHIPPED = json.loads((Path(catalog.__file__).parent / "data" / "catalog.json").read_text())["revision"]

TABLES = {
    "country": [{"ID": "2", "Name": "Japan", "Code": "jp"},
                {"ID": "5", "Name": "Germany", "Code": "de"}],
    "maker": [{"ID": "28", "Name": "Nissan", "Country": "2"},
              {"ID": "50", "Name": "AMG", "Country": "5"}],
    "cars": [{"ID": "3531", "ShortName": "GT3 '20", "Maker": "50"},
             {"ID": "24", "ShortName": "180SX Type X '96", "Maker": "28"}],
    "cargrp": [{"ID": "3531", "Group": "3"}],
    "crsbase": [{"ID": "29", "Name": "Suzuka Circuit", "LogoName": "suzuka"},
                {"ID": "40", "Name": "Trial Mountain", "LogoName": "trial"}],
    "course": [
        {"ID": "1024", "Name": "Trial Mountain Circuit", "Base": "40", "Country": "2",
         "Category": "original", "Length": "5434", "IsReverse": "0", "PitLaneDelta": "25.0",
         "IsOval": "0", "NumCorners": "15"},
        {"ID": "10", "Name": "Suzuka Circuit", "Base": "29", "Country": "2",
         "Category": "circuit", "Length": "5807", "IsReverse": "0", "PitLaneDelta": "?",
         "IsOval": "0", "NumCorners": "20"},
        {"ID": "11", "Name": "High Speed Ring", "Base": "99", "Country": "2",
         "Category": "original", "Length": "4345", "IsReverse": "0", "PitLaneDelta": "10.0",
         "IsOval": "0", "NumCorners": "6"},
    ],
}


@pytest.fixture(autouse=True)
def bundled_only():
    catalog.use(None)
    yield
    catalog.use(None)


def test_the_bundled_database_names_every_car_and_track():
    assert catalog.problems(catalog.database()) == []
    assert (len(catalog.cars()), len(catalog.tracks())) == (597, 133)
    car = catalog.car_list()[3531]
    assert (car.full_name, car.country, car.group_name) == ("AMG GT3 '20", "Germany", "Gr.3")
    daytona = catalog.tracks()[4]
    assert (daytona.name, daytona.venue, daytona.country, daytona.oval, daytona.corners) == (
        "Daytona Tri-Oval", "Daytona International Speedway", "United States", True, 4)
    assert daytona.pit_lane_delta_ms == 14_000


def test_sector_counts_come_from_calibration_first_and_the_table_second():
    tracks = {t.name: t for t in catalog.tracks().values()}
    calibrated = [t for t in tracks.values() if t.sectors_from == catalog.CALIBRATED]
    listed = [t for t in tracks.values() if t.sectors_from == catalog.LISTED]
    # the 48 of his first table and the 39 he filled in on the sheet
    assert (len(calibrated), len(listed)) == (len(SectorMap.load()), 87)
    # every calibrated layout carries the count the game showed on its calibration lap
    for track in SectorMap.load():
        assert (tracks[track.name].sectors, tracks[track.name].sectors_from) == (
            track.sectors, catalog.CALIBRATED)
    assert (tracks["Nurburgring 24h"].sectors, tracks["Nurburgring 24h"].sectors_from) == (
        16, catalog.LISTED)
    assert tracks["Suzuka Circuit"].sectors == sector_capture.sector_count("Suzuka Circuit")[0] == 4
    assert (tracks["Fuji International Speedway"].sectors,
            tracks["Fuji International Speedway"].sectors_from) == (3, catalog.LISTED)
    # most layouts have three, but nobody has counted this one, so it claims nothing
    assert (tracks["Special Stage Route X 400"].sectors,
            tracks["Special Stage Route X 400"].sectors_from) == (None, None)


def test_a_database_is_assembled_from_the_source_tables():
    sector_map = SectorMap.load()
    body = catalog_build.assemble(TABLES, sector_map)
    assert body["cars"] == [
        {"id": 24, "maker": "Nissan", "name": "180SX Type X '96", "country": "Japan"},
        {"id": 3531, "maker": "AMG", "name": "GT3 '20", "country": "Germany", "group": "3"}]
    suzuka, high_speed_ring, trial = body["tracks"]
    assert trial == {
        "id": 1024, "name": "Trial Mountain Circuit", "length_m": 5434, "venue": "Trial Mountain",
        "country": "Japan", "category": "original", "reverse": False, "oval": False,
        "corners": 15, "pit_lane_delta_s": 25.0, "sectors": 3, "sectors_from": "calibrated"}
    # an unknown pit-lane figure is left out, not written as nought
    assert "pit_lane_delta_s" not in suzuka
    assert (suzuka["sectors"], suzuka["sectors_from"]) == (4, "listed")
    # a venue the source does not list, and a layout nobody has counted sectors for
    assert "venue" not in high_speed_ring and "sectors" not in high_speed_ring


def test_a_car_newer_than_the_sources_groups_is_put_in_the_one_it_is_named_for():
    tables = copy.deepcopy(TABLES)
    tables["cars"] += [{"ID": "3657", "ShortName": "Prelude Gr.3", "Maker": "28"},
                       {"ID": "3659", "ShortName": "Prius Z '23", "Maker": "28"}]
    cars = {c["id"]: c for c in catalog_build.assemble(tables)["cars"]}
    assert cars[3657]["group"] == "3"
    assert "group" not in cars[3659]


def test_the_cars_of_update_1_73_are_in_the_shipped_database():
    cars = catalog.car_list()
    assert [cars[i].full_name for i in (865, 3448, 3657, 3658, 3659, 3660, 3661)] == [
        "BMW M5 '05", "BMW 2002 Turbo '74", "HRC Prelude Gr.3", "Toyota GR86 Drift Car '24",
        "Toyota Prius Z Plug-in Hybrid '23", "Yangwang U9 Xtreme '26", "HRC NSX Gr.4"]
    assert (cars[3657].group_name, cars[3661].group_name) == ("Gr.3", "Gr.4")


def test_layouts_the_source_does_not_have_yet_are_added_and_it_is_said_when_it_has_them():
    ours = catalog_build.NEW_TRACKS
    tracks = catalog_build.assemble(TABLES, SectorMap.load(), ours)["tracks"]
    assert len(tracks) == len(TABLES["course"]) + 11
    sugo = next(t for t in tracks if t["name"] == "SUGO International Racing Course")
    assert (sugo["venue"], sugo["length_m"], sugo["corners"], sugo["sectors"]) == (
        "Sportsland SUGO", 3586, 13, 4)
    assert catalog_build.now_in_source(TABLES) == []
    tables = {**TABLES, "crsbase": TABLES["crsbase"] + [{"ID": "99", "Name": "Autumn Ring"}]}
    assert catalog_build.now_in_source(tables) == ["Autumn Ring"]


def test_a_build_numbers_itself_and_says_what_changed():
    first, said = catalog_build.build(TABLES, None, None, "2026-12-04")
    assert (first["format"], first["revision"], first["built"]) == (1, 1, "2026-12-04")
    assert said == ["first build: 2 cars, 3 tracks"]
    assert catalog.problems(first) == []

    # the same tables again: nothing to publish
    assert catalog_build.build(TABLES, first, None, "2026-12-05") == (None, [])

    later = copy.deepcopy(TABLES)
    later["cars"].append({"ID": "4000", "ShortName": "Z Performance '23", "Maker": "28"})
    later["cars"][0]["ShortName"] = "GT3 '20 Evo"
    del later["course"][2]
    second, said = catalog_build.build(later, first, None, "2026-12-20")
    assert second["revision"] == 2
    assert said == ["new car: Z Performance '23 (id 4000)", "car changed: GT3 '20 Evo (name)",
                    "track gone: High Speed Ring (id 11)"]


def test_names_in_the_sector_work_that_match_no_track_are_reported():
    body = catalog_build.assemble(TABLES)
    missing = catalog_build.unplaced(body)
    assert "broad bean raceway" in missing and "suzuka circuit" not in missing


@pytest.mark.parametrize("change, said", [
    (lambda d: d.update(format=2), "format 2"),
    (lambda d: d.pop("revision"), "no revision number"),
    (lambda d: d.update(cars=[]), "no cars"),
    (lambda d: d["tracks"][0].update(name=" "), "have no id or no name"),
    (lambda d: d["cars"][1].update(id=d["cars"][0]["id"]), "share an id"),
    (lambda d: d["cars"][0].update(id="24"), "have no id or no name"),
])
def test_a_database_that_is_not_sound_is_said_to_be(change, said):
    payload = copy.deepcopy(catalog.database())
    change(payload)
    assert any(said in problem for problem in catalog.problems(payload))
    assert catalog.problems("nonsense") == ["not a database"]


def newer(**changes):
    payload = copy.deepcopy(catalog.database())
    payload["revision"] += 1
    payload["cars"].append({"id": 99_999, "maker": "Test", "name": "New Car '27"})
    payload.update(changes)
    return payload


def test_a_fetched_database_is_used_only_when_it_is_sound_and_newer(tmp_path):
    kept = tmp_path / "catalog.json"
    catalog.use(kept)
    assert catalog.car_name(99_999) is None

    kept.write_text(json.dumps(newer()))
    catalog.refresh()
    assert catalog.car_name(99_999) == "Test New Car '27"
    assert catalog.revision() == SHIPPED + 1

    # one no newer than the bundled one, a broken one, and one that is not json at all
    for content in (json.dumps(newer(revision=SHIPPED)), json.dumps(newer(format=7)), "{not json"):
        kept.write_text(content)
        catalog.refresh()
        assert (catalog.revision(), catalog.car_name(99_999)) == (SHIPPED, None)


class Published:
    """stands in for the address the database is published at."""

    def __init__(self, body):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.asked = 0

    def __call__(self, url, timeout):
        self.asked += 1
        if self.body == b"down":
            raise OSError("no route to host")
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit):
        return self.body[:limit]


def test_a_newer_published_database_is_fetched_and_kept(tmp_path):
    catalog.use(tmp_path / "catalog.json")
    published = Published(newer())
    outcome, detail = updates.check(tmp_path, opener=published, now=1000.0)
    assert (outcome, detail) == (updates.UPDATED, f"revision {SHIPPED + 1}: 598 cars, 133 tracks")
    # in use at once, and still there the next time the app starts
    assert catalog.car_name(99_999) == "Test New Car '27"
    catalog.use(tmp_path / "catalog.json")
    assert catalog.revision() == SHIPPED + 1

    # asked again within the day: no request is made
    assert updates.check(tmp_path, opener=published, now=1000.0 + 3600) == (updates.NOT_DUE, "")
    assert published.asked == 1
    # a day later it asks, and has what is published already
    assert updates.check(tmp_path, opener=published, now=1000.0 + 90_000)[0] == updates.CURRENT
    assert published.asked == 2


@pytest.mark.parametrize("body, said", [
    (b"down", "could not be fetched"),
    (b"<html>not found</html>", "not a database"),
    (b"x" * 6_000_000, "far larger"),
])
def test_anything_else_that_comes_back_changes_nothing(tmp_path, body, said):
    catalog.use(tmp_path / "catalog.json")
    outcome, detail = updates.check(tmp_path, opener=Published(body), now=1000.0)
    assert outcome == updates.FAILED and said in detail
    assert not (tmp_path / "catalog.json").exists() and catalog.revision() == SHIPPED


def test_a_database_that_has_lost_most_of_its_cars_is_not_taken(tmp_path):
    catalog.use(tmp_path / "catalog.json")
    shrunk = newer()
    shrunk["cars"] = shrunk["cars"][:100]
    outcome, detail = updates.check(tmp_path, opener=Published(shrunk), now=1000.0)
    assert (outcome, detail) == (updates.FAILED, "lists 100 cars where there were 597")
    wrong_format = newer(format=2)
    assert updates.check(tmp_path, opener=Published(wrong_format), now=1000.0, force=True)[0] \
        == updates.FAILED
    assert not (tmp_path / "catalog.json").exists()


def test_the_tracker_lists_the_tracks_for_the_dashboard_to_offer(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    said = []

    async def ask():
        server = Server(send=said.append)
        await server.command({"cmd": "catalog"})
        return server.hello()

    hello = asyncio.run(ask())
    assert hello["catalog"] == SHIPPED
    (message,) = said
    assert (message["type"], message["revision"], len(message["tracks"])) == ("catalog", SHIPPED, 133)
    # grouped by venue for the picker
    venues = [track["venue"] for track in message["tracks"]]
    assert venues == sorted(venues)
    le_mans = [t for t in message["tracks"] if t["venue"] == "24 Heures du Mans Racing Circuit"]
    assert [t["name"] for t in le_mans] == ["24 Heures du Mans Racing Circuit",
                                            "24 Heures du Mans Racing Circuit No Chicane"]
    assert le_mans[0]["sectors"] == 7
