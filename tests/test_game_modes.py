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
from pathlib import Path

import pytest

import packed
from builders import TICK_NS, FakeTime, build_datagram
from gt7endurance.storage.store import PRACTICE, QUALIFYING, SessionConfig, Store
from gt7endurance.telemetry.pipeline import TelemetryPipeline
from gt7endurance.telemetry.receiver import TelemetryReceiver
from gt7endurance.tools import serve
from gt7endurance.tracking.session import JOIN_STEADY_PACKETS, SessionTracker

CAPTURES = Path(__file__).parent / "fixtures" / "captures"
BEFORE_THE_START = CAPTURES / "ps5-before-the-start-20261204.gt7p"
JOINED_ON_LAP_2 = CAPTURES / "ps5-joined-on-lap-2-20261204.gt7p"
RACE_RESTARTED = CAPTURES / "ps5-race-restarted-20261204.gt7p"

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
        server.session, server.console_ip, server.offer = session, ip, None
        session.on_new_grid = server.new_grid
        session.on_change = lambda text: said.append({"type": "notice", "message": text})
        server.receiver = TelemetryReceiver(ip, pipeline, clock_ns=time.mono_ns)

    async def detach():
        server.receiver = None

    server.attach, server.detach = attach, detach

    async def send(datagrams):
        for datagram in datagrams:
            time.follow(time.mono + TICK_NS)
            pipeline.feed(datagram, time.mono)
            if server.renewing is not None and not server.renewing.done():
                await server.renewing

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


def events(store, session_id, kind):
    return [e.payload for e in store.events(session_id) if e.type == kind]


def notices(said):
    return [m["message"] for m in said if isinstance(m, dict) and m.get("type") == "notice"]


# before the start

def test_the_car_driving_itself_behind_the_menu_starts_nothing(tmp_path):
    store, session, said, send, time = tracker(tmp_path)
    send(packed.datagrams(BEFORE_THE_START))
    # one start, on the packet where the lap counter went 0 to 1 with the car on the road
    (started,) = events(store, session.session_id, "session_started")
    assert started == {"trigger": "lap_counter_0_to_1", "packet_id": 154934,
                       "transition_observed": True}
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
                       "transition_observed": True, "lap_count": 2}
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


def test_a_night_of_races_is_followed_with_the_tracker_started_once(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "compound": "RM",
                              "settings": {"refuel_lps": 3.0}})
        # a two-lap race in one car, run to the flag, with the place in it changing
        await send(packets([(0, None, 5), (1, None, 600)], total_laps=2, car_code=3221,
                           pre_race_position=6, pre_race_car_count=12))
        await send(packets([(2, 80_000, 600), (3, 79_000, 60)], first_id=3000, total_laps=2,
                           car_code=3221, pre_race_position=4, pre_race_car_count=12))
        first = server.state()
        # the room between races: the game shows something else, then a lap round the track
        await send(packets([(3, 79_000, 60)], first_id=5000, flags=IN_A_MENU))
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 60)], first_id=6000,
                           car_code=954))
        warming_up = server.state()
        # the next race: three laps, another car
        await send(packets([(0, None, 30), (1, None, 600), (2, 70_000, 30)], first_id=9000,
                           total_laps=3, car_code=954, pre_race_position=2,
                           pre_race_car_count=12))
        return server, said, first, warming_up, server.state()

    server, said, first, warming_up, second = asyncio.run(scenario())
    store = server.store
    assert first["session"]["finished"] and first["session"]["race_laps"] == 2
    # each lap has the place the car was in as it ended
    assert [(l["number"], l["position"], l["cars"]) for l in first["laps"]] == [
        (1, 4, 12), (2, 4, 12)]
    # three sessions: the race, the lap round between races, the next race
    assert [s.id for s in store.sessions()] == [3, 2, 1]
    assert [e["why"] for n in (2, 3) for e in events(store, n, "follows")] == [
        "race over", "race restarted"]
    assert warming_up["session"]["id"] == 2 and warming_up["session"]["race_laps"] is None
    # the next race has its own distance from the game, its own car, and nothing carried
    # over about tyres or the track
    assert (second["session"]["id"], second["session"]["race_laps"]) == (3, 3)
    assert second["session"]["car_code"] == 954 and second["session"]["status"] == "running"
    assert store.tyre_sets(2) == [] and store.session(2).race_settings["refuel_lps"] == 3.0
    assert [(l["number"], l["position"]) for l in second["laps"]] == [(1, 2)]
    assert any("race over: session 1 ended with 2 laps" in n for n in notices(said))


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
