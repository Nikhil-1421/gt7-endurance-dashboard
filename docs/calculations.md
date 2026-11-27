# Calculations

How pace and remaining laps are worked out, with examples that can be checked by hand.
Every example below is also a test in `tests/test_calc.py`.

All durations are integer milliseconds. Averages are kept as exact fractions and
nothing is rounded until it is displayed. The functions in `calc/` take numbers in and
give numbers out; they read no clock and no database, so the same inputs always give
the same result.

## Pace

Only laps that are **normal**, **timed** and **not excluded** count towards pace.
That leaves out:

- lap 1, the start lap, which the PS5 capture showed is not a full lap;
- laps marked as pit laps;
- laps whose time was never received;
- laps the user has excluded.

Those laps are still stored and still count as completed laps.

| Figure | Definition |
| --- | --- |
| Overall average | sum of counted lap times ÷ number of counted laps |
| Rolling average | the same over the last *N* counted laps, *N* configurable (default 5) |
| Last lap | the most recent counted lap |
| Fastest, slowest | minimum and maximum counted lap time |

The game's own "best lap" is not used: in a lobby it can be a lap from before the
session.

The pace used for a projection is one of: rolling average (the default), overall
average, last lap, or a lap time typed in. If no lap has been counted yet, the
configured expected lap time is used and the projection is labelled as such. If there
is no expected lap time either, there is no projection.

## Remaining laps

Inputs:

| Symbol | Meaning |
| --- | --- |
| *R* | session time remaining. The configured duration is the limit. |
| *e* | time already spent on the lap in progress |
| *p* | projected lap time (the pace) |
| *P* | total time the planned pit stops still to come will cost |

A pit stop's cost is the extra time a lap with the stop takes over a normal lap, not
only the time stationary.

Method:

1. Time available for driving: *A* = *R* − *P*.
2. Time needed to finish the lap in progress: *c* = *p* − *e*, or 0 if the lap has
   already run longer than *p*.
3. If *A* < *c*, the lap in progress cannot be completed: **0 more laps**.
4. Otherwise the lap in progress counts as 1, and the whole laps that fit afterwards
   are ⌊(*A* − *c*) ÷ *p*⌋. **More laps = 1 + ⌊(*A* − *c*) ÷ *p*⌋.**
5. Projected total = laps completed + more laps.
6. Time left over = (*A* − *c*) − ⌊(*A* − *c*) ÷ *p*⌋ × *p*. If it is more than zero, a
   lap will be in progress when the time runs out.

A lap that ends exactly as the time runs out counts as completed.

The lap in progress is counted once, in step 4, by the time it still needs rather than
as a whole lap from now.

What a projection assumes, and says so in its output:

- the lap in progress and every later lap take exactly the projected pace;
- every planned pit stop still to come happens before the end;
- if the lap in progress is already longer than the pace, it finishes now.

A projection is never stored as a lap. Completed laps come only from the game's lap
counter.

### Example A: partial lap, then whole laps

30:00 remaining, 40 laps completed, 0:45 into the current lap, pace 2:15.

- *A* = 1,800,000 ms. *c* = 135,000 − 45,000 = 90,000.
- After the current lap: 1,800,000 − 90,000 = 1,710,000. 1,710,000 ÷ 135,000 = 12.67, so 12 more.
- **13 more laps, 53 total.** The last one finishes 1,710,000 ms from now (28:30), leaving 1:30 on a lap that will not finish.

### Example B: one five-minute pit stop

As A, with one stop costing 5:00.

- *A* = 1,800,000 − 300,000 = 1,500,000. After the current lap: 1,410,000. ÷ 135,000 = 10.44, so 10 more.
- **11 more laps.** 60,000 ms left over.

### Example C: two three-minute pit stops

As A, with two stops costing 3:00 each.

- *A* = 1,800,000 − 360,000 = 1,440,000. After the current lap: 1,350,000. ÷ 135,000 = 10 exactly.
- **11 more laps**, the last ending exactly as the time runs out, so no lap is in progress at the end.

### Example D: not enough time for the current lap

1:00 remaining, 0:45 into the lap, pace 2:15.

- *c* = 90,000, *A* = 60,000. 60,000 < 90,000.
- **0 more laps.** The lap in progress will not be completed.

### Example E: pace needed for 40 more laps

1:30:00 remaining, 0:30 into the current lap.

- *n* laps need *n* × *p* − *e* ≤ *A*, so *p* ≤ (*A* + *e*) ÷ *n* = (5,400,000 + 30,000) ÷ 40 = 135,750 ms.
- **2:15.750 or faster.** At 135,750 exactly 40 laps fit; at 135,751, 39.

### Example F: three seconds a lap faster

2:00:00 remaining, starting a lap, pace 2:15.

- At 135,000: 1 + ⌊(7,200,000 − 135,000) ÷ 135,000⌋ = 1 + 52 = 53 laps.
- At 132,000: 1 + ⌊(7,200,000 − 132,000) ÷ 132,000⌋ = 1 + 53 = 54 laps.
- **One more lap.** Over the 53 laps the old pace would have completed, 53 × 3,000 = 159,000 ms saved (2:39).

### Example G: why averages are not rounded

100,000 ms remaining, starting a lap, pace 100,000 ÷ 3 ms (33,333.33…).

- Exact: three laps take exactly 100,000 ms. **3 laps.**
- Rounded up to 33,334: three laps take 100,002 ms. 2 laps.

## Ranges

A single number hides how much it depends on pace. Two ranges are given alongside it:

- **Across recent lap times.** The projection is repeated at the fastest and the
  slowest lap in the rolling window. If the two agree, the estimate is steady.
- **When lap progress is unknown.** After a restart, the tracker has not seen the
  current lap begin, so it does not know *e*. It gives the result for a lap that has
  just begun and for one about to end; these differ by at most one lap.

## Current lap time

The game does not send the time of the lap in progress. It is estimated as packets
received since the lap began × 1001/60 ms, the packet interval measured from the PS5
capture, and shown as an estimate. When the lap completes, the game's own lap time
replaces it.

## Session clock

The clock starts on the packet in which the game's lap counter goes from 0 to 1.
That this is the moment a race starts is taken from how the lap counter behaved in the
PS5 capture and from other tools' descriptions; it has not been checked against a
captured race start. If it is off, the clock can be shifted, and the shift is logged.
