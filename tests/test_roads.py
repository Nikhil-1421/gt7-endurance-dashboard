"""the track while its first lap is still being driven, and laps that move to another.

what the first league night's recording showed about finding a road early: on the map
alone, the first fourteen seconds of a lap at sardegna lay along laguna seca's line,
21 m lower. so a road is believed only at its own height, after twenty seconds, when
it is the only one, and when every other layout of its venue is a road that is known.
"""

import asyncio
import math

import pytest

from test_game_modes import circuit, events, notices, packets, rig
from gt7endurance.storage.store import PRACTICE
from gt7endurance.tracking.roads import ENOUGH, SAMPLE_PACKETS, KnownRoad, RoadFinder

# one layout at its venue, and one of six at its venue; neither has an outline
YAS_MARINA, SARDEGNA_B_REVERSE = 2003, 839


def ring(radius=300.0, count=600, way=1, centre=(0.0, 0.0)):
    return [(centre[0] + radius * math.cos(way * 2 * math.pi * n / count),
             centre[1] + radius * math.sin(way * 2 * math.pi * n / count)) for n in range(count)]


def road(track_id, points, height=0.0, session_id=None):
    return KnownRoad.of(track_id, session_id, points, [height] * len(points))


def drive(finder, places, height=0.0):
    """feed places a fifth of a second apart; the road found and how many places it took."""
    for n, (x, z) in enumerate(places, start=1):
        found = finder.feed(x, height, z, SAMPLE_PACKETS)
        if found is not None:
            return found, n
    return None, len(places)


def test_a_road_is_believed_after_twenty_seconds_on_it_and_no_sooner():
    finder = RoadFinder([road(1, ring()), road(2, ring(centre=(5_000.0, 0.0)))])
    found, places = drive(finder, ring(count=400))
    assert (found.track_id, places) == (1, ENOUGH)


def test_the_other_way_round_is_not_that_road():
    finder = RoadFinder([road(1, ring())])
    found, _ = drive(finder, ring(count=400, way=-1))
    assert found is None and not finder.open


def test_a_road_at_another_height_is_not_that_road():
    """two tracks over each other on the map. the car is on the one at its own height."""
    finder = RoadFinder([road(1, ring(), height=21.0)])
    assert drive(finder, ring(count=400))[0] is None
    finder = RoadFinder([road(1, ring(), height=21.0), road(2, ring(), height=0.5)])
    assert drive(finder, ring(count=400))[0].track_id == 2


def test_two_layouts_that_share_their_first_stretch_are_undecided_until_they_part():
    whole = ring(count=600)
    # the short layout leaves the long one a third of the way round and cuts across
    short = whole[:200] + [(whole[200][0] + (whole[599][0] - whole[200][0]) * k / 100,
                            whole[200][1] + (whole[599][1] - whole[200][1]) * k / 100)
                           for k in range(100)]
    finder = RoadFinder([road(1, whole), road(2, short)])
    found, places = drive(finder, ring(count=300))
    # 100 places in the car has driven the shared third; it is the long one once the
    # short one has been off its road for two seconds
    assert found.track_id == 1 and ENOUGH < places <= ENOUGH + 15


def test_a_lap_from_a_session_is_preferred_to_the_same_layouts_map():
    finder = RoadFinder([road(1, ring()), road(1, ring(), session_id=7)])
    assert drive(finder, ring(count=400))[0].session_id == 7


async def laps_of(server, send, first_id, track=None, laps=2, per_lap=3000, **how):
    await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 30})
    await send(packets([(0, None, 5)], first_id=first_id, car_code=3221))
    await send(circuit(1, None, per_lap, first_id + 100, laps=laps, part=1.01, **how))
    if track is not None:
        await server.cmd_track({"cmd": "track", "track_id": track})


def test_a_race_at_a_track_driven_before_has_its_track_and_a_lap_to_beat_during_lap_1(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        # an earlier day: three laps of fifty seconds, and the track picked by hand
        await laps_of(server, send, 1000, track=YAS_MARINA, laps=3)
        await server.cmd_end({"cmd": "end"})
        # today, straight into a race: fifteen seconds of lap 1
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 30})
        await send(packets([(0, None, 5)], first_id=20_000, car_code=3221))
        await send(circuit(1, None, 3000, 20_100, part=0.3))
        early = server.session.track_id
        # twenty-five seconds
        await send(circuit(1, None, 3000, 21_000, part=0.2, begin=0.3))
        named = (server.session.track_id, server.state()["delta"])
        # and on to the end of the lap, and a second into the next
        await send(circuit(1, None, 3000, 21_600, part=0.52, begin=0.5))
        return server, early, named

    server, early, (track, delta) = asyncio.run(scenario())
    store = server.store
    assert early is None and track == YAS_MARINA
    (named,) = events(store, 2, "track_identified")
    assert (named["by"], named["from_session"]) == ("road so far", 1)
    # the lap to beat is that day's, with most of lap 1 still to drive
    assert delta["reference"]["session"] == 1 and delta["behind_ms"] is not None
    # the lap, once driven, bears the name out
    assert events(store, 2, "track_confirmed") == [{
        "track_id": YAS_MARINA, "by": "road", "from_session": 1}]
    assert events(store, 2, "track_dropped") == [] and store.session(2).track_id == YAS_MARINA


