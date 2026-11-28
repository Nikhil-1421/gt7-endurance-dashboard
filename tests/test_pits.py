from pathlib import Path

import pytest

from builders import build_plain
from gt7endurance.telemetry.capture import CaptureReader
from gt7endurance.telemetry.packet import decode
from gt7endurance.telemetry.pipeline import TelemetryPipeline, TelemetrySample
from gt7endurance.tracking.pits import PitDetector

CAPTURES = Path(__file__).parent / "fixtures" / "captures"
# 65 seconds around a stop for fuel and tyres in a single-player race at le mans
LE_MANS_STOP = CAPTURES / "ps5-lemans-pitstop-20261127.gt7cap"
LOBBY_LAPS = CAPTURES / "ps5-20261127-154926.gt7cap"


def replay(path):
    detector, found = PitDetector(), []

    def on_sample(sample):
        service = detector.process(sample)
        if service is not None:
            found.append(service)

    pipeline = TelemetryPipeline(on_sample=on_sample)
    for received_ns, datagram in CaptureReader(path):
        pipeline.feed(datagram, received_ns)
    return found


class Feed:
    """packets made by hand: one call per stretch of driving or standing."""

    def __init__(self):
        self.detector = PitDetector()
        self.packet_id = 1000
        self.found = []

    def run(self, packets, speed=0.0, fuel=50.0, temps=(70.0, 71.0, 66.0, 67.0), lap=5,
            flags=1, restarted=False, fuel_step=0.0):
        for index in range(packets):
            self.packet_id += 1
            packet = decode(build_plain(
                packet_id=self.packet_id, lap_count=lap, speed_mps=speed, flags=flags,
                fuel_level=fuel + fuel_step * index, tyre_temps=temps))
            service = self.detector.process(
                TelemetrySample(packet, self.packet_id, 0, restarted and index == 0))
            if service is not None:
                self.found.append(service)
        return self


def test_the_le_mans_stop_is_seen_once_with_what_was_done():
    (stop,) = replay(LE_MANS_STOP)
    # the lap counter had gone to 4 when the car was put in its box
    assert stop.lap_count == 4
    assert stop.tyres_changed
    # 83.04 l to a full 100 l tank
    assert stop.fuel_added == pytest.approx(16.956, abs=0.001)
    # 833 packets at a standstill in the box: 13.9 s
    assert stop.stationary_packets == 833
    assert (stop.started_packet_id, stop.packet_id) == (232389, 233222)
    # the level rose on 340 packets: 5.67 s, which makes 2.99 l/s
    assert stop.fuel_packets == 340
    assert stop.fuel_added / (stop.fuel_packets * 1001 / 60000) == pytest.approx(2.989, abs=0.001)


def test_the_wait_before_the_box_is_not_a_stop():
    # in the same recording the car stands still for 28 s first, with no work done
    assert len(replay(LE_MANS_STOP)) == 1


def test_two_racing_laps_hold_no_stop():
    assert replay(LOBBY_LAPS) == []


def test_fuel_only():
    feed = Feed().run(60, speed=40.0, fuel=30.0)
    feed.run(100, fuel=30.0).run(200, fuel=30.0, fuel_step=0.05).run(30, fuel=40.0)
    assert feed.found == []
    feed.run(5, speed=20.0, fuel=40.0)
    (stop,) = feed.found
    assert (stop.tyres_changed, stop.stationary_packets, stop.fuel_packets) == (False, 330, 200)
    assert stop.fuel_added == pytest.approx(10.0, abs=0.01)


def test_tyres_only():
    feed = Feed().run(60, speed=40.0).run(100)
    feed.run(100, temps=(60.0, 60.0, 60.0, 60.0)).run(5, speed=20.0, temps=(60.1, 60.0, 60.2, 60.1))
    (stop,) = feed.found
    assert (stop.tyres_changed, stop.fuel_added, stop.fuel_packets) == (True, 0.0, 0)


def test_standing_still_with_nothing_done_is_not_a_stop():
    feed = Feed().run(60, speed=40.0).run(900).run(60, speed=40.0)
    assert feed.found == []


def test_fuel_burned_at_idle_and_small_wobbles_are_not_refuelling():
    feed = Feed().run(60, speed=40.0).run(300, fuel=50.0, fuel_step=-0.0001)
    feed.run(50, fuel=50.2).run(5, speed=20.0, fuel=50.2)
    assert feed.found == []


def test_temperatures_that_were_already_equal_are_not_a_tyre_change():
    equal = (60.0, 60.0, 60.0, 60.0)
    feed = Feed().run(60, speed=40.0, temps=equal).run(300, temps=equal).run(5, speed=20.0, temps=equal)
    assert feed.found == []


def test_the_lap_is_the_one_on_the_counter_when_the_work_was_done():
    feed = Feed().run(60, speed=40.0, lap=7).run(100, lap=7)
    feed.run(200, lap=8, fuel=50.0, fuel_step=0.05).run(5, speed=20.0, lap=8, fuel=60.0)
    assert feed.found[0].lap_count == 8


def test_nothing_is_looked_at_before_the_race_or_while_paused():
    feed = Feed().run(100, lap=0, fuel=50.0, fuel_step=0.05).run(5, speed=20.0, lap=0, fuel=55.0)
    assert feed.found == []
    feed = Feed().run(60, speed=40.0).run(50)
    feed.run(600, flags=1 | 2).run(120, fuel=50.0, fuel_step=0.05).run(5, speed=20.0, fuel=56.0)
    # the pause adds nothing to the time at a standstill
    assert feed.found[0].stationary_packets == 170


def test_a_break_in_the_stream_drops_a_half_seen_stop():
    feed = Feed().run(60, speed=40.0).run(100, fuel=50.0, fuel_step=0.05)
    feed.run(50, fuel=90.0, restarted=True).run(5, speed=20.0, fuel=90.0)
    assert feed.found == []
