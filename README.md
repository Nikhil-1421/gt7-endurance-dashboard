# GT7 Endurance Tracking Dashboard

Tracks a Gran Turismo 7 endurance race from the game's live telemetry: laps, pace, pit
stops, and how many more laps fit in the time remaining.

**Status: milestone 1 of 5.** The telemetry receiver and decoder work and are tested.
Lap tracking, predictions and the dashboard are not built yet. The decoder has been
checked against one PS5 capture; pit stops and race starts have not been captured yet.
See [docs/telemetry-protocol.md](docs/telemetry-protocol.md).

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
src/gt7endurance/tools/
    watch.py        live status in the terminal
    record.py       capture to a file
tests/              174 tests, fixtures (including a PS5 capture), and a fake console
docs/
    assessment.md           architecture, feature mapping, gaps, plan
    telemetry-protocol.md   packet format, sources, open questions
```

## Next

1. Record a capture with a pit stop and a race start, to close the remaining open
   questions in [docs/telemetry-protocol.md](docs/telemetry-protocol.md).
2. Milestone 2: session clock, lap detection, pit detection, storage.

The full plan is in [docs/assessment.md](docs/assessment.md).
