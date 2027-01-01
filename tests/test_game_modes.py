"""how a session starts, joins and starts again, in whatever the game is doing.

three recordings from a ps5 on 2026-12-04, each cut from what the tracker kept:

  before the start   the minute before a custom race: the car driving itself round
                     behind the menu with the lap counter running, the grid, a pause,
                     and the start. the tracker of that day took the first for a start.
  joined on lap 2    tracking begun with a race already on its second lap. that day's
                     tracker waited for a start that had been and gone.
  race restarted     a start, most of a lap, a pause, and the race begun again from
                     the pause menu.
"""

import asyncio
import math
import struct
from pathlib import Path

import pytest

import packed
from builders import OFFSETS, TICK_NS, FakeTime, build_datagram
from gt7endurance import catalog
from gt7endurance.telemetry import crypto
from gt7endurance.telemetry.capture import CaptureReader
from gt7endurance.storage.store import PRACTICE, QUALIFYING, SessionConfig, Store
from gt7endurance.telemetry.pipeline import TelemetryPipeline
from gt7endurance.telemetry.receiver import TelemetryReceiver
from gt7endurance.tools import serve
from gt7endurance.tracking.clock import RUNNING
from gt7endurance.tracking.session import JOIN_STEADY_PACKETS, SessionTracker

CAPTURES = Path(__file__).parent / "fixtures" / "captures"
BEFORE_THE_START = CAPTURES / "ps5-before-the-start-20261204.gt7p"
JOINED_ON_LAP_2 = CAPTURES / "ps5-joined-on-lap-2-20261204.gt7p"
RACE_RESTARTED = CAPTURES / "ps5-race-restarted-20261204.gt7p"
# a lap of sugo, the menus after it with the game driving laps of its own, and the start of a
# run at autumn ring, 2026-12-31
MENU_LAPS = CAPTURES / "ps5-menu-laps-20261231.gt7p"
# laps in an online lobby with no race on: the red bull ring in an amg gt3, 2026-11-27
IN_THE_ROOM = CAPTURES / "ps5-20261127-154926.gt7cap"

ON_THE_ROAD, IN_A_MENU = 1, 0


def tracker(tmp_path, config=SessionConfig(duration_ms=600_000)):
    time = FakeTime()
    store = Store(tmp_path / "sessions.db", wall_ms=time.wall_ms)
    session = SessionTracker.create(store, config, time.mono_ns, time.wall_ms)
    said = []
    session.on_change = said.append
    pipeline = TelemetryPipeline(on_sample=session.on_sample)

    def send(datagrams):
        for datagram in datagrams:
            time.follow(time.mono + TICK_NS)
            pipeline.feed(datagram, time.mono)

    return store, session, said, send, time


def rig(tmp_path):
    """a server with no network: packets are handed to whichever session it has attached."""
    time = FakeTime()
    said = []
    server = serve.Server(tmp_path, send=said.append, mono_ns=time.mono_ns, wall_ms=time.wall_ms)
    pipeline = TelemetryPipeline(
        on_sample=lambda sample: server.session and server.session.on_sample(sample))

    async def attach(session, ip):
        server.console_ip = ip
        server.receiver = TelemetryReceiver(ip, pipeline, clock_ns=time.mono_ns)
        server.switch(session)

    async def detach():
        server.receiver = None

    server.attach, server.detach = attach, detach

    async def send(datagrams):
        for datagram in datagrams:
            time.follow(time.mono + TICK_NS)
            pipeline.feed(datagram, time.mono)

    return server, said, send, time


def packets(steps, first_id=1000, **fields):
    """datagrams from (lap count, last lap, how many) steps, packet ids running on."""
    out, packet_id = [], first_id
    for lap_count, last_lap, count in steps:
        for _ in range(count):
            out.append(build_datagram(packet_id=packet_id, lap_count=lap_count,
                                      last_lap_raw=-1 if last_lap is None else last_lap,
                                      **{"flags": ON_THE_ROAD, **fields}))
            packet_id += 1
    return out


def remade(datagrams, add_to_id=0, **fields):
    """recorded datagrams with fields of each packet set to something else."""
    out = []
    for n, datagram in enumerate(datagrams):
        plain = bytearray(crypto.decrypt(datagram)[1])
        for name, value in fields.items():
            struct.pack_into("<" + OFFSETS[name][1], plain, OFFSETS[name][0], value)
        offset, fmt = OFFSETS["packet_id"]
        packet_id = struct.unpack_from("<" + fmt, plain, offset)[0] + add_to_id
        struct.pack_into("<" + fmt, plain, offset, packet_id)
        out.append(crypto.encrypt(bytes(plain), 0x2000 + n))
    return out


