# Calculations

How pace and remaining laps are worked out, with examples that can be checked by hand.
Every example below is also a test, in `tests/test_calc.py` or, for fuel and tyres,
`tests/test_stops.py`.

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

- the two laps at each pit stop: the first lap after it and the lap before that. One of
  them holds the stop and the other the drive into or out of the pits; which is which
  depends on where the pit box is, so both are left out. A stop is known either because
  it was seen in telemetry or because the driver entered new tyres from a lap. A set
  entered from lap 1 is the start, not a stop.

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
average, last lap, or a lap time typed in.

When the driver has entered the tyres on the car, the rolling average is taken over the
last *N* counted laps **on that compound**, across every set of it in the session,
because those say more about the laps to come than laps on whatever was fitted before.
If that compound has no counted lap yet, the rolling average over all tyres is used
until it has, and the display says which it is. The pace tiles always cover all tyres. If no lap has been counted yet, the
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

## A race of a set number of laps

Here the question turns round. The laps left are known and it is the time to the flag
that is projected (`predict_laps`).

1. `laps left = race laps − laps completed`, the lap in progress included. This needs
   no pace and no clock, so it is given from the grid.
2. `time to the flag = (pace − time on this lap) + (laps left − 1) × pace + stops still to come`.
   It is left out until a pace is known and the time on this lap is known. A lap already
   longer than the pace is taken to end now.
3. The race is over when the laps completed reach the race's laps.

The race's length is read from the game: the packet carries it from the grid onward,
and it is 0 in a timed race. Fuel to the flag, stops still needed and the lap the race
ends on all follow from the laps left, exactly as they do in a timed race once the laps
to go have been projected.

Worked from the recorded race (`tests/test_lap_race.py`): five laps at the Nürburgring
GP, ten seconds into lap 3, pace 1:58.673 from the one lap that counted. Three laps
left, and `3 × 118,673 − 10,000` ms to the flag, a little under six minutes.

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

## Fuel

Telemetry gives the fuel level, not the fuel used. A lap's use is the level at the end
of the lap before it minus the level at its own end. Fuel used per lap is the mean of
that over the last *N* laps that can be measured, *N* being the rolling window. Left out:

- laps that are not normal or are excluded, as for pace;
- a lap during which the level went up, since the car was refuelled on it;
- a lap whose neighbour is missing or has no level.

A refuel smaller than a lap's use cannot be told from a lap that used little.

With fuel *F* in the tank, use per lap *u*, and a share *d* of the lap in progress
already driven:

- laps in the tank = *F* ÷ *u*
- last lap the tank reaches = lap in progress + ⌊*F* ÷ *u* − (1 − *d*)⌋
- fuel needed to the flag = *u* × (laps to go − *d*), where laps to go counts the lap
  in progress
- short by = fuel needed − *F*, when positive
- refuelling stops, at least = ⌈short by ÷ tank capacity⌉
- use per lap that just reaches the flag with no more fuel = *F* ÷ (laps to go − *d*)
- fuel needed if the race runs one lap longer = *u* × (laps to go + 1 − *d*)

The dashboard's fuel to the flag is *F* less the fuel needed: spare when positive,
short when negative. The one-lap-longer figure is there because an online timed race
ends on the leader's lap, which can leave this car one more lap to run.

*d* is the same estimate of how far round the lap the car is that decides which lap new
tyres count from. When it is unknown it is taken as 0, the whole lap still to drive,
which errs towards stopping early.

### Example H: fuel

21 l in the tank at 2 l a lap, 30% of lap 40 driven, 12 laps to go counting lap 40, a
100 l tank.

- laps in the tank = 21 ÷ 2 = 10.5
- finishing lap 40 takes 0.7 of a lap, leaving 9.8: laps 41 to 49. Last lap **49**
- fuel needed = 2 × (12 − 0.3) = **23.4 l**
- short by 23.4 − 21 = **2.4 l**, so **1** stop
- to reach the flag with no stop: 21 ÷ 11.7 = **1.79 l a lap**, 0.21 less than now
- one lap longer needs 2 × 12.7 = **25.4 l**, 4.4 l short

