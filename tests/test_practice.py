"""practice and qualifying: sessions made of runs, with no race to count down.

practice is for finding out how long a compound lasts. the driver says what is
fitted, the stints say where time began to go, and the tracker suggests a
stint length that the driver takes or leaves. what a practice session found is
then offered to a race in the same car at the same track.
"""

import asyncio
import sqlite3

import pytest

from gt7endurance import catalog
from gt7endurance.calc.stint import practice_life
from gt7endurance.storage.store import PRACTICE, QUALIFYING, RACE, SessionConfig, Store
from gt7endurance.tracking import practice
from gt7endurance.tracking.laps import LapEvent, TrackerState
from gt7endurance.tracking.session import SessionTracker
from test_game_modes import events, notices, packets, rig

CAR = 3221
TRACK = next(iter(catalog.tracks()))
STEADY = 80_000


# the suggestion

def test_a_stint_length_comes_from_where_stints_on_the_compound_began_to_fade():
    # faded from stint lap 7: six useful laps
    assert practice_life([(9, 7)]) == (6, "fading")
    # several stints: the middle of them, the lower of two
    assert practice_life([(9, 7), (8, 6)]) == (5, "fading")
    assert practice_life([(9, 7), (8, 6), (12, 10), (3, None)]) == (6, "fading")
    # none faded: the longest is a least figure, once long enough to have shown a fade
    assert practice_life([(5, None), (4, None)]) == (5, "no fade yet")
    assert practice_life([(3, None)]) is None and practice_life([]) is None
    # a fade on the very first lap still leaves one
    assert practice_life([(4, 1)]) == (1, "fading")


# a session with stints in it, written as the tracker would have

def stint_times(laps: int, fade_from: int | None) -> list[int]:
    """an out lap, steady laps, and from fade_from each lap half a percent slower than the last."""
    times = [STEADY + 9_000]
    for stint_lap in range(2, laps + 1):
        lost = 0 if fade_from is None or stint_lap < fade_from else stint_lap - fade_from + 1
        times.append(round(STEADY * (1 + 0.005 * lost)))
    return times