def events(store, session_id, kind):
    return [e.payload for e in store.events(session_id) if e.type == kind]


def notices(said):
    return [m["message"] for m in said if isinstance(m, dict) and m.get("type") == "notice"]


# before the start

def test_the_games_own_laps_behind_the_menu_are_not_laps_of_the_session_before_them(tmp_path):
    """sugo driven, then the menus of autumn ring, then its start. two packets carry the driver's
    flag and the menu's lap counter, on lap 4 with a 1:13.010 done."""
    store, session, said, send, time = tracker(tmp_path, SessionConfig(duration_ms=None))
    datagrams = packed.datagrams(MENU_LAPS)
    before_the_car = datagrams[:-160]
    send(before_the_car)
    assert session.clock.status == RUNNING
    assert [lap.duration_ms for lap in store.laps(session.session_id)] == [83_612]
    send(datagrams[-160:])
    assert [lap.duration_ms for lap in store.laps(session.session_id)] == [83_612]
    # lap 1 of the next run is being driven, with nothing carried over from the menu
    assert (session.laps.lap_count, session.laps.run) == (1, 2)


def test_a_lap_counter_that_ran_on_is_believed_once_the_car_is_back_on_the_road(tmp_path):
    store, session, said, send, time = tracker(tmp_path)
    send(packets([(0, None, 90), (1, None, 60), (2, 80_000, 60)]))
    send(packets([(3, 81_000, 60)], first_id=1210, flags=IN_A_MENU))
    send(packets([(3, 81_000, 30)], first_id=1270))
    assert [lap.duration_ms for lap in store.laps(session.session_id)] == [80_000]
    send(packets([(3, 81_000, 1)], first_id=1300))
    assert [lap.duration_ms for lap in store.laps(session.session_id)] == [80_000, 81_000]


def test_the_car_driving_itself_behind_the_menu_starts_nothing(tmp_path):
    store, session, said, send, time = tracker(tmp_path)
    send(packed.datagrams(BEFORE_THE_START))
    # one start, on the packet where the lap counter went 0 to 1 with the car on the road
    (started,) = events(store, session.session_id, "session_started")
    # from a standstill on the grid: the car had stood there for ten seconds
    assert started == {"trigger": "lap_counter_0_to_1", "packet_id": 154934,
                       "transition_observed": True, "start": "standing"}
    # nine seconds of lap 1 follow it in the recording
    assert session.clock.elapsed_ms() == pytest.approx(9_000, abs=20)
    assert store.laps(session.session_id) == [] and session.joined_on_lap is None


def test_two_packets_on_the_road_between_menus_do_not_start_a_practice_session(tmp_path):
    store, session, said, send, time = tracker(tmp_path, SessionConfig(mode=PRACTICE))
    send(packed.datagrams(BEFORE_THE_START))
    (started,) = events(store, session.session_id, "session_started")
    assert (started["trigger"], started["packet_id"]) == ("lap_counter_0_to_1", 154934)


def test_laps_counted_off_the_road_are_not_laps(tmp_path):
    store, session, said, send, time = tracker(tmp_path)
    send(packets([(0, None, 5), (1, None, 600), (2, 80_000, 300)]))
    assert [l.lap_number for l in store.laps(session.session_id)] == [1]
    # the driver leaves the race and the game shows a car lapping behind its menu
    send(packets([(2, 80_000, 100), (3, 61_000, 100), (4, 62_000, 100)], first_id=5000,
                 flags=IN_A_MENU))
    assert [l.lap_number for l in store.laps(session.session_id)] == [1]
    # back in the race: the lap that then ends was not watched all the way round
    send(packets([(2, 80_000, 200), (3, 95_000, 10)], first_id=9000))
    laps = store.laps(session.session_id)
    assert [(l.lap_number, l.duration_ms, l.ticks) for l in laps] == [
        (1, 80_000, 600), (2, 95_000, None)]
    assert store.traced_laps(session.session_id).keys() == {laps[0].id}


# joining a race that is under way