## Tyre life

Telemetry has no tyre wear, so tyre life is not measured. Two things stand in for it.

**A life the driver enters**, in laps, per compound. A set fitted from lap *f* with a
life of *L* laps is meant to do laps *f* to *f* + *L* − 1. Tyre changes needed before
the flag, if every later set lasts as long, are ⌈(final lap − (*f* + *L* − 1)) ÷ *L*⌉,
or none if the set reaches the final lap.

**The pace recorded on the set.** Over the counted laps on one set:

- best = the lowest average of 3 counted laps in a row;
- recent = the average of the last 3;
- drop = recent − best;
- trend = the least-squares slope of lap time against lap number.

Nothing is reported until the set has 4 counted laps, because with 3 the recent laps
are the best laps. The trend includes the car getting lighter as fuel burns off, which
works against tyre wear, so it understates wear on its own.

### Example I: pace on a set

Laps 31 to 36 on one set: 1:15.000, 1:14.400, 1:14.500, 1:14.600, 1:15.100, 1:15.400.

- averages of 3 in a row: 74,633; 74,500; 74,733; 75,033. Best **74,500**
- recent = **75,033.3**, so the drop is **533.3 ms**
- mean lap 33.5, mean time 74,833.3. Σ(lap − 33.5)(time − 74,833.3) = 2,100 and
  Σ(lap − 33.5)² = 17.5, so the trend is 2,100 ÷ 17.5 = **+120 ms a lap**

### Example J: tyre life

A set fitted from lap 31 with a life of 22 laps, the car on lap 40, the flag on lap 96.

- the set does laps 31 to **52**: 12 laps after this one
- 96 − 52 = 44 laps remain after it: ⌈44 ÷ 22⌉ = **2** more changes

## Sectors

Telemetry has no sector times. The path of the first lap seen whole, with no visit to
the pits, is kept as the racing line: one point every six packets, a tenth of a second
apart, each with the speed there. A lap is whole when its last point comes back to
within 15 m of its early part, which the first lap of a session joined partway round
does not.

The number of sectors is the lap time in seconds ÷ 30, rounded, and held between 3 and
12. Gates are placed on the racing line where each *n*th share of that lap's time had
passed, so every sector took the same time on the lap the line came from. A gate is a
line across the track, 40 m either side of the racing line. A sector time is the time
between two gate crossings, with the moment of crossing interpolated between the two
packets either side of the gate, and the last sector ends at the lap event. The sector
times of a lap add up to its lap time to within a millisecond of rounding.

Sectors are of equal time, not equal length, so that a slow sector and a fast one carry
the same weight in a comparison.

## Stint delta

A stint is the laps on one set of tyres. Within it, lap by lap in order:

