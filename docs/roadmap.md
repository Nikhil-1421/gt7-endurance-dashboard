# Roadmap

Agreed with Nikhil on 2026-12-03. It replaces the single-driver, personal-tool scope in
[assessment.md](assessment.md): the tracker is to become something other drivers can
download, sign in to, and share laps through.

## Where this is going

- A clean dashboard for tracking a race as it happens, with the fuel, tyre and pit stop
  work already built.
- Every kind of race: timed races and races of a set number of laps, and every way of
  racing in the game, not only online lobbies.
- A practice mode that helps a driver settle a stint length for each tyre.
- Sector maps per track, and an analysis of where time is lost against a reference lap.
- A car and track database, so nothing is typed by hand.
- A race prepared before it starts: its settings kept to use again, a plan the driver
  can give, and the fastest strategy worked out from what has been driven.
- Car testing: several cars set against each other on pace, fuel and how long each
  tyre lasts.
- Nothing to set up before driving: the tracker is opened, and tells by itself what is
  being driven.
- A user guide and a demonstration covering everything the tracker does.
- A new look, brand and name.
- Spoken tyre and strategy calls.
- A setup calculator that turns what the driver feels into changes to the car.
- New releases noticed by the app and easy to install.
- Accounts, and a shared store of laps that drivers can compare.
- Apps for iOS, Android, tablets, Windows and Mac.

## How it is built

- **In Python now, with app readiness as the end goal.** The tracker keeps its present
  form while features are added. Releases are published on GitHub as downloads that
  need no Python and no Claude app.
- **Nothing new may depend on the Claude artifact.** Today the dashboard page is
  installed as a Mac app through the Claude desktop app, which cannot be handed to
  other drivers. A release has the tracker serve the same page itself.
- **Kept portable.** Calculations stay pure functions with tests, the page talks to the
  tracker only in JSON, and storage sits behind one module. Those are the seams along
  which a phone app can later replace the Python process.
- **One dependency.** `pycryptodome` stays the only thing the tracker needs at run time.

## Build order

| # | Step | Status |
|---|---|---|
| 1 | PS5 discovery and a connection that holds for the whole race | long-run tests built; checks on the PS5 outstanding |
| 1b | First downloadable release | v0.3.0-beta1 released for macOS and Windows on 2026-12-04 and used by league members that night; the newest is v0.3.0-b13 (2026-12-28; there is no b7 or b10), which has everything built but the cars of update 1.73 |
| 2 | Car and track database | built; the repository is public, so updates can be fetched; not yet watched from an installed app |
| 3 | Sector maps per track | built and run on the PS5; 34 layouts calibrated; the long packet still to be seen arriving |
| 4 | Lap traces saved for every lap | built, with the live delta, and run on the PS5; a view to compare two laps comes with step 7 |
| 5 | Session types: lap races, every game mode, practice and qualifying | built and used for a league night in a lobby (2026-12-04); that night's recording read and what it showed fixed (2026-12-05); the lobby hand-over from qualifying to the race and the modes not yet driven still wait on recordings; the race started again on 2026-12-07 replayed and what was wrong fixed (2026-12-28, in b8) |
| 6 | Tyres without typing | built on 2026-12-06 as he chose it: assumed from the rules, asked at a stop where they do not settle it; released in b6; at the one stop driven since (2026-12-07) he tapped the compound before stopping, so nothing was assumed or asked |
| 7 | Home page, history and replay, traces, and the clean race dashboard | built but for other drivers' laps online (with step 8), penalties, and the rest of the home page; the race page driven for 40 minutes on 2026-12-07; what to do at this stop (in b9) and the live delta against the session's best on the same compound (in b11) built on 2026-12-28 |
| 8 | Accounts and shared laps | not started |
| 9 | Phone, tablet and desktop apps | not started |
| 10 | Before the race: settings kept, a plan, and the fastest strategy | added 2026-12-07; the race settings built 2027-01-01, on `next-steps`, tried in Chrome from a recording and not driven; the plan and the strategy not started |
| 11 | The user guide and the demonstration | the guide built 2026-12-28, in the app with walkthroughs, in b13; the demonstration is mapped out once building is complete |
| 12 | Car testing: several cars set against each other | added 2026-12-08; not started |
| 13 | Session recaps and trace analysis, reworked | added 2026-12-08; made a complete rework, and put later, by Nikhil on 2026-12-28; to be planned with him; not started |
| 14 | Open it and drive: sessions told apart with nothing filled in | added and built 2026-12-28; in b12, not driven; telling qualifying from practice unasked waits on a recording |
| 15 | New UI, branding and name | added 2026-12-31; begun 2027-01-02: the name is Sekka, a design preview is built and three looks are in it for him to choose between; nothing is in the app yet |
| 16 | Updates: the app checks for a new release, and installs it easily | added 2026-12-31; the notice built 2027-01-02, on `next-steps`, tried in Chrome against GitHub's real list; installing from inside the app waits on developer accounts |
| 17 | Voice calls for tyres and strategy | added 2026-12-31; not started |
| 18 | Setup calculator: changes suggested from the driver's feedback, per car | added 2027-01-01; not started |

## Next steps

Set again on 2026-12-28, when feedback from two league members was put in: Mower's list,
as Nikhil summed it up, and another tester's that starting to track is too complicated.
Items 2, 5 and 6, the tyre buttons in item 3 and much of item 11 come from it. The same day
Nikhil put all of the trace analysis off to a later step, because how it works now needs
reworking completely (item 15). "Point" below still means a point of Nikhil's own note.
On 2026-12-31 he added steps 15, 16 and 17 and dropped driver stint timers; where the three
sit in the order below is Claude's proposal.

First set on 2026-12-08, from the note Nikhil left with the Feedback button after the evening
of 2026-12-07 (six points, from a 40-minute lobby race at Interlagos in the Nissan
R92CP on b6) and his request the next day for a user guide and a demonstration. The
order is Claude's proposal; it is his to change.

Where things stand on 2027-01-02: `main` is at `3281260`, released as `v0.3.0-b15`, with
items 1 to 7 below. `next-steps` is one commit ahead at `3c610f6`, with item 8, and waits to
be merged as b16. 978 tests pass there; storage is schema 18 and the car and track database
is revision 5. The Start Here page is where a new chat begins.

1. **Built, in b8: a race started again, and the session clock did not start** (his point
   1). See "From the evening of 2026-12-07" under step 5.
2. **Built, in b8: a lap with a penalty was taken as the fastest lap** (Mower). As far as
   it can be without a recording of a penalty: "Penalties and flags", under step 7.
3. **Built, in b9: what to do at this stop** (point 5): the litres to
   leave the pits with and the tyres to fit, said plainly when the car enters the pit
   lane, with the tyre choice on the same panel (Mower). Under step 7.
4. **Built, in b11: the live delta against the session's best lap in the
   same car on the same compound**, not the best of every session (point 2, as he settled
   it on 2026-12-08). Under step 7.
5. **Built, in b12: open it and drive** (a tester, and Nikhil): the tracker finds the PS5,
   follows it and tells sessions apart with nothing filled in. Step 14. Before the race
   settings, because it decides what is left for a form to ask.
6. **Built, in b13: the user guide**, with short how-tos (asked for again
   by Mower) and, as Nikhil asked that day, walkthroughs in the app. Step 11. Moved up
   on 2026-12-28 from after everything else, because testers are asking for it now; it
   follows 5 because that changes the first screen it has to explain. Later items add
   their own pages to it, and comparing laps is left out of it until item 15 is done.
7. **Built on 2027-01-01, in b15: race settings, fuller and kept** (point 3):
   weather, the time of day and the time multiplier, dry and wet laps kept apart, a race's
   settings saved under a name, and the race's length set without a keyboard. Step 10.
8. **Built on 2027-01-02, on `next-steps`: a notice of a new release** (added 2026-12-31).
   The first part of step 16. Testers on b15 and earlier do not have it, so b16 is the last
   release they have to be told about by hand.
9. **New UI, branding and name** (added 2026-12-31). Step 15. Planned with him. Before the
   new pages of items 10 to 15, so that they are built once.
10. **Car testing** (added 2026-12-08): a new kind of session that sets several cars
    against each other. Step 12. It rests on the per-compound best lap of item 4 and on
    the conditions of item 7, and what it measures of a tyre is what the strategy of
    item 13 needs.
11. **Setup calculator** (added 2027-01-01). Step 18. After car testing, whose laps show
    whether a change to a car made it faster.
12. **"What's your plan?"** (point 4): the tyre to start on and for how long, offered
    and never required. Step 10.
13. **The fastest strategy from what has been driven** (point 6), on a planning page
    before the race. Step 10.
14. **Voice calls for tyres and strategy** (added 2026-12-31). Step 17.
15. **Session recaps and trace analysis, reworked completely** (his word, 2026-12-28).
    Step 13. It is planned with him before anything is built, and nothing is added to the
    present screens for it meanwhile. Mower's points on Sessions are part of it.
16. Then as before: the Safari fault, when a tester's account of it or a look on his
    Mac allows; what is left of step 7 (the home page leading to car and track
    information, a whole session saved as a file);
    step 8 when there is somewhere to host it; step 9, and with its developer accounts
    the easy install of step 16.
17. **The demonstration**, last: mapped out once building is complete (his word,
    2026-12-08), and added then to what he tests.

The steps set on 2026-12-05 are done, but for the Safari fault, which still waits on
what testers saw and their macOS version. Other testers' recordings of the first league
night have not been seen.

### 1. Discovery and a connection that holds

Built before this roadmap: finding the console without typing its address, a heartbeat
that never stops, following the same console to a new address, recovery of a running
session after the app is closed.

Built on 2026-12-03:

- A whole race simulated packet by packet and set against what the tracker stored: a
  forty-minute one in the normal tests, an eight-hour one on request
  (`python -m pytest -m soak`). Both lose packets, fall silent across the end of a lap,
  and close and reopen the app four times, once with the car in its pit box and once
  for the whole of a stop.
- A stop that was not watched from start to finish is now found from the fuel level and
  recorded as partly seen, with the fuel as a least figure. Before, a stop made while
  the app was closed was missed, and one half seen was stored as if it were whole.