def test_a_session_begun_on_lap_2_joins_the_race_at_lap_3(tmp_path):
    store, session, said, send, time = tracker(tmp_path)
    sent = packed.datagrams(JOINED_ON_LAP_2)
    send(sent[:200])
    assert session.clock.status == "not_started" and session.armed_lap_count == 2
    send(sent[200:])

    (started,) = events(store, session.session_id, "session_started")
    assert started == {"trigger": "joined_under_way", "packet_id": 99670,
                       "transition_observed": True, "lap_count": 2,
                       "laps_before": 2, "last_lap_ms": 98908}
    assert session.joined_on_lap == 2
    laps = store.laps(session.session_id)
    # lap 2 has the game's own time and was not seen whole; lap 3 was, every packet of it
    assert [(l.lap_number, l.duration_ms, l.kind, l.ticks is not None) for l in laps] == [
        (2, 98_908, "normal", False), (3, 79_043, "normal", True)]
    assert store.traced_laps(session.session_id).keys() == {laps[1].id}
    # two laps had gone by at the join; the clock takes both to have been as long as lap 2
    (estimate,) = events(store, session.session_id, "clock_estimated")
    assert estimate == {"laps_before": 2, "lap_ms": 98_908, "adjust_ms": 197_816}
    assert laps[0].completed_elapsed_ms == 0
    # lap 3 showed the race to be on the game's clock, a thousandth slower than real time
    assert session.clock_mode == "game"
    since = (104413 + 120 - 99670) * 1001 / 60 * float(session.clock.rate)
    assert session.clock.elapsed_ms() == pytest.approx(197_816 + since, abs=20)
    assert any("joined the race as lap 3 began" in text for text in said)


def test_joining_carries_over_a_restart_of_the_app(tmp_path):
    store, session, said, send, time = tracker(tmp_path)
    send(packed.datagrams(JOINED_ON_LAP_2)[:2000])
    again = SessionTracker.resume(store, session.session_id, time.mono_ns, time.wall_ms)
    assert again.joined_on_lap == 2 and again.clock.status == "running"


def test_practice_and_qualifying_join_partway_round_a_lap(tmp_path):
    for number, mode in enumerate((PRACTICE, QUALIFYING)):
        (tmp_path / str(number)).mkdir()
        store, session, said, send, time = tracker(tmp_path / str(number), SessionConfig(mode=mode))
        send(packets([(4, 70_000, JOIN_STEADY_PACKETS)]))
        assert session.clock.status == "not_started"
        send(packets([(4, 70_000, 5), (5, 71_500, 300)], first_id=1000 + JOIN_STEADY_PACKETS))
        (started,) = events(store, session.session_id, "session_started")
        assert (started["trigger"], started["lap_count"]) == ("joined_under_way", 4)
        # no race clock to line up, so none is estimated
        assert events(store, session.session_id, "clock_estimated") == []
        assert [(l.lap_number, l.duration_ms) for l in store.laps(session.session_id)] == [
            (4, 71_500)]


def test_a_paused_game_is_not_joined(tmp_path):
    store, session, said, send, time = tracker(tmp_path, SessionConfig(mode=PRACTICE))
    send(packets([(4, 70_000, 3 * JOIN_STEADY_PACKETS)], flags=ON_THE_ROAD | 2))
    assert session.clock.status == "not_started"


# a race begun again

def test_a_race_restarted_before_a_lap_was_done_waits_for_the_new_start(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 10, "compound": "RH"})
        await send(packed.datagrams(RACE_RESTARTED))
        return server, said

    server, said = asyncio.run(scenario())
    store, session = server.store, server.session
    # the same session, started twice: the first start was taken back
    assert session.session_id == 1 and len(store.sessions()) == 1
    assert [e["packet_id"] for e in events(store, 1, "session_started")] == [142535, 149330]
    assert len(events(store, 1, "start_withdrawn")) == 1
    assert session.clock.status == "running" and store.laps(1) == []
    assert session.clock.elapsed_ms() == pytest.approx((150844 - 149330) * 1001 / 60, abs=40)
    # the tyres entered for the start still stand
    assert [(s.run, s.from_lap, s.compound) for s in store.tyre_sets(1)] == [(1, 1, "RH")]
    assert "back on the grid before a lap was done: waiting for the start again" in notices(said)


