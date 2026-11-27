# Bundled reference data

These tables come from other projects. They are what lets the tracker name the car
and the track without asking.

| File | Contents | Source | Licence of the source |
| --- | --- | --- | --- |
| `cars.csv` | Car id, maker, name (590 cars) | [ddm999/gt7info](https://github.com/ddm999/gt7info), `_data/db/cars.csv` and `maker.csv`, commit `88329768` (2026-11-27) | MIT No Attribution |
| `tracks.csv` | Track id, name, length, pit-lane time loss (122 layouts) | ddm999/gt7info, `_data/db/course.csv`, same commit | MIT No Attribution |
| `track_bounds.csv` | Finish-line segment, crossing direction and bounding box for 102 layouts | [Bornhall/gt7telemetry](https://github.com/Bornhall/gt7telemetry), `gt7trackdetect.csv`, commit `bf3dec0a` (2025-10-22), columns renamed, placeholder row 9999 dropped | GPL-3.0 |

`track_bounds.csv` is taken from a GPL-3.0 project. Keep that in mind when choosing a
licence for this repository.

The car id in telemetry is `car_code` (offset 0x124). The track is not in telemetry at
all; it is recognised from where the car drives. See `tracking/track.py`.

Twenty layouts in `tracks.csv` have no entry in `track_bounds.csv` and cannot be
recognised yet. Pit-lane time loss is the source's figure and has not been checked.
