"""opening the tracker and driving: what is found, followed, made and let go by itself."""

import asyncio
import json

import pytest

import packed
from builders import TICK_NS, FakeTime
from gt7endurance.storage.store import PRACTICE, QUALIFYING, SessionConfig
from gt7endurance.telemetry.capture import CaptureReader
from gt7endurance.telemetry.discover import Console, Search
from gt7endurance.telemetry.pipeline import TelemetryPipeline
from gt7endurance.telemetry.receiver import TelemetryReceiver
from gt7endurance.tools import follow, serve
from gt7endurance.tracking.clock import ENDED, NOT_STARTED, RUNNING
from test_game_modes import (
    BEFORE_THE_START, IN_A_MENU, IN_THE_ROOM, JOINED_ON_LAP_2, ON_THE_ROAD, packets,
)

DRIVING = {"speed_mps": 40.0, "car_code": 3221}
HOUR_NS = 3_600 * 10 ** 9


class Net:
    """a tracker that follows by itself, its packets handed in and its searches answered."""

    def __init__(self, folder, time=None, consoles=()):
        self.time = time or FakeTime()
        self.said, self.asked, self.consoles = [], [], list(consoles)
        self.server = serve.Server(folder, send=self.said.append, mono_ns=self.time.mono_ns,
                                   wall_ms=self.time.wall_ms, by_itself=True)
        self.follower = self.server.follower
        self.follower.search = self.search
        self.server.listen_to = self.listen_to
        self.server.stay_awake = lambda: None

    async def search(self, also=(), telemetry_port=None):
        self.asked.append((also, telemetry_port))
        return Search(tuple(self.consoles))

    def listen_to(self, ip, relay_port):
        server = self.server
        server.console_ip, server.relay_port = ip, relay_port
        server.receiver = TelemetryReceiver(ip or "", TelemetryPipeline(on_sample=server.on_sample),
                                            on_datagram=server.record, clock_ns=self.time.mono_ns,
                                            relayed=relay_port is not None)
        server.receiver_task = asyncio.get_running_loop().create_future()
        server.receiver_task.set_result(None)

    def send(self, datagrams):
        for datagram in datagrams:
            self.time.follow(self.time.mono + TICK_NS)
            self.server.receiver._on_datagram(datagram, (self.server.console_ip, 0))

    async def step(self, look=False):
        if look:
            self.follower._next_look = 0.0
            self.follower._quiet_since = -100.0
        await self.follower.step()

    @property
    def status(self):
        return self.follower.watching()["status"]

    @property
    def sessions(self):
        return sorted(self.server.store.sessions(), key=lambda s: s.id)

    def recordings(self):
        return sorted(path.name for path in self.server.captures.glob("*")) \
            if self.server.captures.exists() else []

    def notices(self):
        return [m["message"] for m in self.said if m["type"] in ("notice", "error")]


PS5 = Console("192.0.2.7", "Nik's PS5", "PS5", "on", id="AA")
OTHER = Console("192.0.2.9", "PS5-9", "PS5", "rest mode", id="BB")


def run(scenario):
    return asyncio.run(scenario())


# finding the console

def test_the_one_console_there_is_found_followed_and_kept_for_next_time(tmp_path):
    async def scenario():
        net = Net(tmp_path)
        assert net.status == "looking"
        await net.step()
        # nothing there yet: it says so and goes on asking
        assert net.status == "none" and net.server.receiver is None
        net.consoles = [PS5]
        await net.step(look=True)
        assert net.server.console_ip == PS5.address and net.status == "silent"
        assert net.asked[0][1] is not None

        # opened again: it listens there at once, and nothing is asked of the network
        again = Net(tmp_path, consoles=[PS5])
        await again.step()
        assert again.server.console_ip == PS5.address and again.asked == []
        assert again.follower.watching()["console"]["name"] == "Nik's PS5"
        await again.step()
        assert again.asked == []

    run(scenario)
    assert json.loads((tmp_path / "data" / "console.json").read_text()) == {
        "ip": PS5.address, "id": "AA", "name": "Nik's PS5"}


def test_a_console_that_has_moved_is_followed_and_one_at_rest_is_said_to_be(tmp_path):
    async def scenario():
        net = Net(tmp_path, consoles=[PS5])
        await net.step()
        # the console answers from where it was: right place, no game
        net.consoles = [Console(PS5.address, PS5.name, "PS5", "rest mode", id="AA"), OTHER]
        await net.step(look=True)
        assert (net.status, net.follower.power) == ("silent", "rest mode")
        # with a listener on the telemetry port only the consoles' own answer is asked for
        assert net.asked[-1] == ((PS5.address,), None)
        # a new address, among others: known by its own identifier
        net.consoles = [OTHER, Console("192.0.2.30", PS5.name, "PS5", "on", id="AA")]
        await net.step(look=True)
        assert net.server.console_ip == "192.0.2.30"

    run(scenario)