def write_session(store, config, stints, car=CAR, track=TRACK, ended=True):
    """stints are (compound, laps, the stint lap the fade starts on or None), a run each."""
    session_id = store.create_session(config)
    store.set_car(session_id, car, "a car")
    store.set_track(session_id, track, "a track", {})
    elapsed, fuel = 0, 100.0
    for run, (compound, laps, fade_from) in enumerate(stints, start=1):
        store.set_tyres(session_id, run, 1, compound)
        fuel = 100.0
        for number, ms in enumerate(stint_times(laps, fade_from), start=1):
            elapsed += ms
            fuel -= 2.5
            thirds = [ms // 3, ms // 3, ms - 2 * (ms // 3)]
            event = LapEvent(run, number, ms, "telemetry", "start" if number == 1 else "normal",
                             True, 0, 1000 * run + number, 0, fuel, ticks=round(ms * 60 / 1001))
            store.record_laps(session_id, [event], elapsed, TrackerState(run, number + 1),
                              sectors={number: {"ms": thirds, "flags": [[], [], []]}})
    if ended:
        raw = sqlite3.connect(store._db.execute("pragma database_list").fetchone()[2])
        raw.execute("update sessions set started_wall_ms = 1, ended_elapsed_ms = ? where id = ?",
                    (elapsed, session_id))
        raw.commit()
        raw.close()
    return session_id


PRACTISED = [("RH", 9, 7), ("RH", 8, 6), ("RM", 5, None), ("RS", 3, None)]


def test_practice_stints_are_read_compound_by_compound(tmp_path):
    store = Store(tmp_path / "s.db")
    session_id = write_session(store, SessionConfig(mode=PRACTICE), PRACTISED)
    found = practice.findings(SessionTracker.view(store, session_id))

    assert [(s.run, s.compound, s.laps, s.counted, s.fading_since) for s in found.stints] == [
        (1, "RH", 9, 8, 7), (2, "RH", 8, 7, 6), (3, "RM", 5, 4, None), (4, "RS", 3, 2, None)]
    assert found.stints[0].best_ms == STEADY and found.stints[0].fading_by == "laps"
    hard, medium, soft = found.compounds
    assert (hard.compound, hard.stints, hard.laps, hard.longest) == ("RH", 2, 17, 9)
    assert hard.useful == (5, 6) and hard.suggested == (5, "fading")
    assert (hard.best_ms, hard.pace_ms) == (STEADY, STEADY)
    assert medium.suggested == (5, "no fade yet") and soft.suggested is None
    # every lap burned two and a half litres; the out lap is not a measure of it
    assert found.fuel_per_lap == pytest.approx(2.5) and hard.fuel_per_lap == pytest.approx(2.5)
    assert found.laps == 25

    figures = practice.starting_figures(found)
    assert figures == {"tyre_life": {"RH": 5, "RM": 5}, "fuel_per_lap": 2.5,
                       "expected_lap_ms": STEADY, "expected_on": "RH"}
    # a race starting on the mediums expects a lap on the mediums
    assert practice.starting_figures(found, "RM")["expected_on"] == "RM"
    assert practice.starting_figures(found, "W")["expected_on"] == "RH"


def test_a_session_has_a_type_and_only_a_race_has_a_distance(tmp_path):
    store = Store(tmp_path / "s.db")
    for config in (SessionConfig(mode=PRACTICE), SessionConfig(mode=QUALIFYING),
                   SessionConfig(mode=QUALIFYING, duration_ms=900_000),
                   SessionConfig(duration_ms=600_000, expected_fuel_per_lap=2.4)):
        assert store.session(store.create_session(config)).config == config
    assert SessionConfig().mode == RACE
    assert [s.config.mode for s in store.sessions(QUALIFYING)] == [QUALIFYING, QUALIFYING]
    assert [s.id for s in store.sessions()] == [4, 3, 2, 1]
    for bad in ({"mode": "warm-up"}, {"mode": PRACTICE, "duration_ms": 600_000},
                {"mode": PRACTICE, "race_laps": 5}, {"mode": QUALIFYING, "race_laps": 5},
                {"expected_fuel_per_lap": 0}):
        with pytest.raises(ValueError):
            SessionConfig(**bad)


def test_a_database_from_before_session_types_holds_races(tmp_path):
    path = tmp_path / "old.db"
    store = Store(path)
    session_id = store.create_session(SessionConfig(duration_ms=600_000))
    store.close()
    raw = sqlite3.connect(path)
    raw.executescript("alter table sessions drop column mode;"
                      "alter table sessions drop column expected_fuel_per_lap;"
                      "pragma user_version = 11;")
    raw.close()
    store = Store(path)
    assert store.session(session_id).config == SessionConfig(duration_ms=600_000)
    assert store.session(store.create_session(SessionConfig(mode=PRACTICE))).config.mode == PRACTICE


# practice as the dashboard sees it

def test_a_practice_session_has_no_race_and_carries_its_tyres_from_run_to_run(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "mode": "practice",
                              "minutes": 30, "laps": 12, "compound": "RH"})
        # a game that says the race is 12 laps is not asked: this is practice
        await send(packets([(0, None, 5), (1, None, 300), (2, 89_000, 300), (3, 80_000, 300),
                            (4, 80_100, 60)], total_laps=12, car_code=CAR))
        first = server.state()
        # back to the pits and out again: a second run
        await send(packets([(0, None, 60), (1, None, 300), (2, 90_000, 300), (3, 80_300, 60)],
                           first_id=20_000, car_code=CAR))
        second = server.state()
        # this time on softs, said during the out lap of the third run
        await send(packets([(0, None, 60), (1, None, 30)], first_id=40_000, car_code=CAR))
        await server.cmd_tyres({"cmd": "tyres", "compound": "RS"})
        return server, said, first, second, server.state()

    server, said, first, second, third = asyncio.run(scenario())
    store = server.store
    assert first["session"]["mode"] == "practice"
    assert (first["session"]["duration_ms"], first["session"]["race_laps"]) == (None, None)
    assert first["projection"]["at_pace"] is None and not first["session"]["finished"]
    assert first["qualifying"] is None and first["practice_offer"] is None
    assert [(s["run"], s["compound"], s["laps"], s["counted"], s["current"])
            for s in first["practice"]["stints"]] == [(1, "RH", 3, 2, True)]
    assert first["practice"]["compounds"][0]["best_ms"] == 80_000

    # one session throughout, and the second run is on what the first was on
    assert len(store.sessions()) == 1
    assert [(s["run"], s["compound"], s["laps"]) for s in second["practice"]["stints"]] == [
        (1, "RH", 3), (2, "RH", 2)]
    assert second["practice"]["compounds"][0]["stints"] == 2
    assert any("new run: taken to be on Racing Hard again" in n for n in notices(said))
    # a tap on the out lap changes the run's tyres, and does not add a set
    assert [(s.run, s.from_lap, s.compound) for s in store.tyre_sets(1)] == [
        (1, 1, "RH"), (2, 1, "RH"), (3, 1, "RS")]
    assert [(s["run"], s["compound"]) for s in third["practice"]["stints"]][-1] == (3, "RS")