- The computer is asked not to sleep while a session is attached.
- If it sleeps anyway, the session clock is moved on by the time asleep. Before, the
  clock silently fell behind by however long the computer slept.

Still needed, on the PS5:

- `python -m gt7endurance.tools.find` with GT7 open, with GT7 closed, and with the PS5
  in rest mode. Discovery has only ever been tried against stand-ins.
- One long real session, to compare with the simulated one.

### 1b. First downloadable release

Built on 2026-12-03:

- `python -m gt7endurance` starts the tracker, serves the dashboard page to this
  computer only and opens it in the browser, with a small window to reopen it from and
  to quit with. The same page still works as the installed Claude artifact.
- Data goes to the user's own folder, not beside the program.
- A session carries on when the browser tab is closed, and a reopened page picks it
  up, including one still waiting for the race to start.
- A PyInstaller recipe and a GitHub Actions build for macOS and Windows, each of which
  starts the built app and has it follow a session before zipping it.
- [QUICKSTART.md](../QUICKSTART.md) for someone who has only the download.

Checked in a real browser against the stand-in console, and as a packaged build on
Linux. Not yet built or run on macOS or Windows: that happens the first time the
release build runs on GitHub. The apps are unsigned, so each system warns on first
opening; signing needs paid developer accounts and can wait for step 9.

Released as `v0.2.0` on 2026-12-03: both apps built and passed their check on the first
run. Not yet opened and used against the PS5.

### 2. Car and track database

Built on 2026-12-04:

- `data/catalog.json`: one numbered file with every car (maker, country, group) and
  layout (venue, country, length, corners, sector count), keyed by the ids the game
  uses. Sector maps, practice results and shared laps are to be keyed on the same ids.
- `tools/catalog_build.py` rebuilds it from the public gt7info tables after a game
  update and says what changed. Nikhil runs it and commits the file.
- The app asks once a day for a newer file and keeps it in its data folder
  (`updates.py`). The repository was made public on 2026-12-04, so the file on `main`
  can be fetched. That has not been watched happening from an installed app.
- When the track is not recognised after the first lap, the dashboard offers the whole
  list, grouped by venue.
- Sector counts are in the database for 132 of the 133 layouts (revision 5, 2027-01-01):
  45 from calibration laps, 48 from Nikhil's first table and 39 that he filled in on the
  sheet. Only Special Stage Route X 400 has none: the game shows no separate layouts
  there, so he filled in the row for 1000 (six, as the full course has).

New cars and tracks (asked for by Nikhil on 2026-12-28):

- **The seven cars of update 1.73** (10 December) are in revision 3 of the database, 597
  cars. The source has the U9 Xtreme under the wrong maker and gives no group yet for the
  Prelude Gr.3 and NSX Gr.4; the build puts both right.
- **SUGO** (one layout, update 1.72) **and Autumn Ring** (ten, update 1.73), built on
  2026-12-31 from Nikhil's laps that day (session 49 of his recordings) and the sector times
  he gave. All eleven are in the database (revision 4, 133 layouts) and the sector map (45
  layouts). His sector times add up to the game's lap time to the millisecond on each.
  Played back with nothing told to it, the tracker names all eleven. The source does not
  have them yet, so they carry ids of this repository's own, 90001 to 90011
  (`NEW_TRACKS` in `tools/catalog_build.py`); the build says when it does.
- **Found in that recording and fixed: laps nobody drove.** Going from a track's menu to the
  car, the game marks two packets as the driver's while the lap counter is still that of the
  laps it drives itself behind the menu. b13 kept a 1:13.010 that way in the session before
  (session 50 on his computer, lap 3), which could have become a best lap. A counter that ran
  on while the car was not his is now believed only after half a second on the road.
- **The sheet**: "GT7 Endurance Tracker: tracks, cars and race settings",
  https://docs.google.com/spreadsheets/d/1K3eEsJE_nJu-9LW4XDL5w3M9gaZkqDt08z6StIne46s/edit
  "Every track" has one row for each layout: rain, earliest and latest time of day, sectors.
  He filled in the sectors on 2027-01-01, all but Special Stage Route X 400. The tab is
  kept in the repository as `tools/every_track.csv`, each row with the layout's id, and
  the build puts rain, the two times of day and the sector counts on every layout
  (revision 5). Where his sheet and a calibration lap both give a sector count, they
  agree on every layout. Rain was checked on 2026-12-31 against
  the source's own flag (`NoRain` in `course.csv`) and agrees on all 122 of its layouts, so
  step 10 can take rain from there. The source also has clock limits for each layout
  (`MinTime`, `MaxTime`); they do not map onto the game's named times of day, so those come
  from the sheet.

Still to do:

- The GPL-3.0 track-bounds file is still what recognises a layout that is not
  calibrated. Since step 3 a calibrated layout is named from its own map, so the file
  can go once every layout in use is mapped.
- One name in the sector table matches no layout in the source: Nurburgring Endurance II.
  (Broad Bean Raceway and its reverse are there as BB Raceway, and matched since revision 3.)

### 3. Sector maps per track

The source is Nikhil's own sector work in his local copy of gt7dashboard, uploaded as
`gt7dashboard-main.zip` on 2026-12-03. None of it was ever committed: it is not in
`gt7-dashboard` or `gt7-race-engineer` on GitHub. (An earlier version of this section
planned three equal-distance sectors from `gt7-race-engineer`. That was the wrong
source and is dropped.)

What it holds:

- **The game's own sectors for 33 layouts** (`sector_data/sector_map.json`). Each was
  calibrated on 2026-09-23 by driving a lap with `gt7capture.py` and entering the
  sector times the game displayed; `build_sector_map.py` places each boundary where
  that much time had passed on the lap. Two to six sectors a track. Each track has a
  reference line at 5 m spacing, its length, and each boundary as a distance, a
  position and a heading. The 33 calibration recordings are in `sector_mapping/`.
- **`gt7sectors.py`**: where the car is along the lap, which track it is on from the
  shape of its path, and a sector timer that interpolates each crossing between
  packets. No dependencies.
- **`gt7delta.py`**: the live delta against a reference lap, by distance, overall and
  per sector.
- **`gt7tyres.py`**: slip ratio per wheel from rolling radius and rotation, and stress
  on the tyres over a stint.
- **`gt7packet.py`**: the 368-byte packet, asked for with heartbeat `C`, which carries
  a live lap clock (0x15C), the surface under each wheel (0x158) and the car's
  category. The tracker refuses that packet today as single-source. These 33
  recordings, each with a lap clock that ends on the lap time the game reported, are
  the second source.
- A table of sector counts for every layout in the game, 2 to 16.

Brought in on 2026-12-03, as it stood:

- `src/gt7endurance/sectors/` (map, delta, tyres, packet, live session and
  `sector_map.json`), the capture, build and check tools under `tools/`, and the 33
  recordings in `calibration/`.
- His checks are now tests: all 33 laps give back the game's sector times within 4 ms,
  and the map is exactly what the build tool makes from the recordings.
- One fault found and fixed. A layout that is not calibrated was often named as one
  that is: half the five-second stretches of the Red Bull Ring lap recorded on the PS5
  were taken for another track. A run of positions now has to sit within 12 m of a
  line on average to be that track.
- Not brought in: the Bokeh panel that drew this in gt7dashboard, and gt7dashboard
  itself.
- Still unconfirmed in the 368-byte packet: the surface under each wheel and the car's
  category. Only the lap clock is borne out by the recordings.

Built on 2026-12-04:

- The first lap seen whole is laid over every calibrated layout. It has to follow one
  of them all the way round, the right way, and no other. Lap length is not used, so
  the first lap of a race, which starts on the grid, is placed too.
- That names the track. It corrects a layout picked wrongly by hand or by the
  track-bounds file. The GPL-3.0 bounds file is still what names an uncalibrated
  layout, and names a calibrated one earlier in the lap, so it has not gone.
- The game's sectors are the named ones, S1 upward. Sectors longer than about 30 s are
  split into equal parts for the stint delta (S2.1, S2.2), so a pit stop still spoils
  only a small part of a lap.
- Each lap's game-sector times, the best of each and the lap they add up to are in the
  state and on the dashboard.
- All 33 recordings, sent through the tracker as telemetry with nothing told to it,
  come out named correctly and timed within 4 ms of the game.
- The 368-byte packet is accepted and asked for, with the 296-byte one asked for as
  well until it arrives. Its lap clock gives the time into a lap whose start was not
  seen. `GT7_PACKET=A` goes back to the short packet alone.

Found on the way: the game's lap clock already reads one packet on the packet where
the lap counter goes up. The tracker starts its laps on that packet, so its first
sector was one packet short of the game's and its last one long. The times shown for
the game's sectors allow for that; the stint delta is unaffected, being lap against lap.

Not built here:

- The live delta against a reference lap. It needs each lap's trace, so it is built
  with step 4.
- Leaving the track from the surface under each wheel. That field of the long packet
  had not been confirmed. Read in recordings on 2026-12-28, it behaves as expected: see
  "Penalties and flags" under step 7.
- A layout is placed once, from the first whole lap. If that lap fits no layout, or
  two equally, the session keeps the tracker's own gates to the end.

Run on the PS5 on 2026-12-04, three single-player races (Interlagos, Red Bull Ring,
Nürburgring GP):

- Interlagos, a calibrated layout, was named and given the game's three sectors.
  Nikhil reported the sectors, the track name, the pit stop and a restart all passing.
- **Asked for both packets together, the game sent the short one**, in every session.
  The receiver now asks for one kind at a time, the long one first. Whether the tracker
  then receives the long one has still to be seen on the PS5.
- **A grid start puts the car past the finish line when lap 1 begins**, 27 m at
  Interlagos and 120 m at the Red Bull Ring, so
  lap 1 is short of a lap and cannot be the racing line. The sectors come from lap 2,
  or the first lap after it with no pit lane in it: at Interlagos, where the stop came
  on laps 2 and 3, that was lap 4. The track is still named at the end of lap 1.
- A layout can now be calibrated from any clean lap of a recorded race and the sector
  times the game showed for it (`tools/sector_from_recording.py`). The Red Bull Ring
  was added that way, making 34 layouts.

Still to check on the PS5: that the tracker receives the long packet when it asks for
it alone.

