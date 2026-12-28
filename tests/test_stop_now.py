"""what to do at a pit stop: the fuel to leave with, the tyres to fit, and when it is shown."""

import asyncio
from pathlib import Path

import pytest

import packed
from test_game_modes import rig
from gt7endurance.calc.stops import stop_fuel
from gt7endurance.tracking import review
from gt7endurance.tracking.tyres import NOT_SAID, REACHES, REQUIRED, WORN, to_fit

FIXTURES = Path(__file__).parent / "fixtures" / "captures"
FIVE_LAPS = FIXTURES / "ps5-nurburgring-gp-5-laps-20261204.gt7p"
WEB = Path(__file__).parent.parent / "src" / "gt7endurance" / "web"


# the fuel

def test_the_stop_of_2026_12_07_worked_out_as_the_car_came_in():
    """he came in on lap 14 with 43.0 l and fifteen laps to go, that one included, and could
    not tell what "14 l short" asked of him. he left with 65.2 l and finished with 8.3 l: the
    race took 56.9 l."""
    fuel = stop_fuel(43.0, 100, 4.062, 15, 0.973, in_pits=True)
    assert fuel.leave_with == pytest.approx(56.98, abs=0.01)
    assert fuel.add == pytest.approx(13.98, abs=0.01)
    assert (fuel.reaches_flag, fuel.stops_after) == (True, 0)
    assert fuel.one_more == pytest.approx(61.04, abs=0.01)


def test_on_the_track_the_stop_is_at_the_end_of_the_lap():
    # four laps to go with this one, half of it driven, at 4 l a lap
    fuel = stop_fuel(10, 100, 4, 4, 0.5, in_pits=False)
    assert (fuel.tank, fuel.leave_with, fuel.add) == (8, 12, 4)
    # where the car is on the lap changes nothing about what is needed after it
    assert stop_fuel(11, 100, 4, 4, 0.25, in_pits=False) == fuel


def test_with_enough_on_board_there_is_nothing_to_add():
    fuel = stop_fuel(30, 100, 4, 6, 0.5, in_pits=True)
    assert (fuel.leave_with, fuel.add, fuel.reaches_flag) == (22, 0, True)


def test_a_race_longer_than_a_tank_is_a_full_tank_and_the_stops_still_to_come():
    # 60 laps at 4 l: 240 l, a tank and two more
    fuel = stop_fuel(5, 100, 4, 60, 0.0, in_pits=True)
    assert (fuel.leave_with, fuel.add, fuel.reaches_flag, fuel.stops_after) == (100, 95, False, 2)
    assert fuel.one_more is None
    # exactly a tank reaches, and a lap more does not fit
    whole = stop_fuel(5, 100, 4, 25, 0.0, in_pits=True)
    assert (whole.leave_with, whole.reaches_flag, whole.stops_after, whole.one_more) == (
        100, True, 0, None)


def test_nothing_is_said_of_fuel_that_cannot_be_worked_out():
    assert stop_fuel(40, 100, None, 10, 0.5, True) is None
    assert stop_fuel(40, 100, 4, None, 0.5, True) is None
    # an electric car has no tank
    assert stop_fuel(0, 0, 4, 10, 0.5, True) is None
    # the last lap: nothing is driven after a stop at the end of it
    assert stop_fuel(40, 100, 4, 1, 0.5, in_pits=False) is None


# the tyres

def test_what_to_fit_is_a_required_compound_then_what_the_laps_given_say():
    assert to_fit(("RS",), 30, 28, ("RM", "RS")) == (("RS",), REQUIRED)
    assert to_fit((), 30, 28) == ((), REACHES)
    assert to_fit((), 28, 28) == ((), REACHES)
    # which of several to put on is the driver's to say, and one is no choice
    assert to_fit((), 20, 28, ("RM", "RS")) == ((), WORN)
    assert to_fit((), 20, 28, ("RM",)) == (("RM",), WORN)
    # no laps given for the set, no race length, or required tyres with none entered yet
    assert to_fit((), None, 28) == to_fit((), 20, None) == to_fit(None, None, 28) == ((), NOT_SAID)


