"""races of a set number of laps.

the recording is a five-lap single-player race at the nürburgring gp, driven on
a ps5 on 2026-12-04: a grid start, a stop for fuel and tyres at the end of lap
3, and ten seconds past the flag. nothing was typed for it here, as nothing
needs to be: the game says how long the race is.
"""

import asyncio
import sqlite3
from fractions import Fraction
from pathlib import Path

import pytest

import packed
from builders import TICK_NS, FakeTime
from gt7endurance.calc.prediction import predict_laps
from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.telemetry.crypto import decrypt
from gt7endurance.telemetry.packet import decode
from gt7endurance.telemetry.pipeline import TelemetryPipeline
from gt7endurance.telemetry.receiver import TelemetryReceiver
from gt7endurance.tools import serve
from gt7endurance.tracking.session import SessionTracker

RACE = Path(__file__).parent / "fixtures" / "captures" / "ps5-nurburgring-gp-5-laps-20261204.gt7p"


# the engine

def test_laps_to_go_are_counted_and_the_time_to_the_flag_projected():
    p = predict_laps(completed_laps=2, race_laps=5, pace_ms=120_000, current_lap_elapsed_ms=30_000)
    assert (p.race_additional_laps, p.additional_laps, p.race_total_laps) == (3, 3, 5)
    assert p.current_lap_completes and not p.lap_in_progress_at_expiry and p.overrun_ms is None
    # the rest of this lap and two more
    assert p.time_to_last_lap_ms == 90_000 + 2 * 120_000
    # stops still to make add their cost to the time and nothing to the laps
    stops = predict_laps(2, 5, 120_000, 30_000, planned_pit_losses_ms=(25_000, 25_000))
    assert stops.race_additional_laps == 3 and stops.time_to_last_lap_ms == 330_000 + 50_000
    assert stops.pit_loss_ms == 50_000


def test_the_laps_to_go_need_no_pace_and_no_lap_progress():
    p = predict_laps(completed_laps=0, race_laps=5)
    assert (p.race_additional_laps, p.pace_ms, p.time_to_last_lap_ms) == (5, None, None)
    # a pace without knowing how far round this lap is gives no time either
    assert predict_laps(1, 5, 100_000).time_to_last_lap_ms is None
    # a lap already longer than the pace is taken to end now
    assert predict_laps(4, 5, 100_000, 130_000).time_to_last_lap_ms == 0
    assert predict_laps(3, 5, Fraction(100_000), 130_000).time_to_last_lap_ms == 100_000


def test_a_finished_lap_race_has_nothing_to_go():
    p = predict_laps(completed_laps=5, race_laps=5, pace_ms=100_000, current_lap_elapsed_ms=4_000)
    assert (p.race_additional_laps, p.current_lap_completes, p.time_to_last_lap_ms) == (0, False, None)
    assert predict_laps(6, 5).race_additional_laps == 0
    for bad in ({"completed_laps": -1, "race_laps": 5}, {"completed_laps": 0, "race_laps": 0},
                {"completed_laps": 0, "race_laps": 5, "pace_ms": 0},
                {"completed_laps": 0, "race_laps": 5, "planned_pit_losses_ms": (-1,)}):
        with pytest.raises(ValueError):
            predict_laps(**bad)


# what a session is given

def test_a_session_may_be_timed_a_number_of_laps_or_neither(tmp_path):
    store = Store(tmp_path / "s.db")
    for config in (SessionConfig(duration_ms=600_000), SessionConfig(race_laps=30),
                   SessionConfig(), SessionConfig(duration_ms=600_000, race_laps=30)):
        stored = store.session(store.create_session(config))
        assert stored.config == config and stored.clock.duration_ms == config.duration_ms
    for bad in ({"duration_ms": 0}, {"race_laps": 0}, {"race_laps": 2001}, {"duration_ms": -5}):
        with pytest.raises(ValueError):
            SessionConfig(**bad)
    # without a time limit the clock runs and counts nothing down
    time = FakeTime()
    session = SessionTracker.create(store, SessionConfig(race_laps=30), time.mono_ns, time.wall_ms)
    session.start()
    time.advance_ms(90_000)
    assert session.clock.elapsed_ms() == 90_000
    assert session.clock.remaining_ms() is None and not session.clock.expired()


