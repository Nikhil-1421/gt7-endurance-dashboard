"""fetch a newer car and track database when there is one.

the game gains cars and tracks every few weeks, and a list that lives inside
the program would be out of date until the next release. so the app asks,
at most once a day, whether the published database is newer than the one it
has, and keeps a newer one in its data folder (catalog.py reads it from
there).

nothing about the user or the session is sent: it is one request for one
file. what comes back is used only if it is a sound database of the same
format, newer than the one in hand, and not suspiciously smaller. a failure
of any kind leaves things as they were.
"""

import json
import time
import urllib.request
from pathlib import Path

from gt7endurance import catalog

# the database as published from this repository. it can only be fetched while the
# repository, or wherever this is pointed, is public
URL = ("https://raw.githubusercontent.com/Nikhil-1421/gt7-endurance-dashboard/main/"
       "src/gt7endurance/data/catalog.json")
CHECK_EVERY_S = 24 * 3600
SIZE_LIMIT = 5_000_000
TIMEOUT_S = 10
# a database with fewer than this share of the cars or tracks in hand is taken to be broken
MIN_SHARE = 0.9

UPDATED, CURRENT, NOT_DUE, FAILED = "updated", "current", "not due", "failed"


def due(folder: Path, now: float) -> bool:
    """whether a day has passed since the last time the question was asked."""
    try:
        return now - float((folder / "catalog.checked").read_text()) >= CHECK_EVERY_S
    except (OSError, ValueError):
        return True


def check(folder: Path, url: str = URL, now: float | None = None, force: bool = False,
          opener=urllib.request.urlopen) -> tuple[str, str]:
    """ask for the published database and keep it if it is newer. returns (outcome, detail)."""
    now = time.time() if now is None else now
    if not force and not due(folder, now):
        return NOT_DUE, ""
    try:
        with opener(url, timeout=TIMEOUT_S) as response:
            raw = response.read(SIZE_LIMIT + 1)
    except Exception as error:
        return FAILED, f"could not be fetched: {error}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "catalog.checked").write_text(str(now))
    except OSError:
        pass
    if len(raw) > SIZE_LIMIT:
        return FAILED, "far larger than a database should be"
    try:
        fetched = json.loads(raw.decode("utf-8"))
    except ValueError:
        return FAILED, "not a database"
    wrong = catalog.problems(fetched)
    if wrong:
        return FAILED, "; ".join(wrong)

    have = catalog.database()
    if fetched["revision"] <= have["revision"]:
        return CURRENT, f"revision {have['revision']}"
    for kind in ("cars", "tracks"):
        if len(fetched[kind]) < MIN_SHARE * len(have[kind]):
            return FAILED, (f"lists {len(fetched[kind])} {kind} where there were "
                            f"{len(have[kind])}")
    try:
        pending = folder / "catalog.json.part"
        pending.write_bytes(raw)
        pending.replace(folder / "catalog.json")
    except OSError as error:
        return FAILED, f"could not be saved: {error}"
    catalog.refresh()
    return UPDATED, (f"revision {fetched['revision']}: {len(fetched['cars'])} cars, "
                     f"{len(fetched['tracks'])} tracks")
