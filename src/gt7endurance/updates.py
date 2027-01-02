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

the same once a day, a download asks whether a newer release of the app has
been published (newer_release, release_check). it is one request for the
repository's public list of releases. the app installs nothing: it says that
there is a newer release and where the download for this computer is, and
the driver fetches it. a release counts once its download for this computer
is attached, so one still being built, or whose build failed, is not
offered. what was learned is kept in the data folder, so the notice is there
on every start until the newer release is the one running.
"""

import json
import sys
import time
import urllib.request
from datetime import datetime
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

# the repository's releases, newest first, as github lists them to anyone
REPOSITORY = "https://github.com/Nikhil-1421/gt7-endurance-dashboard/"
RELEASES = ("https://api.github.com/repos/Nikhil-1421/gt7-endurance-dashboard/releases"
            "?per_page=100")
RELEASES_LIMIT = 3_000_000
# as many releases as one answer lists
LISTED_AT_MOST = 100
# the download the release build attaches for each kind of computer (.github/workflows),
# and after it what that was called before the app was named sekka. b16, the first release
# with this notice, knows only the old name, so the release build attaches a copy under it
DOWNLOADS = {"darwin": ("Sekka-macOS.zip", "GT7-Endurance-Tracker-macOS.zip"),
             "win32": ("Sekka-Windows.zip", "GT7-Endurance-Tracker-Windows.zip")}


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


def _published(text) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def _ours(link) -> bool:
    """a link is passed to the page only when it leads to this repository."""
    return isinstance(link, str) and link.startswith(REPOSITORY)


def releases_read(listed) -> list[dict]:
    """what is needed of github's list of releases, and nothing that is not as expected:
    each published release with its tag, when it was published, its page and its downloads.
    drafts and pre-releases are left out."""
    kept = []
    for entry in listed if isinstance(listed, list) else ():
        if not isinstance(entry, dict) or entry.get("draft") or entry.get("prerelease"):
            continue
        tag, when = entry.get("tag_name"), _published(entry.get("published_at"))
        if not isinstance(tag, str) or not tag or when is None or not _ours(entry.get("html_url")):
            continue
        assets = entry.get("assets") if isinstance(entry.get("assets"), list) else []
        kept.append({
            "tag": tag, "published": when.isoformat(), "page": entry["html_url"],
            "downloads": {a["name"]: a["browser_download_url"] for a in assets
                          if isinstance(a, dict) and a.get("state") == "uploaded"
                          and isinstance(a.get("name"), str)
                          and _ours(a.get("browser_download_url"))}})
    return kept


def newer_release(releases: list[dict], build: str, platform: str = sys.platform,
                  all_listed: bool = True) -> dict | None:
    """the newest release published after the one this app was built as, or None.

    releases is what releases_read kept. tags do not sort (beta2 came between b3 and b4), so
    newer means published later. on a computer there is a download for, a release counts
    only once it has that download. an app that is no release at all (run from source, or
    built by hand from a branch) is told nothing: there is no saying what it is older than.
    a release too old to be in the list any more is older than everything in it; that can
    only be so when the list was cut off (all_listed false).
    """
    wanted = DOWNLOADS.get(platform, ())

    def download(release):
        return next((name for name in wanted if name in release["downloads"]), None)

    offered = [r for r in releases if not wanted or download(r)]
    if not build or not offered:
        return None
    newest = max(offered, key=lambda r: _published(r["published"]))
    own = next((r for r in releases if r["tag"] == build), None)
    if own is None:
        if all_listed or not build.startswith("v"):
            return None
    elif newest["tag"] == build or _published(newest["published"]) <= _published(own["published"]):
        return None
    return {"tag": newest["tag"], "have": build, "published": newest["published"],
            "page": newest["page"], "download": newest["downloads"].get(download(newest)),
            "file": download(newest)}


def release_check(folder: Path, build: str, platform: str = sys.platform, url: str = RELEASES,
                  now: float | None = None, force: bool = False,
                  opener=urllib.request.urlopen) -> dict | None:
    """the newer release there is for this app, if any. github is asked at most once a day;
    between times, and when it cannot be asked, the answer is from what was kept last."""
    if not build:
        return None
    now = time.time() if now is None else now
    kept_at = folder / "releases.json"
    try:
        kept = json.loads(kept_at.read_text("utf-8"))
        kept = kept if isinstance(kept.get("releases"), list) else {}
    except (OSError, ValueError, AttributeError):
        kept = {}
    asked = kept.get("asked")
    if force or not isinstance(asked, (int, float)) or now - asked >= CHECK_EVERY_S:
        try:
            request = urllib.request.Request(url, headers={
                "Accept": "application/vnd.github+json", "User-Agent": "gt7-endurance-tracker"})
            with opener(request, timeout=TIMEOUT_S) as response:
                raw = response.read(RELEASES_LIMIT + 1)
            if len(raw) > RELEASES_LIMIT:
                raise ValueError("far larger than a list of releases should be")
            listed = json.loads(raw.decode("utf-8"))
            if not isinstance(listed, list):
                raise ValueError("not a list of releases")
            kept = {"asked": now, "releases": releases_read(listed),
                    "all_listed": len(listed) < LISTED_AT_MOST}
            folder.mkdir(parents=True, exist_ok=True)
            pending = folder / "releases.json.part"
            pending.write_text(json.dumps(kept), "utf-8")
            pending.replace(kept_at)
        except Exception:
            # github not reached, or an answer that is no list: what was kept before stands
            pass
    try:
        return newer_release(kept.get("releases", []), build, platform,
                             bool(kept.get("all_listed", True)))
    except (KeyError, TypeError, AttributeError):
        return None
