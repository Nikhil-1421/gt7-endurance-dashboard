# Roadmap

Agreed with Nikhil on 2026-12-03. It replaces the single-driver, personal-tool scope in
[assessment.md](assessment.md): the tracker is to become something other drivers can
download, sign in to, and share laps through.

## Where this is going

- A clean dashboard for tracking a race as it happens, with the fuel, tyre and pit stop
  work already built.
- A practice mode that helps a driver settle a stint length for each tyre.
- Sector maps per track, and an analysis of where time is lost against a reference lap.
- A car and track database, so nothing is typed by hand.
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
| 1b | First downloadable release | built; not yet built or run on macOS or Windows |
| 2 | Car and track database | not started |
| 3 | Sector maps per track | not started |
| 4 | Lap traces saved for every lap | not started |
| 5 | Practice and qualifying modes | not started |
| 6 | Tyres without typing | not started |
| 7 | Clean race dashboard | not started |
| 8 | Accounts and shared laps | not started |
| 9 | Phone, tablet and desktop apps | not started |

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

Still to do for the release itself: merge to `main`, run the build once by hand, then
tag `v0.2.0`.

### 2. Car and track database

- One versioned file of cars and tracks with stable ids, which sector maps, practice
  results and shared laps are keyed on.
- Nikhil maintains the content and publishes updates; the app fetches a newer version
  when there is one.
- It replaces the bundled track-bounds file from Bornhall/gt7telemetry, which is
  GPL-3.0. That has to happen before anything goes to an app store.

### 3. Sector maps per track

Ported from `gt7-race-engineer` (`app/track_store.py`, `app/analysis.py`), which is
Nikhil's own work.

- A map stored once per track and loaded in every later session: lap length, reference
  line, best lap, pit-lane loss.
- Three named sectors of equal distance, S1 to S3. The tracker's finer gates, about
  thirty seconds apart, sit inside them, so the stint delta keeps its resolution and a
  pit stop spoils only a small part of a lap. S1 to S3 times are the sums of their parts.
- The tracks already mapped are imported from the race engineer's own file. On a Mac
  that is `~/Library/Application Support/GT7RaceEngineer/tracks.json`. Its tracks are
  keyed by typed name and are matched to track ids on import.
- Nikhil maps the remaining tracks by driving them.
- The analysis: two laps lined up by distance, the zones where time is lost, each with
  its sector and a cause (braking point, mid-corner speed, throttle, coasting). Written
  without numpy.

### 4. Lap traces

Speed, throttle, brake and position stored for each lap. The analysis in step 3, lap
comparison and sharing all need them.

### 5. Practice and qualifying modes

Both are sessions without a race clock, made of short runs on a declared tyre, so the
session type is built once and both modes sit on it.

Practice:

- The driver enters the race settings, says the session is practice, and says which
  compound is fitted.
- The app watches the stint and says when time is being lost lap after lap.
- From that it suggests a stint length for the compound. The driver decides; nothing is
  applied unasked.
- What practice finds is offered as the starting figures for the race.

The stint delta, fade detection and suggested stint length already exist for races.
Practice mode is a session without a race clock built around them.

Qualifying in an online lobby (agreed as the next step on 2026-11-28, placed here on
2026-12-03):

- Today a qualifying session is treated as a short timed race: the clock starts on the
  first out lap rather than with the qualifying timer, each run needs its tyres tapped
  again, race-only widgets mislead, and qualifying and the race need separate sessions.
- To build: runs told apart (out lap, timed laps, return to the pits), the best lap and
  each run's laps shown in place of the race widgets, tyres carried across runs, and
  the hand-over into the race in the same lobby without starting a new session.
- Wanted first: a recording of a lobby qualifying session with two runs and a return
  to the pits, left running into the race start. What the lap counter and the clock do
  across that hand-over is not known.

### 6. Tyres without typing

The game does not report the compound: across the soft-to-medium stop recorded at Le
Mans, no value in the telemetry differed. So the compound cannot be read, only made
unnecessary to enter in most cases.

1. **Race plan.** The strategy is entered once before the race. Tyre changes are
   already detected, so the tracker moves to the next compound at each stop. One tap
   corrects it.
2. **Deduction from the rules.** One usable compound: nothing is asked. Two: each
   change is taken as a swap to the other.
3. **Inference from grip**, once shared laps exist to compare against (after step 8).
   A suggestion with a confidence, not a decision.

### 7. Clean race dashboard

Done once, after steps 5 and 6 have changed what the race screen has to show.

### 8. Accounts and shared laps

- Usernames and passwords through a hosted sign-in service. Passwords are not stored
  by this project.
- Laps uploaded with car, track, tyres and conditions; other drivers' laps browsed and
  compared.

### 9. Apps

A phone cannot run the Python tracker, so the phone app receives and decodes telemetry
itself. `gt7-race-engineer` settled on Flutter with the logic ported from Python and
checked against it by parity tests; that remains the plan unless something better
appears by then.

## Open questions

- Which licence the repository carries.
- Whether tyre surface temperature tracks wear closely enough to use. Telemetry has no
  wear and no core temperature. Practice mode records temperatures beside pace so the
  question can be answered from real stints.
- Whether a pause in a single-player race stops the race countdown. The session clock
  does not stop for one.