Nikhil maps the remaining layouts with the capture tool. A layout with no map keeps
the tracker's own equal-time gates, as now.

Only his own files are ported. The folder they sit in is a copy of gt7dashboard, which
is GPL-3.0.

### 4. Lap traces

Speed, throttle, brake and position stored for each lap. Lap comparison and sharing need
them, and so does the live delta against a reference lap carried over from step 3:
ahead or behind at this point of the lap, overall and by sector.

Built on 2026-12-04:

- Every packet of every lap seen from its start is kept, with engine speed and gear as
  well, exactly as the game sent it. One compressed block a lap in the session
  database, about 60 kB for a two-and-a-half-minute lap; an eight-hour race comes to
  roughly 10 to 15 MB. A lap not seen from its start has no trace.
- The live delta: the lap in progress against the fastest lap that counts and was seen
  whole, read at the place the car is. It uses the reference lap's own path, not a map,
  so it works on every layout. Sent to the dashboard ten times a second (four at first;
  raised after Nikhil saw it lag on the PS5).
- By sector: this lap's finished sectors and the whole of the last lap against the
  reference, in the game's sectors where the layout is calibrated.
- A **Live delta** tile on the dashboard, and `{"cmd": "trace"}` to fetch one lap's
  trace.

Not built here: a view that lays two laps over each other (speed, throttle and brake
round the lap). The traces it needs are stored; the view belongs with the dashboard
work in step 7 and with other drivers' laps in step 8. Choosing the reference lap by
hand also waits for that.

Run on the PS5 on 2026-12-04: traces were kept for all 16 laps of three races, with
ten packets missing among them, and Nikhil reported the live delta working on both a
calibrated and an uncalibrated layout, through a pit stop.

He also saw a slight delay before a lap's time appeared. The recordings show why: twice
a race, at the end of lap 1 and of the lap that set the sectors, the tracker spent about
250 ms laying the lap over every calibrated layout, and nothing else moved meanwhile.
That search now takes about 35 ms and finds the same crossings on all 34 layouts. Every
other lap reached the page in under 10 ms.

### 5. Session types: lap races, every game mode, practice and qualifying

Before this step a session was one thing: a timed race with a countdown. The step gives
a session a type, which all four parts below need, so it is built once. Lap races and
game modes were added to the plan by Nikhil on 2026-12-04. Order within the step: lap
races, then the game modes, then practice, then qualifying.

Races of a set number of laps. **Built on 2026-12-04:**

- The race's lap count is read from the game, from the grid onward, and stored with the
  session. Nothing is typed: the race time on the start form may be left at zero, and a
  time or a lap count typed wrongly gives way to what the game reports.
- Laps to go are the race's laps less the laps done, counted and not projected, with no
  range. The time tile becomes the projected time to the flag. The race is over when the
  last lap is completed.
- Fuel to the flag, stops still needed and the lap the race ends on work from the laps
  left. The pit stop, tyre, sector and delta work is unchanged.
- A session may be given neither a time nor a lap count. If the game then reports no
  lap count it is a timed race of unknown length: recorded in full, with no laps to go.
- Tested with the five-lap race Nikhil recorded on the PS5 (Nürburgring GP), kept in the
  repository packed without loss, and run through the app in a browser.

Not yet:

- Setting or correcting the race length once a session is running.
- What the lap counter does when the leader finishes first and the race ends a lap
  early for a car behind: not recorded.
- The clock-shift buttons still show in a lap race, where they do nothing useful.

Every game mode, not only online lobbies. **Built on 2026-12-04, as far as the
recordings go:**

- The seven recordings of 2026-12-04 were read for what differs around a race. Three
  things did, and each is now a test on a cut of the recording it was found in.
- **The game drives the car round behind the menu before a race, with the lap counter
  counting.** One session's clock was started by that. Those packets leave the "car on
  track" flag clear, and nothing is read from a packet without it: no start, no lap, no
  pit stop.
- **Starting to track with the race already under way.** A session begun on lap 2 used
  to wait for a start that had gone, and recorded nothing. It now joins when the next
  lap begins: the lap that ended there is kept with the game's time for it, later laps
  are timed in full, and the session clock is set from the laps before the join, each
  taken to be as long as that one. That clock is an estimate and the dashboard says so.
  A lap race needs no estimate.
- **A race begun again.** A running race that finds the game back on a grid goes back
  to waiting for the start if no lap was recorded. With laps recorded the session is
  ended and a new one, with the same settings, tyre life, track and starting tyres,
  waits in its place; if the race was over, the session is just ended. Before, the laps
  of the second attempt were added to the first as another run, on a clock still
  counting from the first start.
- **The place in the race** is in the telemetry after all, in single-player races: the
  field the sources call the pre-race position follows the race. It is shown in the
  header as the game gives it.
- **Standing and rolling starts** are told apart by what the car did with the lap
  counter at 0, and the session keeps which it was. Three of the five starts recorded on
  2026-12-04 were rolling, which the notes of that day had missed: at Interlagos twice
  and at the Nürburgring GP the car never stood still and crossed into lap 1 at about
  140 km/h, 236 m past the line at the Nürburgring. The two standing starts stood for
  six and ten seconds and began lap 1 within 5 m of where they stood. The Start field
  in the race settings, which changed nothing, is gone.

Not yet, for want of a recording of each: a Sport mode race, a time trial, a whole race
in an online lobby, a timed race from a rolling start. The session type the driver chooses settles what
telemetry cannot: a race waits for a start or joins at a lap, practice and qualifying
record whatever the car does.

Practice and qualifying are both sessions without a race clock, made of short runs on
a declared tyre, so they sit on the same session type. **Built on 2026-12-04:**

- A session has a type, chosen on the start form and stored with it: race, practice or
  qualifying. Practice has no length; qualifying may have one. Only a race reads its
  distance from the game.
- Both record from the moment the car leaves the pits, or at once when it has been on
  the road on the same lap for a second. A new run is taken to be on the compound the
  last one ended on.
- The dashboard hides what is about the flag (laps to go, time remaining, next stop,
  fuel and stops to the flag, tyre life, the calculator, the race rules) and shows a
  practice or a qualifying widget in their place.

Practice:

- Each run, or the laps between tyre changes, is a stint. The stint delta's fade
  detection says when time is being lost lap after lap.
- Per compound: the laps before the fade in each stint that faded, and from those a
  suggested stint length (the middle of them, the lower of two). With no fade seen, the
  longest stint as a least figure. Also the best and typical lap and the fuel a lap.
- The driver decides: a box per compound and a button that puts the suggestion in it.
  Nothing is applied unasked. What is set is the tyre life.
- A race session in the same car at the same track is offered what the newest practice
  session found: stint lengths, the fuel a lap and a lap time to expect. Taken, they are
  the race's starting figures; the lap time and fuel stand in until the race has
  measured its own. The offer is made once.
- A fade found from the three-lap average is now put at the lap it began on, not at the
  end of the three laps it took to show. That moved one existing test by a lap.

Qualifying:

- Runs told apart: the lap out of the pits, which does not count, and timed laps. The
  best lap, each run's best, and what the best sectors add up to where the game's
  sectors are known.
- With a length given, the time counts down and the laps that can still be begun are
  projected as the laps to go of a timed race are.
- **The hand-over to the race is a button**, on the practice widget too: it ends the
  session and starts a race session on the same console with the same settings, tyre
  life, track and tyres. That session waits for the start and does not join the laps
  still being driven.

Assumed, until a lobby qualifying session has been recorded through to the race start:

- that a run out of the pits takes the lap counter from 0 to 1, as in a lobby's free
  run;
- that the qualifying clock may be started with the first lap out and lined up by hand,
  the lobby's own timer not being in the telemetry;
- that nothing in the telemetry marks the change from qualifying to the race, which is
  why the hand-over is pressed and not detected.

Not built: fade detection without sector times (a stint on a lap with no racing line
yet is not judged); the place in the race kept with each lap.

From Nikhil's first practice session on the PS5 (2026-12-04, Big Willow, a lobby):

- **Fixed.** Tyres tapped in the pits between runs were entered for the run just
  driven, which was then counted on the wrong compound. They are now for the run about
  to begin.
- **Fixed.** The note "Session ended" stayed at the top after a new session was started.
- **Changed.** Tyre tiles are coloured against each tyre's own average on the set
  fitted, not on a fixed 40 to 110 °C scale, on which everything looked red.
- **Changed.** Races, practice and qualifying each have their own arrangement of the
  dashboard, and rows are stretched to fill the width so that hiding a widget leaves no
  hole.
- **Built: what a run was driven under.** He asked to say per run what the car was set
  to and have it count in the suggestion, and for the tracker to cope when a lobby's
  settings change during a session. Both are one thing: stints driven under different
  conditions should not be averaged together. The car's settings (traction control,
  brake balance, ABS, a note) are entered on the practice widget, and the lobby's tyre
  wear and fuel rates are taken from Race settings, each from the lap in progress or
  from the next run when the car is in the pits. A compound has a row for each set of
  conditions; the suggestion to act on is the one under what is in force now; a stint
  during which something changed counts towards neither. A race is offered the stints
  driven under its own rates. Taken as read until he says otherwise: those four car
  settings are enough, and a lobby changing the track or the car mid-session is not
  handled (the session keeps the first of each).
- **Built: feedback without a form.** A Feedback button keeps a note in his words with
  the session, run and lap, and copies everything recorded to Downloads. What passed
  and failed is then read from the recordings and the notes, not asked of him item by
  item. The fill-in sheet tried in the chat was more work for him than the testing.

For Friday-night sprint races in a lobby (asked for on 2026-12-04, built the same day):

- **Race after race.** A race that has run its course is followed by a new session
  waiting for the next start, so the tracker is started once for the night. Only the
  race settings carry over; the car, the track and the race length are read again.
- **A page for short races**: the place, laps to go, time to the flag, live delta,
  sectors and laps. Used for races of 15 laps or 20 minutes, or fewer.
- **The place in the race is kept with each lap** (storage schema 14).
- If following a restart or the next race fails for any reason, the session carries on
  as before and nothing stops being recorded.
