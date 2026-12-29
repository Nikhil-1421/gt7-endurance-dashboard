"""what the tracker said at the moments the walkthroughs stop at, from a real evening.

    PYTHONPATH=src:tests python packaging/walkthrough_states.py <folder of recordings>

plays the recordings of 2026-12-07 (sessions 35, 36 and 37) into the tracker and
keeps its messages in src/gt7endurance/web/walkthrough_states.json. the page
draws them as it draws a live session, so a walkthrough shows the real dashboard
and nothing made up. run again when a state gains or loses something the page
needs; a test compares the two.

each moment is kept as what differs from an earlier one, key by key.
"""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from gt7endurance.storage.store import PRACTICE
from gt7endurance.telemetry.capture import CaptureReader
from test_follow import PS5, Net

OUT = Path(__file__).parent.parent / "src" / "gt7endurance" / "web" / "walkthrough_states.json"
RULES = {"usable_tyres": ["RM", "RS"], "required_tyres": ["RS"], "min_pit_stops": 1,
         "refuel_lps": 7.0}


class Evening:
    """the recordings played one after another into a tracker that was only opened."""

    def __init__(self, recordings: Path):
        self.net = Net(Path(tempfile.mkdtemp()), consoles=[PS5])
        self.recordings, self.kept, self.packet = recordings, {}, None

    @property
    def session(self):
        return self.net.server.session

    async def play(self, number: int):
        """each packet of a recording, handed in at its own time; stops at every tenth."""
        net, base, start = self.net, None, self.net.time.mono
        await net.step()
        for count, (ns, data) in enumerate(CaptureReader(next(self.recordings.glob(f"session-{number}-*")))):
            base = ns if base is None else base
            net.time.follow(start + ns - base)
            net.server.receiver._on_datagram(data, (net.server.console_ip, 0))
            if count % 10 == 0:
                latest = net.server.receiver.pipeline.state.latest
                if latest is not None:
                    yield (ns - base) / 1e9, latest

    def keep(self, name: str) -> None:
        state = json.loads(json.dumps(self.net.server.state()))
        # the parts that are of the computer it is run on, as they are on a driver's own
        state["link"] = {**state["link"], "console": "192.168.1.42", "missed": 0, "kept_awake": "yes"}
        # the strip offering the laps before as practice, as after "No"
        state["practice_offer"] = None
        state["share"] = {**(state.get("share") or {}), "url": "http://192.168.1.20:8379"}
        self.kept[name] = state


async def race(folder: Path) -> dict:
    evening = Evening(folder)
    keep, server = evening.keep, evening.net.server
    async for at, packet in evening.play(35):
        session = evening.session
        if session and "laps" not in evening.kept and len(server.store.laps(session.session_id)) == 3:
            keep("laps")
            await server.cmd_tyres({"cmd": "tyres", "compound": "RM", "from_lap": 1})
            keep("laps_tyres")
    async for at, packet in evening.play(36):
        pass
    refuelled = level = on_lap = since = 0
    async for at, packet in evening.play(37):
        session = evening.session
        if session is None:
            continue
        lap = packet.lap_count or 0
        stop = session.at_a_stop
        if session.on_grid and "grid" not in evening.kept:
            await server.cmd_settings({"cmd": "settings", "settings": RULES, "tyre_life": {"RM": 16, "RS": 14}})
            await server.cmd_tyres({"cmd": "tyres", "compound": "RM"})
            keep("grid")
            session.set_race_length(duration_ms=40 * 60_000)
        if "grid" in evening.kept and session.clock.status == "running":
            if lap != on_lap:
                on_lap, since = lap, at
            # most of the way round a lap, so that every figure has settled
            name = {10: "race", 14: "before_stop", 18: "softs"}.get(lap)
            if name and name not in evening.kept and at - since > 40:
                keep(name)
            if stop and "pits" not in evening.kept:
                keep("pits")
                stint, fuel = session.outlook(), (packet.fuel_level, packet.fuel_capacity)
                session.set_tyres("RS", session.stop_now(stint, session.stint(stint, *fuel), *fuel).from_lap)
                keep("pits_softs")
                level = packet.fuel_level
            elif stop and packet.fuel_level - level > 3.5:
                level = packet.fuel_level
                refuelled += 1
                keep(f"fuel_{refuelled}")
            if "pits" in evening.kept and not stop and "out" not in evening.kept:
                keep("out")
    return evening.kept


async def practice(folder: Path) -> dict:
    """the same drive followed as practice: fourteen laps on each of two compounds."""
    evening = Evening(folder)
    server, tapped = evening.net.server, False
    await evening.net.step()
    await server.cmd_new({"cmd": "new", "ip": PS5.address, "mode": PRACTICE, "compound": "RM",
                          "settings": {**RULES, "tyre_wear": 1, "fuel_use": 1}})
    async for at, packet in evening.play(37):
        session = evening.session
        if not tapped and packet.lap_count == 14 and packet.speed_mps < 1:
            session.set_tyres("RS", packet.lap_count + 1)
            tapped = True
        if tapped and packet.lap_count == 28 and "practice" not in evening.kept:
            evening.keep("practice")
            await server.cmd_tyre_life({"cmd": "tyre_life", "compound": "RS", "laps": 7})
            evening.keep("practice_life")
            break
    return evening.kept


def packed(moments: dict) -> dict:
    """each moment as the keys that differ from the one before it, and that one's name."""
    out, before = {}, None
    for name, state in moments.items():
        if before is None:
            out[name] = {"state": state}
        else:
            out[name] = {"after": before[0], "state": {
                key: value for key, value in state.items() if before[1].get(key) != value}}
        before = (name, state)
    return out


async def main() -> None:
    folder = Path(sys.argv[1])
    moments = await race(folder)
    moments.update(await practice(folder))
    kept = packed(moments)
    text = json.dumps(kept, separators=(",", ":"), ensure_ascii=False)
    OUT.write_text(text + "\n", encoding="utf-8")
    for name, moment in kept.items():
        print(name, len(json.dumps(moment)), sorted(((len(json.dumps(v)), k) for k, v in moment["state"].items()), reverse=True)[:5])
    print(len(text))


if __name__ == "__main__":
    asyncio.run(main())
