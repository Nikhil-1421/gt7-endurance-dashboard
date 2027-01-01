"""the car and track database.

one file, data/catalog.json, built by tools/catalog_build.py from the public
gt7info tables and the sector work in this repository. it is what lets the
tracker name a car from its id, list the tracks to choose from, and say how
many sectors the game gives a layout.

the copy bundled with the program is always there. a newer one fetched by
updates.py sits in the user's data folder and is used in its place, so a new
car or track in the game does not have to wait for a new release of the
program. track_bounds.csv, which recognises a layout from where the car
drives, comes from another project and is kept apart (see data/README.md).
"""

import csv
import json
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from pathlib import Path

FORMAT = 1
# the car groups as the game names them
GROUPS = {"1": "Gr.1", "2": "Gr.2", "3": "Gr.3", "4": "Gr.4", "B": "Gr.B", "X": "Gr.X", "N": "N"}
# how many sectors a layout has: from a calibration lap, or from nikhil's tables: the one of
# the layouts that do not have three, and his sheet with a row for every layout
CALIBRATED, LISTED = "calibrated", "listed"

_override: Path | None = None


@dataclass(frozen=True)
class Car:
    id: int
    maker: str
    name: str
    country: str | None = None
    group: str | None = None

    @property
    def full_name(self) -> str:
        return f"{self.maker} {self.name}".strip()

    @property
    def group_name(self) -> str | None:
        return GROUPS.get(self.group, self.group)


@dataclass(frozen=True)
class Track:
    id: int
    name: str
    length_m: int
    pit_lane_delta_ms: int | None
    venue: str | None = None
    country: str | None = None
    category: str | None = None
    reverse: bool = False
    oval: bool = False
    corners: int | None = None
    # None when nobody has counted them: most layouts have three, but that is an assumption
    sectors: int | None = None
    sectors_from: str | None = None
    # what a lobby here offers: whether it can rain, and the first and last of the game's
    # named times of day. None where nobody has said
    rain: bool | None = None
    earliest: str | None = None
    latest: str | None = None


@dataclass(frozen=True)
class TrackBounds:
    track_id: int
    line: tuple[tuple[float, float], tuple[float, float]]
    direction: str
    box: tuple[float, float, float, float]


def problems(payload) -> list[str]:
    """what is wrong with a database, as a list of plain statements. empty when it is usable."""
    if not isinstance(payload, dict):
        return ["not a database"]
    found = []
    if payload.get("format") != FORMAT:
        found.append(f"format {payload.get('format')!r}, and this program reads format {FORMAT}")
    if not isinstance(payload.get("revision"), int) or payload["revision"] < 1:
        found.append("no revision number")
    for kind, needed in (("cars", ("id", "maker", "name")), ("tracks", ("id", "name", "length_m"))):
        rows = payload.get(kind)
        if not isinstance(rows, list) or not rows:
            found.append(f"no {kind}")
            continue
        bad = [row for row in rows if not isinstance(row, dict)
               or not isinstance(row.get("id"), int) or isinstance(row.get("id"), bool)
               or not isinstance(row.get("name"), str) or not row["name"].strip()
               or any(key not in row for key in needed)]
        if bad:
            found.append(f"{len(bad)} of the {kind} have no id or no name")
        elif len({row["id"] for row in rows}) != len(rows):
            found.append(f"two of the {kind} share an id")
    return found


def _bundled() -> dict:
    return json.loads(files("gt7endurance.data").joinpath("catalog.json").read_text("utf-8"))


def use(path: Path | str | None) -> None:
    """where a fetched database is kept. it is used when it is sound and newer than the bundled one."""
    global _override
    _override = None if path is None else Path(path)
    refresh()


def refresh() -> None:
    """read the database again, after the file in the data folder has changed."""
    for cached in (database, cars, car_list, tracks):
        cached.cache_clear()


@lru_cache(maxsize=None)
def database() -> dict:
    bundled = _bundled()
    if _override is not None:
        try:
            fetched = json.loads(_override.read_text("utf-8"))
        except (OSError, ValueError):
            return bundled
        if not problems(fetched) and fetched["revision"] > bundled["revision"]:
            return fetched
    return bundled


def revision() -> int:
    return database()["revision"]


@lru_cache(maxsize=None)
def car_list() -> dict[int, Car]:
    return {row["id"]: Car(row["id"], row["maker"], row["name"], row.get("country"),
                           row.get("group")) for row in database()["cars"]}


@lru_cache(maxsize=None)
def cars() -> dict[int, str]:
    """each car's name as it is shown, by its id in telemetry."""
    return {car.id: car.full_name for car in car_list().values()}


def _milliseconds(seconds) -> int | None:
    # the source marks an unknown figure with "?" and some entries are 0
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return None
    return round(value * 1000) if value > 0 else None


@lru_cache(maxsize=None)
def tracks() -> dict[int, Track]:
    return {
        row["id"]: Track(
            id=row["id"], name=row["name"], length_m=round(float(row["length_m"])),
            pit_lane_delta_ms=_milliseconds(row.get("pit_lane_delta_s")),
            venue=row.get("venue"), country=row.get("country"), category=row.get("category"),
            reverse=bool(row.get("reverse")), oval=bool(row.get("oval")),
            corners=row.get("corners"), sectors=row.get("sectors"),
            sectors_from=row.get("sectors_from"), rain=row.get("rain"),
            earliest=row.get("earliest"), latest=row.get("latest"))
        for row in database()["tracks"]
    }


def _rows(name: str) -> list[dict]:
    text = files("gt7endurance.data").joinpath(name).read_text(encoding="utf-8")
    return list(csv.DictReader(text.splitlines()))


@lru_cache(maxsize=None)
def track_bounds() -> tuple[TrackBounds, ...]:
    return tuple(
        TrackBounds(
            track_id=int(r["track_id"]),
            line=((float(r["line_x1"]), float(r["line_z1"])),
                  (float(r["line_x2"]), float(r["line_z2"]))),
            direction=r["direction"],
            box=(float(r["min_x"]), float(r["min_z"]), float(r["max_x"]), float(r["max_z"])),
        )
        for r in _rows("track_bounds.csv")
    )


def car_name(car_code: int) -> str | None:
    return cars().get(car_code)