- **Warm-up laps.** Laps with no race on, in a session set up for races, are a warm-up
  and not a race of their own: see "Warm-up laps" in the README. The race that forms
  out of one is a new session that takes the track with it, for the first lap to bear
  out, rename or drop.
- **A lap to beat from lap 1.** (No longer what happens unasked, since 2026-12-28: see
  the live delta under step 7.) The live delta is against the fastest whole lap in this
  car at this track from any session, so a race has one from its first lap when the
  warm-up before it, or an earlier night, had a whole lap. A lap is read over the road
  driven since it began, because lap 1 never begins at the line: 27 m and 120 m past it
  from the two grids recorded, 236 m from the rolling start, 482 m out of the pits in a
  lobby.

- **Sessions: a screen for looking back** (the first part of step 7's history). Every
  session recorded, its laps with sectors and places, and any two laps laid over each
  other by place: time between them, speed, throttle and brake, with a map. Laps from
  other sessions in the same car at the same track can be one of the two. See "Looking
  back: Sessions" in the README. Not yet in it: statistics across sessions, export, a
  replay that plays a lap back in time, and choosing the lap to beat by hand.
- **A race's length can be given while it runs**, in laps or minutes, where the game
  gives no distance and none was typed. It carries to the races that follow.

The two things left over here were built on 2026-12-05:

- **The track, known during lap 1.** With no track yet, the places the car has been
  are set beside every road whose shape and height are known: the 34 layouts with a
  sector map, and roads driven before under a name. When only one has been under the
  car for twenty seconds, at its own height, that is the track. The end of the lap bears the name out or
  takes it back. On the league night's recording five sessions are named this way, 20
  to 27 s into lap 1, all rightly.
  - It was first tried on eight seconds and the map alone, and named Sardegna as
    Laguna Seca: the start of that lap lay along Laguna Seca's line for fourteen
    seconds, and along Interlagos's for thirteen. Their heights were 21 m and 4 m out,
    where a car on its own road is within a metre on average. Hence the height and the
    twenty seconds.
  - **A venue with a layout whose road is not known is not named this way**: a stretch
    of road there could be that layout's. So the Red Bull Ring (its short track is not
    mapped), the Nürburgring and Sardegna still wait for the end of the lap, until
    every layout there has been mapped or driven. Twelve venues have every layout
    mapped today: Interlagos, Blue Moon Bay, Gilles-Villeneuve, Colorado Springs,
    Daytona, Grand Valley, Northern Isle, Road Atlanta, Trial Mountain, Watkins Glen,
    Laguna Seca and Willow Springs.
  - Roads kept before 2026-12-05 have no heights and are not used for this. They still
    name a track at the end of the lap.
- **Laps that move to another track** with no race between: when the car has been
  further than 150 m from the session's racing line for five seconds, out of the pit
  lane, the session ends with its track and its laps and a new one of the same kind
  takes what is driven there, told nothing about where it is. In a warm-up and in
  practice and qualifying; a race is never ended this way.

The screen for looking at a race afterwards and the delta against the best lap from
earlier sessions, once listed here as still to do, are both built.

From the first league night, 2026-12-04, as Nikhil reported it the next day. He and
other league members ran v0.3.0-beta1 through a night of lobby races, and it went well.

- Some testers still had the Safari fault (see "Next steps").
- Laps were sometimes off. Explained for his own recording, below.
- Asked for: more from the traces, and widgets that can be dragged (both under step 7).

From the recording of the first league night, read on 2026-12-05. One recording holds
the whole night: 750,886 packets, none lost, eleven races. What a lobby does is written
up in [telemetry-protocol.md](telemetry-protocol.md), "Learned from a night of lobby
races". Replayed through the tracker of that night, and through today's:

- **Every race was counted right.** All eleven got a session of their own with the
  game's lap count (read from the grid each time) and the game's time for every lap.
  The place followed each race.
- **What was off was around the races**, and each is fixed, with a test on a cut of the
  recording or on packets made to match it:
  - **The laps before the first race were counted as a five-lap race**, because five
    laps had been typed, and ran to "lap 6 of 5". A car leaving the pits is now told
    from a race start by what the game shows, and is a warm-up whatever was typed.
  - **A 24-second "race lap" at Eiger Nordwand**: the pit box there is 28 m from where
    lap 1 begins, which was within the 50 m allowed for a start from a grid. A grid
    start moves the lap counter within 5 m in both of those recorded; the allowance is
    now 12 m.
  - **Every race clock was 3.3 to 8.9 s short.** A lobby's rolling start begins timing
    the race before the cars reach the line. The session clock now starts where the
    game's lap clock did, and the lap in progress is read from that clock. A
    single-player standing start was a second short the same way. With the short
    packet, which has no lap clock, the clock is put back when lap 1's time shows it.
  - **Two sessions were filed under the wrong car.** The car was changed in the pits
    and the session took the new car's name with the old car's laps in it. A session
    now keeps its car; another car is another session, in practice too.
  - **A lap out of the pits given up and begun again** was timed from the first time
    out. It is timed from where it began again, and a warm-up back in the pits with no
    lap done starts afresh.
  - **Yas Marina, picked by hand in the warm-up, was dropped by the race**, and three
    other sessions there and at Eiger had no track at all. Neither track has an outline
    or a sector map. A carried track is now borne out by the road itself, and a track
    picked once is known from then on (see the README, "Car and track database").
- **A timed race from a rolling start no longer needs its button** in single-player
  races: the car there is put on the road already moving, where a car leaving the pits
  always stood first. Decided from three such starts and 28 pit exits; it is Nikhil's
  to overturn.
- Still unknown, because not driven that night: a lobby race from a grid start, a
  timed lobby race, qualifying in a lobby, a penalty.

From the evening of 2026-12-07: a lobby at Interlagos in the Nissan R92CP, on b6.
Nikhil's note and `sessions.db` were read on 2026-12-08, and the recordings (sessions 35,
36 and 37) were replayed on 2026-12-28.

- **As meant, by what was stored:**
  - Session 35's laps out of the pits were taken as a warm-up, with no length typed.
    He said he liked that.
  - The track was named 20 to 23 s into lap 1 in all three sessions and borne out at
    the end of the lap. It is the first time naming a track during lap 1 has run on
    the PS5.
  - The race clocks of sessions 36 and 37 began 3.3 s before the line, as a lobby's
    rolling start does.
  - Session 37 is the first timed lobby race recorded: 40 minutes, 28 laps, the place
    kept with every lap, one stop on lap 15 seen whole (22.2 l added, tyres changed,
    8.3 s in the box, 49.6 s in the pit lane), and 8.3 l in the tank at the end.
- **What looked like a clock that did not start** (his point 1). He was back in the pits
  from 19:30. The race's grid formed at 19:37:26 and its start was called off 19 seconds
  later, before the line, so there was no race yet to time; he ended the session 7 seconds
  after that. A timed race gives no distance, so all that while the page said "Warm-up"
  and gave no sign that a race was forming. The race he did start by hand was timed right,
  then stopped by the room on its second lap. Played into the b6 code as one evening with
  nothing pressed, every race was followed and timed: the clock was not at fault, the page
  was. **Built on 2026-12-28:**
  - A timed race's grid is told by where the game puts the car down: on the road the laps
    were on, where a pit box is beside it. On 15 grids recorded that was within 6.9 m of
    the road, and no pit box was nearer than 10.6 m. The warm-up ends there and the page
    says **On the grid**, about half a minute before the start.
  - The race's length can be given on the grid. He had been ending and starting sessions
    by hand to do that.
  - A race still running that the game has taken the car out of says so, and that nothing
    needs pressing.
  - Limits: it needs one lap of the warm-up finished at speed past the line. With none,
    the page says it is waiting for the race to start, and still follows it.
  - Tried on both evenings' recordings whole, on the league night with its lap counts
    taken out so that every race looked like a timed one, and in Chrome. Not driven.
- **Not tried by it: tyres without typing.** With three compounds usable he tapped the
  soft on the lap in, before the stop, so nothing was assumed and nothing asked.
- His other five points are things to build, not faults: two under step 7 and three
  that make step 10.

### 6. Tyres without typing

The game does not report the compound: across the soft-to-medium stop recorded at Le
Mans, no value in the telemetry differed. So the compound cannot be read, only made
unnecessary to enter in most cases.

1. **Race plan.** The strategy is entered once before the race. Tyre changes are
   already detected, so the tracker moves to the next compound at each stop. One tap
   corrects it. **Not built: Nikhil did not want a plan entered before the race**
   (2026-12-05). On 2026-12-07 he asked for it back as something offered and never
   required: see "What's your plan?" under step 10.
2. **Deduction from the rules.** One usable compound: nothing is asked. Two: each
   change is taken as a swap to the other.
3. **Inference from grip**, once shared laps exist to compare against (after step 8).
   A suggestion with a confidence, not a decision.

**Built on 2026-12-06**, the two he chose from six put to him: assume what the rules
make obvious, and ask only at a stop where they do not.

- `tyres.assumed(usable, before)` is the rule: one compound allowed is that compound
  (`only`); two allowed with the car on one is the other (`other`); otherwise what came
  off (`same`), which is a guess and is asked about; nothing known of what came off,
  nothing taken.
- It is applied when a stop's tyre change is seen with no compound entered for it
  (`SessionTracker._assume_tyres`, from `_record_stop`), and at the start of a session
  when one compound is allowed. A set so made is stored with why (`tyre_sets.assumed`,
  storage schema 15); an entry by the driver over it clears that.
- The question is a bar above the dashboard with one large button per compound, and
  the phone page's tyre row. Until answered the tyres are what came off, so tyre life,
  the next stop and the stint delta carry on. **Leave it unconfirmed** stops the
  asking and keeps the mark (`left`).
- A pick from the tyre buttons within a lap of the change says what those tyres are;
  it does not add another change a lap later.
- Tried on the recorded Le Mans stop (tests) and by playing his Interlagos race, which
  has a stop with new tyres, into the app under each of the three kinds of rules. Not
  driven.
- Not done: practice and qualifying still take a new run to be on the last run's
  compound without marking it or asking; a stop the tracker did not see whole, where
  the tyres may or may not have changed, is not asked about.

### 7. Home page, history and replay, traces, and the clean race dashboard

