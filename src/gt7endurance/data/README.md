# Bundled reference data

These tables come from other projects. They are what lets the tracker name the car
and the track without asking.

| File | Contents | Source | Licence of the source |
| --- | --- | --- | --- |
| `catalog.json` | The car and track database: 597 cars with maker, country and group; 133 layouts with venue, country, length, corners, pit-lane time loss and sector count | Built by `tools/catalog_build.py` from [ddm999/gt7info](https://github.com/ddm999/gt7info), `_data/db` (`cars`, `maker`, `country`, `cargrp`, `course`, `crsbase`), commit `4973bfd` (2026-12-29). SUGO and Autumn Ring, and sector counts, are this repository's own | MIT No Attribution |
| `track_bounds.csv` | Finish-line segment, crossing direction and bounding box for 102 layouts | [Bornhall/gt7telemetry](https://github.com/Bornhall/gt7telemetry), `gt7trackdetect.csv`, commit `bf3dec0a` (2025-10-22), columns renamed, placeholder row 9999 dropped | GPL-3.0 |

`track_bounds.csv` is taken from a GPL-3.0 project. Keep that in mind when choosing a
licence for this repository. It is to be replaced by the sector map's own path matching
(`sectors/map.py`) as layouts are calibrated.

A sector count in `catalog.json` is `calibrated` when it is what the game showed on that
layout's calibration lap, and `listed` when it comes from the table of layouts that do
not have three (`tools/sector_capture.py`). A layout with neither has no count: most
have three, but nobody has checked.

The car id in telemetry is `car_code` (offset 0x124). The track is not in telemetry at
all; it is recognised from where the car drives. See `tracking/track.py`.

Twenty layouts have no entry in `track_bounds.csv` and cannot be recognised from it.
The dashboard offers the full list of tracks to pick from instead. Pit-lane time loss is the source's figure and has not been checked.
