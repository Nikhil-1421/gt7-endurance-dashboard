"""car testing over what is stored: practice stints as runs, and the cars ranked."""

import asyncio

import pytest

from gt7endurance import catalog
from gt7endurance.storage.store import PRACTICE, RACE, SessionConfig, Store
from gt7endurance.tracking import cartest, testing
from test_game_modes import rig
from test_practice import write_session

GR3 = [car.id for car in catalog.car_list().values() if car.group_name == "Gr.3"][:3]
GR4 = [car.id for car in catalog.car_list().values() if car.group_name == "Gr.4"][:1]
HERE, THERE = list(catalog.tracks())[:2]


def cars_driven(store):
    """three gr.3 cars and a gr.4 one. a fades from stint lap 7 on hards and b from 5; on softs a
    has a full run and b a short one; c was only driven somewhere else."""
    a = write_session(store, SessionConfig(mode=PRACTICE), [("RH", 9, 7), ("RS", 6, None)], car=GR3[0], track=HERE)
    b = write_session(store, SessionConfig(mode=PRACTICE), [("RH", 9, 5), ("RS", 3, None)], car=GR3[1], track=HERE)
    c = write_session(store, SessionConfig(mode=PRACTICE), [("RH", 9, None)], car=GR3[2], track=THERE)
    d = write_session(store, SessionConfig(mode=PRACTICE), [("RH", 9, None)], car=GR4[0], track=HERE)
    write_session(store, SessionConfig(mode=RACE, duration_ms=3_600_000), [("RH", 9, None)], car=GR3[2], track=HERE)
    return a, b, c, d


def test_practice_stints_are_runs_and_the_cars_are_ranked(tmp_path):
    store = Store(tmp_path / "s.db")
    a, b, c, d = cars_driven(store)
    found = testing.entries(store)
    # a race is not a test; each practice stint on a compound is a run
    assert [(e.session_id, e.run.compound, e.run.clean, e.run.life) for e in found] == [
        (a, "RH", 8, 6), (a, "RS", 5, 6), (b, "RH", 8, 4), (b, "RS", 2, None), (c, "RH", 8, 9), (d, "RH", 8, 9)]
    assert found[0].run.average_ms == 80_300 and found[2].run.average_ms == 80_750
    assert found[0].run.fuel_per_lap == 2.5 and found[0].run.car == str(GR3[0]) and found[0].run.track == str(HERE)

    said = testing.report(store, group="Gr.3")
    assert said["groups"] == ["Gr.3", "Gr.4"] and said["weights"] == cartest.WEIGHTS
    first, second = said["scored"]
    assert (first["car"], first["score"], first["parts"]) == (
        str(GR3[0]), 100.0, {"pace": 100.0, "tyres": 100.0, "fuel": 100.0, "best": 100.0})
    # b averages 80.750 against 80.300, and its hards last 4 laps against 6
    assert (second["car"], second["score"], second["parts"]) == (
        str(GR3[1]), 81.6, {"pace": 86.0, "tyres": 66.7, "fuel": 100.0, "best": 100.0})
    assert said["waiting"] == [{"car": str(GR3[2]), "why": cartest.ALONE, "clean": 0}]
    assert said["next"] == [
        {"what": "finish", "car": str(GR3[1]), "track": str(HERE), "compound": "RS"},
        {"what": "rival", "car": str(GR3[2]), "track": str(THERE), "compound": "RH"}]
    board = said["boards"][str(HERE)]
    assert sorted(board) == ["RH", "RS", "all"] and [(row["car"], row["gap_ms"]) for row in board["RH"]["average"]] == [
        (str(GR3[0]), None), (str(GR3[1]), 450.0)]
    assert said["by_track"][str(GR3[0])][str(HERE)] == {"average_ms": 80_000.0, "compound": "RS"}
    assert [(one["session_id"], len(one["runs"])) for one in said["sessions"]] == [(c, 1), (b, 2), (a, 2)]
    # every car, with no group asked for: the gr.4 car is set against the two on hards here
    assert [one["car"] for one in testing.report(store)["scored"]][0] == str(GR4[0])
    assert testing.report(store, group="Gr.1")["scored"] == []


