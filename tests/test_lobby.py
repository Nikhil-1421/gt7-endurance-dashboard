"""what an online lobby does, from the first night of lobby races recorded: 2026-12-04.

eleven races in a room, each with the cars driven up to the line before it. three cuts
of that night's recording, and one of a single-player race the same day:

  lobby race start   the last seconds of the laps before a race at sardegna, the grid, the
                     rolling start, lap 1 and a second of lap 2. the game's clock for lap
                     1 starts 3.3 s before the car reaches the line.
  lobby pit exit     out of the pits at eiger nordwand with no race on: nineteen seconds
                     in the pit box, away, lap 1 beginning 28 m on, and the 24 s to the line.
  rolling start      a timed single-player race: the car is put on the road already moving
                     and never stands.
  timed race         2026-12-07, interlagos: a lap of a warm-up, the pits, the grid of a timed
                     race whose start was called off before the line, the pits, its grid again,
                     the start, and the race stopped on lap 2.
"""

import asyncio
from pathlib import Path

import pytest

import packed
from builders import build_sample
from test_game_modes import MOVING, circuit, events, notices, packets, rig, tracker
from gt7endurance.storage.store import PRACTICE, SessionConfig
from gt7endurance.tracking.laps import LapTracker
from gt7endurance.tracking.line import same_road

CAPTURES = Path(__file__).parent / "fixtures" / "captures"
LOBBY_RACE_START = CAPTURES / "ps5-lobby-race-start-20261204.gt7p"
LOBBY_PIT_EXIT = CAPTURES / "ps5-lobby-pit-exit-20261204.gt7p"
ROLLING_START = CAPTURES / "ps5-rolling-start-20261204.gt7p"
CALLED_OFF = CAPTURES / "ps5-lobby-timed-race-called-off-20261207.gt7p"
# a layout with no outline and no sector map: nothing but the driver can name it
YAS_MARINA = 2003


# the start of a lobby race

def test_a_lobby_race_is_timed_from_where_the_game_began_timing_it(tmp_path):
    store, session, said, send, time = tracker(tmp_path, SessionConfig())
    send(packed.datagrams(LOBBY_RACE_START))
    (started,) = events(store, session.session_id, "session_started")
    # the lap counter went to 1 at the line, 3.3 s after the game's clock for lap 1 began
    assert started == {"trigger": "lap_counter_0_to_1", "packet_id": 1498985,
                       "transition_observed": True, "start": "rolling",
                       "before_the_line_ms": 3283}
    assert not session.warm_up and session.config.race_laps == 5
    assert events(store, session.session_id, "taken_as") == []
    (lap,) = store.laps(session.session_id)
    # so lap 1 ends, on the session's clock, when the game says it took: before, the clock
    # began at the line and the race read 3.3 s shorter than it was
    assert (lap.lap_number, lap.duration_ms) == (1, 71_330)
    assert lap.completed_elapsed_ms == pytest.approx(71_330, abs=60)


def test_without_a_lap_clock_the_race_is_put_back_to_its_start_by_lap_1s_time(tmp_path):
    """the same race as the short packet would have shown it: nothing says the race began
    before the line until lap 1 comes in longer than the packets counted since."""
    from gt7endurance.telemetry import crypto
    from gt7endurance.telemetry.protocol import KIND_A
    short = [crypto.encrypt(crypto.decrypt(d)[1][:KIND_A.size], 0x3000 + n)
             for n, d in enumerate(packed.datagrams(LOBBY_RACE_START))]
    store, session, said, send, time = tracker(tmp_path, SessionConfig())
    send(short)
    (started,) = events(store, session.session_id, "session_started")
    assert started["start"] == "rolling" and "before_the_line_ms" not in started
    (put_back,) = events(store, session.session_id, "clock_put_back")
    # 4,080 packets at the line-to-line pace against a lap the game timed at 71.330 s
    assert put_back["before_the_line_ms"] == pytest.approx(3_283, abs=40)
    (lap,) = store.laps(session.session_id)
    assert lap.completed_elapsed_ms == pytest.approx(71_330, abs=60)


def test_the_lap_in_progress_is_on_the_games_clock(tmp_path):
    store, session, said, send, time = tracker(tmp_path, SessionConfig())
    datagrams = packed.datagrams(LOBBY_RACE_START)
    # ten seconds past the line on lap 1
    send(datagrams[:2035 + 600])
    current = session.outlook(packet_id=1498985 + 599).current_lap_elapsed_ms
    assert current == pytest.approx(3_283 + 10_000, abs=40)


