"""build the car and track database from the public gt7info tables.

    python -m gt7endurance.tools.catalog_build                 fetch the tables and build
    python -m gt7endurance.tools.catalog_build <folder>        build from a copy of gt7info's _data/db

run from the project folder after a game update that adds cars or tracks. it
writes src/gt7endurance/data/catalog.json and says what changed since the
last build. nothing is written when nothing changed. commit the file to
publish it: the app fetches a newer one by itself (updates.py).

what comes from where:

    cars, makers, countries, car groups, tracks    ddm999/gt7info, _data/db (mit no attribution)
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


def assemble(tables: dict[str, list[dict]], sector_map: SectorMap | None = None) -> dict:
    """the database's cars and tracks from the source tables. no revision yet."""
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

    return {"cars": sorted(cars, key=lambda c: c["id"]),
            "tracks": sorted(tracks, key=lambda t: t["id"])}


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
          today: str) -> tuple[dict | None, list[str]]:
    """the next database and what changed; no database when nothing did."""
    body = assemble(tables, sector_map)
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
    sector_map = SectorMap.load()
    payload, said = build(tables, old, sector_map, time.strftime("%Y-%m-%d"))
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
