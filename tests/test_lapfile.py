"""a lap as a file: written out, read back, and brought in."""

import asyncio
import base64
import json
import zlib

import pytest

from builders import FakeTime
from gt7endurance.storage.store import IMPORTED, SessionConfig
from gt7endurance.tools import serve
from gt7endurance.tracking import lapfile
from gt7endurance.tracking.session import SessionTracker
from gt7endurance.tracking.trace import _HEAD, MAGIC
from test_against import one_corner
from test_game_sectors import send
from test_traces import race


def written(**changes):
    trace = one_corner()
    said = json.loads(lapfile.write(15_000, len(trace), 4, trace, car="AMG GT3 '20", car_code=3352,
                                    track="Big Willow", track_id=122, compound="RS", driver="Nikhil",
                                    written_by="GT7 Endurance Tracker 0.3.0 v0.3.0-b4"))
    for path, value in changes.items():
        at = said
        *first, last = path.split(".")
        for key in first:
            at = at[key]
        at[last] = value
    return json.dumps(said)


def test_a_lap_written_to_a_file_is_read_back_the_same():
    from gt7endurance.tracking.trace import LapTrace
    made = one_corner().with_later(fuel=tuple(60.0 - 0.001 * n for n in range(len(one_corner()))))
    # as a tracker holds it: the single-precision numbers the game sends
    trace = LapTrace.decode(made.encode())
    text = lapfile.write(74_159, 4446, 2, trace, car="Lancer Evolution Final Gr.3", car_code=2185,
                         track="Willow Springs: Big Willow", track_id=122, compound="RS", driver="Nikhil")
    lap = lapfile.read(text)
    assert lap.trace == trace and lap.packed == trace.encode()
    assert (lap.duration_ms, lap.ticks, lap.number) == (74_159, 4446, 2)
    assert (lap.car, lap.car_code, lap.track, lap.track_id, lap.compound, lap.driver) == (
        "Lancer Evolution Final Gr.3", 2185, "Willow Springs: Big Willow", 122, "RS", "Nikhil")
    assert lapfile.file_name("Willow Springs: Big Willow", "Lancer Evolution Final Gr.3", 74_159) \
        == "Willow-Springs-Big-Willow_Lancer-Evolution-Final-Gr-3_1-14-159.gt7lap"
    assert lapfile.file_name("", "", 59_001) == "0-59-001.gt7lap"


@pytest.mark.parametrize("text", [
    "", "not json", "[]", '{"gt7lap": 2}', json.dumps({"gt7lap": 1}),
    written(**{"lap.duration_ms": 0}), written(**{"lap.duration_ms": "74159"}),
    written(**{"lap.ticks": 10 ** 9}), written(**{"lap.ticks": True}),
    written(trace="@@@"), written(trace=base64.b64encode(b"GT7T").decode()),
    written(trace=base64.b64encode(b"nope" + bytes(40)).decode()),
    written(**{"session.car": 5}), written(**{"session.track_id": -1}),
    # a lap of ten packets with the trace of a much longer one
    written(**{"lap.ticks": 10}),
])
def test_a_file_that_is_not_a_lap_is_refused(text):
    with pytest.raises(lapfile.NotALapFile):
        lapfile.read(text)


def test_a_trace_that_unpacks_to_more_than_its_packets_hold_is_refused_unread():
    # twenty megabytes of nothing behind a header that says three packets
    bomb = _HEAD.pack(MAGIC, 1, 3) + zlib.compress(bytes(20_000_000), 9)
    assert len(bomb) < 30_000
    with pytest.raises(lapfile.NotALapFile, match="more than its packets can hold"):
        lapfile.read(written(trace=base64.b64encode(bomb).decode()))
    # names are cut to a line of ordinary characters
    lap = lapfile.read(written(**{"from": "N\n" + "x" * 500, "session.track": "  Big\tWillow  "}))
    assert lap.driver == "N" + "x" * 119 and lap.track == "BigWillow"


