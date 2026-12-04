# Initial assessment and plan

Written 2026-11-27, before and alongside milestone 1. Protocol detail and sources are
in [telemetry-protocol.md](telemetry-protocol.md).

## 1. Existing project structure

There was no existing project directory. The session started in an empty workspace
with no git repository, and no repository for this project existed on GitHub, so
`Nikhil-1421/gt7-endurance-dashboard` was created new and this code is its first
content.

Related work that was inspected, and what was taken from it:

| Where | What it is | Used here |
| --- | --- | --- |
| `Nikhil-1421/gt7-race-engineer` (GitHub, last pushed 2026-06-15) | Race engineer app: FastAPI server, Flutter port, a vendored copy of the gt7dashboard decoder, and parity test vectors | The decoder was read as a reference (source S2). The parity vectors were copied in as test fixtures. No code was copied. |
| Folders on the Mac named `race-engineer`, `gt7_laps`, `gt7dashboard-main`, `.gt7telem` | Not inspected; no folder was connected to the session | Nothing. If any holds raw packet captures, they would be valuable fixtures. |

One thing to settle: the project description says the first version relies on manual
lap entry, while the project context document and the build prompt make telemetry the
first phase. This plan follows the context document and the prompt. Manual entry and
correction stay in the design as the fallback wherever telemetry has a gap.

## 2. Proposed architecture

One Python process. Each box is a module with no knowledge of the ones to its right.

```
PS5 ──UDP──▶ receiver ──▶ pipeline ──▶ tracking ──▶ storage
             (I/O)        decrypt      session clock   SQLite
                          decode       lap detector    event log
                          validate     pit detector
                          sequence          │
                                            ▼
                                       calculation ──▶ web server ──▶ dashboard
                                       pace, prediction,   (WebSocket)   (browser)
                                       pace calculator
```

| Component (context doc §10) | Module | Milestone |
| --- | --- | --- |
| 1. Telemetry receiver | `telemetry/receiver.py` | 1, done |
| 2. Packet decoder | `telemetry/crypto.py`, `telemetry/packet.py` | 1, done |
| 3. Validation and state | `telemetry/validation.py`, `telemetry/state.py`, `telemetry/pipeline.py`, `telemetry/monitor.py` | 1, done |
| 4. Lap detection and timing | `tracking/laps.py` | 2, done |
| 5. Pit-stop detection and timing | manual records in `storage/store.py`; detector not built | 2, waiting on a pit-stop capture |
| 6. Session timekeeping | `tracking/clock.py`, `tracking/session.py` | 2, done |
| 7. Pace calculation | `calc/pace.py` | 3, done |
| 8. Lap prediction | `calc/prediction.py` | 3, done |
| 9. Pace calculator | `calc/scenarios.py` | 3 engine done, 4 interface |
| 10. Persistence | `storage/store.py` | 2, done |
| 11. Dashboard | `src/gt7endurance/web/dashboard.html` (was `app/index.html`), a Claude artifact installed as a Mac app, talking to `tools/serve.py` | 4, built, not yet run against the PS5 |
| 12. Reporting and export | `reports/` | 5 |

Rules the design holds to:

- The pipeline is pure: bytes and a receive time in, an outcome out. Live reception,
  capture replay and tests run the same code.
- Every accepted packet reaches listeners exactly once, in order. Duplicates, late
  packets, undecodable datagrams and invalid packets are counted and dropped.
- Missing values stay missing. An unset lap time is `None`, never 0 or a guess.
- Durations are integer milliseconds; receive times are integer nanoseconds from a
  monotonic clock.
- The calculation modules will be pure functions of recorded data and configuration,
  with no clock, socket or database access, so identical inputs give identical outputs.
- Every stored value is one of: measured (telemetry), entered (user), calculated, or
  projected, and is labelled as such through to the dashboard.
- Stints and the race are separate records from the start, so driver rotation can be
  added without reshaping stored data.

## 3. Telemetry research findings

Summary; the full layout and sources are in [telemetry-protocol.md](telemetry-protocol.md).

- GT7 streams one packet per simulation tick, 59.94 per second as measured (sources
  say 60), over UDP to any machine that keeps sending it a one-byte heartbeat. Heartbeat to port 33739, telemetry on 33740.