# a recorded race of five laps, with a stop for fuel and tyres at the end of lap 3

def raced(tmp_path, tap=None):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "compound": "RM", "settings": {
            "usable_tyres": ["RH", "RM", "RS"], "required_tyres": ["RS"]}})
        seen, tapped = [], False
        datagrams = packed.datagrams(FIVE_LAPS)
        for at in range(0, len(datagrams), 30):
            await send(datagrams[at:at + 30])
            state = server.state()
            if tap and state["stop_now"] and state["stop_now"]["open"] and not tapped:
                await server.cmd_tyres({"cmd": "tyres", "compound": tap})
                tapped, state = True, server.state()
            seen.append((state["stop_now"], state["live"], state["session"]))
        return server, seen

    return asyncio.run(scenario())


@pytest.fixture(scope="module")
def race(tmp_path_factory):
    return raced(tmp_path_factory.mktemp("race"))


def test_the_panel_is_up_from_the_way_in_until_the_car_is_driven_off(race):
    server, seen = race
    up = [n for n, (stop, live, session) in enumerate(seen) if stop and stop["open"]]
    # one stretch, begun as the car came off the track and over with it at speed again
    assert up == list(range(up[0], up[-1] + 1))
    assert seen[up[0]][1]["in_pit"] and not seen[up[0] - 1][1]["in_pit"]
    assert seen[up[-1] + 1][1]["speed_kmh"] > 100
    # it held while it was read, though the line was crossed in the pit lane: all that moved
    # it was the pit lane driven, a twentieth of a lap
    figures = [seen[n][0]["fuel"]["leave_with"] for n in up]
    assert len({seen[n][0]["per_lap"] for n in up}) == 1
    assert figures == sorted(figures, reverse=True) and figures[0] - figures[-1] < 0.5


def test_the_fuel_it_named_is_what_the_race_took(race):
    server, seen = race
    up = [n for n, (stop, live, session) in enumerate(seen) if stop and stop["open"]]
    named = seen[up[0]][0]["fuel"]["leave_with"]
    left_with = max(live["fuel_level"] for _, live, _ in seen[up[0]:up[-1] + 1])
    over = next(n for n, (_, _, session) in enumerate(seen) if session["finished"])
    assert left_with - seen[over][1]["fuel_level"] == pytest.approx(named, abs=0.8)
    # nothing is said once there is no race to stop in
    assert seen[over][0] is None


def test_a_tap_at_the_stop_is_the_tyres_for_it(tmp_path):
    server, seen = raced(tmp_path, tap="RS")
    stop = next(stop for stop, _, _ in seen if stop and stop["open"])
    assert (stop["chosen"]["compound"], stop["fit"]) == ("RS", [])
    sets = [(s.from_lap, s.compound, s.assumed) for s in server.store.tyre_sets(1)]
    assert sets == [(1, "RM", None), (4, "RS", None)]


def test_before_the_tap_it_asks_for_the_required_one(race):
    server, seen = race
    stop = next(stop for stop, _, _ in seen if stop and stop["open"])
    assert ([one["compound"] for one in stop["fit"]], stop["why"]) == (["RS"], "required")
    assert stop["chosen"] is None and stop["taken"]["why"] == "same"


def test_the_tank_is_kept_and_a_race_estimate_counts_its_stops(race):
    server, seen = race
    assert server.store.session(1).fuel_capacity == 100
    short, long = (review.race_estimate(server.store, 1, race_laps=laps) for laps in (5, 90))
    assert (short["tank"], short["stops"]) == (100, 0)
    assert long["stops"] == -(-long["fuel"] // 100) - 1 > 0
    server.store._db.execute("update sessions set fuel_capacity = null")
    assert review.race_estimate(server.store, 1, race_laps=90)["stops"] is None


def test_the_phone_says_what_the_dashboard_says():
    def words(page):
        text = (WEB / page).read_text(encoding="utf-8")
        begins = text.index("// what the pit stop panel says.")
        return text[begins:text.index("const stopView", begins)]

    assert words("dashboard.html") == words("phone.html")