def test_a_race_restarted_after_laps_is_ended_and_another_waits_in_its_place(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({
            "cmd": "new", "ip": "192.0.2.1", "minutes": 45, "compound": "RM",
            "expected_lap_ms": 81_000, "settings": {"refuel_lps": 3.0, "min_pit_stops": 1},
            "tyre_life": {"RM": 12}})
        await send(packets([(0, None, 5), (1, None, 600), (2, 80_000, 600), (3, 79_000, 300)]))
        first = server.state()
        # the pause menu's restart: a grid again
        await send(packets([(0, None, 120)], first_id=20_000))
        waiting = server.state()
        await send(packets([(1, None, 600), (2, 80_500, 5)], first_id=20_120))
        return server, said, first, waiting

    server, said, first, waiting = asyncio.run(scenario())
    store = server.store
    old, new = store.session(1), store.session(2)
    assert first["session"]["id"] == 1 and len(first["laps"]) == 2
    assert old.clock.ended_elapsed_ms is not None and len(store.laps(1)) == 2
    assert (waiting["session"]["id"], waiting["session"]["status"]) == (2, "not_started")
    # nothing is typed again
    assert new.config == old.config
    assert new.race_settings == old.race_settings and new.tyre_life == {"RM": 12}
    assert [(s.from_lap, s.compound) for s in store.tyre_sets(2)] == [(1, "RM")]
    assert events(store, 2, "follows") == [{"session": 1, "why": "race restarted"}]
    assert any("back on a grid: session 1 ended with 2 laps" in n for n in notices(said))
    # and the new one starts on the new start
    assert server.session.session_id == 2 and server.session.clock.status == "running"
    assert [(l.lap_number, l.duration_ms) for l in store.laps(2)] == [(1, 80_500)]


MOVING = {"speed_mps": 40.0}


def test_a_night_of_races_is_followed_with_the_tracker_started_once(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "compound": "RM",
                              "settings": {"refuel_lps": 3.0}})
        # a two-lap race in one car, run to the flag, with the place in it changing
        await send(packets([(0, None, 5), (1, None, 600)], total_laps=2, car_code=3221,
                           pre_race_position=6, pre_race_car_count=12, **MOVING))
        await send(packets([(2, 80_000, 600), (3, 79_000, 60)], first_id=3000, total_laps=2,
                           car_code=3221, pre_race_position=4, pre_race_car_count=12, **MOVING))
        first = server.state()
        # the room between races: the game shows something else, then laps round the track
        # with no race on
        await send(packets([(3, 79_000, 60)], first_id=5000, flags=IN_A_MENU))
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 300), (3, 90_000, 60)],
                           first_id=6000, car_code=954, **MOVING))
        warming_up = server.state()
        # the next race forms: three laps, as the game says from the grid
        await send(packets([(0, None, 30)], first_id=9000, total_laps=3, car_code=954))
        on_the_grid = server.state()
        await send(packets([(1, None, 600), (2, 70_000, 30)], first_id=9030, total_laps=3,
                           car_code=954, pre_race_position=2, pre_race_car_count=12, **MOVING))
        return server, said, first, warming_up, on_the_grid, server.state()

    server, said, first, warming_up, on_the_grid, second = asyncio.run(scenario())
    store = server.store
    assert first["session"]["finished"] and first["session"]["race_laps"] == 2
    assert not first["session"]["warm_up"]
    # each lap has the place the car was in as it ended
    assert [(l["number"], l["position"], l["cars"]) for l in first["laps"]] == [
        (1, 4, 12), (2, 4, 12)]
    # three sessions: the race, the laps in the room between races, the next race
    assert [s.id for s in store.sessions()] == [3, 2, 1]
    assert [e["why"] for n in (2, 3) for e in events(store, n, "follows")] == [
        "race over", "race after a warm-up"]
    # the laps between races are a warm-up: recorded, with nothing counted down
    assert (warming_up["session"]["id"], warming_up["session"]["warm_up"]) == (2, True)
    assert warming_up["session"]["race_laps"] is None and len(warming_up["laps"]) == 2
    assert warming_up["projection"]["at_pace"] is None
    assert not warming_up["session"]["finished"]
    # the grid of the next race ends it, before a lap of that race is driven
    assert (on_the_grid["session"]["id"], on_the_grid["session"]["status"]) == (3, "not_started")
    assert on_the_grid["session"]["race_laps"] == 3
    assert store.session(2).clock.ended_elapsed_ms is not None and len(store.laps(2)) == 2
    # the race has its own distance from the game, its own car, and nothing carried over
    # about tyres or the track
    assert (second["session"]["id"], second["session"]["race_laps"]) == (3, 3)
    assert second["session"]["car_code"] == 954 and second["session"]["status"] == "running"
    assert not second["session"]["warm_up"]
    assert store.tyre_sets(3) == [] and store.session(3).race_settings["refuel_lps"] == 3.0
    assert [(l["number"], l["position"]) for l in second["laps"]] == [(1, 2)]
    texts = notices(said)
    assert any("race over: session 1 ended with 2 laps" in n for n in texts)
    assert any("laps with no race on: recorded as laps" in n for n in texts)
    assert any("a race is forming: the warm-up, session 2, ended with 2 laps" in n for n in texts)


