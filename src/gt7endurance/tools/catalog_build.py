"""build the car and track database from the public gt7info tables.

    python -m gt7endurance.tools.catalog_build                 fetch the tables and build
    python -m gt7endurance.tools.catalog_build <folder>        build from a copy of gt7info's _data/db

run from the project folder after a game update that adds cars or tracks. it
writes src/gt7endurance/data/catalog.json and says what changed since the
last build. nothing is written when nothing changed. commit the file to
publish it: the app fetches a newer one by itself (updates.py).

what comes from where:

    cars, makers, countries, car groups, tracks    ddm999/gt7info, _data/db (mit no attribution)
    sugo and autumn ring                           NEW_TRACKS below, until the source has them
    sectors of a calibrated layout                 this repository's sector map
    sectors of a layout that does not have three   the table in tools/sector_capture.py
"""

import csv
import json
import re
import sys
import time
import urllib.request
from importlib.resources import files
from pathlib import Path

from gt7endurance import catalog
from gt7endurance.sectors.map import SectorMap
from gt7endurance.sectors.map import slugify as slug
from gt7endurance.tools import sector_capture

SOURCE = "https://raw.githubusercontent.com/ddm999/gt7info/web-new/_data/db/"
TABLES = ("cars", "maker", "country", "cargrp", "course", "crsbase")
# makers the source has wrong, by car id: the u9 xtreme is a yangwang, listed there as a xiaomi
MAKERS = {"3660": "165"}
# layouts in the game that the source does not have yet: id, name, length, corners, reverse. the
# game sends no track id, so these are this repository's own, well clear of the source's
AUTUMN_RING, SUGO = "Autumn Ring", "Sportsland SUGO"
NEW_TRACKS = [
    (90001, SUGO, "SUGO International Racing Course", 3586, 13, False),
    (90002, AUTUMN_RING, "Autumn Ring", 2950, 17, False),
    (90003, AUTUMN_RING, "Autumn Ring Reverse", 2950, 17, True),
    (90004, AUTUMN_RING, "Autumn Ring - Mini", 1265, 11, False),
    (90005, AUTUMN_RING, "Autumn Ring - Mini Reverse", 1265, 11, True),
    (90006, AUTUMN_RING, "Autumn Ring - East", 5323, 27, False),
    (90007, AUTUMN_RING, "Autumn Ring - East Reverse", 5323, 27, True),
    (90008, AUTUMN_RING, "Autumn Ring - West", 6350, 32, False),
    (90009, AUTUMN_RING, "Autumn Ring - West Reverse", 6350, 32, True),
    (90010, AUTUMN_RING, "Autumn Ring - Grand Prix", 8723, 42, False),
    (90011, AUTUMN_RING, "Autumn Ring - Grand Prix Reverse", 8723, 42, True),
]
OUT = Path(str(files("gt7endurance.data").joinpath("catalog.json")))


def fetch(base: str = SOURCE) -> dict[str, list[dict]]:
    tables = {}
    for name in TABLES:
        with urllib.request.urlopen(f"{base}{name}.csv", timeout=30) as response:
            tables[name] = list(csv.DictReader(response.read().decode("utf-8").splitlines()))
    return tables


def read(folder: Path) -> dict[str, list[dict]]:
    return {name: list(csv.DictReader((folder / f"{name}.csv").read_text("utf-8").splitlines()))
            for name in TABLES}


def _number(text, kind=float):
    try:
        return kind(float(text))
    except (TypeError, ValueError):
        return None


def assemble(tables: dict[str, list[dict]], sector_map: SectorMap | None = None,
             new_tracks=()) -> dict:
    """the database's cars and tracks from the source tables and new_tracks. no revision yet."""
    countries = {r["ID"]: r["Name"] for r in tables["country"]}
    makers = {r["ID"]: r for r in tables["maker"]}
    groups = {r["ID"]: r["Group"] for r in tables["cargrp"]}
    venues = {r["ID"]: r["Name"] for r in tables["crsbase"]}

    cars = []
    for r in tables["cars"]:
        maker = makers.get(MAKERS.get(r["ID"], r["Maker"]), {})
        car = {"id": int(r["ID"]), "maker": maker.get("Name", ""), "name": r["ShortName"]}
        if countries.get(maker.get("Country")):
            car["country"] = countries[maker["Country"]]
        # a car newer than the source's groups may still say its own: "Prelude Gr.3"
        named = re.search(r"\bGr\.([1-4B])\b", r["ShortName"])
        group = groups.get(r["ID"]) or (named and named[1])
        if group:
            car["group"] = group
        cars.append(car)

    calibrated = {} if sector_map is None else {t.slug: t.sectors for t in sector_map}
    listed = {slug(name): count for name, count in sector_capture.TRACKS.items()}
    tracks = []
    for r in tables["course"]:
        track = {"id": int(r["ID"]), "name": r["Name"], "length_m": _number(r["Length"], int)}
        if venues.get(r["Base"]):
            track["venue"] = venues[r["Base"]]
        if countries.get(r["Country"]):
            track["country"] = countries[r["Country"]]
        track["category"] = r["Category"]
        track["reverse"] = r["IsReverse"] == "1"
        track["oval"] = r["IsOval"] == "1"
        if _number(r["NumCorners"], int):
            track["corners"] = _number(r["NumCorners"], int)
        if _number(r["PitLaneDelta"]):
            track["pit_lane_delta_s"] = _number(r["PitLaneDelta"])
        key = slug(r["Name"])
        if key not in calibrated:
            plain = sector_capture.slugify(r["Name"])
            key = slug(sector_capture.ALIASES.get(plain, plain))
        if key in calibrated:
            track["sectors"], track["sectors_from"] = calibrated[key], catalog.CALIBRATED
        elif key in listed:
            track["sectors"], track["sectors_from"] = listed[key], catalog.LISTED
        tracks.append(track)

    for track_id, venue, name, length_m, corners, reverse in new_tracks:
        track = {"id": track_id, "name": name, "length_m": length_m, "venue": venue,
                 "country": "Japan", "category": "circuit" if venue == SUGO else "original",
                 "reverse": reverse, "oval": False, "corners": corners}
        if slug(name) in calibrated:
            track["sectors"], track["sectors_from"] = calibrated[slug(name)], catalog.CALIBRATED
        tracks.append(track)

    return {"cars": sorted(cars, key=lambda c: c["id"]),
            "tracks": sorted(tracks, key=lambda t: t["id"])}


