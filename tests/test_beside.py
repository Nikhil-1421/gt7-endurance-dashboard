"""the lap to beat, read beside the lap being driven."""

from bisect import bisect_left
from types import SimpleNamespace

import pytest

from builders import FakeTime
from gt7endurance.tracking.beside import Beside
from test_against import one_corner
from test_game_sectors import send, tracker
from test_traces import race


def driven(beside, reference, lap, upto=None, start=0):
    """send the packets of a lap through, each at the place on the reference lap its car is."""
    for n in range(start, len(lap) if upto is None else upto):
        # a straight road along x: the reference was at this x so many packets in
        hi = min(max(bisect_left(reference.x, lap.x[n]), 1), len(reference) - 1)
        lo = hi - 1
        here = lo + (lap.x[n] - reference.x[lo]) / (reference.x[hi] - reference.x[lo])
        beside.update(here, SimpleNamespace(
            position=(lap.x[n], 0.0, lap.z[n]), speed_mps=lap.speed[n], throttle=lap.throttle[n],
            brake=lap.brake[n], current_gear=lap.gear[n],
            steering_rad=None if lap.steering is None else lap.steering[n]))
    return beside.now()


def test_the_reference_lap_is_read_at_the_place_the_car_is():
    reference = one_corner()
    # braked for twelve packets later, and a metre and a half to the right of its line
    lap = one_corner(braking_from=312, slow_to=33.0, gear=3, z=1.5)
    beside = Beside(reference)
    assert [(c["number"], round(c["brakes_m"]), round(c["slowest_kmh"])) for c in beside.corners] == [(1, 300, 108)]

    # on the straight before the corner
    now = driven(beside, reference, lap, upto=101)
    assert now["at_m"] == pytest.approx(100, abs=0.1) and now["length_m"] == pytest.approx(reference.x[-1], abs=0.1)
    assert now["reference"] == {"kmh": 216.0, "throttle": 100, "brake": 0, "gear": 5, "steering_deg": 0.0}
    assert now["own"]["kmh"] == 216.0 and now["own"]["gear"] == 5
    assert now["line_m"] == 1.5
    # the reference's brakes go on two hundred metres ahead, for a corner taken at 108 in 2nd
    assert now["corner"] == {"number": 1, "brake_in_m": pytest.approx(200, abs=0.2),
                             "slowest_in_m": pytest.approx(reference.x[420] - 100, abs=0.2),
                             "slowest_kmh": 108, "gear": 2}
    assert now["braked"] is None

    # past where the reference braked, this lap still off the brakes
    now = driven(beside, reference, lap, upto=311, start=101)
    assert now["corner"]["brake_in_m"] == pytest.approx(-10, abs=0.2) and now["braked"] is None
    assert now["reference"]["brake"] == 78 and now["own"]["brake"] == 0
    # this lap's brakes go on: twelve metres later than the reference's
    now = driven(beside, reference, lap, upto=320, start=311)
    assert now["braked"] == {"number": 1, "own_m": pytest.approx(312, abs=0.1),
                             "reference_m": pytest.approx(300, abs=0.1), "apart_m": pytest.approx(12, abs=0.1)}

    # out of the corner: what is coming is the same corner, a lap on; the braking just done stays
    now = driven(beside, reference, lap, upto=700, start=320)
    assert now["corner"]["number"] == 1
    assert now["corner"]["brake_in_m"] == pytest.approx(reference.x[-1] - now["at_m"] + 300, abs=0.2)
    assert now["braked"]["apart_m"] == pytest.approx(12, abs=0.1)
    assert now["reference"]["gear"] == 5 and now["own"]["kmh"] == 216.0


def test_off_the_reference_laps_road_there_is_nothing_and_a_new_lap_starts_afresh():
    reference = one_corner()
    beside = Beside(reference)
    assert driven(beside, reference, one_corner(), upto=500)["braked"]["apart_m"] == 0
    # the car leaves the road
    beside.update(None, SimpleNamespace())
    assert beside.now() is None
    # round again: the braking of the lap before is not this lap's
    now = driven(beside, reference, one_corner(), upto=50)
    assert now["braked"] is None and now["corner"]["number"] == 1
    # a lap with no steering in it gives none, the reference's is still read
    plain = one_corner()
    plain = type(plain)(*[getattr(plain, name) for name in
                          ("ticks", "x", "y", "z", "speed", "rpm", "throttle", "brake", "gear")])
    now = driven(Beside(reference), reference, plain, upto=400)
    assert now["own"]["steering_deg"] is None and now["reference"]["steering_deg"] == pytest.approx(28.6, abs=0.1)
    # a reference lap that never slows has no corner to speak of
    flat = Beside(type(plain)(plain.ticks, plain.x, plain.y, plain.z, (60.0,) * len(plain), plain.rpm,
                              (255,) * len(plain), (0,) * len(plain), plain.gear))
    now = driven(flat, reference, plain, upto=100)
    assert flat.corners == [] and now["corner"] is None and now["braked"] is None


def test_a_session_reads_its_lap_to_beat_beside_the_lap_in_progress(tmp_path):
    sent, lead, lap, meta, lap_ms = race("lake_louise_short_track", 1500, 1800)
    time = FakeTime()
    store, session = tracker(tmp_path, time)
    # no lap to beat until one that counts has been driven
    send(session, time, sent[:lead + 2 * lap])
    assert session.beside() is None
    # lap 3 is lap 2 driven again: the same place, the same speed, on its line
    send(session, time, sent[lead + 2 * lap:lead + 2 * lap + 600])
    now = session.beside()
    reference = store.lap_trace(store.laps(session.session_id)[1].id)
    assert now["own"]["kmh"] == pytest.approx(now["reference"]["kmh"], abs=1.0)
    assert abs(now["line_m"]) < 0.2 and now["length_m"] == pytest.approx(meta.get("length_m", now["length_m"]), rel=0.03)
    assert now["at_m"] == pytest.approx(sum(reference.speed[:600]) / 60, rel=0.03)
    assert now["corner"]["number"] >= 1 and now["own"]["steering_deg"] is None
    # further round it is further along
    send(session, time, sent[lead + 2 * lap + 600:lead + 2 * lap + 1200])
    assert session.beside()["at_m"] > now["at_m"] + 100