def test_a_database_from_before_lap_races_gains_the_column(tmp_path):
    path = tmp_path / "old.db"
    store = Store(path)
    session_id = store.create_session(SessionConfig(duration_ms=600_000))
    store.close()
    raw = sqlite3.connect(path)
    raw.executescript("alter table tyre_sets drop column assumed; alter table sessions drop column fuel_capacity; alter table laps drop column off_road_ms; alter table laps drop column off_road_allowed; alter table laps drop column position; alter table laps drop column cars; drop table conditions; alter table sessions drop column race_laps;"
                      " alter table sessions drop column mode;"
                      " alter table sessions drop column expected_fuel_per_lap; pragma user_version = 10;")
    raw.close()
    store = Store(path)
    assert store.session(session_id).config == SessionConfig(duration_ms=600_000)
    store.set_race_laps(session_id, 12, {"by": "game"})
    assert store.session(session_id).config.race_laps == 12


# the recorded race

@pytest.fixture(scope="module")
def race():
    sent = packed.datagrams(RACE)
    counts = [decode(decrypt(datagram)[1]).lap_count for datagram in sent]
    # where each lap of the race begins in the recording
    return sent, {lap: counts.index(lap) for lap in range(1, 7)}


def follow(tmp_path, config=SessionConfig(), server=None):
    time = FakeTime()
    tmp_path.mkdir(exist_ok=True)
    store = Store(tmp_path / "sessions.db", wall_ms=time.wall_ms)
    session = SessionTracker.create(store, config, time.mono_ns, time.wall_ms)
    session.set_tyres("RS", 1)
    said = []
    session.on_change = said.append
    pipeline = TelemetryPipeline(on_sample=session.on_sample)
    seen = {"packet": None}
    if server is not None:
        # never run: it only gives the server a link status and the latest packet
        server.store, server.session = store, session
        server.receiver = TelemetryReceiver("192.0.2.1", pipeline, clock_ns=time.mono_ns)
        server.console_ip = "192.0.2.1"

    def send(datagrams):
        for datagram in datagrams:
            time.follow(time.mono + TICK_NS)
            pipeline.feed(datagram, time.mono)
        seen["packet"] = decode(decrypt(datagrams[-1])[1])
        return session.outlook(seen["packet"].packet_id, fuel_level=seen["packet"].fuel_level,
                               fuel_capacity=seen["packet"].fuel_capacity)

    return store, session, said, send


def test_the_race_length_comes_from_the_game_and_the_laps_count_down(tmp_path, race):
    sent, begins = race
    store, session, said, send = follow(tmp_path)

    # on the grid: nothing was typed, and the game has already said five laps
    grid = send(sent[:begins[1] - 10])
    assert session.config.race_laps == 5 and said[0] != "" and "race: 5 laps, as the game reports" in said
    assert (grid.status, grid.race_laps, grid.finished, grid.remaining_ms) == (
        "not_started", 5, False, None)
    assert grid.prediction.race_additional_laps == 5 and grid.time_to_flag_ms is None
    event = [e for e in store.events(session.session_id) if e.type == "race_length_set"]
    assert [e.payload for e in event] == [{"laps": 5, "by": "game"}]

    # half a minute into lap 1: five to go, this one included, and no pace yet to time them by
    early = send(sent[begins[1] - 10:begins[1] + 1800])
    assert (early.status, early.completed_laps) == ("running", 0)
    assert early.prediction.race_additional_laps == 5 and early.prediction.pace_ms is None
    assert early.time_to_flag_ms is None

    # into lap 3: three to go, and the time to the flag is what is left of them at the pace
    third = send(sent[begins[1] + 1800:begins[3] + 600])
    assert (third.completed_laps, third.prediction.race_additional_laps) == (2, 3)
    assert third.prediction.race_total_laps == 5 and not third.finished
    pace = third.choice.pace_ms
    assert pace == 118_673
    assert third.time_to_flag_ms == round(3 * pace - third.current_lap_elapsed_ms)
    assert third.current_lap_elapsed_ms == pytest.approx(10_000, abs=40)
    # no range: the laps do not depend on how fast they are driven
    assert third.fewest is None and third.most is None

    # the last lap
    last = send(sent[begins[3] + 600:begins[5] + 600])
    assert (last.completed_laps, last.prediction.race_additional_laps, last.finished) == (4, 1, False)
    assert last.time_to_flag_ms < last.choice.pace_ms

    # the flag: five laps recorded, nothing to go, and the lap counter has gone past the total
    done = send(sent[begins[5] + 600:])
    assert (done.completed_laps, done.finished, done.prediction) == (5, True, None)
    assert session.laps.lap_count == 6
    laps = store.laps(session.session_id)
    assert [(l.lap_number, l.duration_ms) for l in laps] == [
        (1, 118_214), (2, 118_673), (3, 159_405), (4, 128_771), (5, 117_732)]
    (stop,) = store.pit_stops(session.session_id)
    assert stop.lap_number == 4 and stop.detail["fuel_added"] == pytest.approx(16.9, abs=0.1)