def test_a_timed_race_from_the_grid_is_picked_out_of_a_warm_up(tmp_path):
    """no distance from the game and none typed: what marks the race is the start itself."""
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 60)], **MOVING))
        warm_up = server.state()["session"]
        # back to the pits, out again: another run of the warm-up, not a race
        await send(packets([(0, None, 30), (1, None, 300), (2, 96_000, 60)], first_id=3000,
                           **MOVING))
        still = server.state()["session"]
        # then the grid: two seconds at a standstill, away, and lap 1 begins a few metres on
        await send(packets([(0, None, 120)], first_id=6000, speed_mps=0.0))
        await send(packets([(0, None, 20), (1, None, 600), (2, 88_000, 30)], first_id=6120,
                           speed_mps=8.0))
        return server, said, warm_up, still, server.state()

    server, said, warm_up, still, race = asyncio.run(scenario())
    store = server.store
    assert (warm_up["id"], warm_up["warm_up"], warm_up["start"]) == (1, True, "rolling")
    assert (still["id"], still["warm_up"]) == (1, True)
    assert [(l.run, l.lap_number) for l in store.laps(1)] == [(1, 1), (2, 1)]
    # the race is a session of its own, started on the packet lap 1 began on
    assert (race["session"]["id"], race["session"]["warm_up"], race["session"]["start"]) == (
        2, False, "standing")
    (started,) = events(store, 2, "session_started")
    assert (started["packet_id"], started["start"]) == (6140, "standing")
    assert [(l.lap_number, l.duration_ms, l.ticks) for l in store.laps(2)] == [(1, 88_000, 600)]
    assert store.session(1).clock.ended_elapsed_ms is not None
    assert any("a race has started from the grid" in n for n in notices(said))


def test_laps_taken_for_a_warm_up_can_be_said_to_be_the_race(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 60)], **MOVING))
        before = server.state()["session"]["warm_up"]
        await server.cmd_take_as_race({"cmd": "take_as_race"})
        again = server.resumed(1)
        return before, server.state()["session"]["warm_up"], again.warm_up

    assert asyncio.run(scenario()) == (True, False, False)


def test_a_length_typed_for_the_night_does_not_make_races_of_the_laps_between(tmp_path):
    """a lobby that gives no distance: the driver types it once, and it holds for each
    race without turning the laps in the room into one."""
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "laps": 2})
        grid = lambda first: packets([(0, None, 120)], first_id=first, speed_mps=0.0)
        await send(grid(1000))
        await send(packets([(1, None, 600), (2, 80_000, 600), (3, 79_000, 60)], first_id=1120,
                           speed_mps=8.0))
        first = server.state()["session"]
        # the room: a menu, then out of the pits and round
        await send(packets([(3, 79_000, 60)], first_id=3000, flags=IN_A_MENU))
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 60)], first_id=4000,
                           **MOVING))
        between = server.state()["session"]
        # and the next race, from its grid
        await send(grid(6000))
        await send(packets([(1, None, 600), (2, 81_000, 30)], first_id=6120, speed_mps=8.0))
        return server, first, between, server.state()

    server, first, between, second = asyncio.run(scenario())
    assert (first["id"], first["finished"], first["race_laps"]) == (1, True, 2)
    assert (between["id"], between["warm_up"], between["race_laps"]) == (2, True, None)
    assert (second["session"]["id"], second["session"]["warm_up"]) == (3, False)
    assert second["session"]["race_laps"] == 2 and second["projection"]["at_pace"] is not None
    assert [e["why"] for n in (2, 3) for e in events(server.store, n, "follows")] == [
        "race over", "race after a warm-up"]


def test_a_race_can_be_given_its_length_once_it_is_running(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        # from a grid, with no distance from the game: a race nothing can be counted down in
        await send(packets([(0, None, 120)], speed_mps=0.0))
        await send(packets([(1, None, 600), (2, 80_000, 30)], first_id=1120, speed_mps=8.0))
        before = server.state()
        await server.cmd_race_length({"cmd": "race_length", "laps": 4})
        laps = server.state()
        # and a warm-up given a length in minutes is the race, on a clock
        await server.cmd_end({"cmd": "end"})
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 60)], first_id=3000,
                           **MOVING))
        warm_up = server.state()["session"]
        await server.cmd_race_length({"cmd": "race_length", "minutes": 20})
        return server, before, laps, warm_up, server.state()["session"], server.resumed(2)

    server, before, laps, warm_up, timed, again = asyncio.run(scenario())
    assert (before["session"]["race_laps"], before["projection"]["at_pace"]) == (None, None)
    assert laps["session"]["race_laps"] == 4 and laps["projection"]["at_pace"] is not None
    assert events(server.store, 1, "race_length_set") == [{"laps": 4, "by": "driver"}]
    assert (warm_up["warm_up"], warm_up["duration_ms"], warm_up["remaining_ms"]) == (
        True, None, None)
    assert (timed["warm_up"], timed["duration_ms"]) == (False, 1_200_000)
    assert 0 < timed["remaining_ms"] < 1_200_000
    # and it holds when the app is started again
    assert not again.warm_up and again.clock.state.duration_ms == 1_200_000