- Packets are Salsa20-encrypted with a fixed key and a per-packet seed carried in the
  datagram. A decrypted packet starts with a fixed magic number.
- There are three well-documented packet kinds: A (296 bytes), B (316) and ~ (344).
  Each longer kind extends the shorter one. The base packet has everything this
  project uses, so A is requested.
- The base layout is corroborated by two independent implementations that agree on the
  offset of every field this project uses.
- A fourth kind, C (368 bytes), is described by one source as carrying the current lap
  time. Another source disagrees about the same bytes. It is not used.
- The stream has no pit flag, no current lap time, no session time, no track id, no
  tyre compound and no driver identity.
- The decoder is tested against vectors produced by the gt7dashboard reference
  decoder, against an independently transcribed offset table, and against one PS5
  capture (187 s, two completed laps, no pit stop). The capture confirms decryption,
  packet ids, lap count, lap times, fuel and several other fields. Pit stops, race
  starts, timed-race finishes and pausing have not been captured yet.

## 4. Features mapped to telemetry fields

| Feature | Source | Field | Confidence |
| --- | --- | --- | --- |
| Completed laps | measured | `lap_count` (0x74): completed = `lap_count` − 1 once racing | corroborated; boundary behaviour unverified |
| Lap event | measured | `lap_count` increases; `last_lap` updates in the same packet | confirmed by capture |
| Lap time of a completed lap | measured | `last_lap` (0x7C), integer ms | confirmed by capture |
| Fastest lap | calculated | fastest recorded lap. `best_lap` (0x78) is shown only as the game's figure: in a lobby it can be a lap from before the session | confirmed by capture |
| Race lap total | measured | `total_laps` (0x76), 0 in timed races | corroborated |
| Current lap elapsed | estimated | packets counted since the lap event × 1001/60000 s, or the application clock | estimate; shown as such |
| Elapsed and remaining session time | calculated | application monotonic clock against configured duration | no telemetry field exists |
| Fuel level and capacity | measured | 0x44, 0x48 | corroborated; unreliable for EVs |
| Tyre temperatures, live | measured | 0x60–0x6C, surface temperature in °C, front left, front right, rear left, rear right | plausible values in the PS5 capture; not checked against the in-game display |
| Tyre temperatures per lap | calculated | average, lowest and highest of the readings received during the lap, leaving out packets flagged paused or loading (`tracking/tyres.py`). Marked incomplete when the lap was not watched from start to finish; absent when laps were missed | implemented |
| Tyre compound | entered | chosen by the driver at the start and at each tyre change; telemetry has no compound field | implemented; never inferred |
| Pace on the tyres fitted | calculated | rolling average over the last counted laps on the compound entered as fitted; falls back to all tyres until that compound has a counted lap. Laps either side of a tyre change are not counted | implemented |
| Fuel used per lap, laps in the tank, fuel short of the flag | estimated | fuel level (0x44) at the end of each lap, averaged over recent normal laps; a lap on which the level rose is a refuelling lap and is left out | implemented; not yet checked against a real stint |
| Tyre life | entered | laps a set of each compound is meant to last. Telemetry has no wear: tyre radius (0xB4) did not change at all over the PS5 capture | implemented |
| Pace drop on a set | calculated | last 3 counted laps on the set against its best 3 in a row; least-squares slope of lap time over the set | implemented |
| Next stop, stops to the flag | estimated | earlier of the last lap on fuel and the last lap of the entered tyre life; least number of stops for either | implemented |
| Lap a tyre change counts from | estimated | distance covered on the lap in progress (speed added up over packets) against the last lap seen whole, or the listed track length; past halfway means the next lap. Shown before the tap and correctable after it | measured lap distance is within 0.6% of the listed length in the PS5 capture; not yet tried at a real pit stop |
| Vehicle | measured | `car_code` (0x124), named from the bundled car list | confirmed by capture |
| Track | inferred | position (0x04): finish-line crossing and area covered, matched against bundled layout data | confirmed by capture for one track; 102 of 122 layouts have data |
| On track, paused, loading | measured | flags bits 0, 1, 2 | bits 0–1 corroborated, bit 2 single source |
| Speed, position | measured | 0x4C, 0x04 | corroborated |
| Connection status and data age | calculated | arrival time of the last valid packet | implemented |
| Packet loss | calculated | gaps in `packet_id` (0x70) | implemented |
| Pit stop | measured | while the car is at a standstill: fuel level rising (refuel), and all four tyre temperatures jumping to one identical value (tyre change). Time in the box, fuel added and whether tyres were changed are recorded (`tracking/pits.py`) | built from one stop in a single-player race at Le Mans; one false-positive-free 40-minute race. Online lobbies not yet seen. A stop with no fuel and no tyres is not detected |
| Time lost at a stop | calculated | the two laps the stop touched, less a normal lap each | 36.8 s for the Le Mans stop |
| Console address | discovered | Sony's device discovery protocol and the GT7 heartbeat, both sent to the broadcast address (`telemetry/discover.py`). The console's own id tells the same console at a new address | tested against stand-ins only; not yet run against a PS5 |
| Sector times | calculated | position (0x04) through gates placed on the racing line, the path of the first lap seen whole (`tracking/line.py`) | sector times add up to lap times over the recorded Le Mans race; gates are this application's, not the game's |
| In the pit lane | inferred | the game taking the car over (instant halt or a jump in position), or position off the racing line at pit-limiter speed (`tracking/pits.py`) | the first is confirmed on the one recorded stop; the second has no recording yet |
| Off the track | inferred | more than 8 m from the racing line and under 85% of its speed for half a second | flagged the two slow sectors of the recorded race and nothing else; thresholds are choices |
| Stint delta, fade | calculated | each sector against the same sector earlier on the same tyres (`calc/stint.py`) | implemented; no stint long enough to fade has been recorded |
| Suggested stint length | calculated | the laps before a fade, or two more than entered when none is seen | implemented; offered, never applied |
| Fuel to the flag | estimated | fuel level against use per lap × laps to go; the use that would just reach the flag; the same for one lap more | implemented |
| Race time per tyre set | calculated | lap end times on the session clock, by the laps each entered set covers | implemented |

