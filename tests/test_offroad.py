"""laps on which all four wheels left the road, from what the long packet says is under them.

the recording is lap 3 of a lobby race at eiger nordwand, 2026-12-04, with a second of the
laps either side: the fastest lap of that race, and a corner cut, all four wheels off the
road for 17 packets in a row at a steady 116 km/h.
"""

import asyncio
import sqlite3
from pathlib import Path

import pytest

import packed
from test_game_modes import MOVING, events, packets, rig, tracker
from gt7endurance.calc.pace import PaceLap, summarise
from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.telemetry import crypto
from gt7endurance.telemetry.capture import CaptureWriter
from gt7endurance.telemetry.packet import decode
from gt7endurance.telemetry.protocol import KIND_A
from gt7endurance.tracking import refill, review
from gt7endurance.tracking.offroad import OffRoad, from_recording

CORNER_CUT = Path(__file__).parent / "fixtures" / "captures" / "ps5-lobby-corner-cut-20261204.gt7p"
OFF_MS = 284


def test_a_wheel_on_the_road_or_a_kerb_is_not_leaving_it():
    off = OffRoad(whole=True)
    for under in (b"TTTT", b"CGCG", b"GGGC", b"GSDT") * 20:
        assert not off.feed(under)
    assert off.ms() == 0


def test_a_moment_in_the_air_over_a_kerb_is_not_leaving_it_and_a_tenth_of_a_second_is():
    off = OffRoad(whole=True)
    for under in [b"GGGG"] * 5 + [b"TCTC"]:
        assert not off.feed(under)
    assert off.ms() == 0
    assert [off.feed(b"GGSG") for _ in range(17)] == [False] * 5 + [True] * 12
    # all of it is counted once it is long enough to count
    assert off.ms() == OFF_MS


def test_a_lap_not_wholly_seen_is_only_ever_known_to_have_left_the_road():
    assert OffRoad().ms() is None
    short = OffRoad(whole=True)
    short.feed(b"TTTT")
    short.feed(None)
    assert short.ms() is None
    late = OffRoad()
    for _ in range(10):
        late.feed(b"GGGG")
    assert late.ms() == 167


def test_the_long_packet_says_what_is_under_each_wheel():
    plain = packed.unpack(CORNER_CUT.read_bytes())
    assert decode(plain[0]).surfaces == b"TTTT"
    assert decode(plain[0][:KIND_A.size]).surfaces is None


def test_a_lap_keeps_how_long_it_was_off_the_road(tmp_path):
    store, session, said, send, time = tracker(tmp_path, SessionConfig())
    send(packed.datagrams(CORNER_CUT))
    lap = store.laps(session.session_id)[-1]
    assert (lap.duration_ms, lap.off_road_ms, lap.barred) == (69_455, OFF_MS, True)


def test_with_the_short_packet_it_is_not_known(tmp_path):
    short = [crypto.encrypt(crypto.decrypt(d)[1][:KIND_A.size], 0x3000 + n)
             for n, d in enumerate(packed.datagrams(CORNER_CUT))]
    store, session, said, send, time = tracker(tmp_path, SessionConfig())
    send(short)
    lap = store.laps(session.session_id)[-1]
    assert (lap.off_road_ms, lap.barred) == (None, False)


def test_the_fastest_lap_is_the_fastest_that_kept_to_the_road():
    laps = [PaceLap(1, 2, 90_000), PaceLap(1, 3, 88_000, barred=True), PaceLap(1, 4, 91_000)]
    found = summarise(laps, 5)
    assert found.fastest_ms == 90_000
    # it was driven, so the averages and the last lap have it
    assert (found.eligible_laps, float(found.overall_ms)) == (3, pytest.approx(89_666.67, abs=0.01))
    assert summarise([laps[1]], 5).fastest_ms is None


def lapped(tmp_path):
    """a server with a session of four laps, the third the quickest and off the road."""
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 300), (3, 90_000, 300),
                            (4, 88_000, 300), (5, 91_000, 60)], **MOVING))
        return server, said

    server, said = asyncio.run(scenario())
    laps = {lap.lap_number: lap.id for lap in server.store.laps(1)}
    server.store.tell_off_road({laps[3]: 284, laps[2]: 0}, "a recording")
    return server, said, laps


