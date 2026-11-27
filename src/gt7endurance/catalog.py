"""car and track reference tables bundled with the package (see data/README.md)."""

import csv
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files


@dataclass(frozen=True)
class Track:
    id: int
    name: str
    length_m: int
    pit_lane_delta_ms: int | None


@dataclass(frozen=True)
class TrackBounds:
    track_id: int
    line: tuple[tuple[float, float], tuple[float, float]]
    direction: str
    box: tuple[float, float, float, float]


def _rows(name: str) -> list[dict]:
    text = files("gt7endurance.data").joinpath(name).read_text(encoding="utf-8")
    return list(csv.DictReader(text.splitlines()))


def _milliseconds(seconds: str) -> int | None:
    # the source marks an unknown figure with "?" and some entries are 0
    try:
        value = float(seconds)
    except ValueError:
        return None
    return round(value * 1000) if value > 0 else None


@lru_cache(maxsize=None)
def cars() -> dict[int, str]:
    return {int(r["id"]): f"{r['maker']} {r['name']}".strip() for r in _rows("cars.csv")}


@lru_cache(maxsize=None)
def tracks() -> dict[int, Track]:
    return {
        int(r["id"]): Track(
            id=int(r["id"]),
            name=r["name"],
            length_m=round(float(r["length_m"])),
            pit_lane_delta_ms=_milliseconds(r["pit_lane_delta_s"]),
        )
        for r in _rows("tracks.csv")
    }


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