### Race settings

The game's race settings are not in telemetry. The settings below are the ones named in
the Gran Turismo 7 online manual (Custom Race; How to Create a Room) and in the update
notes that added Minimum No. of Pit Stops and Required Tyre Type Change. Each was
checked against one question: does it change what the tracker should show?

| Setting | Used? | Why |
| --- | --- | --- |
| Race Type, Time Limit | entered already | the race length. Only Endurance (timed) races are supported; a Lap race is not |
| Usable tyres | entered | limits the tyre buttons |
| Required Tyre Type Change | entered | every listed tyre has to be used: shown as used or still to use, and a stop is counted for each still to use. A tyre counts as used once it has been entered as fitted; the game's own test is not documented |
| Minimum No. of Pit Stops | entered | stops made are counted against it |
| Refuelling Speed (litres/sec) | entered, then measured | costs the refuelling at stops still to come. A stop seen in telemetry gives the real rate: 2.99 l/s at Le Mans |
| Initial Fuel | not asked | the fuel level is read from the car before the start |
| Fuel Consumption Rate (off, 1x to 50x) | recorded only | the multiplier is already in the fuel used per lap, which is measured |
| Tyre Wear Rate (off, 1x to 50x) | recorded only | wear is not in telemetry and no base wear per car and track is known, so the multiplier cannot be turned into laps. The driver enters the laps a set lasts instead |
| Start Type | not asked | the clock starts from the lap counter whatever the start |
| Race Finish Delay | not asked | see the assumption on timed races and the leader below |
| Mechanical Damage, Boost, Slipstream, penalties, weather, time of day, BoP, grip reduction | not asked | none changes a figure the tracker shows |

Entered settings are kept with the session and every change is in the audit log
(`tracking/settings.py`).

## 5. Telemetry gaps