Done once, after steps 5 and 6 have changed what the race screen has to show. The home
page, replay and penalties were added by Nikhil on 2026-12-04, after his first session
with the tracker on the PS5. Traces and dragged widgets were added on 2026-12-05, after
the first league night, and are taken ahead of the rest (see "Next steps").

- **Traces, taken further.** Added by Nikhil on 2026-12-05. The Sessions screen lays two
  laps over each other (the time between them, speed, throttle and brake, with a map).
  That is a start. To find what else is worth having, Coach Dave Delta and the Traces
  application are looked at for what they show a driver and how; Nikhil has both on his
  laptop, and when this step is reached Claude takes control of the laptop with him
  there, goes through both beside this one, and the two of them decide what to build.
  They are looked at for ideas about what helps a driver, not to be copied. Decided
  already:
  - **Reference laps loaded from recordings.** A driver can bring in a lap to compare
    against from a recording or a file, their own or one they were sent, without waiting
    for accounts.
  - **Other drivers' laps from a shared store** are the same comparison with the lap
    coming from step 8.
  - Choosing the lap to beat by hand, for the live delta as well as for looking back.

  **Looked at on 2026-12-05.** Both applications are built round one view: two laps on
  one distance axis, the lap cut into corners, and the time lost in each. What they add
  to that, and what this one lacks, in the order agreed with him that day:
  1. More channels in the comparison: gear and engine speed, which every trace has, and
     steering, fuel and tyre temperatures, which it does not (see below). Peaks
     labelled, both laps read out at the cursor. **Built on 2026-12-05**: a trace keeps
     the three from now on; the comparison draws whichever channels are switched on,
     with lap A's lows and highs of speed labelled beside lap B's. Found on the way and
     fixed: lap B was not drawn at all when its first packet lay nearest the end of lap
     A's road, which is about half the time for two laps that both begin at the line.
  2. The lap cut into corners, found from the reference lap itself (each braking zone,
     the slowest point after it, the exit), with the time lost in each, the worst
     ranked, and a click to look at one. **Built on 2026-12-05** (`tracking/corners.py`):
     a corner is where the lap slows by 10 km/h or more, from the last packet at full
     speed to where it slows for the next. Laguna Seca comes out as nine (its first
     turn is taken flat), an oval lapped flat as none. On Nikhil's copy of 2026-12-04
     all sixteen sessions with two laps to compare are cut and timed. Found on the way and fixed:
     lap B was wiped from the comparison when its last packet lay past the end of lap
     A's road. The setting of one lap against another is done in the page and has no
     test of its own; item 3 moves it into the tracker, where it can have one.
  3. Findings in words, for each corner and for the lap: where the brakes go on and
     come off, speed at the slowest point and on the way out, the gear, where the car
     is turned in, how far apart the two lines are, time spent on neither pedal.
     **His condition (2026-12-05): the words say only what the two traces measure.**
     Each line is one lap's figure beside the other's, or the difference between them
     ("brakes on 40 m earlier", "8 km/h slower at the slowest point"). No cause, no
     advice, no judgement of the driving, and nothing said about a difference smaller
     than the packets can resolve. Corners are ranked by the time lost in them, which
     is itself a measurement; the page does not say what to do about it.
     **Built on 2026-12-05** (`tracking/against.py`, `tracking/findings.py`): a table
     for the lap and one for each corner, lap A's figure, lap B's, and B against A.
     The rows: time through the corner, brakes on, brakes off, slowest speed and where,
     gear there, full throttle from, seconds on neither pedal, wheel past 15°, line
     where A is slowest, fastest before the next corner. "The same" where the two are
     closer than two packets' travel, a tenth of a second or half a metre of line. A
     test holds the wording to figures and differences. Setting one lap against another
     is now done in the tracker, with tests, and each lap is timed on its own clock, so
     the corners add up to the difference in lap times within a hundredth. The page
     still places lap B itself to draw the charts; the figures no longer depend on it.
  4. Whether the reference is a fair one: its top speed, fuel on board, car and tyres
     against the lap's own. **Built on 2026-12-05**, as rows of the lap's table: the
     car, the tyres, the laps those tyres had done, the fuel on board as the lap began,
     beside the fastest speed that was there already. "Another car", "another
     compound", "7.1 l less": the page says what differs and leaves it there. Tyres
     that were never entered are said to be not entered.
  5. Replay (below), with the map and the charts moving together. **Built on
     2026-12-05**, in the comparison: play and pause, a quarter of real speed to four
     times it, a slider to move through by hand; a dot for each lap on the map, a line
     for each on every chart, each lap's figures at that moment and the metres of road
     between them. Both laps run from their own starts. It plays two laps: one lap
     alone, and a lap of another driver's, come with items 6 and 7.
  6. The lap to compare against, and the lap to beat live, picked by hand. **Built on
     2026-12-05.** Sessions offers every lap at the track from other sessions, in any
     car, as lap A or B (the three fastest in this car first, the rest on asking; the
     laps that are timed whole, count towards pace and have a trace). **Make lap A the
     lap to beat** sets the live delta of the session being followed against it; the
     tile says so and has **Back to the fastest lap**. The choice is one session's: a
     race started from practice, or the next race of a night, goes back to the fastest
     lap until a lap is chosen again.
  7. A lap as a file, in and out. **Built on 2026-12-05** (`tracking/lapfile.py`): in
     Sessions, **Save lap A as a file** and **Bring in a lap file**. A `.gt7lap` file
     is JSON holding the lap's time, packets, car, track, tyres, who it is from and
     its trace as the tracker packs it, about 100 kB. A lap brought in is kept in a
     session of its own kind ("imported"), so everything that works on a lap works on
     it: comparing, corners, findings, replay, the lap to beat by choice. It is left
     out of the laps the live delta picks by itself. The file is checked on the way
     in, down to how large its trace may unpack. Tried between two trackers in Chrome.
     Not built: a lap read straight out of a `.gt7cap` recording someone sends; the
     recording has to be played into a tracker first.
  8. A session summary. **Built on 2026-12-05** (`figures` in `tracking/review.py`):
     above a session's laps in Sessions, the time driven, the average of the laps that
     count, their spread as a standard deviation, how many are within 1% of the best
     and the fuel a lap; then a row for each run on one set of tyres with its laps,
     compound, best, average, fuel a lap and the lap times in order as a small line.
     **Save the laps as CSV** writes the lap table out. The best sectors added up was
     already under the lap table. Fuel a lap is measured between the ends of
     consecutive laps of one run, so a lap with fuel put in and a run's first lap
     have no figure. Figures only: nothing says whether a spread is good. Tried in
     Chrome on his sessions.
  9. A fuel estimate before a race from an earlier session at that track. **Built on
     2026-12-05** (`race_fuel` in `calc/stops.py`, `race_estimate` in
     `tracking/review.py`): under a session's figures in Sessions, a race length in
     minutes or laps gives the laps it comes to and the fuel they take, from that
     session's average lap and fuel a lap. A timed race is every lap begun before the
     time is up with no time in the pits, so the fuel is not understated; it also says
     the average that fits one lap more in and that lap's fuel. It answers in litres:
     the size of the tank is not kept with a session, so it does not say how many
     stops that is. It does not allow for a lobby's fuel rate differing from the
     session's. A race being followed already takes its starting figures from a
     practice session in that car at that track; this is for any session, with no race
     set up. Tried in Chrome on his sessions.
  10. Figures across sessions, on the home page (below). **Built on 2026-12-05**
      (`across` in `tracking/review.py`): beside the start form, "What has been
      driven": sessions, laps, laps that count and time driven over 7 days, 30 days,
      a year or everything, and a row for each track and car with its best lap, the
      average of its laps that count, fuel a lap, laps, sessions and the day last
      driven. A row opens the session of its best lap. Not in it: tyre figures across
      sessions, and anything about clean laps, which the game does not tell. The rest
      of the home page as the section below describes it (the page the app opens on
      leading to everything, replays, car and track information) is not built: the
      start form is still the opening page, with this beside it.
  11. Laps from other drivers and rankings: with step 8.
  12. **Live feedback against a reference lap.** Added by Nikhil on 2026-12-05, who
      called it a "practice mode" lap. While driving, the dashboard sets the car
      against a reference lap at the place it is: the reference's braking point coming
      up and where this lap's brakes went on, where the car is across the road against
      the reference's line, and steering angle, throttle, brake, gear and speed beside
      the reference's there. Built after item 6, since it needs the steering of item 1,
      the corners of item 2 and a reference picked by hand. The same condition as item
      3 holds: it shows the reference's figures and the difference, not advice. It is
      a widget for the Practice session type (the one that settles stint lengths),
      shown when a reference lap is chosen; whether it should also be offered in
      qualifying and races is his to say. **Built on 2026-12-05** (`tracking/beside.py`,
      the widget "Against the lap to beat, at this place"): metres to where the lap to
      beat's brakes go on for the corner coming and then past it, that corner's
      slowest speed and gear, where this lap's brakes went on against it, how far left
      or right of its line the car is, and speed, throttle, brake, gear and steering
      side by side. Sent ten times a second. Tried by playing his practice recording
      of 2026-12-04 into the tracker in real time; not yet driven.

  Left out unless he asks: video beside the telemetry, pedal and steering drills,
  overlays for streaming, a dashboard built from blocks, car setups.

  **What the traces hold.** Until 2026-12-05 a lap's trace kept position, speed, engine
  speed, throttle, brake and gear. It now also keeps fuel, the four tyre temperatures
  and, from the long packet, steering (see "Packet kinds" in
  `docs/telemetry-protocol.md`), bit for bit like the rest: about 17 bytes a packet
  where it was 8, so an eight-hour race is roughly 30 MB. Laps kept before are given
  the three when the app starts, from the recording made beside their session, and
  only where every packet of the lap is found in it unchanged (`tracking/refill.py`;
  the session gets a `traces_filled_in` event). On Nikhil's copy of 2026-12-04 that
  was all 96 laps, 80 of them with steering, in ten seconds.
