"""the lap to beat, left alone: this session's fastest on the compound now on the car."""

import asyncio

import pytest

from gt7endurance.tracking import tyres as tyre_rules
from gt7endurance.tracking.session import SessionTracker
from test_game_modes import circuit, packets, rig

LAP_MS = {ticks: round(ticks * 1001 / 60) for ticks in (540, 600, 610, 630, 660, 700)}


class Drive:
    """laps round a circle, each of so many packets, one after another."""

    def __init__(self, server, send):
        self.server, self.send = server, send
        self.packet_id, self.lap, self.last, self.owed = 1000, 0, None, None

    async def grid(self):
        await self.send(packets([(0, None, 5)], first_id=self.packet_id, car_code=3221))
        self.packet_id += 5
        self.lap, self.last, self.owed = 1, None, None

    async def part(self, ticks, begin, part):
        """some of the lap in progress."""
        out = circuit(self.lap, self.last, ticks, self.packet_id, part=part, begin=begin)
        self.packet_id += len(out)
        await self.send(out)

    async def laps(self, *each):
        """whole laps, the last with its line crossed and a tenth of the next one driven."""
        for ticks in each:
            await self.part(ticks, self.owed or 0.0, 1.0 - (self.owed or 0.0))
            self.lap, self.last, self.owed = self.lap + 1, LAP_MS[ticks], None
        await self.part(600, 0.0, 0.1)
        self.owed = 0.1


def driven(tmp_path, scenario, **new):
    async def run():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 60, **new})
        drive = Drive(server, send)
        await drive.grid()
        return await scenario(server, drive, time)
    return asyncio.run(run())


def beat(server):
    """the lap to beat, its compound, and what is waited for when there is none."""
    state = server.state()
    delta = state["delta"]
    if delta is None:
        return None, state["delta_waits"]
    assert state["delta_waits"] is None
    return delta["reference"]["lap"], delta["reference"]["compound"]


def test_each_compound_has_its_own_lap_to_beat_and_keeps_it(tmp_path):
    async def scenario(server, drive, time):
        seen = {"at the start": beat(server)}
        await drive.laps(600, 610, 630)
        seen["mediums"] = beat(server)
        server.session.set_tyres("RS", 5)
        await drive.laps(600)
        # lap 5 is the first on the softs: the mediums' best says nothing about it
        seen["on softs"] = beat(server), server.session.behind_ms(), server.session.beside()
        await drive.laps(540)
        # the lap out of the pits is no lap to beat, quick as it was
        seen["after the out lap"] = beat(server)
        await drive.laps(610)
        seen["a soft lap"] = beat(server), server.state()["delta"]["last"]
        await drive.laps(630)
        seen["a slower one"] = beat(server)
        # mediums again: their best is still the one from before the softs
        server.session.set_tyres("RM", 9)
        await drive.laps(600)
        seen["mediums again"] = beat(server), server.state()["delta"]["last"]
        # and it is read the same from storage
        again = SessionTracker.resume(server.store, server.session.session_id, time.mono_ns, time.wall_ms)
        return seen, again.delta()["reference"]

    seen, stored = driven(tmp_path, scenario, compound="RM")
    assert seen["at the start"] == (None, {"compound": "RM", "elsewhere": False, "surface": None})
    first = seen["mediums"][0]
    assert seen["mediums"] == (first, "RM")
    waiting = (None, {"compound": "RS", "elsewhere": True, "surface": None})
    assert seen["on softs"] == (waiting, None, None) and seen["after the out lap"] == waiting
    assert seen["a soft lap"][0] == (6, "RS") == seen["a slower one"]
    assert seen["mediums again"][0] == (first, "RM") and first < 4
    # the lap before this one was on the other compound, so it is not set against this one's best
    assert seen["mediums again"][1] is None
    assert (stored["lap"], stored["compound"]) == (first, "RM")


def test_a_tap_put_right_puts_the_lap_to_beat_right(tmp_path):
    async def scenario(server, drive, time):
        await drive.laps(600, 610, 630)
        before = beat(server)
        server.session.set_tyres("RH", 4)
        wrong = beat(server)
        server.session.set_tyres("RM", 4)
        return before, wrong, beat(server)

    before, wrong, right = driven(tmp_path, scenario, compound="RM")
    assert wrong == (None, {"compound": "RH", "elsewhere": True, "surface": None})
    assert before[1] == "RM" and right[1] == "RM"


def test_with_no_tyres_entered_every_lap_is_on_the_same(tmp_path):
    async def scenario(server, drive, time):
        await drive.laps(660, 600, 630)
        return beat(server)

    assert driven(tmp_path, scenario) == (2, None)


def test_a_lap_chosen_by_hand_stays_through_a_change_of_tyres(tmp_path):
    async def scenario(server, drive, time):
        await drive.laps(660, 600, 630)
        slow = server.store.laps(server.session.session_id)[2]
        await server.cmd_reference({"cmd": "reference", "lap_id": slow.id})
        server.session.set_tyres("RS", 5)
        await drive.laps(600, 610)
        chosen = server.state()["delta"]["reference"]
        await server.cmd_reference({"cmd": "reference", "lap_id": None})
        return chosen, beat(server)

    chosen, after = driven(tmp_path, scenario, compound="RM")
    assert (chosen["lap"], chosen["chosen"], chosen["compound"]) == (3, True, None)
    # given up on tyres with no lap of their own yet, there is no lap to beat
    assert after == (None, {"compound": "RS", "elsewhere": True, "surface": None})


@pytest.mark.parametrize("run, lap, compound", [
    (1, 1, None), (1, 2, "RM"), (1, 9, "RS"), (2, 1, "RS"), (2, 4, "RH"), (3, 1, "RH")])
def test_a_compound_is_taken_to_stay_on_until_another_is_entered(run, lap, compound):
    class Set:
        def __init__(self, run, from_lap, compound):
            self.run, self.from_lap, self.compound = run, from_lap, compound

    sets = [Set(1, 2, "RM"), Set(1, 8, "RS"), Set(2, 3, "RH")]
    assert tyre_rules.compound_on(sets, run, lap) == compound
    assert tyre_rules.compound_on([], run, lap) is None