def test_a_lap_goes_out_as_a_file_and_comes_in_as_a_lap_of_its_own(tmp_path):
    sent, lead, lap_packets, meta, lap_ms = race("lake_louise_short_track", 1500, 1800)

    async def scenario():
        time, said, other_said = FakeTime(), [], []
        home = serve.Server(tmp_path / "home", send=said.append, mono_ns=time.mono_ns, wall_ms=time.wall_ms)
        session = SessionTracker.create(home.store, SessionConfig(duration_ms=3_600_000), time.mono_ns, time.wall_ms)
        send(session, time, sent)
        session.end()
        quick = home.store.laps(session.session_id)[1]
        await home.cmd_lap_file({"lap_id": quick.id, "from": "Nikhil", "id": 3})
        out = said[-1]
        assert (out["type"], out["id"], out["lap_id"]) == ("lap_file", 3, quick.id)
        assert out["name"].endswith("_1-17-198.gt7lap")
        with pytest.raises(ValueError):
            await home.cmd_lap_file({"lap_id": 9999})

        # another driver's tracker brings it in
        away = serve.Server(tmp_path / "away", send=other_said.append, mono_ns=time.mono_ns, wall_ms=time.wall_ms)
        await away.cmd_lap_import({"text": out["text"], "name": out["name"], "id": 4})
        came = other_said[-1]
        assert (came["type"], came["id"], came["new"], came["duration_ms"], came["from"]) == (
            "lap_imported", 4, True, lap_ms, "Nikhil")
        stored = away.store.session(came["session"])
        assert stored.config.mode == IMPORTED and away.store.running_session() is None
        assert away.store.lap_trace(came["lap_id"]) == home.store.lap_trace(quick.id)
        kept, _ = away.store.lap(came["lap_id"])
        assert (kept.duration_ms, kept.ticks, kept.lap_number, kept.source) == (lap_ms, quick.ticks, 2, "imported")
        # the same file again is the lap that is already there
        await away.cmd_lap_import({"text": out["text"], "name": "again.gt7lap"})
        assert (other_said[-1]["new"], other_said[-1]["lap_id"]) == (False, came["lap_id"])
        assert len(away.store.sessions()) == 1
        # a file that is not a lap is refused, and nothing is kept of it
        with pytest.raises(ValueError):
            await away.cmd_lap_import({"text": "{}", "name": "x.gt7lap"})
        assert len(away.store.sessions()) == 1

        # it is in the list of sessions as what it is, and its lap can be looked at
        await away.cmd_history({})
        (listed,) = other_said[-1]["sessions"]
        assert listed["mode"] == IMPORTED and listed["imported"] == {"file": out["name"], "from": "Nikhil"}
        assert (listed["laps"], listed["best_ms"]) == (1, lap_ms)
        await away.cmd_review({"session_id": came["session"]})
        (row,) = other_said[-1]["laps"]
        assert row["counts"] and row["traced"] and row["kind"] == "normal"

        # driven at the same track, it is offered to compare with but is not the lap to beat
        # unless it is chosen
        drive = SessionTracker.create(away.store, SessionConfig(duration_ms=3_600_000), time.mono_ns, time.wall_ms)
        send(drive, time, sent)
        track_id, car_code = away.store.session(drive.session_id).track_id, away.store.session(drive.session_id).car_code
        assert away.store.best_laps(car_code or 0, stored.track_id or 0, drive.session_id) == []
        if track_id is not None and track_id == stored.track_id:
            assert [found[0].id for found in away.store.laps_at(track_id, drive.session_id)] == [came["lap_id"]]
        drive.set_reference(came["lap_id"])
        assert drive.delta()["reference"]["lap_id"] == came["lap_id"] and drive.delta()["reference"]["chosen"]
        # and one lap can be set against the other
        own = away.store.laps(drive.session_id)[2]
        await away.cmd_compare({"a": came["lap_id"], "b": own.id})
        assert other_said[-1]["lap"][0]["against"] == "5.000 s slower"

    asyncio.run(scenario())