def test_a_name_given_during_the_lap_is_taken_back_when_the_lap_goes_elsewhere(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await laps_of(server, send, 1000, track=YAS_MARINA, laps=3)
        await server.cmd_end({"cmd": "end"})
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 30})
        await send(packets([(0, None, 5)], first_id=20_000, car_code=3221))
        # the first half of the lap on that road; then the road bears away on a wider arc
        await send(circuit(1, None, 3000, 20_100, part=0.5))
        named = server.session.track_id
        await send(circuit(1, None, 3000, 21_600, part=0.52, begin=0.5, radius=700,
                           centre=(400.0, 0.0)))
        return server, named

    server, named = asyncio.run(scenario())
    assert named == YAS_MARINA and server.session.track_id is None
    (dropped,) = events(server.store, 2, "track_dropped")
    assert dropped["why"] == "the laps here are on another road"


def test_a_venue_with_layouts_whose_roads_are_not_known_is_not_named_before_the_lap_is_done(
        tmp_path):
    """sardegna has six layouts. with one of them driven, a stretch of road there could
    be any of the others: the lap says which, not its first twenty seconds."""
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await laps_of(server, send, 1000, track=SARDEGNA_B_REVERSE, laps=3)
        await server.cmd_end({"cmd": "end"})
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 30})
        await send(packets([(0, None, 5)], first_id=20_000, car_code=3221))
        await send(circuit(1, None, 3000, 20_100, part=0.9))
        during = server.session.track_id
        await send(circuit(1, None, 3000, 22_800, laps=1.12, begin=0.9))
        return server, during

    server, during = asyncio.run(scenario())
    assert during is None and server.session.track_id == SARDEGNA_B_REVERSE
    assert [e["by"] for e in events(server.store, 2, "track_identified")] == ["road"]


# laps that move to another track

def test_a_warm_up_that_moves_to_another_track_is_two_sessions(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 5)], car_code=3221))
        await send(circuit(1, None, 600, 2000, laps=3, part=1.01))
        await server.cmd_track({"cmd": "track", "track_id": YAS_MARINA})
        # the room moves: back in the pits, and out somewhere else. four seconds in,
        # nothing has changed
        await send(packets([(0, None, 60)], first_id=5000, car_code=3221))
        there = {"centre": (4_000.0, 4_000.0)}
        await send(circuit(1, None, 600, 5100, part=0.4, **there))
        still = server.session.session_id
        # six seconds in, the laps are another session's
        await send(circuit(1, None, 600, 5340, laps=3, part=0.9, begin=0.4, **there))
        return server, said, still, server.state()["session"]

    server, said, still, session = asyncio.run(scenario())
    store = server.store
    assert still == 1 and session["id"] == 2 and session["warm_up"]
    # the first keeps its track and its laps, and is ended
    assert store.session(1).track_id == YAS_MARINA and len(store.laps(1)) == 3
    assert store.session(1).clock.ended_elapsed_ms is not None
    # the second is told nothing about where it is, and takes the laps driven there
    assert events(store, 2, "follows") == [{"session": 1, "why": "another track"}]
    assert store.session(2).track_id is None and events(store, 2, "track_identified") == []
    assert [l.lap_number for l in store.laps(2)] == [1, 2, 3]
    assert any("moved to another track" in n for n in notices(said))


def test_practice_that_moves_to_another_track_is_two_sessions(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "mode": PRACTICE})
        await send(packets([(0, None, 5)], car_code=3221))
        await send(circuit(1, None, 600, 2000, laps=3, part=1.01))
        await send(packets([(0, None, 60)], first_id=5000, car_code=3221))
        await send(circuit(1, None, 600, 5100, laps=3, part=0.9, centre=(4_000.0, 4_000.0)))
        return server, server.state()["session"]

    server, session = asyncio.run(scenario())
    assert (session["id"], session["mode"]) == (2, PRACTICE)
    assert events(server.store, 2, "follows") == [{"session": 1, "why": "another track"}]


def test_a_race_is_never_ended_for_being_off_its_line(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "laps": 20})
        await send(packets([(0, None, 5)], car_code=3221, total_laps=20))
        await send(circuit(1, None, 600, 2000, laps=3, part=1.01, total_laps=20))
        await send(circuit(4, 10_010, 600, 5000, laps=2, part=0.9, total_laps=20,
                           centre=(4_000.0, 4_000.0)))
        return server.state()["session"]

    assert asyncio.run(scenario())["id"] == 1