- **Widgets moved by dragging.** Added by Nikhil on 2026-12-05, from testers. On the race
  dashboard a widget is picked up and dropped where the driver wants it, and stays
  there. The Layout button stays, for showing and hiding widgets and for going back to
  the arrangement that comes with each kind of session. **Built on 2026-12-05:** a
  widget is picked up by its title strip and dropped on another, before it or after it
  by which half it is dropped on; the page scrolls under the pointer near its top and
  foot; Esc puts it back. With a finger the title is held for a third of a second
  first, so a swipe that begins on a title still scrolls the page. Nothing inside a
  widget starts a drag, so the tyre buttons and the rest work as before. It changes
  the order only: widths are still set in Layout.

- **A home page.** Where the app opens: start a session, and get to everything that has
  been recorded. Past sessions with their results, laps and pit stops; statistics across
  sessions (best laps by track and car, pace, fuel and tyre figures); replays; the car
  and track information. Today the app opens straight onto the start form and a finished
  session can be reached only as "the latest". This is also where history and export,
  never built, belong.
- **Replay.** Play back a recorded lap from its trace: the car moving round the track,
  with speed, throttle, brake and gear, at real speed or scrubbed by hand, alone or
  against the reference lap. Every lap seen whole since step 4 has the trace this needs.
  The view that lays two laps over each other is the same piece of work.
- **The race dashboard**, laid out afresh. To settle while doing it: the word "stint".
  The tracker means the laps on one set of tyres. Each row of the Stint delta table was
  labelled "stint 1", "stint 2", meaning the first and second lap on those tyres, which
  read as every lap being a stint; the label now says "tyre lap 1". Choosing the
  reference lap by hand also belongs here. **Built on 2026-12-06**, for the page of a
  race longer than 15 laps or 20 minutes:
  - **The race, start to flag**, a new widget across the top: the race as one line in
    laps, filled in the colour of the tyres driven on, a notch at each stop, a mark
    where the car is, the next stop's lap and reason, and the flag (amber where it is
    a projection). Laps and not time, so that the stop and the flag sit on one scale.
  - Under it two rows of four: laps to go, time remaining, next stop, last lap; fuel
    to the flag, tyre life, tyre surface, the tyre buttons. On a 1440 by 900 screen
    those are all in view with the live delta beginning under them; before, the next
    stop and the fuel were below the fold.
  - **Last lap and pace** is a new tile (the last lap against the best, the rolling and
    overall averages, the lap in progress, laps done). **Next stop** now also says how
    far the fuel and the tyres each go, the stops still to make and what a stop
    costs. **Tyre life** has its laps on the set, the life entered and the lap to
    change by as rows. The six single tiles these replace are hidden to begin with.
  - Every page: labels in sentence case; a note under a figure is kept to two lines,
    said in full when pointed at and opened by a click; the tyre temperatures are
    shorter tiles; on a phone a tile of rows takes the whole width.
  - The race page's arrangement is kept under a new key, so everyone begins on the new
    one; an arrangement of the race page saved earlier is not carried over.
  - "Stint" is left meaning the laps on one set of tyres, as the Stint delta and Tyre
    stints widgets use it. The project's first brief used it for a driver's time in
    the car; driver stint timers were dropped on 2026-12-31.
  - Tried in Chrome at 1440, 1024, 820 and 390 wide, on the sample race and by playing
    his Interlagos and Nürburgring GP races and his practice session into the app.
    Not seen in Safari, and not driven.
- **What to do at this stop.** Added by Nikhil on 2026-12-07 (point 5 of his note). In
  the 40-minute race the fuel tile read about −14 l as he came in, meaning 14 l short
  of the flag. He could not tell what to do with that, took 22.2 l, and left the pits
  8 l over. **Built on 2026-12-28** (`stop_fuel` in `calc/stops.py`, `stop_now` in
  `tracking/session.py`), as below. Played through that same race it says 57 litres as the
  car comes in, where the race went on to use 56.9. Tried in Chrome and on the phone page
  with that recording; not driven. Two things differ from the plan: the panel goes when
  the car is driven off at speed, not when it is back on the racing line, which at
  Interlagos is 15 seconds later; and where no rule asks for a change and no tyre life has
  been given it says the choice is the driver's. As planned:
  - When the car is seen to enter the pit lane (the header already says so), a panel
    comes up over the dashboard and on the phone page and stays until the car is back
    on the track. It leads with one figure, **the litres to leave the pits with**,
    with the litres to add beside it, and **the tyres to fit**. His word on
    2026-12-08: the tank reads 100 l, so litres and per cent are the same number and
    one figure serves for both.
  - The fuel is what the rest of the race needs less what is in the tank, as fuel to
    the flag works it out now. Where that is more than the tank holds: a full tank,
    and the stops still to come. Beside it, what it rests on (fuel a lap, laps to go)
    and what one lap more would take.
  - The tyres are a required compound not yet used, the plan's next compound where a
    plan was given (step 10), or "no change needed" where the set fitted reaches the
    flag.
  - **The tyre choice is made on this panel** (added 2026-12-28, from Mower: choosing
    tyres at a stop should be simpler). One large button for each compound the race
    allows, with the one the tracker would assume already marked, so that a tap is
    needed only when it is wrong. The bar above the dashboard then asks only when the
    car has left the pits with the question still open. What b6 does already is under
    step 6; whether Mower was on b6 is not known.
  - The same panel can be opened on the lap before, from the next stop tile.
  - Fuel to the flag stops showing a signed number and says "14.1 l short" or
    "8.1 l spare".
  - The tank's size arrives in every packet and is not kept with a session today.
    Kept from now on, it caps what the panel can ask for and lets the race estimate in
    Sessions answer in stops.
- **The live delta against the session's best in the same car on the same compound.**
  Changed by Nikhil on 2026-12-07 (point 2): a delta against the best lap of every
  earlier session was confusing. Settled by him on 2026-12-08. **Built on 2026-12-28**
  (`_choose_reference` in `tracking/session.py`, `compound_on` in `tracking/tyres.py`), as
  below. Played through his race of 2026-12-07: the mediums' best stood at lap 12
  (1:25.315) until the stop on lap 14; there was no delta on laps 15 and 16; the softs
  then had their own, from lap 16 (1:24.961). Watched in Chrome with that recording; not
  driven. The lap out of the pits does not count, so a new compound has its first delta
  on its third lap. As planned:
  - The lap to beat is the fastest lap that counts in this session on the compound
    now on the car. A session is already one car's. A new run on the same compound
    keeps the session's best on it.
  - With no change of compound indicated, laps count towards the compound already
    on the car. After a change to another compound, that compound has its own best,
    and the tile shows no delta and says so until it has a whole lap.
  - Where no tyres were entered at all, the session's laps count as one compound.
  - This is what the tracker picks unasked. A lap picked by hand in Sessions with
    **Make lap A the lap to beat**, from another session or another car, stays, and
    the tile says which lap it is. Taken as read until he says otherwise.
  - "Against the lap to beat, at this place" follows the same lap.
  - This overturns "A lap to beat from lap 1" under step 5 as what happens unasked.
- **Penalties and flags.** The game sends neither. The packet's flag field holds twelve
  known bits, all about the car (on track, paused, loading, in gear, turbo, rev limiter,
  handbrake, lights, ASM, TCS), and in the 144,771 packets of 2026-12-04 no other bit
  was ever set. Whether a penalty was in force at any point in those races is not known.
  So, in order: record a session in which a penalty is taken on purpose and look for
  anything in the telemetry that moves with it; if nothing does, penalties are entered
  with a tap (seconds, and served or added to the result) and counted into the outlook.
  Yellow and other flags are in the same position.

  **From Mower, 2026-12-28: his fastest lap was a lap with a penalty, and it was not
  marked invalid.** Nothing in b6 knows of penalties, so such a lap counted like any
  other. **Built on 2026-12-28, but for the penalty itself:**
  - **Leave out and Count it in Sessions**, for any lap of any session. The lap is kept
    and tagged, and the change is recorded, as on the dashboard.
  - **Laps that left the track, marked by the tracker** (`tracking/offroad.py`). The long
    packet carries the surface under each wheel (0x158). Over the league night and the
    evening of 2026-12-07 it has all four wheels off the tarmac and kerbs only where the
    car went off. A lap with that for a tenth of a second or more is tagged "off track"
    and is not taken as the fastest lap, the best of a run or the lap to beat, unless
    **Allow as best** is pressed. It still counts towards the averages.
  - Laps already recorded are told from their recordings when the app starts. On his copy
    that marked ten laps in six seconds and changed one best: the race at Eiger Nordwand
    on 2026-12-04, from 1:09.455 to 1:09.921. On the 1:09.455 all four wheels were off for
    0.28 s at a steady 116 km/h, which is what a cut corner would look like.
  - What that does not catch: a cut across tarmac outside the lines, a penalty for
    contact, and any session with the short packet. What the game itself calls a
    penalty is still not known to be in the telemetry.
  - **The penalty itself** waits on a recording of one. Mower no longer has the data from
    that session (2026-12-28), so it is the penalty taken on purpose on Nikhil's test
    list. If something moves with it, the lap is marked from that. If nothing does, the
    tap described above.

### 8. Accounts and shared laps

- Usernames and passwords through a hosted sign-in service. Passwords are not stored
  by this project.
- Laps uploaded with car, track, tyres and conditions; other drivers' laps browsed and
  compared.
- A lap from the shared store can be the reference lap: in the traces view of step 7,
  and as the lap to beat on the live delta.

### 9. Apps

A phone cannot run the Python tracker, so the phone app receives and decodes telemetry
itself. `gt7-race-engineer` settled on Flutter with the logic ported from Python and
checked against it by parity tests; that remains the plan unless something better
appears by then.

### 10. Before the race: settings kept, a plan, and the fastest strategy

Added by Nikhil on 2026-12-07 (points 3, 4 and 6 of his note). Three parts, each of use
without the next, built in this order. The first was built on 2027-01-01; the other two
are not started.

**Built on 2027-01-01** (`tracking/weather.py`, `tracking/settings.py`, `saved_settings`
in the store, on `next-steps`), as planned below but where it says otherwise:

- **The settings.** Weather selection method, the preset value or the custom blocks, equal
  conditions, the time of day and the time multiplier (x1 to x30) are race settings,
  checked against the game's lists. At a track that has been named the form lists only
  what the layout offers. What is entered against the database (rain at a track listed
  as having none, a time outside its day) is said on the page and not refused: the
  database may be the one that is wrong.