def test_the_driver_can_let_such_a_lap_stand_and_take_it_back(tmp_path):
    server, said, laps = lapped(tmp_path)

    def best():
        return review.session(server.store, 1)["session"]["best_ms"], \
            server.state()["pace"]["fastest_ms"]

    assert best() == (90_000, 90_000)
    asyncio.run(server.cmd_mark({"cmd": "mark", "lap_id": laps[3], "off_road_allowed": True}))
    assert best() == (88_000, 88_000)
    asyncio.run(server.cmd_mark({"cmd": "mark", "lap_id": laps[3], "off_road_allowed": False}))
    assert best() == (90_000, 90_000)
    # both are on the record, and the lap's time was never touched
    assert len(events(server.store, 1, "off_road_allowed")) == 1
    assert len(events(server.store, 1, "off_road_barred")) == 1
    assert {l.lap_number: l.duration_ms for l in server.store.laps(1)}[3] == 88_000
    with pytest.raises(ValueError, match="not seen to leave the road"):
        asyncio.run(server.cmd_mark({"cmd": "mark", "lap_id": laps[2], "off_road_allowed": True}))


def test_a_lap_of_a_session_long_over_can_be_left_out_and_counted_again(tmp_path):
    server, said, laps = lapped(tmp_path)
    asyncio.run(server.cmd_end({"cmd": "end"}))
    assert server.session is None
    asyncio.run(server.cmd_mark({"cmd": "mark", "lap_id": laps[2], "excluded": True}))
    assert said[-1] == {"type": "marked", "lap_id": laps[2], "session_id": 1}
    found = review.session(server.store, 1)
    assert found["session"]["best_ms"] == 91_000
    assert found["figures"]["counted"] == 2
    asyncio.run(server.cmd_mark({"cmd": "mark", "lap_id": laps[2], "excluded": False}))
    assert review.session(server.store, 1)["session"]["best_ms"] == 90_000
    with pytest.raises(ValueError, match="there is no lap 999"):
        asyncio.run(server.cmd_mark({"cmd": "mark", "lap_id": 999, "excluded": True}))


def test_laps_recorded_before_this_are_told_from_their_recording_once(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        datagrams = packed.datagrams(CORNER_CUT)
        await send(datagrams)
        # as an earlier version left it: the lap with nothing said, and its recording
        server.store._db.execute("update laps set off_road_ms = null")
        server.captures.mkdir(parents=True, exist_ok=True)
        with CaptureWriter(server.captures / "session-1-20261204-213834.gt7cap") as writer:
            for n, datagram in enumerate(datagrams):
                writer.write(datagram, n * 16_683_333)
        return server, await server.read_off_road(), await server.read_off_road()

    server, first, second = asyncio.run(scenario())
    assert (first, second) == (1, 0)
    lap = server.store.laps(1)[-1]
    assert lap.off_road_ms == OFF_MS
    assert events(server.store, 1, "off_road_found")[0]["laps"] == [3]
    assert list(refill.done(server.captures, refill.DONE_OFF_ROAD)) == [
        "session-1-20261204-213834.gt7cap"]


def test_a_lap_with_packets_missing_from_its_recording_is_not_answered_for(tmp_path):
    datagrams = packed.datagrams(CORNER_CUT)
    ended = next(decode(crypto.decrypt(d)[1]).packet_id for d in reversed(datagrams)
                 if decode(crypto.decrypt(d)[1]).lap_count == 3) + 1
    whole, holed = tmp_path / "whole.gt7cap", tmp_path / "holed.gt7cap"
    for path, kept in ((whole, datagrams), (holed, datagrams[:3000] + datagrams[3010:])):
        with CaptureWriter(path) as writer:
            for n, datagram in enumerate(kept):
                writer.write(datagram, n)
    assert from_recording(whole, {ended: 7}) == {7: OFF_MS}
    assert from_recording(holed, {ended: 7}) == {}


def test_a_database_from_before_opens_with_nothing_said_of_its_laps(tmp_path):
    server, said, laps = lapped(tmp_path)
    path = tmp_path / server.database.relative_to(tmp_path)
    server.store.close()
    raw = sqlite3.connect(path)
    raw.execute("alter table laps drop column off_road_ms")
    raw.execute("alter table laps drop column off_road_allowed")
    raw.execute("alter table sessions drop column fuel_capacity")
    raw.execute("pragma user_version = 15")
    raw.commit()
    raw.close()
    store = Store(path)
    assert [(l.off_road_ms, l.barred) for l in store.laps(1)] == [(None, False)] * 4