| Gap | Handling |
| --- | --- |
| No pit flag or pit lane entry and exit | Inference with manual correction. Candidate signals: fuel level increasing while the car is slow, sustained standstill after racing speed, all four tyre temperatures resetting together. Each needs checking against a real pit stop before it is trusted. Pit-lane time, as opposed to stationary time, cannot be observed without per-track pit-lane geometry; until then pit duration is measured between inferred events or entered by hand, and is labelled accordingly. |
| No session clock | The application keeps time. The clock starts on the packet in which the lap counter goes from 0 to 1, and can be shifted to sync with the in-game clock. That this is the moment a race starts is an assumption until a race start has been captured (question 2). |
| No current lap time | Estimated, labelled as an estimate, and replaced by the measured time when the lap completes. |
| Track | Recognised from position data at the first finish-line crossing. Layouts whose outlines nearly coincide are told apart by which one the car stayed inside; if that does not settle it the driver is asked. Twenty layouts have no reference data and stay unidentified. |
| No sector times | Timed from position through the application's own gates, about 30 s apart, and labelled as such. They are not the game's sectors and will not match its sector display. |
| Tyre compound | Not in telemetry, and not inferred from temperatures. Entered by the driver as a compound and the lap it was fitted from (`tyre_sets` table), and always labelled as entered. A lap's compound is the latest one entered at or before it in the same run of the game session. |
| Car name | From the bundled car list by `car_code`. An unknown code is stored as a code, with no name. |
| One console only | Not a gap for this project: it is a single-driver tracker, pointed at that driver's console (decided 2026-11-27). |
| First lap is not a full lap | In the captured session the first lap began away from where later laps were counted and was 7.1 s shorter than the next lap. A lap that begins with the 0 to 1 transition is recorded as a start lap and kept out of pace calculations by default. |
| Timed-race finish | A GT7 timed race ends at the first finish-line crossing after the time runs out, and that lap counts; a tracked race confirmed it. Projections give both the laps completed before the time runs out and the laps at the flag. |
| Game clock against real time | In a single-player race the game's lap timer ran 0.1% slower than real time; in an online lobby it matched real time. The tracker tells which applies from the first clean lap, by comparing its reported time with its packet count, and runs the session clock to match. That the race countdown follows the lap timer's clock is assumed. |

## 6. Technology stack

| Layer | Choice | Why |
| --- | --- | --- |
| Language | Python 3.10+ (developed and tested on 3.13) | Matches your existing GT7 tooling. Decode cost measured at about 26 µs per packet in the development sandbox, 0.16% of one core at 60 Hz. |
| Decryption | `pycryptodome` | The only runtime dependency. A maintained Salsa20 rather than a hand-written one. |
| Networking | `asyncio` datagram endpoint (standard library) | No dependency; one event loop for UDP, timers and later the web socket. |
| Storage (milestone 2) | SQLite through the standard library `sqlite3`, write-ahead logging | Single file, transactional, survives a crash mid-write, no server. |
| Dashboard (milestone 4) | A Claude artifact installed as a Mac app. It starts the tracker as a child process and exchanges JSON lines with it. No web server and no extra dependencies. | Chosen over a browser dashboard. An artifact page cannot reach the local network, so it only works as the installed app. |
| Tests | `pytest` | |

## 7. Implementation plan

| Milestone | Delivers | Done when |
| --- | --- | --- |
| **1. Telemetry** (this commit) | Receiver, heartbeat, decryption, decoder, validation, sequencing, link status, capture and replay, `watch` and `record` tools | Tests pass; `watch` shows live values from a PS5; a capture is recorded |
| **1b. Capture validation** (started) | Real captures as fixtures; answers to the open questions; corrections to the decoder if any. First capture added: decoder confirmed, no corrections needed. | Each open question is closed with a capture, or explicitly left open |
| **2. Core tracking** (done) | Session clock with persisted state; lap detector guarded against duplicates by lap number; SQLite storage with an append-only event log; manual pit-stop records; `track` tool. Automatic pit detection waits for a capture with a pit stop. | Replaying a capture twice produces identical lap records; a restart at any point in the capture loses and duplicates nothing |
| **3. Calculation engine** (done) | Overall and rolling pace with explicit handling of start, pit, untimed and excluded laps; remaining-lap prediction that accounts for the lap in progress; planned pit stops; target-pace and required-pace scenarios; prediction ranges. Method and worked examples in [calculations.md](calculations.md). | Every documented worked example reproduces by hand; property tests hold |
| **4. Interface** | Live dashboard; pace calculator; connection and data-age display; measured, entered, calculated and projected values visually distinct | All critical values on one screen; calculator answers each question in the context document |
| **5. Reliability and reporting** | Eight-hour replay and simulator runs; restart and interruption tests; memory profile; history, comparison, CSV and JSON export | Eight simulated hours with injected interruptions and restarts give correct, duplicate-free records and flat memory |