def test_with_two_consoles_the_driver_chooses(tmp_path):
    async def scenario():
        net = Net(tmp_path, consoles=[PS5, OTHER])
        await net.step()
        assert net.status == "choose" and net.server.receiver is None
        assert [c["address"] for c in net.follower.watching()["consoles"]] == [PS5.address, OTHER.address]
        await net.server.cmd_follow({"cmd": "follow", "ip": OTHER.address})
        assert net.server.console_ip == OTHER.address and net.status == "silent"
        # what the page remembers from before is a hint, and gives way to what is known
        await net.server.cmd_follow({"cmd": "follow", "ip": PS5.address, "hint": True})
        assert net.server.console_ip == OTHER.address

    run(scenario)


def test_another_programs_port_is_listened_to_again(tmp_path):
    async def scenario():
        net = Net(tmp_path)
        await net.server.cmd_follow({"cmd": "follow", "relay_port": 33741})
        again = Net(tmp_path, consoles=[PS5])
        await again.step()
        await again.step(look=True)
        # there is no console to look for: SimHub asks it
        assert again.server.relay_port == 33741 and again.asked == []

    run(scenario)


# when a session begins

def test_nothing_is_kept_until_something_is_driven(tmp_path):
    async def scenario():
        net = Net(tmp_path, consoles=[PS5])
        await net.step()
        # menus, with a demonstration lap going round behind them
        net.send(packets([(0, None, 60), (1, None, 300), (2, 90_000, 60)], flags=IN_A_MENU, **DRIVING))
        assert net.status == "ready" and net.sessions == [] and net.recordings() == []
        # in the pit box: there is a session to enter tyres in
        net.send(packets([(0, None, 120)], first_id=5000, car_code=3221, speed_mps=0.0))
        (waiting,) = net.sessions
        assert waiting.clock.started_wall_ms is None and len(net.recordings()) == 1
        capture = net.server.capture
        left = net.server.session
        await net.server.detach()
        net.server.leave(left, capture)
        assert net.sessions == [] and net.recordings() == []

    run(scenario)


def test_a_race_is_told_from_the_menus_before_it_with_nothing_pressed(tmp_path):
    async def scenario():
        net = Net(tmp_path, consoles=[PS5])
        await net.step()
        datagrams = packed.datagrams(BEFORE_THE_START)
        net.send(datagrams)
        return net

    net = run(scenario)
    (race,) = net.sessions
    session = net.server.session
    assert session.clock.status == RUNNING and not session.warm_up
    # its recording begins with what the game was showing before the car was his
    kept = [d for _, d in CaptureReader(net.server.capture.path)]
    assert len(kept) > 0


def test_laps_in_a_room_are_laps_and_shown_as_practice_and_qualifying_both(tmp_path):
    async def scenario():
        net = Net(tmp_path, consoles=[PS5])
        await net.step()
        net.send([d for _, d in CaptureReader(IN_THE_ROOM)])
        state = net.server.state()
        await net.server.cmd_name({"cmd": "name", "as": PRACTICE})
        named = net.server.state()
        await net.server.cmd_name({"cmd": "name", "as": None})
        with pytest.raises(ValueError):
            await net.server.cmd_name({"cmd": "name", "as": "a race"})
        await net.server.cmd_end({"cmd": "end"})
        # said afterwards, in Sessions
        await net.server.cmd_name({"cmd": "name", "as": QUALIFYING, "session_id": 1})
        await net.server.cmd_history({"cmd": "history"})
        return net, state, named

    net, state, named = run(scenario)
    assert state["session"]["warm_up"] and state["session"]["named"] is None
    assert state["session"]["by_itself"]
    assert state["practice"]["stints"] and state["qualifying"]["best"]
    assert named["session"]["named"] == PRACTICE and len(named["laps"]) == len(state["laps"])
    (listed,) = next(m for m in net.said if m["type"] == "history")["sessions"]
    assert (listed["warm_up"], listed["named"], listed["before_a_race"]) == (True, QUALIFYING, False)


def test_opened_with_a_race_under_way_it_joins_and_is_told_the_length(tmp_path):
    async def scenario():
        net = Net(tmp_path, consoles=[PS5])
        await net.step()
        net.send(packed.datagrams(JOINED_ON_LAP_2))
        return net

    net = run(scenario)
    session = net.server.session
    # a timed race says nothing of its length, and its start was not seen: laps, until told
    assert session.clock.status == RUNNING and session.warm_up
    (first, *_) = net.server.store.laps(1)
    since_joining = session.clock.elapsed_ms()
    session.set_race_length(duration_ms=600_000)
    # the race was on before that: its clock is put on by the laps before, an estimate
    assert session.racing
    assert session.clock.elapsed_ms() - since_joining == first.lap_number * first.duration_ms