def test_tyres_tapped_in_the_pits_between_runs_are_for_the_next_run(tmp_path):
    """found on the ps5 on 2026-12-04: hards tapped in a lobby's pits before going out again
    were entered for the run just driven, and that run's laps were then counted as hards."""
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "mode": "practice",
                              "compound": "RM"})
        await send(packets([(0, None, 5), (1, None, 300), (2, 89_000, 300), (3, 80_000, 60)]))
        lapping = server.state()["tyres"]
        # back in the pits: the lap counter is at 0 and the next run has not begun
        await send(packets([(0, None, 60)], first_id=20_000))
        await server.cmd_tyres({"cmd": "tyres", "compound": "RS"})
        await server.cmd_tyres({"cmd": "tyres", "compound": "RH"})
        waiting = server.state()
        await send(packets([(1, None, 300), (2, 91_000, 60)], first_id=20_060))
        out = server.state()
        # the same with the game showing the pit menu, the car off the road, on lap 2
        await send(packets([(2, 91_000, 30)], first_id=30_000, flags=0))
        await server.cmd_tyres({"cmd": "tyres", "compound": "RS"})
        return server, said, lapping, waiting, out, server.state()

    server, said, lapping, waiting, out, menu = asyncio.run(scenario())
    assert (lapping["between_runs"], lapping["next_run"]) == (False, None)
    assert waiting["tyres"]["between_runs"]
    # tapped twice: the second tap is the one that stands, and the run behind keeps its tyres
    assert waiting["tyres"]["next_run"]["compound"] == "RH"
    assert [(s["run"], s["compound"], s["laps"]) for s in waiting["practice"]["stints"]] == [
        (1, "RM", 2)]
    # the run that then begins is on what was tapped, with nothing carried over it
    assert (out["tyres"]["between_runs"], out["tyres"]["next_run"]) == (False, None)
    assert [(s["run"], s["compound"], s["laps"]) for s in out["practice"]["stints"]] == [
        (1, "RM", 2), (2, "RH", 1)]
    assert not any("taken to be on" in n for n in notices(said))
    assert menu["tyres"]["between_runs"] and menu["tyres"]["next_run"]["compound"] == "RS"
    assert [(s.run, s.from_lap, s.compound) for s in server.store.tyre_sets(1)] == [
        (1, 1, "RM"), (2, 1, "RH"), (3, 1, "RS")]


def test_a_race_is_never_between_runs(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 30, "compound": "RM"})
        await send(packets([(0, None, 5), (1, None, 300), (2, 89_000, 300), (3, 80_000, 30)]))
        await send(packets([(3, 80_000, 30)], first_id=30_000, flags=0))
        await server.cmd_tyres({"cmd": "tyres", "compound": "RH"})
        return server.state()["tyres"]

    tyres = asyncio.run(scenario())
    assert not tyres["between_runs"] and tyres["next_run"] is None
    assert [(s["run"], s["compound"]) for s in tyres["sets"]] == [(1, "RM"), (1, "RH")]