def test_a_way_out_of_the_pits_is_not_a_race_whatever_length_was_typed(tmp_path):
    """the night's first three sessions: laps before the first race, counted as a race
    of five laps because five had been typed, the third of them to six."""
    store, session, said, send, time = tracker(tmp_path, SessionConfig(race_laps=5))
    send(packed.datagrams(LOBBY_PIT_EXIT))
    (started,) = events(store, session.session_id, "session_started")
    assert (started["packet_id"], started["start"]) == (1596034, "from the pits")
    assert "before_the_line_ms" not in started
    assert session.warm_up
    (taken,) = events(store, session.session_id, "taken_as")
    assert taken["what"] == "warm_up" and "out of the pits" in taken["why"]
    # the lap out is kept with the game's time for it, as a lap that does not count
    assert [(l.duration_ms, l.kind) for l in store.laps(session.session_id)] == [(24_126, "start")]


def test_a_pit_box_near_where_lap_1_begins_is_not_a_grid(tmp_path):
    """the same cut with nothing typed. the car stood nineteen seconds and lap 1 began
    28 m on: that night it was taken for a start from a grid, and so for a race."""
    store, session, said, send, time = tracker(tmp_path, SessionConfig())
    send(packed.datagrams(LOBBY_PIT_EXIT))
    assert session.warm_up and session.start_kind == "from the pits"


def test_a_car_put_on_the_road_already_moving_is_starting_a_race(tmp_path):
    """a timed race from a rolling start, with no length given: the game sends no
    distance, and the car was never in a pit box."""
    store, session, said, send, time = tracker(tmp_path, SessionConfig())
    send(packed.datagrams(ROLLING_START))
    (started,) = events(store, session.session_id, "session_started")
    assert (started["packet_id"], started["start"]) == (637608, "rolling")
    assert "before_the_line_ms" not in started
    assert not session.warm_up and events(store, session.session_id, "taken_as") == []


def test_a_timed_lobby_race_is_picked_out_of_a_warm_up_by_its_clock(tmp_path):
    """the game gives a timed race no distance. with laps of a warm-up done, what marks
    the race is the lap clock already running when the car reaches the line."""
    race = [d for d in packed.datagrams(LOBBY_RACE_START)]
    from test_game_modes import remade
    # the night's race again as a timed one: no lap count from the game
    race = remade(race[70:], total_laps=0)

    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 60)], car_code=3529,
                           **MOVING))
        warm_up = server.state()["session"]
        await send(race)
        return server, said, warm_up, server.state()["session"]

    server, said, warm_up, session = asyncio.run(scenario())
    assert (warm_up["id"], warm_up["warm_up"]) == (1, True)
    assert (session["id"], session["warm_up"], session["race_laps"]) == (2, False, None)
    (started,) = events(server.store, 2, "session_started")
    assert started["before_the_line_ms"] == 3283
    assert [l.duration_ms for l in server.store.laps(2)] == [71_330]
    assert any("a race has started" in n for n in notices(said))


def turns(tmp_path, datagrams):
    """what the page is told each time the session or what is said of it changes."""
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        seen = []
        for at in range(0, len(datagrams), 20):
            await send(datagrams[at:at + 20])
            session = server.state()["session"]
            now = (session["id"], session["status"], session["warm_up"], session["on_grid"],
                   session["left_race"])
            if not seen or seen[-1] != now:
                seen.append(now)
        return server, said, seen

    return asyncio.run(scenario())


def test_a_timed_race_is_seen_forming_and_a_start_called_off_is_waited_out(tmp_path):
    """2026-12-07: the page said warm-up all the while the grid stood, so when the race was
    called off and formed again the driver took the tracker to have missed it, ended the
    session and began another by hand. nothing but where the car is put down says a timed
    race is forming."""
    server, said, seen = turns(tmp_path, packed.datagrams(CALLED_OFF))
    waiting, running = "not_started", "running"
    # session, status, warm-up, on a grid, out of a race still running
    assert seen == [
        (1, waiting, False, False, False),
        (1, running, True, False, False),
        # the pits are not a grid, and the grid is
        (2, waiting, False, True, False),
        (2, waiting, False, False, False),
        (2, waiting, False, True, False),
        (2, running, False, False, False),
        (2, running, False, False, True)]
    assert any("a race is forming: the warm-up, session 1, ended with" in n
               for n in notices(said))
    (started,) = events(server.store, 2, "session_started")
    assert (started["packet_id"], started["before_the_line_ms"]) == (113618, 3333)


