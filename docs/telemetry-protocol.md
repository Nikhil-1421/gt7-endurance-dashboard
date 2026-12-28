# GT7 telemetry protocol

What this project knows about the GT7 "Simulator Interface" UDP stream, where each
fact comes from, and what is still unverified. The decoder implements only what is
in this document.

**Validation status: checked against one PS5 capture so far** (187 seconds, 11,227
packets, kind A, an online lobby at the Red Bull Ring with one car on track, no pit
stop). What that capture confirms is listed
under "Checked against a PS5 capture". Everything else is taken from published
community implementations: where two independent implementations agree it is marked
*corroborated*; where only one source says it, it is marked *single source*.

## Sources

| Ref | Source | Used for |
| --- | --- | --- |
| S1 | [MacManley/gt7-udp](https://github.com/MacManley/gt7-udp) (MIT), `src/GT7UDPParser.h` and `.cpp` at commit `fa8ed1d` (2026-11-10) | Packed struct for packets A, B, ~ and C; flag bits; ports; packet sizes; IV masks; key; heartbeat timeout |
| S2 | snipem's gt7dashboard decoder, as vendored in `Nikhil-1421/gt7-race-engineer` at commit `251e617` (`gt7dashboard/gt7communication.py`) | Byte offsets and types read by `GTData`; ports; key; mask for A; magic; heartbeat cadence |
| S3 | GTPlanet thread "GT7 is compatible with motion rig ?" ([field table, page 4](https://www.gtplanet.net/forum/threads/gt7-is-compatible-with-motion-rig.410728/page-4); [lap timing, page 10](https://www.gtplanet.net/forum/threads/gt7-is-compatible-with-motion-rig.410728/page-10)) | Meaning of the lap and race fields; absence of a current-lap-time field |
| S4 | [Community telemetry spreadsheet](https://docs.google.com/spreadsheets/d/1Ll9nTdGbhBcseDykq1IUXFBlOsX89L8oPqfhPhSU3BY) | Field notes (lap count before the first lap, race laps in endurance races, fuel on EVs) |
| S5 | Project write-ups found by search: [gt-racing-broadcast #711](https://github.com/jegr78/gt-racing-broadcast/issues/711), [those-who-run/salsa #4](https://github.com/those-who-run/salsa/pull/4), [ApexNorth](https://github.com/ElevenNorthCo/ApexNorth), [gt-telem](https://github.com/deaneckles/gt-telem), [GT7-telemetry-poc](https://github.com/stavrostzagadouris/GT7-telemetry-poc) | Packet kinds, sizes and masks; heartbeat cadence |
| S6 | Pit detection write-ups: [gt7tracetelem](https://pypi.org/project/gt7tracetelem/0.6.0/), [Race-Strategies #16](https://github.com/Jeremy-Luyckfasseel/Race-Strategies/pull/16), [paddock #78](https://github.com/those-who-run/paddock/issues/78), [denwilliams/gt7-race-engineer](https://github.com/denwilliams/gt7-race-engineer) | Absence of a pit flag; inference approaches |
| S7 | [pyremoteplay](https://pypi.org/project/pyremoteplay/) 0.7.6 (GPL-3.0), `pyremoteplay/ddp.py` and `const.py`, read for facts only, no code taken | Console discovery: ports, search message, reply fields, the local port a PS5 expects |
| S8 | GTPlanet thread "Overview of GT7 Telemetry Software", [page 3](https://www.gtplanet.net/forum/threads/overview-of-gt7-telemetry-software.418011/page-3) (GeekyDeaks's suggestion and Stoobert's confirmation, 2023-06-29) and [page 4](https://www.gtplanet.net/forum/threads/overview-of-gt7-telemetry-software.418011/page-4) (snipem's go-gt7-telemetry) | The heartbeat can be sent to the broadcast address |

Nenkai's PDTools is the original reverse-engineering work that most of these sources
credit. Its repository now carries a notice prohibiting use by AI tools, so it was
not used as a basis for this document or for the decoder. A person can still compare
this table against it by hand.

## Transport

| Fact | Value | Status |
| --- | --- | --- |
| Heartbeat destination | UDP port 33739 on the console | corroborated (S1, S2) |
| Telemetry arrives on | UDP port 33740 on the machine that sent the heartbeat | corroborated (S1, S2) |
| Programs that can receive it | one a computer: the port cannot be changed in the game, so a second program has to be passed the packets by the first (SimHub's UDP forwarding), which this tracker takes on a port of its choosing | SimHub's own documentation; not yet seen with SimHub |
| Heartbeat payload | one ASCII byte naming the packet kind: `A`, `B` or `~` | corroborated (S1, S5) |
| Packet rate | 60000/1001 ≈ 59.94 per second. Sources say 60. | measured |
| Stream stops without heartbeats | after about 1000 packets, roughly 16 s | corroborated (S1, S5) |

Heartbeat cadence differs between implementations: every 100 received packets (S2),
about once a second (S5), or every 10 seconds (S5). All are inside the 16 s limit.
This project sends one every second, whether or not packets are arriving.

## Finding the console

None of this has been run against a PS5 yet. It is tested against stand-ins that answer
as the sources describe (`tests/test_discover.py`), and is only a convenience: tracking
needs nothing but the console's address.

Two questions are sent together and the answers merged by address
(`telemetry/discover.py`).

**Sony's device discovery protocol**, the one Remote Play clients use.

| Fact | Value | Status |
| --- | --- | --- |
| Search destination | UDP port 9302 for a PS5, 987 for a PS4, to the broadcast address 255.255.255.255 | single source (S7) |
| Search message | `SRCH * HTTP/1.1`, a newline, `device-discovery-protocol-version:00030010`, a newline | single source (S7) |
| Local port | the search is sent from UDP port 9303, which S7 marks as necessary for a PS5 | single source (S7) |
| Reply | to the sender: a status line, `HTTP/1.1 200` when on and `HTTP/1.1 620` in rest mode, then `key:value` lines | single source (S7) |
| Reply fields used | `host-name`, `host-type` (PS5 or PS4), `host-id`, `running-app-name` | single source (S7); the app name's presence on a PS5 is not confirmed |

The Chiaki project's notes add that a console is found only on the same network
segment, when on or in rest mode. `host-id` is used to know the same console again at
a new address, and is kept only in the app's own settings.

**The GT7 heartbeat sent to the broadcast address.** S8 reports that a heartbeat sent
to 255.255.255.255 on port 33739 is answered with telemetry like one sent to the
console itself. A datagram that arrives on port 33740 and decrypts to the packet magic
marks its sender as a console with the game running. Not known: whether two consoles
both answer, and whether a console already streaming to another machine is disturbed.
After a search the console keeps sending to this machine for the 16 s the heartbeat
lasts.

When a tracker is already running it holds port 33740, so only the first question is
asked.

Which console is used without asking: the only one sending telemetry, or failing that
the only one that answered. Otherwise the driver chooses.

## Checked against a PS5 capture

`tests/fixtures/captures/ps5-20261127-154926.gt7cap`, recorded 2026-11-27 with
`tools/record.py`. `tests/test_real_capture.py` asserts each of these.

| Finding | Evidence |
| --- | --- |
| Key, nonce construction, mask for A and magic are right | All 11,227 datagrams are 296 bytes and decrypt to the magic |
| `packet_id` increases by exactly one per packet | 11,227 consecutive ids, none missing or repeated |
| Packets are sent every 1001/60000 s, not every 1/60 s | Mean arrival interval 16.6833 ms (59.9401 per second). The game's own lap timer agrees: 5,029 packets span a lap it reports as 83,900 ms, and 5,029 × 1001/60 = 83,900.5 |
| `last_lap` updates in the same packet in which `lap_count` increases | Both lap completions in the capture |
| `last_lap` is the real elapsed time between lap events | Reported 83,900 and 91,000 ms; arrival times give 83,901 and 91,007 ms |
| `lap_count` is 0 at first and lap times are unset (−1) until set | First 395 packets |
| `total_laps` is 0 outside a lap-count race | Whole capture |
| `total_laps` is the race's lap count in a lap race, from before the start | A 5-lap single-player race at the Nürburgring GP on 2026-12-04: 5 in every packet, the grid included. `lap_count` went to 6 as the fifth lap ended |
| Single-player races are timed at 1/60 s a packet, online lobbies at 1001/60000 | Three single-player races on 2026-12-04: 5,500 packets for a lap reported as 91,655 ms. The lobby recording above: 5,455 packets for 91,000 ms |
| Lap 1 never begins at the finish line | Measured along lap 2 of each recording of 2026-12-04, from where lap 2 began to where the lap counter went 0 to 1: 27 m at Interlagos and 120 m at the Red Bull Ring from standing starts, 236 m at the Nürburgring GP from a rolling start. In the lobby recording of 2026-11-27, out of the pits at the Red Bull Ring, 482 m. Lap 1 is short of a lap by that much |
| A standing start and a rolling start look different with the lap counter at 0 | Standing (Interlagos, Red Bull Ring): the car stood for 612 and 391 packets, then moved 5 m and 4 m and was at about 30 km/h as lap 1 began. Rolling (Interlagos twice, Nürburgring GP): never at a standstill on the road, 164 to 309 m driven, 136 to 146 km/h as lap 1 began. The lobby pit exit looks like a rolling start: 79 km/h, no standstill in the recording |
| Water and oil temperature are the constants 85 and 110 | Whole capture |
| Fuel level falls steadily from a capacity of 100 | 99.92 to 96.10, never increasing |
| Speed equals the length of the velocity vector | Sampled across the capture |
| Gear nibbles: low is current, high 15 means no suggestion | Gears 1 to 5 seen; six descending ratios then zeros |
| `car_code` identifies the car | 3531 throughout, which the public car list names AMG GT3 '20 |
| Position is in metres in a fixed frame per track | The lap events fall on the Red Bull Ring finish line in the public track data, the area covered overlaps that layout's bounding box by 0.99, and the lap driven measures 4,287 m against a listed 4,318 m |

Observed but not yet understood:

- **The first lap did not start where later laps were counted.** `lap_count` went
  from 0 to 1 at a point about 455 m (straight line) from where the next two lap
  events happened, at 79 km/h. The car was already being driven before that: it
  accelerated to 144 km/h and braked to 68 during the 6.6 s of the capture that
  precede the transition. The game reported 83,900 ms for that first lap against
  91,000 for the next one, and did not take it as the best lap. The session was an
  online lobby. What triggers the 0 to 1 transition there is unknown, so lap tracking
  treats lap 1 as a start lap, not a full lap.
- **0x84 and 0x86 read 1 and 1 for the whole capture**, not −1.

Explained by the driver:

- **`best_lap` can hold a lap from before the recording.** It became 91,169 ms
  part-way through the first lap, before any lap had been completed in the capture.
  That was the best lap from an earlier run in the same lobby. The fastest lap of a
  tracked session therefore has to be calculated from recorded laps; `best_lap` is
  only the game's own figure.
- **The reported lap times (1:23.900 and 1:31.000) matched what the game displayed.**

## Learned from a tracked race

A five-minute timed race at Willow Springs (Big Willow) was run with `tools/track.py`
on 2026-11-27. No packets were saved, so this rests on what the tracker stored: the
packet id, tracker time and reported lap time at each lap event. The numbers are in
`tests/test_calc.py` and `tests/test_session.py`.

| Finding | Evidence |
| --- | --- |
| The lap counter goes 0 to 1 at the start of a race, within a few packets of when lap 1 timing begins | The clock started on that packet; the game timed lap 1 at 75,934 ms and the tracker saw it end 75,959 ms later |
| A timed race ends at the first finish-line crossing after the time runs out, and that lap counts | Laps were completed at 75.959, 161.379, 240.392 and 314.783 s of a 300 s race; the result was four laps |
| The lap counter increases at the finishing crossing too | It read 5 after the fourth lap |
| Lap 1 of a race from the grid is a full lap | 75.9 s against 74.3 to 85.3 s for the others, and a full lap of fuel used |
| Track and car recognition work on a second track | Big Willow matched at the first crossing with an overlap of 0.99; car 3531 again |

**The game's clock ran slower than real time in this race.** For laps 2 to 4 the
reported lap time equals packets ÷ 60 to within 8 ms (5,120 packets, 85,340 ms; 4,736,
78,929; 4,459, 74,324), while the tracker's clock measured 67 to 84 ms more per lap,
the 1001/1000 ratio of the packet interval. In the lobby capture the reported lap
times matched real time instead (5,029 packets, 83,900 ms). The race was a
single-player custom race; the capture was an online lobby. That is one example of
each, so "single-player uses the game clock, online uses real time" is a working
explanation, not an established rule.

The tracker does not rely on the explanation. It compares each cleanly observed lap's
reported time with its packet count, which separates the two cases by 1 ms per second
of lap, and sets the session clock to match (`tracking/clockrate.py`). On the game
clock a session lasts 0.1% longer in real time than its nominal length: 0.3 s over five
minutes, 28.8 s over eight hours.

Still assumed: that the race countdown runs on the same clock as the lap times. In this
race the two possibilities put the end of the five minutes 0.3 s apart and no lap
ended in between, so it could not be told. To check, compare the tracker's remaining
time with the in-game countdown late in a long single-player race.

**The pit stop.** The driver pitted at the end of lap 2 for tyres, with no fuel. Lap 2
was 11.0 s slower than lap 4 and used 0.65 l less fuel; lap 3, leaving the pits, was
4.6 s slower. The public track table lists Big Willow's pit-lane loss as 11.0 s. A stop
therefore affects two laps, the one into the pits and the one out, and a stop without
refuelling leaves no trace in the fuel level. No packets were saved from that race; the
next section has a stop that was.

## Learned from a recorded race with a pit stop

On 2026-11-27 the dashboard app tracked a 40-minute single-player race at Le Mans (the
layout with the chicanes) in the AMG GT3 '20, and saved all 156,890 packets, with none
missing. Ten laps were recorded and the race ended on the tenth, which was in progress
when the time ran out. Replayed through the tracker, the projection says 10 laps at
the flag after every lap from lap 2 onward.

**The game's clock again.** Lap times equalled packets ÷ 60, as in the earlier
single-player race. That is two single-player races on the game's clock and one online
lobby on real time.

**The pit stop**, for 17 l of fuel and a change from soft to medium tyres, at the end
of lap 3. Packet numbers are relative to the packet on which the lap counter went from
3 to 4.

| Packets | Time | What the packets show |
| --- | --- | --- |
| −1,920 | −32 s | braking from 238 km/h for the pit entry |
| −1,672 to −1 | 27.9 s | speed exactly 0 at one fixed position, flags `0x01` (no gear). The game shows the drive down the pit lane; telemetry stands still |
| 0 | | lap counter 3 → 4 and `last_lap` updated; position jumps 340 m to the pit box; loading flag set for this one packet |
| +206 to +1,038 | 13.9 s | speed 0 in the box |
| +585 | | all four tyre temperatures go from 69.3, 65.8, 64.7, 62.6 to 59.999 each, in one packet: the tyre change |
| +661 to +1,000 | 5.7 s | fuel rises from 83.04 to 100.00 in steps of 0.051, 0.051 and 0.048 l a packet: 16.96 l in 5.67 s, 2.99 l/s. The race's Refuelling Speed setting was presumably 3 litres/sec |
| +1,034 | | in gear; moving from +1,039 |
| +1,120 | | at 80 km/h the loading flag is set for one packet |

So in this mode the lap counter increases when the car is placed in its box, the lap
into the pits includes the wait before it, and the work is done at the start of the
next lap. Tyre radius did not change with the new tyres.

Those were the only two standstills in the race. The lap into the pits was 271.132 s
and the lap out 269.975 s, against 251.008 s before and an average of 253.348 s over
the three laps after: the stop cost **36.8 s**.

**What a stop looks like, for the detector** (`tracking/pits.py`): the car at a
standstill, and during it either the fuel level rising or the four tyre temperatures
jumping together to one identical value. The 28 s wait before the box has neither and
is not counted. A stop with no fuel and no tyres would not be seen. This is one stop in
one mode at one track; an online lobby has not been recorded.

**Fuel use** was 5.6 to 6.0 l a lap, on a 13.6 km lap.

**The track.** Both Le Mans layouts share a finish line, and their outlines overlap by
more than 99%, so the area covered does not separate them. Lap distance does not
either: the laps measured 13,554 to 13,567 m from speed, against 13,629 m listed for
the layout driven and 13,567 m for the other. What does is that the chicanes reach a
few metres outside the other layout's outline: the first lap went 4.4 m beyond it on
one side, and 0.7 m beyond the chicane layout's. When two layouts fit equally well,
the tracker now picks the one the car stayed inside, allowing 2 m, and if both or
neither hold it, offers the choice to the driver. Replayed, this race is named at the
first crossing of the finish line.

**Position as a signal.** Replayed, the tracker took lap 2 as the racing line, and:

- eight sector gates gave sector times that add up to each lap time;
- the pit stop was seen as the game taking the car over, 27.9 s before the lap counter
  moved, and the car was back on the racing line 55.6 s after leaving it;
- two slow excursions were flagged, on laps 7 and 9, each in the one sector where that
  lap lost time (31.95 s against about 31.0 s, and 34.44 s against about 32.0 s), and
  nowhere else in ten laps.

The car's path in the pit lane is not in this recording, because the game holds the
position still while it shows the drive down the pit lane.

**Tyre temperatures.** In the lobby capture the four values sat at about 60 °C before
the start. Over the two laps the fronts ranged from 53 to 82 °C and the rears from 58
to 62 °C, and no value changed by more than 0.8 °C from one packet to the next. That
fits a surface temperature in °C that moves with cornering and braking load. It has not
been compared with the tyre display in the game, and the packet carries no inner or
core temperature, wear or compound.

**Tyre radius does not show wear.** `tyre_radius` held exactly 0.340 m at the front and
0.3525 m at the rear in every one of the capture's 11,227 packets. Whether tyre wear was
switched on in that lobby is not known, so this does not prove the field never moves,
but nothing in the packet has been seen to change as tyres wear.

## Learned from the recordings of 2026-12-04

Seven recordings from one evening of single-player custom races (Interlagos, the Red
Bull Ring, the Nürburgring GP and one track not recognised), 144,771 packets. Cuts of
three of them are test fixtures (`tests/test_game_modes.py`).

- **Before a race the game drives the car round by itself behind the menu, and the lap
  counter counts.** In those packets the "car on track" flag is clear, the place and
  car count read −1, and `last_lap` carries that demonstration's lap times. One
  recording goes 0 to 1 this way; the tracker took it for the race start. Only packets
  with the flag set are used now: no lap, start or pit stop is read from the others.
- **Two packets with the flag set and the lap counter at 1** come between that
  demonstration and the grid, just before the loading flag. Nothing is to be started on
  so little.
- **The place in the race (0x84) follows the race.** In a 20-car race it went from 10
  on the grid to 1 by the end of lap 1, to 2 while the car stood in its pit box and
  back to 1. In the four-car and two-car races it moved the same way. The car count
  (0x86) held throughout. In the online lobby of 2026-11-27, alone on track, both read
  1.
- **Restarting from the pause menu** shows as the paused flag, then the loading flag
  with the lap counter back at 0, then the grid and a new 0 to 1. Packet ids run on.
- **Joined on lap 2**, `last_lap` already held lap 1's time, and each later lap's time
  arrived with its lap as usual. Nothing in the packet says how long the race has been
  running: the time of day at 0x80 is not the race clock.
- The loading flag also comes on for a packet or two around a pit stop, with the car on
  track and the lap counter unchanged.

## Learned from a night of lobby races

The first whole lobby races recorded: 2026-12-04, one room, eleven races of 1 to 10
laps with up to 16 cars, a different car and track for most, 750,886 packets of kind C
with none lost. Cuts are test fixtures (`tests/test_lobby.py`). The single-player
figures beside them are from that day's other recordings.

**In the room, with no race on**

- In the pits the car is on track with the lap counter at 0, `total_laps` at 0 and the
  lap clock unset. Before the room's first race that evening the counter read −1 in the
  pits instead, and went −1, 0, 1 on the way out.
- The menus between (car choice, settings) clear every flag and set the lap counter,
  `total_laps`, place and car count to −1.
- Arriving anywhere on the road, pits or grid, is one packet with the loading flag.
- **Out of the pits the car stands first, in every one of 28 exits**, for half a second
  to over a minute. The lap counter goes 0 to 1 where the pit lane ends: 28 m from the
  pit box at Eiger Nordwand, 75 m at Big Willow, 124 to 530 m elsewhere, at 58 to 173
  km/h. The lap clock starts from zero on that packet.
- That first lap has a time from the game like any other, from where the pit lane ends
  to the line: 24.1 s at Eiger, and at Sardegna B a second and a half quicker than a
  flying lap. It is not a lap of the track.
- The place (0x84) is the order in the room, moving as cars come and go, and with times
  set it follows the best lap. The car count (0x86) is the cars in the room.

**A race forming, and its start**

- **The grid is announced one second early.** For 60 packets the game repeats the car's
  last state, speed and lap clock frozen, with `total_laps` now set to the race's laps.
  Then one packet with the loading flag, the lap counter at 0 and the car on its grid
  slot. All eleven races were lap races and all eleven gave their lap count this way. A
  timed lobby race has not been recorded.
- **Every start was a rolling one, driven by the game.** The cars stand for about 16 s,
  are driven forward at about 80 km/h for about 13 s, 210 to 270 m, and then the race
  is on: **the lap clock starts there, with the lap counter still at 0.** The counter
  goes to 1 only at the line, 3.3 to 8.9 s and 125 to 316 m later, depending on the
  track and the grid slot. The clock does not restart at the line, so lap 1's time
  from the game includes the run to it.
- So the race began where the lap clock began, not where the lap counter moved. A
  tracker that starts its clock on the counter is those seconds short for the whole
  race. With the short packet (kind A), which has no lap clock, that cannot be seen.
- A single-player rolling start is different: the car is put on the road already
  moving (30 to 167 km/h on the first packet), never stands, and the lap clock starts
  on the packet the counter goes to 1. A single-player standing start: the counter goes
  to 1 exactly one second after the car first moves, 4.3 and 4.7 m on, at about 30 km/h,
  and the game's time for lap 1 is that second longer than the packets since: there too
  the race is timed from before the counter moves. (Those two were recorded with the
  short packet, so the lap clock itself was not seen running.)
- Where the packet has no lap clock, the same thing shows at the end of lap 1: its time
  from the game is longer than the packets counted since the lap counter moved.
- The place on the grid is the grid slot, and from then on it follows the race, lap by
  lap, through every race recorded. The car count falls as cars leave.

**After the flag**

- The lap counter goes one past `total_laps` as the last lap ends (6 of 5), with that
  lap's time. The lap clock then stays at the last lap's time while the game drives the
  car on at 80 km/h, for 11 s to two minutes.
- Leaving is the mirror of arriving: a second with `total_laps` back at 0 and all else
  frozen, the loading packet, and the pits with the lap counter at 0.
- A grid that formed and was abandoned before the line (once, at Yas Marina) goes
  straight from the grid to the menus.

**Other things seen**

- A stop in a lobby race (Road Atlanta, lap 2): the loading flag as the car crosses the
  line in the pit lane, 50 km/h down to a standstill, 6 s standing with the tyre
  temperatures reset and no fuel added, 27 s in the lane. Found from telemetry as a
  single-player stop is.
- The car code changes on the first packet back on the road after the car was changed
  in the menus, with the lap counter at −1 or 0.
- Not seen that night: a grid start in a lobby, a timed lobby race, qualifying, a
  penalty, a pause.

**A grid and a pit box are told apart by where they are** (read on 2026-12-28 from this
night and from 2026-12-07)

- With the lap counter at 0 the game puts the car down with one loading packet, and the
  next packet has its place. On 15 grids that was 0.5 to 6.9 m from the road as the laps
  there were driven. In every pit box it was 10.6 m or more.
- On a rolling start's grid the car stands for about 16 s, is driven off by the game, and
  a timed race's lap clock starts some 13 s later, 3.3 s before the line.
- A timed race called off on its way to the line leaves the "car on track" flag clear and
  the lap counter at −1, 2.6 s after the cars set off in the one recorded. A race stopped
  on lap 2 looked the same. The lap counter went back to 0 with the car in a pit box 50 to
  65 s later.

**What is under each wheel** (0x158, the long packet; read on 2026-12-28)

- Four letters, front left first: T and C in 2,880,668 of 2,903,892 readings with the lap
  counter at 1 or more, and G, D and S in the rest; nothing else, and never 0. C comes on
  the two left or the two right wheels together, as a kerb would.
- On most laps no packet has all four wheels on G, D or S. Where they are, the car slows
  as it would off the road, but for one lap: lap 3 of the race at Eiger Nordwand, all four
  off for 17 packets at a steady 116 km/h, the fastest lap of that race.
- So T is taken for tarmac and C for a kerb. Which of G, D and S is grass, dirt or sand is
  not needed and not checked.

**Tracks lie over each other in the game's coordinates**

- Positions are in each track's own frame, near its origin, so on the map (x and z)
  the road of one track runs along another's. The first lap out of the pits at Sardegna
  Road Track B Reverse stayed within a car's width or two of Laguna Seca's reference
  line for fourteen seconds, and of Interlagos's for thirteen. Between layouts with a
  sector map the longest such stretch at different venues is 315 m.
- Height (y) tells them apart. A car on its own road is within a metre of the mapped
  height on average (up to 4.5 m on Daytona's banking). In the false matches it was 4.4
  m out (Interlagos), 6 to 7 m (Northern Isle) and 21 m (Laguna Seca).
- Layouts of one venue share road at one height for up to 3.6 km (Watkins Glen), 2 km
  (Daytona, Blue Moon Bay), 1.7 km (Grand Valley). Nothing but driving on tells those
  apart.

## Packet kinds

| Kind | Heartbeat | Size | IV mask | Adds | Status |
| --- | --- | --- | --- | --- | --- |
| A | `A` | 296 (0x128) | `0xDEADBEAF` | base packet | corroborated (S1, S2, S5) |
| B | `B` | 316 (0x13C) | `0xDEADBEEF` | 5 floats: steering and body accelerations | corroborated (S1, S5) |
| ~ | `~` | 344 (0x158) | `0x55FABB4F` | pedal bytes, 6 floats | corroborated (S1, S5) |
| C | `C` | 368 (0x170) | `0xDEADBEEF` | lap clock at 0x15C; rest see open questions | size, mask and lap clock borne out by 33 recordings; rest single source (S1) |

The kind of an incoming datagram is chosen by its length. This project requests kind A
by default, because the base packet holds every field the application needs. B and ~
are accepted and their base 296 bytes decoded; their extra bytes are kept raw and not
interpreted.

Kind C is accepted since 2026-12-04, and the tools ask for it, falling back to A when
nothing arrives (`telemetry/receiver.py`). Its base 296 bytes are decoded like any other. Of
its tail only the int32 at 0x15C is interpreted: the clock of the lap in progress in
milliseconds, not positive when the car is not on a lap. The evidence is the 33
calibration recordings in `calibration/`, made on a PS5 on 2026-09-23 with heartbeat
`C`: every datagram was 368 bytes and decrypted with this mask, the value at 0x15C
reads one packet on the first packet of a lap and one more each packet after, and it
stops within a packet of the lap time the game then reports (`tests/test_game_sectors.py`).
The other fields S1 gives for this packet are not read, but for the steering (below) and
the surface under each wheel (0x158, above).

Looked at on 2026-12-05 in one recording (a practice session of 2026-12-04, the 24,581
packets in which the car was above 15 m/s), and not read by the program yet:

- The float at 0x128 runs between −2.8 and +2.7 and follows the car's turning: its
  correlation with yaw rate over speed is 0.93. That is what a steering wheel angle in
  radians would do (161° to one side, 154° to the other).
- The float at 0x130 follows yaw rate times speed (−0.99), as sideways acceleration
  would.
- The floats at 0x160 and 0x164 stay within ±0.22 and follow the yaw rate (0.90 over a
  shorter stretch), as the angles of the two front wheels would. The float at 0x168
  stays between 2.63 and 2.66.

**The value at 0x128 is read since 2026-12-05**, in kind C only, as the steering
wheel's angle in radians (`TelemetryPacket.steering_rad`), and kept in each lap's
trace. Positive is to the left: in the first long lap of each of eight sessions of
2026-12-04, at four tracks, it was positive in under 3% of the packets in which the
car's path was turning clockwise on the map, and the map as drawn (x to the right, z
down) is not a mirror image: Interlagos, Daytona and Laguna Seca run anticlockwise on
it and Road Atlanta, the Red Bull Ring and Watkins Glen clockwise, as they do. It
reached 176° to one side in those laps. Its scale to the degree has not been checked
against a wheel held at a known angle. The values at 0x130, 0x160, 0x164 and 0x168 are
still not read.

## Encryption

Salsa20, 20 rounds, 256-bit key, 8-byte nonce. Corroborated by S1 and S2.

1. Key: the first 32 bytes of the ASCII string `Simulator Interface Packet GT7 ver 0.0`.
2. Read the 4 bytes at offset `0x40` of the datagram as a little-endian uint32, `seed`.
   These bytes are not encrypted.
3. Nonce: `(seed XOR mask)` as 4 little-endian bytes, followed by `seed` as 4
   little-endian bytes.
4. Decrypt the whole datagram.
5. The first 4 bytes of the result must be the little-endian int32 `0x47375330`
   (bytes `30 53 37 47`). Anything else is rejected.

## Base packet layout

Little-endian, packed, 296 bytes. Offsets are derived from the S1 struct. "S2" in the
last column means gt7dashboard reads the same type at the same offset.

| Offset | Type | Field | Meaning | Agreement |
| --- | --- | --- | --- | --- |
| 0x00 | int32 | magic | `0x47375330` | S1, S2 |
| 0x04 | float ×3 | position | metres | S1, S2 |
| 0x10 | float ×3 | velocity | m/s per axis | S1, S2 |
| 0x1C | float ×3 | rotation | pitch, yaw, roll, −1 to 1 | S1, S2 |
| 0x28 | float | orientation_to_north | 1.0 north to 0.0 south | S1 only |
| 0x2C | float ×3 | angular_velocity | rad/s | S1, S2 |
| 0x38 | float | body_height | | S1, S2 |
| 0x3C | float | engine_rpm | | S1, S2 |
| 0x40 | 4 bytes | IV seed | unencrypted, see above | S1, S2 |
| **0x44** | float | **fuel_level** | litres | S1, S2, S4 |
| **0x48** | float | **fuel_capacity** | 100 for most cars, 5 for karts, 0 for EVs | S1, S2, S4 |
| 0x4C | float | speed_mps | metres per second | S1, S2, S4 |
| 0x50 | float | boost | subtract 1 for the gauge reading (×100 kPa) | S1, S2 |
| 0x54 | float | oil_pressure | bar | S1, S2 |
| 0x58 | float | water_temp | constant 85 | S1, S2 |
| 0x5C | float | oil_temp | constant 110 | S1, S2 |
| **0x60** | float ×4 | **tyre_temps** | surface temperature, FL FR RL RR | S1, S2, S4 |
| **0x70** | int32 | **packet_id** | increases by one per packet | S1, S2, S4 |
| **0x74** | int16 | **lap_count** | lap the car is on; 0 before the first lap starts | S1, S2, S3, S4 |
| **0x76** | int16 | **total_laps** | laps in the race; 0 for time trials and endurance races | S1, S2, S3, S4 |
| **0x78** | int32 | **best_lap** | milliseconds, −1 when not set | S1, S2, S3 |
| **0x7C** | int32 | **last_lap** | milliseconds, −1 when not set | S1, S2, S3 |
| 0x80 | int32 | day_progression_ms | in-game time of day; not usable for timing | S1, S2, S3 |
| 0x84 | int16 | pre_race_position | place in the race; it follows the race in single-player races (see "Learned from the recordings of 2026-12-04") | S1, S2, S3 (see conflicts), captures |
| 0x86 | int16 | pre_race_car_count | cars in the race; −1 in a menu | S1, S2, S3 (see conflicts), captures |
| 0x88 | int16 | min_alert_rpm | | S1, S2 |
| 0x8A | int16 | max_alert_rpm | | S1, S2 |
| 0x8C | int16 | calculated_max_speed | | S1, S2 |
| **0x8E** | uint16 | **flags** | bit field, below | S1, S2 (bits 0 and 1) |
| 0x90 | uint8 | gears | low nibble current gear, high nibble suggested gear | S1, S2, S4 |
| 0x91 | uint8 | throttle | 0 to 255 | S1, S2, S4 |
| 0x92 | uint8 | brake | 0 to 255 | S1, S2, S4 |
| 0x93 | uint8 | padding | | S1, S4 |
| 0x94 | float ×3 | road_plane | | S1 only |
| 0xA0 | float | road_plane_distance | | S1 only |
| 0xA4 | float ×4 | wheel_rps | | S1, S2 |
| 0xB4 | float ×4 | tyre_radius | metres | S1, S2 |
| 0xC4 | float ×4 | suspension_height | | S1, S2 |
| 0xD4 | 32 bytes | unknown | not decoded | S1, S2 |
| 0xF4 | float | clutch | 0 to 1 | S1, S2 |
| 0xF8 | float | clutch_engagement | 0 to 1 | S1, S2 |
| 0xFC | float | rpm_after_clutch | | S1, S2 |
| 0x100 | float | transmission_top_speed | | S1 only |
| 0x104 | float ×8 | gear_ratios | | S1, S2 |
| **0x124** | int32 | **car_code** | game's car id; can be overwritten on cars with very many gears | S1, S2, S4 |

Fields in bold are the ones the tracking and prediction layers will use.

### Flags (0x8E)

| Bit | Name | Bit | Name |
| --- | --- | --- | --- |
| 0 | car on track | 6 | handbrake |
| 1 | paused | 7 | lights |
| 2 | loading or processing | 8 | high beam |
| 3 | in gear | 9 | low beam |
| 4 | has turbo | 10 | ASM active |
| 5 | rev limiter alert | 11 | TCS active |

All twelve bits come from S1. S2 independently reads bit 0 as "in race" and bit 1 as
"paused". The recordings of 2026-12-04 bear out bit 0: it is clear while the game shows
the car driving itself round behind a menu, with the lap counter running all the same,
and set for every packet of all five races, pit stops included.

## What the stream does not contain

| Missing | Evidence | Consequence |
| --- | --- | --- |
| Pit lane flag, pit entry or exit | Four independent projects state there is none (S6) | Inferred: service from fuel and tyre temperatures at a standstill, the pit lane from position against the racing line |
| Sector times | No such field in S1 or S2 | Timed by this application through gates placed on the racing line |
| Off-track or track-limits flag | No such field | A slow excursion is inferred from distance to the racing line and speed |
| Current lap time | S3; other tools derive it from packet counts | Any current-lap time is an estimate |
| Race or session elapsed time | No such field in S1 or S2; day progression is time of day (S3) | Session time comes from this application's own clock |
| Track identity | No such field in S1 or S2 | Recognised from position: finish-line crossing and area covered, against a table of known layouts (`data/track_bounds.csv`) |
| Tyre compound or wear | Only surface temperatures exist | Compound is user input |
| Live race position | S1 and S3 say 0x84 is −1 once the race starts; S6 says there is none. The captures say otherwise for single-player races | Shown as the game gives it; not yet seen in a lobby race |
| Driver identity | No such field | Not needed: single-driver tracker |

## Conflicts between sources

1. **0x84 and 0x86.** S1 and S3 describe pre-race values that become −1 at the start.
   S2 and S4 label them current race position and car count. The captures side with S2
   and S4 in single-player races: the place changes as cars are passed, and during a
   pit stop. Passed on to the dashboard as the game's own figure.
2. **Signedness of lap_count.** S1 and S2 read int16. S4 lists uint16 and says the
   value is 65535 when the car is not on track, which is −1 as int16. Decoded as
   signed, so that case reads −1.
3. **"~" pedal bytes at 0x13C.** S1 calls them filtered throttle and brake; one S5
   source calls them raw input before assists. Not decoded.
4. **Second float of the B extension.** S1 calls it steering angular velocity; one S5
   source names the other four floats and leaves this one out. Not decoded.
5. **Packet C.** S1 lists surface type, a current lap time in milliseconds, front
   wheel steering angles, wheelbase and a car category string. Another project
   ([gt7-switch-sim-ddu](https://github.com/d9053326-bot/gt7-switch-sim-ddu)) lists
   aerodynamic downforce and transmission oil temperature at the same offsets. Not
   supported until a capture settles it.

## Open questions that need a real capture

Record with `python -m gt7endurance.tools.record <ps5-ip>`. Each question says what to
do in the game while recording.

1. **Lap boundary.** Answered by the first capture: `last_lap` changes in the same
   packet in which `lap_count` increases. Still open: whether that also holds for a
   lap that ends in the pit lane.
2. **Race start.** Answered for single-player races and for a lobby's rolling start
   (see "Learned from a night of lobby races"): `total_laps` is set a second before a
   lobby's grid, a lobby's rolling start begins its lap clock seconds before the lap
   counter moves, and a pit box can be 28 m from where lap 1 begins (a start is taken
   for a grid's when the car stood and then went no more than 12 m). Still open: a
   grid start in a lobby, with and without the false start check; a timed lobby race,
   which is expected to give no `total_laps`; and what a lobby's qualifying shows.
3. **Timed race.** Answered in part by the tracked race: the lap in progress when the
   time runs out is completed and counts. Still open: `total_laps` and the flags
   during and after the finish, and whether the countdown follows the same clock as
   the lap times (see "Learned from a tracked race").
4. **Pit stop.** Answered for a single-player race by the recorded Le Mans stop (see
   "Learned from a recorded race with a pit stop"): the lap counter increases when the
   car is placed in its box, the loading flag is set for that one packet, tyre
   temperatures reset together and the fuel level climbs. Still open: whether an online
   lobby looks the same, what a stop with no service or with damage repair shows, and
   whether a pit lane driven by the player is found by position as intended. A lobby
   race at Le Mans with one stop would answer the first and the last.
5. **Pause.** Is the paused flag set in an online lobby? Does `packet_id` keep
   increasing while paused?
6. **Packet id resets.** Does `packet_id` restart when a new session loads, or only
   when the game restarts?
7. **Off track.** What is `lap_count` in menus and replays, and is the stream active
   there?
8. **Lap time of 0.** Does the game ever send 0 instead of −1 for an unset lap time?
9. **Packet C.** A `C` heartbeat alone, from the first heartbeat, produces 368-byte
   packets (the calibration recordings), and the value at 0x15C is the lap clock. Asked
   for A and then C together every second, the PS5 sent only 296-byte packets (seven
   sessions, 144,771 packets, on 2026-12-04). Asked for one kind at a time it still sent
   A while the console search was asking for A moments before the receiver started; once
   the search asked for C first, the tracker received C (seen on the dashboard, same
   day). Still open: whether a `C` heartbeat changes a stream already running as A, or
   the kind is fixed by the first heartbeat until the stream lapses; and the car's
   category (0x16C). The surface under each wheel (0x158) is borne out by two evenings'
   recordings.
10. **EV and hybrid fuel.** What do the fuel fields show for those cars?
11. **Finding the console.** Does the PS5 answer the discovery search and the broadcast
    heartbeat as the sources say? Run `python -m gt7endurance.tools.find` with the PS5
    on and GT7 open, then with GT7 closed, then with the PS5 in rest mode.