def test_fuel_and_stops_to_the_flag_work_from_the_laps_left(tmp_path, race):
    sent, begins = race
    store, session, said, send = follow(tmp_path)
    packet = decode(decrypt(sent[begins[3] + 600])[1])
    outlook = send(sent[:begins[3] + 601])
    stint = session.stint(outlook, packet.fuel_level, packet.fuel_capacity)
    # three laps to go from lap 3, so the race ends on lap 5
    assert (stint.lap_in_progress, stint.final_lap) == (3, 5)
    # the rest of this lap and two more, at what a lap has been using
    used = stint.fuel_use.per_lap
    assert stint.fuel.needed_to_flag == pytest.approx(2.9 * used, rel=0.05)
    assert stint.fuel.needed_one_more == pytest.approx(stint.fuel.needed_to_flag + used, rel=0.01)


def test_a_typed_time_gives_way_to_the_games_lap_count(tmp_path, race):
    """the start form still offers a race time; in a lap race it means nothing."""
    sent, begins = race
    store, session, said, send = follow(tmp_path, SessionConfig(duration_ms=3_600_000))
    outlook = send(sent[:begins[2] + 600])
    assert (outlook.race_laps, outlook.prediction.race_additional_laps) == (5, 4)
    assert outlook.remaining_ms is not None and not outlook.finished
    # and a lap count typed wrongly is put right
    store, session, said, send = follow(tmp_path / "typed", SessionConfig(race_laps=8))
    send(sent[:200])
    assert session.config.race_laps == 5
    (event,) = [e for e in store.events(session.session_id) if e.type == "race_length_set"]
    assert event.payload == {"laps": 5, "by": "game", "was": 8}


def test_the_dashboard_is_told_it_is_a_lap_race(tmp_path, race, monkeypatch):
    sent, begins = race

    async def scenario():
        monkeypatch.chdir(tmp_path)
        said = []
        server = serve.Server(tmp_path, send=said.append)
        store, session, _, send = follow(tmp_path, server=server)
        send(sent[:begins[4] + 900])
        state = server.state()
        with pytest.raises(ValueError, match="this race is 5 laps"):
            await server.cmd_calc({"pace_ms": 118_000})
        return state

    state = asyncio.run(scenario())
    assert (state["session"]["race_laps"], state["session"]["duration_ms"]) == (5, None)
    assert (state["session"]["remaining_ms"], state["session"]["finished"]) == (None, False)
    projection = state["projection"]
    assert projection["at_pace"]["laps_to_go"] == 2 and projection["at_pace"]["total_at_flag"] == 5
    assert projection["fewest"] == projection["most"] == projection["at_pace"]
    assert projection["time_to_flag_ms"] == projection["at_pace"]["time_to_last_lap_ms"] > 100_000
    # the same laps at every pace; only the time to the flag can differ, and with one lap
    # counted so far (lap 1 was the start, lap 3 ended in the pits) every pace is that lap's
    assert {s["laps_to_go"] for s in state["scenarios"]} == {2}
    assert {s["pace_ms"] for s in state["scenarios"]} == {118_673}
    assert {s["time_to_last_lap_ms"] for s in state["scenarios"]} == {projection["time_to_flag_ms"]}


def test_a_session_can_be_started_by_laps_or_with_no_length(tmp_path, monkeypatch):
    async def scenario(command):
        monkeypatch.chdir(tmp_path)
        server = serve.Server(tmp_path / command.get("name", "x"), send=lambda message: None)
        server.attach = lambda session, ip: asyncio.sleep(0, result=setattr(server, "session", session))
        await server.cmd_new({"cmd": "new", "ip": "127.0.0.1", **command})
        return server.session.config

    assert asyncio.run(scenario({"laps": 30, "name": "a"})) == SessionConfig(race_laps=30)
    assert asyncio.run(scenario({"name": "b"})) == SessionConfig()
    assert asyncio.run(scenario({"minutes": 45, "name": "c"})) == SessionConfig(duration_ms=2_700_000)
    with pytest.raises(ValueError):
        asyncio.run(scenario({"laps": 5000, "name": "d"}))