def test_a_race_given_a_length_is_a_race_however_it_starts(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 20})
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 60)], **MOVING))
        return server.state()["session"]

    session = asyncio.run(scenario())
    assert (session["warm_up"], session["start"], session["duration_ms"]) == (
        False, "rolling", 1_200_000)


def test_a_warm_up_with_no_lap_done_is_the_session_its_race_is_followed_in(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        # out of the pits and over the line, and the race forms before the lap is round
        await send(packets([(0, None, 30), (1, None, 300)], **MOVING))
        warm_up = server.state()["session"]
        await send(packets([(0, None, 30)], first_id=3000, total_laps=3))
        waiting = server.state()["session"]
        await send(packets([(1, None, 600), (2, 70_000, 30)], first_id=3030, total_laps=3,
                           **MOVING))
        return server, warm_up, waiting, server.state()

    server, warm_up, waiting, race = asyncio.run(scenario())
    assert (warm_up["id"], warm_up["warm_up"], warm_up["status"]) == (1, True, "running")
    assert (waiting["id"], waiting["warm_up"], waiting["status"]) == (1, False, "not_started")
    assert [s.id for s in server.store.sessions()] == [1]
    assert (race["session"]["warm_up"], race["session"]["race_laps"]) == (False, 3)
    assert [e["what"] for e in events(server.store, 1, "taken_as")] == ["warm_up", "race"]
    assert [(l["number"], l["duration_ms"]) for l in race["laps"]] == [(1, 70_000)]
    # and it is still a race after the app is started again
    assert not server.resumed(1).warm_up


def test_a_warm_up_in_another_car_is_a_warm_up_of_its_own(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 60)], car_code=3221,
                           **MOVING))
        # the same car out again is another run of the same warm-up
        await send(packets([(0, None, 30), (1, None, 300), (2, 94_000, 60)], first_id=3000,
                           car_code=3221, **MOVING))
        same = server.state()["session"]["id"]
        # another car is not
        await send(packets([(0, None, 30), (1, None, 300), (2, 99_000, 60)], first_id=6000,
                           car_code=954, **MOVING))
        return server, said, same, server.state()

    server, said, same, state = asyncio.run(scenario())
    store = server.store
    assert same == 1 and [(l.run, l.duration_ms) for l in store.laps(1)] == [
        (1, 95_000), (2, 94_000)]
    assert (state["session"]["id"], state["session"]["warm_up"]) == (2, True)
    assert state["session"]["car_code"] == 954 and store.session(1).car_code == 3221
    assert [l.duration_ms for l in store.laps(2)] == [99_000]
    assert events(store, 2, "follows") == [{"session": 1, "why": "warm-up in another car"}]
    assert store.session(1).clock.ended_elapsed_ms is not None
    assert any("out in another car" in n for n in notices(said))


def test_a_race_in_the_room_its_warm_up_was_in_has_the_track_and_can_be_given_its_lap_to_beat(
        tmp_path):
    """the laps of a real lobby, then the same laps again as a three-lap race."""
    room = [datagram for _, datagram in CaptureReader(IN_THE_ROOM)]
    race = remade(room, add_to_id=100_000, total_laps=3)
    lap_1, lap_2 = (next(n for n, d in enumerate(race)
                         if crypto.decrypt(d)[1][OFFSETS["lap_count"][0]] == lap) for lap in (1, 2))

    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(room)
        warm_up = server.state()
        # the grid, and forty seconds of lap 1
        await send(race[:lap_1 + 1200])
        unasked = server.state()["delta"]
        whole = server.store.laps(1)[1]
        await server.cmd_reference({"cmd": "reference", "lap_id": whole.id})
        await send(race[lap_1 + 1200:lap_1 + 2400])
        on_lap_1 = {**server.state(), "track_id": server.session.track_id}
        # forty seconds of lap 2
        await send(race[lap_1 + 2400:lap_2 + 2400])
        on_lap_2 = server.state()
        await send(race[lap_2 + 2400:])
        return server, warm_up, unasked, on_lap_1, on_lap_2, server.state()

    server, warm_up, unasked, on_lap_1, on_lap_2, after = asyncio.run(scenario())
    store = server.store
    ring = store.session(1).track_id
    assert warm_up["session"]["warm_up"] and warm_up["session"]["track"] == "Red Bull Ring"
    # the lap out of the pits began short of the line: the lap after it is the one whole lap
    out, whole = (l["duration_ms"] for l in warm_up["laps"])
    # the race is told where it is by the warm-up. its own laps are the ones to beat, so there
    # is none on lap 1, until the driver chooses the warm-up's whole lap
    assert unasked is None
    assert (on_lap_1["session"]["id"], on_lap_1["session"]["warm_up"]) == (2, False)
    assert on_lap_1["track_id"] == ring and on_lap_1["laps"] == []
    assert on_lap_1["delta"]["reference"]["session"] == 1
    assert on_lap_1["delta"]["reference"]["ms"] == whole
    # these laps being the room's, lap 1 began out of the pits, a tenth of the way round. it
    # is read over the road driven since: forty seconds in, 1.7 s down on the whole lap over
    # the same road, where a reading from the line would have it nine seconds ahead
    assert on_lap_1["delta"]["began"] == pytest.approx(0.102, abs=0.002)
    assert on_lap_1["delta"]["behind_ms"] == pytest.approx(1_680, abs=60)
    # lap 2 of the race is that same lap again, packet for packet: level with it
    assert on_lap_2["delta"]["reference"]["session"] == 1
    assert on_lap_2["delta"]["behind_ms"] == pytest.approx(0, abs=20)
    # the first lap of the race bears the track out
    assert [e["by"] for e in events(store, 2, "track_identified")] == ["carried"]
    assert [e["track_id"] for e in events(store, 2, "track_confirmed")] == [ring]
    assert events(store, 2, "track_dropped") == []
    assert store.session(2).track_id == ring and after["session"]["race_laps"] == 3