def test_the_driver_decides_the_stint_length(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        write_session(server.store, SessionConfig(mode=PRACTICE), PRACTISED, ended=False)
        await server.attach(server.resumed(1), "192.0.2.1")
        before = server.state()["practice"]["compounds"]
        await server.cmd_tyre_life({"cmd": "tyre_life", "compound": "RH", "laps": 6})
        return before, server.state()["practice"]["compounds"]

    before, after = asyncio.run(scenario())
    assert [(c["compound"], c["suggested"], c["entered"]) for c in before] == [
        ("RH", {"laps": 5, "why": "fading"}, None),
        ("RM", {"laps": 5, "why": "no fade yet"}, None), ("RS", None, None)]
    # the suggestion stands as a suggestion; what is entered is the driver's
    assert (after[0]["suggested"], after[0]["entered"]) == ({"laps": 5, "why": "fading"}, 6)


# what practice found, offered to a race

def race_after_practice(tmp_path, practised=PRACTISED):
    server, said, send, time = rig(tmp_path)
    write_session(server.store, SessionConfig(mode=PRACTICE), practised)
    return server, said, send


def test_a_race_in_the_car_and_at_the_track_practised_is_offered_what_was_found(tmp_path):
    async def scenario():
        server, said, send = race_after_practice(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 60, "compound": "RH"})
        await send(packets([(0, None, 30)], car_code=CAR))
        unknown_track = server.state()["practice_offer"]
        await server.cmd_track({"cmd": "track", "track_id": TRACK})
        offered = server.state()
        await server.cmd_use_practice({"cmd": "use_practice"})
        await send(packets([(1, None, 120)], first_id=2000, car_code=CAR, fuel_level=60.0,
                           fuel_capacity=100.0))
        return server, unknown_track, offered, server.state()

    server, unknown_track, offered, used = asyncio.run(scenario())
    # not before the track is known: practice somewhere else says nothing about here
    assert unknown_track is None
    offer = offered["practice_offer"]
    assert (offer["session"], offer["laps"]) == (1, 25)
    assert offer["tyre_life"] == {"RH": 5, "RM": 5}
    assert (offer["expected_lap_ms"], offer["expected_on"], offer["fuel_per_lap"]) == (
        STEADY, "RH", 2.5)
    assert offered["tyres"]["life"] == {} and offered["fuel"]["per_lap"] is None

    # taken: the race starts with a tyre life, a lap time and the fuel a lap uses
    assert used["practice_offer"] is None
    assert used["tyres"]["life"] == {"RH": 5, "RM": 5}
    config = server.store.session(2).config
    assert (config.expected_lap_ms, config.expected_fuel_per_lap) == (STEADY, 2.5)
    assert (used["fuel"]["per_lap"], used["fuel"]["expected"], used["fuel"]["laps_used"]) == (
        2.5, True, 0)
    assert used["fuel"]["laps_in_tank"] == pytest.approx(24.0)
    assert used["projection"]["pace_ms"] == STEADY
    assert events(server.store, 2, "practice_used") == [{"session": 1}]


def test_the_offer_can_be_turned_down_and_is_not_made_twice(tmp_path):
    async def scenario():
        server, said, send = race_after_practice(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 60})
        await send(packets([(0, None, 30)], car_code=CAR))
        await server.cmd_track({"cmd": "track", "track_id": TRACK})
        offered = server.state()["practice_offer"]
        await server.cmd_decline_practice({"cmd": "decline_practice"})
        declined = server.state()
        with pytest.raises(ValueError, match="no practice session"):
            await server.cmd_use_practice({"cmd": "use_practice"})
        return offered, declined

    offered, declined = asyncio.run(scenario())
    assert offered is not None and declined["practice_offer"] is None
    assert declined["tyres"]["life"] == {}


def test_practice_in_another_car_or_at_another_track_is_not_offered(tmp_path):
    async def scenario(folder, car, track):
        server, said, send = race_after_practice(folder)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 60})
        await send(packets([(0, None, 30)], car_code=car))
        await server.cmd_track({"cmd": "track", "track_id": track})
        return server.state()["practice_offer"]

    other_track = [t for t in catalog.tracks() if t != TRACK][0]
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    assert asyncio.run(scenario(tmp_path / "a", CAR + 1, TRACK)) is None
    assert asyncio.run(scenario(tmp_path / "b", CAR, other_track)) is None


# from practice or qualifying into the race

def test_handing_over_to_the_race_types_nothing_twice(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({
            "cmd": "new", "ip": "192.0.2.1", "mode": "qualifying", "minutes": 15,
            "compound": "RS", "settings": {"refuel_lps": 4.0, "required_tyres": ["RM"],
                                           "usable_tyres": ["RM", "RS"]},
            "tyre_life": {"RS": 7}})
        await send(packets([(0, None, 5), (1, None, 300), (2, 88_000, 300), (3, 79_500, 60)],
                           car_code=CAR))
        await server.cmd_track({"cmd": "track", "track_id": TRACK})
        await server.cmd_handover({"cmd": "handover", "minutes": 60})
        waiting = server.state()
        await send(packets([(0, None, 30), (1, None, 60)], first_id=9000, car_code=CAR))
        with pytest.raises(ValueError, match="already a race"):
            await server.cmd_handover({"cmd": "handover"})
        return server, said, waiting, server.state()

    server, said, waiting, racing = asyncio.run(scenario())
    store = server.store
    old, new = store.session(1), store.session(2)
    assert old.config.mode == QUALIFYING and old.clock.ended_elapsed_ms is not None
    # the car is read from the game again, and is the same car
    assert new.config == SessionConfig(duration_ms=3_600_000, track=old.config.track,
                                       car=old.config.car)
    assert (new.race_settings, new.tyre_life) == (old.race_settings, {"RS": 7})
    assert new.track_id == TRACK
    assert [(s.from_lap, s.compound) for s in store.tyre_sets(2)] == [(1, "RS")]
    assert (waiting["session"]["id"], waiting["session"]["mode"], waiting["session"]["status"]) == (
        2, "race", "not_started")
    assert racing["session"]["status"] == "running" and racing["session"]["track"]
    assert events(store, 2, "follows") == [{"session": 1, "why": "qualifying"}]


def test_a_race_handed_over_to_waits_for_its_start_while_the_car_is_still_lapping(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "mode": "practice",
                              "compound": "RH"})
        await send(packets([(0, None, 5), (1, None, 300), (2, 88_000, 300), (3, 80_000, 60)]))
        await server.cmd_handover({"cmd": "handover", "minutes": 30})
        # the run goes on: laps end, and none of them is the race
        await send(packets([(3, 80_000, 300), (4, 80_100, 300), (5, 80_200, 60)], first_id=3000))
        lapping = server.state()["session"]
        again = server.resumed(2)
        # then the grid and the start
        await send(packets([(0, None, 60), (1, None, 30)], first_id=9000))
        return server, lapping, again

    server, lapping, again = asyncio.run(scenario())
    assert (lapping["id"], lapping["status"]) == (2, "not_started")
    # and it still waits if the app is closed and opened in between
    assert not again.joins_under_way
    assert len(server.store.sessions()) == 2 and server.session.clock.status == "running"
    (started,) = events(server.store, 2, "session_started")
    assert started["trigger"] == "lap_counter_0_to_1" and server.store.laps(2) == []