def now_in_source(tables: dict[str, list[dict]]) -> list[str]:
    """the layouts of NEW_TRACKS that the source has caught up with, by venue.

    they are not swapped by themselves: sessions are kept under the ids given here.
    """
    venues = " ".join(row["Name"].lower() for row in tables["crsbase"])
    return [name for name, word in ((SUGO, "sugo"), (AUTUMN_RING, "autumn ring")) if word in venues]


def unplaced(body: dict, sector_map: SectorMap | None = None) -> list[str]:
    """layouts in the sector work that match no track in the source by name."""
    names = {slug(track["name"]) for track in body["tracks"]}
    known = set(sector_capture.TRACKS) | ({t.name for t in sector_map} if sector_map else set())
    return sorted(name for name in known if slug(name) not in names)


def changes(old: dict | None, new: dict) -> list[str]:
    """what a new build adds, removes or renames, in words."""
    if old is None:
        return [f"first build: {len(new['cars'])} cars, {len(new['tracks'])} tracks"]
    said = []
    for kind, label in (("cars", "car"), ("tracks", "track")):
        before = {row["id"]: row for row in old.get(kind, [])}
        after = {row["id"]: row for row in new[kind]}
        for row_id in sorted(after.keys() - before.keys()):
            said.append(f"new {label}: {after[row_id]['name']} (id {row_id})")
        for row_id in sorted(before.keys() - after.keys()):
            said.append(f"{label} gone: {before[row_id]['name']} (id {row_id})")
        for row_id in sorted(after.keys() & before.keys()):
            if after[row_id] != before[row_id]:
                moved = sorted(key for key in after[row_id].keys() | before[row_id].keys()
                               if after[row_id].get(key) != before[row_id].get(key))
                said.append(f"{label} changed: {after[row_id]['name']} ({', '.join(moved)})")
    return said


def build(tables: dict[str, list[dict]], old: dict | None, sector_map: SectorMap | None,
          today: str, new_tracks=()) -> tuple[dict | None, list[str]]:
    """the next database and what changed; no database when nothing did."""
    body = assemble(tables, sector_map, new_tracks)
    said = changes(old, body)
    if old is not None and not said:
        return None, []
    payload = {"format": catalog.FORMAT, "revision": (old or {}).get("revision", 0) + 1,
               "built": today,
               "note": "generated by tools/catalog_build.py. cars and tracks from "
                       "ddm999/gt7info; sector counts from this repository",
               **body}
    wrong = catalog.problems(payload)
    if wrong:
        raise ValueError("the tables do not make a sound database: " + "; ".join(wrong))
    return payload, said


def main() -> None:
    tables = read(Path(sys.argv[1])) if len(sys.argv) > 1 else fetch()
    old = json.loads(OUT.read_text("utf-8")) if OUT.exists() else None
    for venue in now_in_source(tables):
        print(f"the source has {venue} now: move its sessions to the source's ids, then take it "
              "out of NEW_TRACKS")
    sector_map = SectorMap.load()
    payload, said = build(tables, old, sector_map, time.strftime("%Y-%m-%d"), NEW_TRACKS)
    if payload is None:
        print(f"nothing changed: still revision {old['revision']}, "
              f"{len(old['cars'])} cars, {len(old['tracks'])} tracks")
        return
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"wrote {OUT}")
    print(f"  revision {payload['revision']}: {len(payload['cars'])} cars, "
          f"{len(payload['tracks'])} tracks")
    for line in said[:60]:
        print(f"  {line}")
    if len(said) > 60:
        print(f"  and {len(said) - 60} more")
    for name in unplaced(payload, sector_map):
        print(f"  no track in the source is called: {name}")


if __name__ == "__main__":
    main()