def test_a_track_carried_from_the_warm_up_is_dropped_when_the_first_lap_is_not_of_it(tmp_path):
    track = next(iter(catalog.tracks()))

    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 60)], **MOVING))
        await server.cmd_track({"cmd": "track", "track_id": track})
        # the room moves somewhere this app has no map of, and the race is there
        await send(packets([(0, None, 30), (1, None, 300)], first_id=3000, total_laps=3,
                           **MOVING))
        carried = server.session.track_id
        await send(packets([(2, 70_000, 30)], first_id=3330, total_laps=3, **MOVING))
        return server, said, carried, server.state()["session"]

    server, said, carried, session = asyncio.run(scenario())
    assert carried == track and session["id"] == 2 and session["track"] is None
    assert server.store.session(2).track_id is None
    (dropped,) = events(server.store, 2, "track_dropped")
    assert (dropped["was"], dropped["carried_from"]) == (track, 1)
    assert any("not the one the laps before were on" in n for n in notices(said))


def test_a_restart_that_cannot_be_followed_leaves_the_session_tracking(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 30})
        await send(packets([(0, None, 5), (1, None, 600), (2, 80_000, 60)]))

        def broken(*args):
            raise RuntimeError("no room on the disk")
        server.successor = broken
        await send(packets([(0, None, 30), (1, None, 600), (2, 81_000, 5)], first_id=5000))
        return server, said

    server, said = asyncio.run(scenario())
    # as it was before restarts were followed: the same session, the laps another run
    assert server.session.session_id == 1 and not server.session.superseded
    assert [(l.run, l.lap_number) for l in server.store.laps(1)] == [(1, 1), (2, 1)]
    assert any(m.get("type") == "error" and "no room on the disk" in m["message"]
               for m in said if isinstance(m, dict))


def test_without_anyone_to_decide_a_new_grid_is_a_new_run_as_before(tmp_path):
    store, session, said, send, time = tracker(tmp_path)
    send(packets([(0, None, 5), (1, None, 600), (2, 80_000, 600), (3, 79_000, 60),
                  (0, None, 30), (1, None, 600), (2, 82_000, 5)]))
    assert [(l.run, l.lap_number) for l in store.laps(session.session_id)] == [
        (1, 1), (1, 2), (2, 1)]


# the lap to beat, from before this session

def circuit(lap_count, last_lap, packets_a_lap, first_id, laps=1, part=1.0, begin=0.0,
            radius=300, way=1, centre=(0.0, 0.0), **fields):
    """datagrams for laps round a circle, a lap taking this many packets. begin and part
    are shares of a lap: where the first datagram is, and how much is driven. way is -1
    for the other way round."""
    out = []
    first = round(packets_a_lap * begin)
    for n in range(first, first + round(packets_a_lap * laps * part)):
        angle = way * 2 * math.pi * (n % packets_a_lap) / packets_a_lap
        done = n // packets_a_lap
        out.append(build_datagram(
            packet_id=first_id + n - first, lap_count=lap_count + done,
            last_lap_raw=-1 if last_lap is None and not done else
            (last_lap if not done else round(packets_a_lap * 1001 / 60)),
            position=(centre[0] + radius * math.cos(angle), 0.0,
                      centre[1] + radius * math.sin(angle)),
            **{"flags": ON_THE_ROAD, "speed_mps": 50.0, "car_code": 3221, **fields}))
    return out