def test_the_length_of_a_timed_race_can_be_given_on_the_grid(tmp_path):
    datagrams = packed.datagrams(CALLED_OFF)

    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(datagrams[:5700])
        grid = server.state()["session"]
        await server.cmd_race_length({"cmd": "race_length", "minutes": 40})
        await send(datagrams[5700:-250])
        return grid, server.state()["session"]

    grid, race = asyncio.run(scenario())
    assert (grid["id"], grid["on_grid"], grid["duration_ms"]) == (2, True, None)
    assert (race["id"], race["status"], race["duration_ms"]) == (2, "running", 2_400_000)
    assert race["remaining_ms"] == pytest.approx(2_400_000 - 3_333 - 2_000, abs=1_500)


# out and back with no lap done

def test_a_warm_up_back_in_the_pits_with_no_lap_done_starts_again(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 30), (1, None, 300)], **MOVING))
        out = server.state()["session"]
        # back in the pits, and out again
        await send(packets([(0, None, 200)], first_id=2000, speed_mps=0.0))
        waiting = server.state()["session"]
        await send(packets([(0, None, 30), (1, None, 600), (2, 91_000, 30)], first_id=2200,
                           **MOVING))
        return server, said, out, waiting, server.state()["session"]

    server, said, out, waiting, session = asyncio.run(scenario())
    store = server.store
    assert out["warm_up"] and waiting["id"] == session["id"] == 1
    assert [e["why"] for e in events(store, 1, "start_withdrawn")] == [
        "back at the start with no lap done"]
    # the lap that was driven is timed whole, on a clock that began when it did
    (lap,) = store.laps(1)
    assert (lap.duration_ms, lap.ticks) == (91_000, 600)
    assert lap.completed_elapsed_ms == pytest.approx(600 * 1001 / 60, abs=20)
    assert any("back in the pits before a lap was done" in n for n in notices(said))


def test_lap_1_begun_again_is_timed_from_where_it_began_again():
    laps = LapTracker.started_at(build_sample(1000, 1))
    assert laps.process(build_sample(1300, 0)) == []
    assert laps.process(build_sample(1400, 1)) == []
    # the same run, and its lap 1 is the one that began on the second of those packets
    assert laps.run == 1 and laps.lap_started_packet_id == 1400
    (lap,) = laps.process(build_sample(2000, 2, last_lap=10_010))
    assert (lap.run, lap.lap_number, lap.ticks) == (1, 1, 600)


# another car

def test_a_race_left_for_another_car_keeps_its_car_and_its_laps(tmp_path):
    """the night's first session was a supra's two laps filed under the amg that came
    out next: the car changed in the pits and the session took the new one's name."""
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "laps": 5})
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 60)], car_code=3352,
                           **MOVING))
        # in the pits of that room the lap counter reads -1, and the other car is there
        await send(packets([(-1, None, 120)], first_id=3000, car_code=3531, speed_mps=0.0))
        waiting = server.state()["session"]
        await send(packets([(0, None, 30), (1, None, 300), (2, 97_000, 60)], first_id=3200,
                           car_code=3531, **MOVING))
        return server, said, waiting, server.state()["session"]

    server, said, waiting, session = asyncio.run(scenario())
    store = server.store
    assert store.session(1).car_code == 3352 and "Supra" in store.session(1).config.car
    assert [l.duration_ms for l in store.laps(1)] == [95_000]
    assert store.session(1).clock.ended_elapsed_ms is not None
    assert events(store, 1, "car_changed") == []
    assert (waiting["id"], waiting["status"]) == (2, "not_started")
    assert events(store, 2, "follows") == [{"session": 1, "why": "another car"}]
    assert session["car_code"] == 3531 and [l.duration_ms for l in store.laps(2)] == [97_000]
    # five laps were typed for a race, and these are not it
    assert session["warm_up"]
    assert any("out in another car" in n for n in notices(said))


def test_another_car_before_a_lap_was_done_is_the_same_session(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 30), (1, None, 300)], car_code=3352, **MOVING))
        await send(packets([(0, None, 60)], first_id=3000, car_code=3531, speed_mps=0.0))
        return server, server.state()["session"]

    server, session = asyncio.run(scenario())
    assert (session["id"], session["status"], session["car_code"]) == (1, "not_started", 3531)
    assert len(events(server.store, 1, "start_withdrawn")) == 1