- a sector **does not count** if the car was in the pit lane during it, if it is the
  first sector of the race, if the car was off the racing line in it (more than 8 m
  from the line and under 85% of the line's speed there, for half a second or more),
  or if the lap was left out by the driver;
- a sector that counts is compared with the **reference**: the same sector on the
  stint's first lap for the second lap, and after that the mean of that sector over up
  to three laps before, taking only laps where it counted;
- the difference is **gained** or **lost** when it is more than 0.5% of the reference,
  and otherwise **the same**;
- the lap's difference is the sum over the sectors that could be compared, judged
  against the sum of their references with a band of 0.3%.

The stint is **fading** from the first lap of a run of three or more laps in a row that
lost time and reaches the latest lap, or from the lap at which the mean of the last
three clean laps went more than 0.8% above the best three-lap mean of the stint and has
stayed there, whichever is earlier. A clean lap is one where every sector counted.

The bands and the fade rules are choices, not measurements. At Le Mans, with sectors of
about 31 s, the sector band is 0.16 s and the lap band 0.76 s.

### Example L: the Le Mans medium stint

Sector times in seconds for laps 4 to 6, the first three on medium tyres. Lap 4 left
the pits in its first sector.

| Lap | S1 | S2 | S3 | S4 | S5 | S6 | S7 | S8 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | pit | 32.37 | 31.02 | 31.54 | 31.87 | 32.02 | 31.97 | 33.17 |
| 5 | 31.00 | 31.70 | 31.17 | 31.80 | 31.37 | 31.87 | 32.75 | 32.00 |
| 6 | 30.29 | 31.31 | 30.72 | 31.75 | 31.50 | 31.59 | 32.80 | 32.59 |

- lap 5, S2: 31.70 against 32.37 is −0.67 s, more than 0.5% of 32.37 (0.16 s): **gained**
- lap 5, S1 has nothing to be compared with, since lap 4's S1 was in the pits
- lap 5 over its seven comparable sectors: **−1.28 s**, gained
- lap 6, S1: 30.29 against 31.00, the only earlier S1 that counts: −0.71 s, **gained**
- lap 6, S7: 32.80 against the mean of 31.97 and 32.75 (32.36): +0.44 s, **lost**
- lap 6 over all eight: **−1.76 s**, gained

No fade was seen in the seven laps of that stint.

## Suggested stint length

For the compound on the car, in this order:

- the stint is fading from its lap *f*: suggest *f* − 1, the laps before the fade;
- the laps done have reached the length entered for the compound with no fade: suggest
  the laps done + 2;
- an earlier set of the same compound in this run faded from its lap *f*: suggest
  *f* − 1.

Nothing is suggested when the result equals the length already entered. The suggestion
is offered as a button and changes nothing until it is pressed.

## Race time on a set of tyres

A set's time runs from the end of the lap before its first lap, or the race start for
the starting set, to the end of its last lap, or to now for the set on the car. Lap
ends are on the session clock, so the times add up to the elapsed time shown. Because a
set is taken to change at a lap boundary, time in the pits falls to whichever set owns
the lap it happened on.

## Time in the pit lane

The pit lane is not flagged in telemetry. The car is taken to be in it from either of:

- **the game taking the car over**: its speed going from above 8 m/s to a standstill
  within three packets, or its position jumping more than 30 m. This is what a
  single-player stop looks like;
- **position**: more than 12 m from the racing line at 95 km/h or less, for 150 m of
  driving. This is what a driven pit lane should look like, and has not yet been seen
  in a recording.

It is back on the track when it is within 6 m of the racing line and moving. The time
in the pit lane runs from where it left the racing line to there. The time that
stretch of track takes on the racing line's own lap is subtracted to give what the pit
lane cost, a second measure of the stop beside the lap-time one below.

A pass seen by position alone, with no fuel added and no tyres changed, is recorded as
a stop only if the lap counter went up on the way through, since a pit lane passes the
finish line and a run-off does not.

In the recorded Le Mans race the car left the racing line 55.6 s before it rejoined,
and that stretch took 19.9 s on the racing line: **35.7 s** lost, against 36.8 s by lap
times.

## Next stop

The next stop is at the end of the earlier of two laps: the last lap the tank reaches
and the last lap of the entered tyre life. A limit that reaches the projected final lap
forces no stop. In examples H and J together, with the flag on lap 51 for H: fuel gives
lap 49 and there is no tyre limit, so the stop is at the end of lap 49, for fuel.

Stops to the flag is the larger of the refuelling stops and the tyre changes, since one
stop can do both. It is a floor, not a plan.

## Fuel to leave a stop with

`stop_fuel` in `calc/stops.py`. With `u` litres a lap, `L` laps to go counting the one in
progress, and `f` of that lap done:

- in the pits the laps still to drive are `L - f`, and what is on board is the level now;
- on the track the stop is at the end of this lap: `L - 1` laps, and the level less
  `u × (1 - f)`.

The litres to leave with are `u ×` those laps, or a full tank if that is less. The litres
to add are that less what is on board, never below nothing. Past a full tank, the fuel
stops still to come are the litres left over divided by the tank, rounded up. The panel
rounds the figure up to a whole litre; nothing else is added to it.

### Example M: Interlagos, 2026-12-07

In on lap 14 of 28 with 97.3% of it driven, 4.062 l a lap and 43.0 l on board: 14.027 laps
take 56.98 l, so 13.98 l to add. Shown as 57 litres. The car left with 65.17 l and crossed
the line at the end with 8.3 l: 56.9 l used.

## Time lost at a pit stop

A stop is spread over two laps. Its cost is their two times, less a normal lap each:
the average of up to 3 counted laps just before the stop for the first, and of up to 3
counted laps just after it for the second. With counted laps on one side only, that
side stands in for both, and the figure settles as laps after the stop come in. What a
stop costs in a session is the mean of its measured stops.

### Example K: the Le Mans stop

Lap 2 was 251.008 s. The stop touched lap 3, 271.132 s, and lap 4, 269.975 s. Laps 5,
6 and 7 were 253.417, 252.309 and 254.318 s, average 253.348 s. Lap 1 was the start lap.

- the two laps: 541.107 s
- less 251.008 before and 253.348 after: **36.751 s**

## What a stop still to come costs

A stop costs a fixed part, the pit lane and any tyre change, plus the time to put the
fuel in.

- **The fixed part.** For each stop measured in the session, its time lost less the
  time its refuelling took, when the stop was seen in telemetry. The mean of those is
  used. Until a stop has been measured, the time a stop costs before refuelling from
  the race settings is used; with neither, stops are not costed. A stop known only from
  a tyre entry has no refuelling time to take off, so its whole cost is used.
- **The refuelling.** The fuel still to go in before the flag (the shortfall in the
  Fuel section) divided by the refuelling rate, in total across the stops. The rate is
  the mean of fuel added ÷ refuelling time over the stops seen in telemetry, or the
  Refuelling Speed from the race settings before there is one. With no rate the
  refuelling is left out, and the display says so.

At Le Mans: 36.751 s lost, of which 5.67 s was 16.96 l going in at 2.99 l/s, so the
fixed part is **31.081 s**. A later stop for 60 l would be costed at
31.1 + 60 ÷ 2.99 = 51.1 s.

## Stops the race rules demand

Two race settings add stops that fuel and tyres would not: every tyre in Required Tyre
Type Change has to be used, and a Minimum No. of Pit Stops has to be made.

- A required tyre counts as used once a set of it has been entered as fitted from a lap
  that has begun. Each one not yet used needs a stop. While no tyre has been entered at
  all, nothing is said about the required ones.
- Stops made are the pit stops known of in this run of the game session, whether seen
  in telemetry or known from a tyre entry.
- Stops needed is the largest of: refuelling stops, tyre changes by tyre life, required
  tyres still to use, and stops still owed to the minimum.
- If *k* stops are still owed to the rules, the first must come by the end of lap
  (final lap − *k*), since each needs a lap to end on. That lap joins the fuel and tyre
  limits in deciding the next stop.

## Stops still to come in the projection

The projection takes off the stops still needed, each at the cost above. How many are
needed depends on how many laps are left, which depends on the time the stops take, so
the count is found by trial: with 0 stops taken off, work out the laps to go and the
stops that many laps need; if more are needed than were taken off, try one more. The
first count that is enough is used. Within each trial the refuelling time is settled
the same way, since the fuel still to go in depends on the laps left. Stops for fuel
can only be counted when the fuel in the tank is known.

This is not done when pit stops were planned as the session was set up; those are used
as given. When stops cannot be costed, because none has been measured and the race
settings give no stop time, nothing is taken off. The calculator uses the same stops
unless it is given its own.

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
