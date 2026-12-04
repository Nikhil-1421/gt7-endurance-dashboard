"""
build the sector map used by the dashboard.

reads the calibration sessions under calibration/ -- each one a 60 Hz lap
trace plus the sector times gt7 displayed for that lap -- and writes a single
lookup table, sector_map.json, into the sectors package.

for every track the table holds:

  * a reference line: the lap's path, resampled to a fixed spacing, with the
    cumulative distance at each point. this is what lets the dashboard turn a
    live x/y/z into "you are 1,240 m into the lap".
  * the sector boundaries, as a distance along that line, a world position and
    the direction of travel through the boundary.

gt7 places sector lines by hand, so there is no formula to fall back on: a
boundary is only known for a track that has been through tools/sector_capture.py.

no dependencies. python 3.10+.

run from the project folder:

    python -m gt7endurance.tools.sector_build
"""

import csv
import json
import math
import re
import sys
from bisect import bisect_left
from pathlib import Path

from gt7endurance import catalog
from gt7endurance.sectors.map import MAP_FILE

CAPTURES = Path("calibration")
OUT = MAP_FILE

# spacing of the reference line, in metres. 5 m keeps every track under a few
# thousand points while staying far finer than any positioning we need.
STEP_M = 5.0


def slugify(s):
    s = s.lower().replace("ü", "u").replace("ó", "o").replace("+", " ")
    return "_".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def read_runs(path):
    """split a capture into contiguous runs. gt7 restarts its lap counter on
    every retry, so one 'lap 1' in the file can be several separate attempts;
    a run ends wherever the lap clock jumps backwards."""
    rows = []
    with open(path) as f:
        for r in csv.DictReader(f):
            if not r["lap_time_s"]:
                continue
            rows.append((int(r["packet_id"]), float(r["lap_time_s"]),
                         float(r["x"]), float(r["y"]), float(r["z"]),
                         float(r["speed_kmh"])))
    rows.sort()
    out, cur = [], []
    for p in rows:
        if cur and p[1] < cur[-1][1]:
            out.append(cur)
            cur = []
        cur.append(p)
    if cur:
        out.append(cur)
    return out


def pick_lap(path, lap_time):
    """the run that covers the lap gt7 timed: starts on the line, ends within a
    frame or two of the reported time."""
    best, best_err = None, 1e9
    for run in read_runs(path):
        if len(run) < 50 or run[0][1] > 0.2:
            continue
        err = abs(run[-1][1] - lap_time)
        if err < best_err:
            best, best_err = run, err
    return best, best_err


def cumulative(run):
    d = [0.0]
    for a, b in zip(run, run[1:]):
        d.append(d[-1] + math.dist(a[2:5], b[2:5]))
    return d


def lerp(xs, pts, x):
    """interpolate a point from a trace indexed by xs (times or distances)."""
    i = bisect_left(xs, x)
    if i <= 0:
        return list(pts[0])
    if i >= len(xs):
        return list(pts[-1])
    span = xs[i] - xs[i - 1]
    f = 0.0 if span == 0 else (x - xs[i - 1]) / span
    return [a + f * (b - a) for a, b in zip(pts[i - 1], pts[i])]


def resample(run, dist, step):
    """the lap's path at an even distance spacing, so the dashboard can index
    into it cheaply.

    the spacing is the lap length divided by a whole number of points, not
    `step` exactly, so that point i sits at exactly i * spacing along the lap
    and the wrap from the last point back to the first is the same length as
    every other segment. getting this wrong puts the sector boundaries metres
    out by the far side of the lap."""
    pts = [[p[2], p[3], p[4]] for p in run]
    total = dist[-1]
    n = max(2, round(total / step))
    spacing = total / n
    line = [[round(v, 2) for v in lerp(dist, pts, i * spacing)] for i in range(n)]
    return line, spacing


def heading(run, dist, at):
    """unit direction of travel through a point, from a 10 m chord. the
    dashboard uses it to tell a real crossing from a car sitting on the line."""
    pts = [[p[2], p[3], p[4]] for p in run]
    a = lerp(dist, pts, max(0.0, at - 5.0))
    b = lerp(dist, pts, min(dist[-1], at + 5.0))
    v = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
    n = math.hypot(math.hypot(v[0], v[1]), v[2]) or 1.0
    return [round(c / n, 4) for c in v]


def official_lengths():
    """the listed length of each layout, from the bundled track table."""
    return {slugify(track.name): track.length_m for track in catalog.tracks().values()}


def build(captures=CAPTURES):
    """the sector map as a dict, and the sessions that could not be used."""
    lengths = official_lengths()
    tracks, skipped = {}, []

    for jp in sorted(Path(captures).glob("*/*.json")):
        meta = json.loads(jp.read_text())
        sectors = meta.get("sector_times") or []
        laps = meta.get("laps") or {}
        name = meta.get("track")
        if not sectors or not laps or not name:
            skipped.append((jp.name, "no sector times recorded"))
            continue

        lap_time = min(laps.values())
        run, err = pick_lap(jp.parent / meta["csv"], lap_time)
        if run is None or err > 0.1:
            skipped.append((name, f"no run matches the {lap_time:.3f}s lap"))
            continue

        dist = cumulative(run)
        total = dist[-1]

        # the trace is a racing line, so it reads a little short against the
        # official centre-line length. integrating speed is an independent
        # check that the lap is actually complete and gap-free.
        by_speed = sum((a[5] + b[5]) / 2 / 3.6 * (b[1] - a[1])
                       for a, b in zip(run, run[1:]))
        if not 0.95 < total / by_speed < 1.05:
            skipped.append((name, f"path and speed disagree by "
                                  f"{abs(1 - total / by_speed) * 100:.0f}%"))
            continue

        times = [p[1] for p in run]
        dists = [[d] for d in dist]

        bounds, cum = [], 0.0
        for s in sectors[:-1]:
            cum += s
            at = lerp(times, dists, cum)[0]
            bounds.append({
                "sector": len(bounds) + 1,     # the sector that ENDS here
                "at_m": round(at, 1),
                "at_frac": round(at / total, 5),
                "split_s": round(cum, 3),
                "xyz": [round(v, 2) for v in lerp(times, [[p[2], p[3], p[4]] for p in run], cum)],
                "heading": heading(run, dist, at),
            })

        line, spacing = resample(run, dist, STEP_M)
        slug = slugify(name)
        tracks[slug] = {
            "name": name,
            "sectors": len(sectors),
            "length_m": round(total, 1),
            "official_length_m": lengths.get(slug),
            "reference_lap_s": lap_time,
            "reference_sector_times": sectors,
            "captured": meta.get("recorded"),
            "line_spacing_m": round(spacing, 4),
            "line": line,
            "boundaries": bounds,
        }

    return {
        "format": 1,
        "note": "generated by tools/sector_build.py from the calibration/ captures",
        "step_m": STEP_M,
        "tracks": tracks,
    }, skipped


def main():
    payload, skipped = build()
    tracks = payload["tracks"]
    OUT.write_text(json.dumps(payload, indent=1))

    pts = sum(len(t["line"]) for t in tracks.values())
    print(f"wrote {OUT}")
    print(f"  {len(tracks)} tracks, {pts} reference points, "
          f"{OUT.stat().st_size / 1e6:.2f} MB")
    missing = [t["name"] for t in tracks.values() if not t["official_length_m"]]
    if missing:
        print(f"  no official length for {len(missing)}: "
              f"{', '.join(sorted(missing)[:3])}...")
    for n, why in skipped:
        print(f"  skipped {n}: {why}", file=sys.stderr)


if __name__ == "__main__":
    main()