- **Dry and wet.** Rain (R01 to R08) makes the track wet and anything else dry, from the
  lap in progress when it is entered. With custom weather in a race the track follows the
  blocks on the race clock, from the first lap begun in a block that changes it; laps with
  no race on are under the first block. A line above the dashboard shows the weather in
  force, the block and what comes next, and **dry** and **wet** to say otherwise; what is
  said stands until the weather entered next goes from dry to rain or back.
- **Kept apart.** Once dry or wet has been said: the lap to beat is one on the same
  compound on a track like it; the projection's pace is of laps on a track like it when
  there are any; practice has a row for each; a race is offered practice stints from a
  track like its own (stints from before either was said are not taken to be either); a
  wet lap is marked in the lap list. One dry value against another separates nothing.
  Not done: the figures on the opening page and in Sessions still take a track and car's
  laps together.
- **Saved settings.** Kept by the tracker under a name (storage schema 18), with the laps
  a set lasts, the race's length and the track and car where known. Picked on the start
  form they fill it in; a session being followed is given them whole, and the race's
  length where the game has said none and none was typed; a session that began by itself
  offers them by name. Given to a warm-up, the length waits for the race that follows.
- **The length without a keyboard.** The usual lengths a tap each and a minus and a plus
  on hours, minutes and laps on the start form; the lengths offered, in minutes, where a
  running race asks how long it is.
- Tried in Chrome by playing the race of 2026-12-07 into the app; the eight-hour simulated
  race passes. Not driven, and no wet race has been recorded.
- **Waiting on his word:** the names of the times of day between Early Morning and Evening
  (taken as Late Morning and Afternoon) and that Evening comes before Sunset; whether a
  block of custom weather is five minutes of the race whatever the time multiplier.

Race settings, fuller and kept (point 3):

- **Weather, the time of day and the time multiplier** join the settings copied from
  the game. The game reports none of them. Like the tyre wear and fuel rates they are
  part of what a run was driven under, so laps in the wet are not averaged with laps
  in the dry; weather that changes during a session is entered when it changes, as a
  lobby's rates are.
- The weather settings of an online lobby, as Nikhil gave them on 2026-12-08:
  - **Weather selection method**: preset weather (one value from the list below), or
    custom weather (blocks of five minutes each, for timed races).
  - **Equal conditions**: on or off. Offered only with preset weather.
  - **Time of day**: varies by track. The earliest and latest for each layout are in his
    sheet, and since 2027-01-01 in the database.
  - **The weather values**, read from his two recordings of the game's list. Which
    are offered varies by whether the track can have rain, which is in the sheet and the
    database too.
    - Sunny: S01 Dry, Cloudless and Pleasant · S02 Dry and Pleasant with a Few Clouds
      · S03 Dry, Cloudy and Pleasant · S04 Dry, Cloudy and Sunny · S05 Misty,
      Cloudless and Sunny · S06 Humid, Cloudless and Pleasant · S07 Humid and Pleasant
      with a Few Clouds · S08 Humid, Sunny and Cloudy · S09 Humid and Sunny with Lots
      of Clouds · S10 Misty and Sunny with Lots of Clouds · S11 Sunny with Alpine Mist
      · S12 Sunny with Lots of Monsoon Clouds · S13 Sunny with a Few Monsoon Clouds ·
      S14 Sunny with Lots of Monsoon Clouds · S15 Hazy, Cloudless and Pleasant · S16
      Hazy and Sunny with a Few Clouds · S17 Hazy, Cloudy and Sunny · S18 Hazy, Cloudy
      and Sunny
    - Cloudy: C01 Cloudy and Bright · C02 Cloudy and Warm · C03 Cloudy and Dark · C04
      Cloudy and Chilly · C05 Cloudy · C06 Thick Clouds
    - Rain: R01 Light Drizzle · R02 Cloudless with Warm Rain · R03 Light Rain · R04
      Cloudy with Rain · R05 Cloudy with Rain · R06 Thick Cloud with Rain · R07 Cloudy
      with Torrential Rain · R08 Thick Cloud with Torrential Rain
  - Three pairs carry the same words in the game: S12 and S14, S17 and S18, R04 and
    R05. The code is what tells them apart, so the form shows the code with the words.
  - Both recordings stop at the end of their list (C06 and R08): the row of pictures
    no longer moves on. Taken as the whole list until he says there are more.
  - The time multiplier is x1 to x30 in whole steps (Nikhil, 2026-12-31).
- What counts as the same conditions when laps are set against each other: dry or wet
  (S and C against R) is kept apart from the start. Whether one S value against
  another matters is not known and is not assumed.
- **A race's settings saved under a name** and picked from a list on the start form,
  for practice, qualifying and the race alike, so that practising for a race does not
  mean entering its settings each time. With them: the race's length, and the track
  and car where they are known.
- **The race's length set without a keyboard**: hours, minutes and laps on steppers or
  a slider, with the usual lengths one tap each. Typing still works.

"What's your plan?" (point 4):

- A button on the start form and while a session waits for its start. Never required.
- It asks, where more than one compound is usable, which tyre the race starts on, and
  for how many laps if the driver knows. Left blank, the tracker says when to change
  from the fuel, the tyre life and the pace, as the next stop tile does now.
- With a plan given, new tyres at a stop are taken to be the plan's next compound and
  marked as taken from the plan; one tap corrects it. This is item 1 of step 6, now
  offered. With no plan, step 6 is unchanged.
- The plan's stops are drawn on the race line, apart from the stops the tracker works
  out, so the two can be seen to agree or not.
- The plan is the race's. Laps before a lobby race stay a warm-up and do not use it.

The fastest strategy (point 6):

- A planning page before the race. From the race's saved settings (length, rates,
  refuelling speed, required tyres, minimum stops) and from what has been driven in
  this car at this track under those conditions (for each compound its pace, how it
  fades and how long a set lasts; fuel a lap; what a stop costs), it sets out the ways
  the race can be run: the stops, the compound and laps of each stint, the fuel at
  each stop, and the race time or laps each comes to, fastest first.
- Each is a projection and is shown as one, with the figures it rests on beside it. A
  compound with no laps driven under these conditions is left out, and the page says
  which. Nothing is filled in by guesswork.
- Choosing one makes it the plan above.
- It needs two things not measured today: how much a set loses a lap once it fades
  (practice finds where a fade begins, not how steep it is), and what a stop costs at
  a track where none has been made (the car and track database has a pit lane figure
  for 117 of the 122 layouts, not yet set against a measured stop).
- Worked out by pure functions in `calc/`, with tests, like the rest.
- Not allowed for until asked: weather changing during the race, traffic, damage, a
  second driver.

### 11. The user guide and the demonstration

Added by Nikhil on 2026-12-08, and asked for by Mower on 2026-12-28 as a user guide and
how-tos. **The guide was built on 2026-12-28**, inside the app and with interactive
instruction, as Nikhil asked that day:

- **Help** in the header opens it, with a search. One file
  (`src/gt7endurance/web/guide.md`), read on GitHub too. Three pictures, not one for each
  part: in the app the real page is shown instead.
- **Seven walkthroughs** on the real page: a first drive, the race page, a pit stop, how long
  a set lasts, the phone, arranging the dashboard, and SimHub. Each points at a control and
  waits for it to be pressed. They are drawn from the tracker's own messages at moments of
  his evening of 2026-12-07 (`packaging/walkthrough_states.py`), and nothing pressed is kept.
  One closes itself when a car goes out.
- **What is this?** explains whatever is pressed next.
- **Show me around** on the opening page starts the first one.
- Every walkthrough was taken from start to finish in Chrome. Not seen in Safari.

It goes some way towards the demonstration; what that still needs is his to say. As planned:

- **How-tos first.** One short page for each thing a driver sets out to do: track a race,
  settle a stint length in practice, change tyres at a stop, run beside SimHub. Each is a
  few steps with a picture, and leads into the guide for the rest. Comparing two laps and
  sending one to someone are written after the rework of step 13.

- **The guide.** Every function of the tracker, in the order a driver meets them:
  getting it and finding the PS5, with SimHub or without; starting a session and the
  race settings; the race page and the short-race page, widget by widget; pit stops,
  fuel and tyres; practice; qualifying; the lap to beat and the live delta; Sessions
  (comparing two laps, corners, findings, replay, lap files, CSV, the race estimate);
  what has been driven; the phone page; arranging the dashboard; Feedback; and what
  the game does not tell the tracker. Each with a picture of the screen taken from a
  real recording. It lives in the repository (`docs/guide.md`), is shipped inside the
  app as a Help page that needs no internet, and is linked from the Quickstart, which
  stays the one-page start.
- **The demonstration.** His word on 2026-12-08: it is mapped out after building is
  complete, and is then added to what he tests. Nothing about its form is settled.
  What was proposed, to start that from: in the app, with no PlayStation, a recorded
  race played into the tracker at real speed or faster, with every page live and a
  short caption at each stage; written to a data folder of its own, so no
  demonstration lap is ever mixed with a driver's own.
- **Kept true.** A test fails when a page, widget or button of the dashboard has no
  entry in the guide, and the guide is revised in the commit that changes the
  feature, so it cannot fall behind a release.

### 12. Car testing: several cars set against each other

Added by Nikhil on 2026-12-08. Not started.

- A new kind of session beside race, practice and qualifying. A car test holds
  several cars, and may hold more than one track.
- Under it, each car at each track is still a session of its own: a session is one
  car's (step 5), and a change of car begins the next one. The test is what holds
  them together, so everything that works on a session works on each part of a test.
- Within a test each car and compound has its own best lap. With no tyre change
  indicated, laps count towards the compound already on the car.
- **A leaderboard of the cars in the test**, weighing three measures: the fastest lap
  at each track, the fuel a lap, and each compound's effective window, which is the
  laps on a set before the fade, found as practice finds it.

Taken as read until he says otherwise (the first two were asked of him on 2026-12-08
and not yet answered):

- The weights start equal and are his to set in the app, and the three figures are
  always shown beside the rank, so the rank can be checked against what it rests on.
- Cars are ranked against each other on the same compound.
- Over several tracks, a car's pace is its gap to the fastest car at each track as a
  percentage, averaged over the tracks both were driven at.