def test_practice_in_another_car_is_a_practice_session_of_its_own(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "mode": PRACTICE})
        await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 60)], car_code=3352,
                           **MOVING))
        await send(packets([(0, None, 30), (1, None, 300), (2, 97_000, 60)], first_id=3000,
                           car_code=3531, **MOVING))
        return server, server.state()["session"]

    server, session = asyncio.run(scenario())
    store = server.store
    assert store.session(1).car_code == 3352 and store.session(1).config.mode == PRACTICE
    assert (session["id"], session["mode"], session["car_code"]) == (2, PRACTICE, 3531)
    assert [l.duration_ms for l in store.laps(1)] == [95_000]
    assert [l.duration_ms for l in store.laps(2)] == [97_000]


# the track, from roads driven before

def ring(radius=300.0, count=600, way=1, shift=0.0):
    import math
    return [(radius * math.cos(way * 2 * math.pi * n / count) + shift,
             radius * math.sin(way * 2 * math.pi * n / count), 50.0) for n in range(count)]


def test_two_laps_are_of_one_road_when_each_lies_along_the_other_the_same_way_round():
    assert same_road(ring(), ring())
    # another lap of it, on another line and begun elsewhere
    other = ring(shift=6.0, count=540)
    assert same_road(ring(), other[200:] + other[:200])
    # the other way round, a bigger circle, and a place elsewhere
    assert not same_road(ring(), ring(way=-1))
    assert not same_road(ring(), ring(radius=330.0))
    assert not same_road(ring(), ring(shift=2_000.0))
    # a layout that shares half of its road with a longer one
    half = [p for p in ring() if p[1] >= 0]
    assert not same_road(ring(), half) and not same_road(half, ring())


def test_a_track_picked_by_hand_once_is_known_from_then_on(tmp_path):
    """yas marina that night: no outline, no sector map. two races and their warm-ups
    went by unnamed until it was picked by hand, and the pick did not carry."""
    async def laps_of(server, send, first_id, **how):
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 10})
        await send(packets([(0, None, 5)], first_id=first_id, car_code=3221))
        await send(circuit(1, None, 600, first_id + 100, laps=2, part=1.01, **how))

    async def scenario():
        server, said, send, time = rig(tmp_path)
        # a first visit: nothing names the track
        await laps_of(server, send, 1000)
        first = server.session.track_id
        await server.cmd_end({"cmd": "end"})
        # a second, and the driver says where it is
        await laps_of(server, send, 5000)
        await server.cmd_track({"cmd": "track", "track_id": YAS_MARINA})
        await server.cmd_end({"cmd": "end"})
        # a third names itself once a lap has been driven
        await laps_of(server, send, 9000)
        third = server.session.track_id
        await server.cmd_end({"cmd": "end"})
        # the same road the other way round is another layout
        await laps_of(server, send, 13_000, way=-1)
        return server, first, third, server.session.track_id

    server, first, third, reverse = asyncio.run(scenario())
    store = server.store
    assert first is None and third == YAS_MARINA and reverse is None
    assert events(store, 3, "track_identified")[0]["by"] == "road"
    assert events(store, 3, "track_identified")[0]["from_session"] == 2
    # and the first visit, which had a lap on that road and no name, is filed there too
    assert store.session(1).track_id == YAS_MARINA
    assert events(store, 1, "track_identified") == [{
        "track_id": YAS_MARINA, "name": "Yas Marina Circuit", "by": "road", "from_session": 2}]


def test_a_track_with_no_outline_carried_into_the_race_is_borne_out_by_the_road(tmp_path):
    """that night the pick made in the warm-up was dropped by the race: the first lap
    did not fit an outline the track has not got."""
    async def scenario(radius):
        server, said, send, time = rig(tmp_path / str(radius))
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 5)], car_code=3221))
        await send(circuit(1, None, 600, 2000, laps=2, part=1.01))
        await server.cmd_track({"cmd": "track", "track_id": YAS_MARINA})
        # the grid of a three-lap race, and its first lap and a bit
        await send(packets([(0, None, 30)], first_id=5000, car_code=3221, total_laps=3))
        carried = (server.session.session_id, server.session.track_id)
        await send(circuit(1, None, 600, 6000, part=1.01, radius=radius, total_laps=3))
        return server, carried

    server, carried = asyncio.run(scenario(300))
    assert carried == (2, YAS_MARINA) and server.session.track_id == YAS_MARINA
    assert events(server.store, 2, "track_dropped") == []
    assert events(server.store, 2, "track_confirmed") == [{
        "track_id": YAS_MARINA, "by": "road", "from_session": 1}]

    # the room moved somewhere else between the warm-up and the race
    server, carried = asyncio.run(scenario(500))
    assert carried == (2, YAS_MARINA) and server.session.track_id is None
    (dropped,) = events(server.store, 2, "track_dropped")
    assert dropped["why"] == "the laps here are on another road"