def test_a_race_begun_again_is_not_offered_practice_a_second_time(tmp_path):
    async def scenario():
        server, said, send = race_after_practice(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 60, "compound": "RH"})
        await send(packets([(0, None, 30)], car_code=CAR))
        await server.cmd_track({"cmd": "track", "track_id": TRACK})
        await server.cmd_use_practice({"cmd": "use_practice"})
        await send(packets([(1, None, 300), (2, 88_000, 300), (0, None, 30)], first_id=2000,
                           car_code=CAR))
        return server, server.state()

    server, state = asyncio.run(scenario())
    assert state["session"]["id"] == 3 and state["practice_offer"] is None
    # what was taken from practice came along
    config = server.store.session(3).config
    assert (config.expected_lap_ms, config.expected_fuel_per_lap) == (STEADY, 2.5)
    assert state["tyres"]["life"] == {"RH": 5, "RM": 5}


# qualifying

def test_qualifying_is_runs_of_an_out_lap_and_timed_laps(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "mode": "qualifying",
                              "minutes": 15, "compound": "RM"})
        await send(packets([(0, None, 5), (1, None, 120)], total_laps=10))
        out = server.state()
        await send(packets([(2, 95_000, 300), (3, 80_400, 300), (4, 79_900, 60)], first_id=2000))
        first = server.state()
        # into the pits, softs on, out again
        await send(packets([(0, None, 60), (1, None, 30)], first_id=30_000))
        await server.cmd_tyres({"cmd": "tyres", "compound": "RS"})
        await send(packets([(1, None, 300), (2, 93_000, 300), (3, 79_200, 300), (4, 79_650, 30)],
                           first_id=30_090))
        return server, out, first, server.state()

    server, out, first, second = asyncio.run(scenario())
    assert (out["session"]["mode"], out["session"]["duration_ms"]) == ("qualifying", 900_000)
    assert out["session"]["race_laps"] is None and out["practice"] is None
    assert (out["qualifying"]["on"], out["qualifying"]["best"], out["qualifying"]["run"]) == (
        "out", None, 1)

    assert first["qualifying"]["on"] == "timed"
    assert first["qualifying"]["best"] == {"run": 1, "lap": 3, "ms": 79_900,
                                           "lap_id": first["laps"][2]["id"]}
    (run,) = first["qualifying"]["runs"]
    assert [(l["number"], l["ms"], l["out"], l["counts"]) for l in run["laps"]] == [
        (1, 95_000, True, False), (2, 80_400, False, True), (3, 79_900, False, True)]
    # the qualifying time counts down, and the laps that can still be begun are projected
    assert first["session"]["remaining_ms"] < 900_000
    assert first["projection"]["at_pace"]["laps_to_go"] >= 1

    one, two = second["qualifying"]["runs"]
    assert (one["compound"], one["best_ms"], two["compound"], two["best_ms"]) == (
        "RM", 79_900, "RS", 79_200)
    assert second["qualifying"]["best"]["ms"] == 79_200 and second["qualifying"]["run"] == 2
    assert [l["out"] for l in two["laps"]] == [True, False, False]
