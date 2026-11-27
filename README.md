# GT7 Endurance Tracking Dashboard

Tracks a Gran Turismo 7 endurance race from the game's live telemetry: laps, pace, pit
stops, and how many more laps fit in the time remaining.

**Status: milestone 2 of 5, except pit detection.** Telemetry reception, decoding, the
session clock, lap recording and storage work and are tested, including against a PS5
capture. Automatic pit detection, predictions and the dashboard are not built yet. Pit
stops and race starts have not been captured from the game; see
[docs/telemetry-protocol.md](docs/telemetry-protocol.md).

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Try it against the PS5

The computer and the PS5 must be on the same network, and the computer must allow
incoming UDP on port 33740. Find the PS5's IP address under Settings → Network →
Connection Status → View Connection Status. GT7 needs to be running.

```bash
python -m gt7endurance.tools.watch 192.168.1.42      # live status, one line a second
python -m gt7endurance.tools.record 192.168.1.42     # save raw packets to a .gt7cap file
```

`GT7_IP` in the environment works in place of the argument.

`watch` prints the link status, packet counters, and the lap, lap time, fuel and flag
values from the latest packet. Values are marked "last known" with their age whenever
the link is not live.

## Track a session

```bash
python -m gt7endurance.tools.track 192.168.1.42 480 "Daytona Road Course" "911 RSR"
```

The arguments are the PS5's IP, the session length in minutes, the track and the car.
Press Enter when the race starts to start the session clock. Each completed lap is
printed and stored, with a status line every five seconds. Lap 1 is marked as a start
lap. The current lap time shown is an estimate from packet counts.

Ctrl-C leaves the session running. `python -m gt7endurance.tools.track 192.168.1.42`
resumes it with its clock and laps intact, and records any lap that finished in
between. `python -m gt7endurance.tools.track end` ends it. Sessions are stored in
`data/sessions.db` under the folder you run the command from.

Without a PS5, a fake console streams made-up packets on localhost:

```bash
PYTHONPATH=src:tests python tests/fake_console.py 5 &   # a "lap" every 5 seconds
python -m gt7endurance.tools.watch 127.0.0.1
```

## Layout

```
src/gt7endurance/telemetry/
    protocol.py     ports, key, magic, packet kinds
    crypto.py       Salsa20 decryption
    packet.py       packet layout and decoder
    validation.py   sanity checks on a decoded packet
    state.py        latest valid packet, sequencing, counters
    pipeline.py     decrypt → decode → validate → sequence
    monitor.py      link status from packet arrival times
    receiver.py     UDP socket and heartbeat
    capture.py      record and replay raw datagrams
src/gt7endurance/tracking/
    clock.py        session clock, with recovery after a restart
    laps.py         lap detection
    session.py      clock + laps + storage for one session
src/gt7endurance/storage/
    store.py        SQLite: sessions, laps, pit stops, audit log
src/gt7endurance/tools/
    watch.py        live status in the terminal
    record.py       capture to a file
    track.py        track a session in the terminal
tests/              254 tests, fixtures (including a PS5 capture), and a fake console
docs/
    assessment.md           architecture, feature mapping, gaps, plan
    telemetry-protocol.md   packet format, sources, open questions
```

## Next

1. Record a capture with a pit stop and a race start, to close the remaining open
   questions in [docs/telemetry-protocol.md](docs/telemetry-protocol.md).
2. Pit detection, once there is a capture to build it from.
3. Milestone 3: pace calculations and remaining-lap predictions.

The full plan is in [docs/assessment.md](docs/assessment.md).
