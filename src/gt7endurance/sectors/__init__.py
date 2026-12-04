"""the game's own sectors, and where the car is on the lap.

gt7 sends a position but no track, no distance round the lap and no sector
times. this package supplies them for every layout that has been calibrated:
a lap driven with tools/sector_capture.py, the sector times the game showed
for it typed in, and tools/sector_build.py placing each boundary where that
much time had passed. the recordings are in calibration/ and the result is
sector_map.json here.

    map.py      where on the lap, which track, and a sector timer
    delta.py    the live delta against a reference lap, by distance
    tyres.py    wheel slip, and the stress put on the tyres over a stint
    packet.py   the game's packet in all four lengths, including the longest,
                which carries a live lap clock
    live.py     one object that takes packets and keeps all of the above current

this is nikhil's sector work, brought in from his own project on 2026-12-03
as it stood. the tracker does not use it yet: wiring it into the session is
step 3 of docs/roadmap.md.
"""

from .map import LapDone, Match, Position, SectorMap, SectorTimer, Split, Track

__all__ = ["LapDone", "Match", "Position", "SectorMap", "SectorTimer", "Split", "Track"]