Milestone 1b comes before milestone 2 because lap and pit detection depend directly on
the answers.

## 8. Automated tests

499 tests so far.

| Area | What is tested |
| --- | --- |
| Cipher | Published Salsa20 known-answer vector; key; keystreams from an independent implementation; nonce construction for all three masks |
| Decryption | Reference ciphertexts decrypt to the magic; corrupted reference ciphertext is rejected; round trip for A, B and ~; unsupported lengths; garbage of a valid length; mask chosen by length; corrupted seed; input not modified |
| Decoder | Every documented field read from its documented offset, using an offset table kept separately from the decoder; the documented layout covers all 296 bytes with no overlap; reference packets decode to the reference decoder's values; unset lap times become `None`; signed lap count; all twelve flag bits; B and ~ tails kept raw; bad lengths and magic |
| Validation | Each impossible value is flagged; plausible edge values are not |
| Sequencing | First packet; consecutive; duplicate; late; gaps counted; reordered pair; stream restart after silence and when far behind; a long run of recent lower ids is never accepted; replaying a stream never accepts a packet twice |
| Pipeline | Accepted packets reach the listener once and in order; every rejection is counted and leaves state untouched; an invalid packet does not consume its id; gap and restart reported on the sample |
| Link status | Waiting, connected, stale, disconnected and back; exact thresholds; last known data is kept but aged |
| Receiver (loopback, fake console) | Heartbeat sent from the telemetry socket on an interval; heartbeat byte per kind; packets reach the pipeline; interruption reported and reception resumes; duplicates delivered once; garbage ignored; other hosts ignored; raw tap; failing listener counted without stopping reception; lost socket reopened; bind failure retried; stop releases the port |
| Capture | Round trip; empty file; refuses to overwrite; wrong file rejected; cut-off final record reported; replay equals live feed; replay is deterministic |
| Session clock | Elapsed and remaining time on the monotonic clock; whole milliseconds; wall-clock jumps ignored while running; drift between the clocks exposed; expiry; adjustment; end; invalid transitions; recovery after a restart |
| Lap tracker | Baseline on the first packet; 0 to 1 starts a lap without completing one; lap 1 is a start lap; no second event for a repeated lap count; missing lap time stays missing; lap-count jumps; negative lap count ignored; a counter that drops and returns is the same run; a counter that drops and climbs is a new run; restored state; current-lap estimate |
| Storage | Session round trip; input validation; laps stored with tracker state in one transaction; duplicate lap refused and logged, and refused by the database itself; corrections keep the original and are audited; exclusions; pit stops; event order; reopen; write-ahead logging; schema version |
| Session (PS5 capture replay) | Recorded laps equal the game's; repeated packets add nothing; two replays give identical records; a restart at eleven different points, including exactly on a lap event, loses and duplicates nothing; laps before the start are ignored; ended session ignores telemetry; clock adjustment; recovery downtime; laps finished while the tracker was down; game session restart; interruptions logged |
| Pace and prediction | Seven worked examples from calculations.md; averages exact; which laps count; pace choices and the expected-lap fallback; the current lap counted once; a lap ending exactly at expiry; expired session; overdue lap; pit stops; stated assumptions; input validation; determinism; properties over 3,000 random inputs (every millisecond accounted for, slower or more pit time never gives more laps, more time never gives fewer); required pace agrees with the prediction over 2,000 random inputs |
| Track and car | The capture is recognised as the Red Bull Ring at the first finish-line crossing; the start of lap 1 is not a crossing; too little coverage, wrong direction, unknown line and two similar layouts give no match; layouts sharing a line are told apart; every bundled layout is consistent; car names |
| Automatic start and outlook | The clock starts on the 0 to 1 packet; a session armed mid-race waits; off-track packets ignored; the projection at the end of the capture; expected-lap fallback; ranges; planned pit stops reduce as stops are recorded; excluding a lap changes the pace |
| Console discovery (loopback, fake consoles) | Reply parsing for a console that is on and one in rest mode; anything else ignored; a console running the game is found and picked; one without the game says so; telemetry alone finds a console; a packet that is not GT7 telemetry does not count; the telemetry port held by a tracker leaves the search working; the search goes out from the port a PS5 answers; an unreachable address is a note; which console is used without asking |
| Racing line and sectors | A line is built from one lap and refused for a lap that does not close; gates split the lap into equal times; crossings are interpolated; sector times add up to the lap; distance from the line; a lap joined partway is not timed |
| Stint delta | First lap is the reference for the second; rolling reference of three; bands; sectors left out on both sides of a comparison; fading by laps in a row and by drop; a lap with no sectors; suggested stint length in each case |
| Pit lane and off-track (synthetic track) | Sectors timed from the first lap; a slow excursion flags its sector only; a pit road followed past the finish line is a stop seen by position, counts towards the minimum and keeps its laps out of pace; the same road away from the line is not a stop; race time per tyre set; the suggested stint length through a fade |
| Game clock | Laps from the single-player race classify as game clock and the lobby lap as real time; the race's first lap and short laps are not decisive; the session clock, the current-lap estimate and the remaining time follow the result; it survives a restart; laps that disagree fall back to real time |
| PS5 capture | Every datagram decodes; consecutive packet ids; packet rate; lap time arrives with the lap-count increment; reported lap times match elapsed time; documented constants; fuel only decreases; speed matches velocity; gear fields |