def test_wear_feel_and_a_verdict_go_into_the_ranking(tmp_path):
    store = Store(tmp_path / "s.db")
    a, b, c, d = cars_driven(store)
    # photographed after the hard stints: a has used 36 percent in 9 laps, b 18
    store.set_tyre_wear(a, 1, 1, {"fl": 64, "fr": 70, "rl": 80, "rr": 80}, 9, 1)
    store.set_tyre_wear(b, 1, 1, {"fl": 82, "fr": 85, "rl": 90, "rr": 90}, 9, 1)
    store.set_car_marks(a, {"cornering": 5, "braking": 3}, None, "lively", 1)
    said = testing.report(store, group="Gr.3")
    by_car = {one["car"]: one for one in said["scored"]}
    # on wear, b is the one that lasts: 2 percent a lap against 4
    assert (by_car[str(GR3[0])]["parts"]["tyres"], by_car[str(GR3[1])]["parts"]["tyres"]) == (50.0, 100.0)
    assert by_car[str(GR3[0])]["parts"]["feel"] == 75.0
    row = said["boards"][str(HERE)]["RH"]["average"][0]
    assert (row["wear_rate"], row["wear"]["worst"], row["wear"]["life"]) == (4.0, "fl", 22)
    marked = next(one for one in said["sessions"] if one["session_id"] == a)
    assert (marked["feel"], marked["verdict"], marked["notes"]) == ({"cornering": 5, "braking": 3}, None, "lively")
    # ruled out, a car keeps its score and goes below the rest
    store.set_car_marks(a, {}, "out", "", 2)
    assert [(one["car"], one["ruled_out"]) for one in testing.report(store, group="Gr.3")["scored"]] == [
        (str(GR3[1]), False), (str(GR3[0]), True)]


def test_marks_are_checked_before_they_are_kept():
    assert testing.marks_given({"kerbs": 4}, "retest", "  again on softs ") == ({"kerbs": 4}, "retest", "again on softs")
    assert testing.marks_given(None, None, None) == ({}, None, "")
    for feel, verdict, notes in (({"kerbs": 9}, None, ""), ({}, "maybe", ""), ({}, None, "x" * 2001)):
        with pytest.raises(ValueError):
            testing.marks_given(feel, verdict, notes)


def test_the_tracker_answers_with_the_ranking_and_keeps_the_marks(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        a, b, c, d = cars_driven(server.store)
        await server.cmd_car_marks({"session_id": a, "feel": {"stability": 4}, "verdict": "keep", "notes": "the one"})
        await server.cmd_car_test({"id": 3, "group": "Gr.3", "weights": {"tyres": 0}})
        refused = []
        for bad in ({"session_id": a, "feel": {"stability": 7}}, {"session_id": 5, "verdict": "keep"},
                    {"session_id": 99, "verdict": "keep"}):
            try:
                await server.cmd_car_marks(bad)
            except (ValueError, KeyError) as error:
                refused.append(type(error).__name__)
        try:
            await server.cmd_car_test({"weights": {"pace": 400}})
        except ValueError:
            refused.append("weights")
        return a, [m for m in said if m.get("type") == "car_test"], refused

    a, answers, refused = asyncio.run(scenario())
    answer, = answers
    assert (answer["id"], answer["group"], answer["weights"]["tyres"]) == (3, "Gr.3", 0)
    assert answer["scored"][0]["parts"]["feel"] == 75.0
    assert next(one for one in answer["sessions"] if one["session_id"] == a)["verdict"] == "keep"
    # a mark that cannot be, a session that is a race, one that is not there, and a weight too great
    assert refused == ["ValueError", "ValueError", "KeyError", "weights"]