# when one is over

def out_and_round(first_id=1000):
    return packets([(0, None, 5), (1, None, 300), (2, 95_000, 60)], first_id=first_id, **DRIVING)


def test_after_end_session_the_next_begins_with_the_next_time_out(tmp_path):
    async def scenario():
        net = Net(tmp_path, consoles=[PS5])
        await net.step()
        net.send(out_and_round())
        await net.server.cmd_end({"cmd": "end"})
        await net.step()
        # still lapping: that is what was ended
        net.send(packets([(2, 95_000, 120)], first_id=2000, **DRIVING))
        assert net.status == "held" and len(net.sessions) == 1
        # stood in the box, and out again
        net.send(packets([(0, None, 60)], first_id=2200, car_code=3221, speed_mps=0.0))
        assert len(net.sessions) == 1
        net.send(packets([(0, None, 5)], first_id=2300, **DRIVING))
        assert len(net.sessions) == 2 and net.server.session.clock.status == NOT_STARTED

    run(scenario)


def test_a_session_nobody_ended_is_ended_as_of_when_the_car_was_last_out(tmp_path):
    async def scenario():
        net = Net(tmp_path, consoles=[PS5])
        await net.step()
        net.send(out_and_round())
        driven_ms = net.server.session.clock.real_elapsed_ms()
        net.time.follow(net.time.mono + HOUR_NS // 2)
        await net.step()
        assert net.server.session is not None
        # the console goes on sending from its menus: the car is what counts
        net.send(packets([(0, None, 60)], first_id=9000, flags=IN_A_MENU, **DRIVING))
        net.time.follow(net.time.mono + HOUR_NS // 2)
        await net.step()
        assert net.server.session is None and net.notices()[-1] == "session ended"
        (left,) = net.sessions
        assert left.clock.ended_elapsed_ms == pytest.approx(driven_ms, abs=50)
        # and the tracker goes on listening for the next
        await net.step()
        assert net.server.receiver is not None and not net.follower.held

    run(scenario)


def test_a_timed_race_with_time_left_and_one_set_up_beforehand_are_not_let_go(tmp_path):
    async def scenario():
        net = Net(tmp_path, consoles=[PS5])
        await net.step()
        await net.server.cmd_new({"cmd": "new", "ip": PS5.address, "minutes": 240})
        net.time.follow(net.time.mono + 5 * HOUR_NS)
        await net.step()
        assert net.server.session.clock.status == NOT_STARTED
        net.server.session.start()
        net.follower.on_road()
        net.time.follow(net.time.mono + 3 * HOUR_NS)
        await net.step()
        assert net.server.session is not None
        net.time.follow(net.time.mono + 2 * HOUR_NS)
        await net.step()
        assert net.server.session is None

    run(scenario)


def test_opened_again_a_session_is_carried_on_with_or_ended_by_how_long_ago_it_was(tmp_path):
    async def scenario():
        net = Net(tmp_path, consoles=[PS5])
        await net.step()
        net.send(out_and_round())
        # quit in the middle of it, and opened a few minutes later
        soon = Net(tmp_path, time=net.time)
        net.time.follow(net.time.mono + HOUR_NS // 10)
        await soon.step()
        assert soon.server.session.session_id == 1 and len(soon.sessions) == 1
        assert soon.server.session.clock.status == RUNNING
        # quit again, and opened the next day
        later = Net(tmp_path, time=net.time)
        net.time.follow(net.time.mono + 14 * HOUR_NS)
        await later.step()
        assert later.server.session is None and later.server.receiver is not None
        (left,) = later.sessions
        assert left.clock.ended_elapsed_ms < HOUR_NS // 10 ** 6
        later.send(out_and_round(first_id=50_000))
        assert [s.id for s in later.sessions] == [1, 2]

    run(scenario)


def test_what_was_taken_for_a_race_can_be_said_not_to_be(tmp_path):
    async def scenario():
        net = Net(tmp_path, consoles=[PS5])
        await net.step()
        # put on the road already moving, as a time trial would be
        net.send(packets([(0, None, 5)], flags=ON_THE_ROAD | 4, **DRIVING))
        net.send(packets([(0, None, 200), (1, None, 300), (2, 95_000, 60)], first_id=1005, **DRIVING))
        assert net.server.session.racing
        await net.server.cmd_take_as_laps({"cmd": "take_as_laps"})
        assert net.server.session.warm_up and net.server.state()["practice"]

    run(scenario)