- Laps driven under different lobby rates or weather are not set against each other.
- A car with no laps on a compound or at a track is shown as not driven there, and is
  not ranked last for it.

### 13. Session recaps and trace analysis, reworked

Added by Nikhil on 2026-12-08 as a revisit: the base functions are all there, and the
screens could do more for a driver. **On 2026-12-28 he made it a complete rework of how
trace analysis functions, for a later step.** Not started, and not planned: what follows
is what goes into the planning, not a design. What the rework keeps of the present
comparison, corners, findings and replay is open.

**What Mower asked for on 2026-12-28**, and what the present screen does:

- **A page, not a box.** Sessions is a box over the dashboard today, at most 1,320 pixels
  wide, with chart labels at 10 pixels and most text at 12 or 13. It becomes a page using
  the whole window, with larger text and taller charts, and the list of sessions folds
  away once one is open. A session being followed carries on behind it.
- **The map stays in view.** It sits at the top of a column beside the charts and scrolls
  away with them, so the lower charts are read without it. It is to stay put while the
  charts scroll, and be larger. (Taken as what he meant.)
- **Zoom.** Today the only way in is to click a corner. To add: drag across any chart to
  zoom to that stretch, the wheel or a pinch to go in and out, a drag to move along, one
  button back to the whole lap. Every chart and the map show the same stretch.
- **Mini-sector times.** The tracker times and keeps every part of a lap (S1.1, S1.2) and
  shows the times poorly: the Stint delta table gives the difference in each cell and the
  time only on hovering, and Sessions gives the game's sectors alone where the layout is
  mapped. To add: the times in both, with a switch between sectors and mini-sectors, and
  the best of each. The parts are stored with each lap, so sessions already recorded have
  them too.
- **Sectors and mini-sectors on the map**: a line across the road where each ends, with
  its name, and a click to zoom to it as for a corner. The map shows only lap A's corner
  numbers today.
- Whether he also wants a map on the dashboard while driving is asked of him. There is
  none today.

**How it begins:**

- With what he finds wrong in how it functions now, and his notes from using Sessions on
  his own laps (the checks under "At the computer afterwards" in his test document), then
  a sitting together like the one of 2026-12-05 to decide what it should do.
- What is recorded stays as it is: every lap goes on being kept packet by packet, so laps
  driven before the rework can be looked at after it.
- To settle with him first: his condition of 2026-12-05 was that findings say only
  what the two traces measure, with no advice. "Improvement for drivers" may mean
  that changes, for instance by saying where the most time is. It is his to say.

### 14. Open it and drive: sessions told apart with nothing filled in

Added by Nikhil on 2026-12-28, from a tester who found starting to track too
complicated: people should be able to start the tool, and it should tell the sessions
apart by itself. **Built on 2026-12-28** (`tools/follow.py`), in the form below, which was
Claude's proposal. Both recorded evenings were played into an app that had only been
opened: the eleven lobby races of 2026-12-04 and the three of 2026-12-07 were each found as
a race of its own, with the laps between them as laps. Tried in Chrome with the start of
2026-12-07. Not driven, and finding a real PS5 this way is untried. Beyond the plan:

- **Nobody has to end a session.** One whose car has not been on the road for an hour is
  ended as of when it last was, but not a timed race with time left. The same for one left
  running when the app was closed. After End session the next begins with the next time out.
- **This is not a race**: a car the game puts on the road already moving is taken to be
  starting a race, and a time trial may begin that way too.
- A timed race whose start was not seen is laps until its length is given, or it is said to
  be the race; its clock is then put on by the laps before, as an estimate.
- The next race is offered figures from laps never called practice only when they were
  enough to say how long a compound lasts.
- `GT7_BY_HAND=1` opens the app as it was before.

What was automatic already: the car, the track, a lap race's length, the start of the
clock, a race told from the laps before it, a race begun again, the next race of a night,
a change of car, and a change of track between races. What is not: finding the PS5 and
starting to track are each a button, and race, practice or qualifying is chosen before
anything is driven.

- **On opening, it finds the PS5 and follows it**, the last one used first, or the port a
  program such as SimHub forwarded to last time. The page says what it is doing. A
  session is made when the car is first on the road, so opening the app and not driving
  leaves nothing behind.
- **A race is a race when the game shows one**, by the rules under step 5.
- **Everything else is "laps"**, one kind of session in place of the warm-up, practice
  and qualifying. It works out both what practice shows (stints on each compound, the
  suggested length) and what qualifying shows (runs, the best lap, the best sectors
  together), so nothing is lost by not choosing. A tap says "practice" or "qualifying" at
  any time, during or afterwards, and changes only which page is shown.
- **Telling qualifying from practice unasked** waits on a recording of a lobby going from
  qualifying to the race, which is on his test list. So does handing over to the race
  with nothing pressed.
- **What the game does not send is asked for while it runs, never before**: how long a
  timed race is (the headline asks already), the tyres, the race's settings. Until they
  are given, what depends on them says so. Saved settings (step 10) are offered, not
  applied unasked.
- **The start form stays, behind "Set up by hand"**, for an address typed in or a race
  prepared beforehand.
- Not yet recorded, so not promised: a Sport mode race, a time trial, a lobby race from a
  grid start.

### 15. New UI, branding and name

Added by Nikhil on 2026-12-31: the entire UI, the branding and the naming are to be
updated. Planned with him before anything is built: the name first, then the look.

- The name is settled before developer accounts and store listings (step 9). One that
  does not lean on "GT7" or "Gran Turismo", which are Sony's marks, is safer there.
- **The name is Sekka** (Nikhil, 2027-01-02): 石火, the spark struck from a flint, from the
  Japanese idiom "denkō sekka", lightning speed. He asked for short, sharp and brandable,
  about speed. Nothing in racing was found using it. sekka.app is taken by an unrelated
  product, and SEKKA is a US trademark for rice; a store listing may need a longer name,
  such as "Sekka: Race Tracker", and a proper trademark check first.
- **The design preview** (his idea, built 2027-01-02, `packaging/preview.py`): the app's
  own page with no tracker, every screen drawn from the recorded moments of his race of
  2026-12-07, published as a private Claude artifact and again after each change, so that
  he decides on what he sees.
- **Three looks to choose between** are in it (`packaging/looks.css`): Flint, Lightning and
  Daylight. What a colour means stays the same in each; the brand accent is kept apart from
  those meanings. The chosen one, as he changes it, then goes into the app with the name.
- Covers every page, the phone page, the icon, the downloads, the guide and its
  walkthroughs, and the README.

### 16. Updates

Added by Nikhil on 2026-12-31: a way to make sure software updates are checked for and
easily installed, probably after there are developer accounts. Today the app fetches only
newer car and track lists (step 2); it does not look for a newer release.

- **First:** the app checks GitHub for a newer release and says so, with the download.
  **Built on 2027-01-02** (`newer_release` and `release_check` in `updates.py`):
  - Once a day a download asks GitHub for the repository's public list of releases. When
    one was published after the release it was built as, the page has a bar at the top
    (**Download for Mac** or **for Windows**, **What changed**, **Later**), the small
    window has a line, and the version at the foot of the page has one.
  - Nothing is installed by the app. Opening the newer download takes the running one's
    place, with sessions, settings and a session under way kept, as it did already.
  - Newer means published later: the tags do not sort (`beta2` came between `b3` and `b4`).
  - A release counts once the download for this kind of computer is attached, so one
    still being built, or whose build failed, is not offered.
  - What was learned is kept in the data folder, so the notice is there on every start,
    with or without a network, until the newer release is the one running.
  - The bar keeps away while a race is running; **Later** puts it off until the release
    after. Links are passed to the page only when they lead to this repository.
  - An app run from source, or built by hand from a branch, is told nothing.
  - Tried by running the app as b14: it asked GitHub and offered b15. The tests read
    GitHub's own answer of 2027-01-02. Not seen on a Mac or Windows download, which
    happens the first time a release after b16 is published.
- **With developer accounts (step 9):** installed from inside the app, signed.

### 17. Voice calls for tyres and strategy

Added by Nikhil on 2026-12-31: voice communication for tyre and strategy calls, in the app.
Taken as the tracker speaking the calls (box this lap, litres, tyres, the plan's next
stop) until he says whether the driver should also be able to talk to it.

### 18. Setup calculator

Added by Nikhil on 2027-01-01: a setup calculator that gives the ideal setup from driver
feedback, for different cars. Not started. The intent, in his words of that day: use
knowledge of the game's physics, the tuning variables, the car's and the track's
characteristics and the driver's feel to suggest changes that guide drivers to a more
optimal setup.

- It starts from a setup the driver enters, or suggests one for the chosen car and track.
- The driver says what the car does and where (understeer or oversteer on entry,
  mid-corner or exit, braking, kerbs, traction). It suggests different changes, a few at a
  time, with what each is meant to do. The driver tries them, reports back, and so on.
- Setups are kept per car and track. The ranges the game offers for a car, and the setup
  itself, are not in the telemetry and are entered.
- A suggestion is not a proven ideal: it is judged by the laps driven on it.

What it needs that is not there yet:

- **Physics and tuning rules for the current version of the game**, to be researched and
  written down with their sources, and looked at again when an update changes the physics.
- **Car characteristics.** The database has a car's maker, name, country and group only.
  Drivetrain, engine position, weight, power and aero need a source or entering.
- **Track characteristics.** The database has length, corners and whether it is an oval;
  how fast the corners are can be read from laps driven there.

## Asked for and not to be built

- **Multiple driver stint timers** (in the first brief; dropped by Nikhil on 2026-12-31 as
  no longer relevant). Driver rotation, handoffs and team totals are not planned.
- **Tyre pressure** (Mower, 2026-12-28). The game does not send it; the only pressures in
  the telemetry are the engine's oil and boost. Any figure shown would be made up. Tyre surface
  temperature, which it does send, is on the dashboard and in the traces.

## Open questions

- Which licence the repository carries.
- Whether tyre surface temperature tracks wear closely enough to use. Telemetry has no
  wear and no core temperature. Practice mode records temperatures beside pace so the
  question can be answered from real stints.
- Whether a pause in a single-player race stops the race countdown. The session clock
  does not stop for one.
