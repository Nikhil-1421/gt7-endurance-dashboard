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

### The lap in progress when the time runs out

A GT7 timed race does not end when the clock reaches zero. The lap in progress at that
moment is driven to the line and counts. A tracked five-minute race showed it: the
fourth lap was completed 14.8 s after the time ran out, and the race result was four
laps.

So two totals are given:

- **Laps before the time runs out**: steps 4 and 5 above.
- **Laps at the flag**: one more, whenever step 6 leaves a lap in progress. This is
  the race result and the headline number.

The time by which that last lap overruns is *p* minus the time left over. Once a lap
has been completed after the time ran out, the race is complete and nothing more is
projected.

For a driver who is not leading, the race ends at the first crossing of the line after
the leader has finished, which can occasionally be one lap different. The tracker sees
one car and cannot know the leader's position.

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
- **13 more laps before the time runs out, 53 total.** The last one finishes 1,710,000 ms from now (28:30), leaving 1:30.
- **At the flag: 14 more, 54 total.** The lap in progress at 30:00 needs another 135,000 − 90,000 = 45,000 ms.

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
- **0 more laps before the time runs out.** The lap in progress finishes 30 s after it, so **1 more at the flag**.

### The five-minute race

Recorded by the tracker on the PS5: laps completed at 75.959, 161.379, 240.392 and
314.783 s, with lap times 75.934 (start lap), 85.340, 78.929 and 74.324 s.

- After lap 2 (138,621 ms left, pace 85,340 from the one counted lap): the current lap
  needs 85,340, leaving 53,281, which is less than a lap. 1 more before the time runs
  out, plus the lap in progress: **4 at the flag.**
- After lap 3 (59,608 ms left, pace (85,340 + 78,929) ÷ 2 = 82,134.5): the current lap
  cannot finish in time. 0 more before the time runs out, plus the lap in progress:
  **4 at the flag**, projected to overrun by 22.5 s.
- Result: 4 laps, the last one 14.8 s after the time ran out.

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

The game does not send the time of the lap in progress. It is estimated from the
packets received since the lap began, on whichever clock the session follows (next
section), and shown as an estimate. When the lap completes, the game's own lap time
replaces it.

## Which lap new tyres count from

The compound is entered by the driver, in the pits. The lap it counts from is worked
out, so that no lap number has to be typed.

A pit box is either just before the finish line or just after it. If it is after, the
lap counter has already gone up when the car stops, and the lap in progress is the one
that will be driven on the new tyres. If it is before, the lap in progress is the one
that came into the pits, and the new tyres start with the next lap. The two cases
differ in how far round the lap the car is: nearly all the way, or hardly any.

Telemetry has no lap distance, so the tracker adds up speed × packet interval over the
lap in progress and divides by the same sum for the last lap it saw from start to
finish. If there is no such lap yet, the listed length of the recognised track is used.

- At half a lap or more, tyres picked now count from the next lap.
- Under half a lap, or when the distance is not known, they count from the lap in
  progress.

The distance is not known before the first lap boundary is seen after the tracker
starts or restarts, or when the track is unrecognised and no lap has been seen whole.

Checked against the PS5 capture at the Red Bull Ring: lap 2, seen whole, adds up to
4,291 m against a listed 4,318 m, 0.6% less. 300 packets before the end of that lap the
car is 1.06 laps round by this measure (more than 1 because lap 1, a free-run lap that
did not start at the line, was the yardstick), and tyres picked there count from
lap 3. 352 m into lap 3 it is 0.08 laps round, and they count from lap 3 as well.
`tests/test_session.py` holds both.

This is an estimate. The dashboard shows which lap a pick would count from before it is
made, and the pick can be moved one lap or undone afterwards.

## Which clock

Packets arrive every 1001/60000 s of real time. Lap times recorded on the PS5 show two
behaviours:

| Session | Packets in the lap | Reported lap time | Packets ÷ 60 | Real time |
| --- | --- | --- | --- | --- |
| Online lobby | 5,455 | 91.000 s | 90.917 s | **91.008 s** |
| Single-player race | 5,120 | 85.340 s | **85.333 s** | 85.419 s |
| Single-player race | 4,736 | 78.929 s | **78.933 s** | 79.012 s |
| Single-player race | 4,459 | 74.324 s | **74.317 s** | 74.391 s |

In the single-player race the game counted 1/60 s per packet, so its clock ran 0.1%
slower than real time. Lap times and the time remaining have to be on the same clock
for a projection to be right, so the tracker works out which one applies:

- For each lap whose start and end packets were both seen with nothing missing, it
  compares the reported time with packets × 1000/60 ms and with packets × 1001/60 ms.
- A lap is decisive if it is within one packet (16.7 ms) of one and not of the other.
  That needs a lap longer than about 17 s. Lap 1 is not used, because its timing
  begins a few packets before the lap counter moves.
- On the game clock, session time = real time × 1000/1001. Over eight hours that is
  28.8 s.
- If two decisive laps disagree, the tracker says so and uses real time.

Times written to storage are always real milliseconds since the start. Times shown and
used in projections are on the session's clock.

## Session clock

The clock starts on the packet in which the game's lap counter goes from 0 to 1.
That this is the moment a race starts is taken from how the lap counter behaved in the
PS5 capture and from other tools' descriptions; it has not been checked against a
captured race start. If it is off, the clock can be shifted, and the shift is logged.