def test_the_best_lap_of_an_earlier_session_is_the_lap_to_beat_only_when_chosen(tmp_path):
    track = next(iter(catalog.tracks()))

    async def scenario():
        server, said, send, time = rig(tmp_path)
        # an earlier session: three laps of 600 packets, ten seconds each
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 10})
        await send(packets([(0, None, 5)], car_code=3221))
        await send(circuit(1, None, 600, 2000, laps=3, part=1.01))
        await server.cmd_track({"cmd": "track", "track_id": track})
        earlier = server.state()["delta"]
        await server.cmd_end({"cmd": "end"})

        # tonight: the same car and track, and a slower first lap
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 10})
        await send(packets([(0, None, 5)], first_id=9000, car_code=3221))
        await server.cmd_track({"cmd": "track", "track_id": track})
        await send(circuit(1, None, 660, 10_000, part=0.5))
        unasked = server.state()
        await server.cmd_reference({"cmd": "reference", "lap_id": earlier["reference"]["lap_id"]})
        await send(circuit(1, None, 660, 10_330, part=0.25, begin=0.5))
        chosen = server.state()["delta"]
        # the choice is given up, and the lap is finished: a slower one, and this session's
        await server.cmd_reference({"cmd": "reference", "lap_id": None})
        await send(circuit(1, None, 660, 10_495, part=0.25, begin=0.75))
        await send(circuit(2, 11_011, 660, 10_660, part=1.02))
        return server, earlier, unasked, chosen, server.state()["delta"]

    server, earlier, unasked, chosen, own = asyncio.run(scenario())
    best_before = min(l.duration_ms for l in server.store.laps(1) if l.kind == "normal")
    assert earlier["reference"]["session"] is None and earlier["reference"]["ms"] == best_before
    # on lap 1 of the new session there is nothing to beat, though the track was driven before
    assert unasked["delta"] is None
    assert unasked["delta_waits"] == {"compound": None, "elsewhere": False, "surface": None}
    # that lap can still be asked for, and the car is behind it, being ten percent slower
    # over three quarters of a lap
    assert chosen["reference"] == {**earlier["reference"], "session": 1, "chosen": True}
    assert chosen["behind_ms"] == pytest.approx(0.75 * 1_001, abs=60)
    # left alone, a lap of this session is the one to beat, slower as it is
    assert own["reference"]["session"] is None and own["reference"]["ms"] == 11_011 > best_before


# where the car is in the race

def test_the_place_in_the_race_is_passed_on_as_the_game_gives_it(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 10})
        await send(packets([(0, None, 5), (1, None, 60)], pre_race_position=7,
                           pre_race_car_count=20))
        placed = server.state()["live"]
        await send(packets([(1, None, 60)], first_id=2000, pre_race_position=-1,
                           pre_race_car_count=-1))
        return placed, server.state()["live"]

    placed, unplaced = asyncio.run(scenario())
    assert (placed["position"], placed["cars"]) == (7, 20)
    assert (unplaced["position"], unplaced["cars"]) == (None, None)


def test_the_page_is_told_which_tyre_change_is_asked_about_and_can_leave_it(tmp_path):
    from pathlib import Path
    from gt7endurance.telemetry.capture import CaptureReader
    stop = [datagram for _, datagram in CaptureReader(
        Path(__file__).parent / "fixtures" / "captures" / "ps5-lemans-pitstop-20261127.gt7cap")]

    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 180})
        # the race is joined part-way, on soft tyres, as the recording begins
        server.session.start()
        await server.cmd_tyres({"cmd": "tyres", "compound": "RS", "from_lap": 1})
        await send(stop)
        asked = server.state()["tyres"]
        await server.cmd_tyres_leave({"cmd": "tyres_leave"})
        left = server.state()["tyres"]
        with pytest.raises(ValueError, match="no tyres are waiting"):
            await server.cmd_tyres_leave({"cmd": "tyres_leave"})
        return asked, left

    asked, left = asyncio.run(scenario())
    # new tyres at the stop and no rules given: the same again, and the driver is asked
    assert [(s["from_lap"], s["compound"], s["assumed"]) for s in asked["sets"]] == [
        (1, "RS", None), (4, "RS", "same")]
    about = asked["asked_about"]
    assert (about["from_lap"], about["compound"], about["name"], about["usable"]) == (4, "RS", "Racing Soft", [])
    assert about["tyre_set_id"] == asked["sets"][1]["id"]
    # left as it was taken to be: still marked, no longer asked
    assert left["asked_about"] is None and left["sets"][1]["assumed"] == "left"