Also run once by hand for this milestone, not yet automated: 1,728,000 packets (eight
hours at 60 Hz) through the pipeline, all accepted, with traced memory unchanged
between packet 100,000 and the last (498,086 and 498,342 bytes). The automated
eight-hour tests belong to milestone 5.

## Assumptions and unresolved questions

- Protocol facts are as published by the sources listed, verified against a PS5 only
  where telemetry-protocol.md says so. The open questions are listed there.
- The link thresholds (stale after 0.5 s, disconnected after 3 s) and the heartbeat
  interval (1 s) are choices, not protocol facts.
- A lower packet id is treated as a new stream only after 2 s of silence or when more
  than 600 ids behind. A new stream can repeat earlier ids, so lap tracking keys on
  lap number as well.
- When the game's lap counter drops and then climbs again from the lower value, the
  laps that follow are recorded as a new run of the same session, on the assumption
  that the game session was restarted mid-race. If the counter instead returns to
  where it was, nothing is recorded twice. How the game behaves here is unverified.
- The session clock starts on the packet in which the lap counter goes from 0 to 1.
  This has not been checked against a captured race start. A tracker launched after
  the race has started cannot see that packet and waits; it can be told to start now.
- In an online timed race the race ends when the leader finishes the lap they were on
  when the time ran out, not when this car does. The tracker assumes this car finishes
  the lap it is on when the time runs out. A car close ahead of the leader on the road
  can cross the line once more before the leader does and so run one lap more than
  projected. Not yet seen in a recording.
- Planned pit stops are modelled as time lost against a normal lap, and all of them
  are assumed to happen before the end of the session.
- Console discovery follows two sources (pyremoteplay for Sony's protocol, a GTPlanet
  thread for the broadcast heartbeat) and has not been run against a PS5. It reaches
  only the Mac's own network. If it finds nothing the address can be typed as before.
- The racing line is one lap's path, whatever line was driven on it, so "off the line"
  means away from that lap, not outside the track limits. A different but equally fast
  line is not flagged, because the speed test fails.
- A driven pit lane is assumed to run more than 12 m from the racing line, to be driven
  at 95 km/h or less, to be at least 150 m long and to pass the finish line. These hold
  for the pit lanes checked by eye but have not been tested on a recording.
- The stint delta's bands (0.5% a sector, 0.3% a lap) and fade rules (three losing laps
  in a row, or 0.8% off the best three) are starting values to be tuned on real stints.
- After a restart the clock is rebuilt from the wall-clock time of the start, the only
  reference that survives a restart. While running it uses the monotonic clock, and
  the difference between the two is exposed rather than corrected.
- Compatibility with Python 3.10 to 3.12 is expected from the language features used
  but has only been run on 3.13.
- The repository has no licence file. The test vectors were generated in
  gt7-race-engineer, which carries a GPL-3.0 licence file; choose a licence for this
  repository with that in mind.
