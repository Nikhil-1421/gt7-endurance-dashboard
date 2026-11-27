from builders import build_sample
from gt7endurance.tracking.laps import (
    KIND_NORMAL,
    KIND_START,
    SOURCE_MISSING,
    SOURCE_TELEMETRY,
    LapTracker,
    TrackerState,
)


def feed(tracker, steps, start_id=1000):
    """steps: (lap_count, last_lap) per packet; returns all lap events."""
    events = []
    for offset, (lap_count, last_lap) in enumerate(steps):
        events += tracker.process(build_sample(start_id + offset, lap_count, last_lap))
    return events


def summary(events):
    return [(e.run, e.lap_number, e.duration_ms, e.kind) for e in events]


def test_first_packet_only_sets_the_baseline():
    tracker = LapTracker()
    assert tracker.process(build_sample(1, 7, last_lap=95_000)) == []
    assert tracker.lap_count == 7
    assert tracker.state == TrackerState(run=1, lap_count=7)


def test_going_from_zero_to_one_starts_a_lap_without_completing_one():
    tracker = LapTracker()
    assert feed(tracker, [(0, None), (0, None), (1, None), (1, None)]) == []
    assert tracker.lap_count == 1


def test_first_lap_is_a_start_lap_and_later_laps_are_normal():
    tracker = LapTracker()
    events = feed(tracker, [
        (0, None), (1, None), (1, None), (2, 83_900), (2, 83_900), (3, 91_000), (4, 90_500),
    ])
    assert summary(events) == [
        (1, 1, 83_900, KIND_START), (1, 2, 91_000, KIND_NORMAL), (1, 3, 90_500, KIND_NORMAL),
    ]
    assert all(e.source == SOURCE_TELEMETRY and e.boundary_observed for e in events)


def test_lap_event_carries_the_packet_it_came_from():
    tracker = LapTracker()
    tracker.process(build_sample(500, 4))
    (event,) = tracker.process(build_sample(501, 5, last_lap=91_000, fuel=42.5, received_ns=99))
    assert (event.packet_id, event.received_ns, event.fuel_level) == (501, 99, 42.5)
    assert event.lap_number == 4
    assert event.boundary_gap_packets == 0


def test_repeated_lap_count_never_produces_a_second_event():
    tracker = LapTracker()
    events = feed(tracker, [(2, 90_000)] + [(3, 91_000)] * 500)
    assert summary(events) == [(1, 2, 91_000, KIND_NORMAL)]


def test_missing_lap_time_is_recorded_as_missing_not_invented():
    tracker = LapTracker()
    events = feed(tracker, [(2, 90_000), (3, None)])
    assert summary(events) == [(1, 2, None, KIND_NORMAL)]
    assert events[0].source == SOURCE_MISSING

    events = feed(tracker, [(4, 0)])
    assert (events[0].duration_ms, events[0].source) == (None, SOURCE_MISSING)


def test_lap_count_jump_records_the_unseen_laps_without_times():
    tracker = LapTracker()
    tracker.process(build_sample(100, 3, last_lap=90_000))
    events = tracker.process(build_sample(20_000, 6, last_lap=92_000, missed=19_899))
    assert summary(events) == [
        (1, 3, None, KIND_NORMAL), (1, 4, None, KIND_NORMAL), (1, 5, 92_000, KIND_NORMAL),
    ]
    assert [e.source for e in events] == [SOURCE_MISSING, SOURCE_MISSING, SOURCE_TELEMETRY]
    assert not any(e.boundary_observed for e in events)
    assert events[-1].boundary_gap_packets == 19_899


def test_jump_from_zero_past_the_first_lap():
    tracker = LapTracker()
    tracker.process(build_sample(100, 0))
    events = tracker.process(build_sample(9_000, 2, last_lap=84_000, missed=8_899))
    assert summary(events) == [(1, 1, 84_000, KIND_START)]
    assert events[0].boundary_observed is False


def test_boundary_inside_a_small_gap_is_still_one_lap_with_the_gap_noted():
    tracker = LapTracker()
    tracker.process(build_sample(100, 3))
    (event,) = tracker.process(build_sample(104, 4, last_lap=91_000, missed=3))
    assert (event.lap_number, event.boundary_observed, event.boundary_gap_packets) == (3, True, 3)


def test_negative_lap_count_is_ignored():
    tracker = LapTracker()
    events = feed(tracker, [(3, 90_000), (-1, None), (-1, None), (3, 90_000), (4, 91_000)])
    assert summary(events) == [(1, 3, 91_000, KIND_NORMAL)]
    assert tracker.run == 1


def test_counter_that_drops_and_returns_is_the_same_run_with_no_duplicates():
    tracker = LapTracker()
    events = feed(tracker, [(5, 90_000), (6, 91_000), (0, None), (0, None), (6, 91_000), (7, 92_000)])
    assert summary(events) == [(1, 5, 91_000, KIND_NORMAL), (1, 6, 92_000, KIND_NORMAL)]
    assert tracker.run == 1


def test_counter_that_drops_and_returns_higher_records_the_laps_between():
    tracker = LapTracker()
    events = feed(tracker, [(5, 90_000), (0, None), (7, 93_000)])
    assert summary(events) == [(1, 5, None, KIND_NORMAL), (1, 6, 93_000, KIND_NORMAL)]
    assert not any(e.boundary_observed for e in events)


def test_counter_that_drops_and_climbs_again_is_a_new_run():
    tracker = LapTracker()
    events = feed(tracker, [
        (4, 90_000), (5, 91_000), (0, None), (1, None), (2, 84_000), (3, 90_800),
    ])
    assert summary(events) == [
        (1, 4, 91_000, KIND_NORMAL), (2, 1, 84_000, KIND_START), (2, 2, 90_800, KIND_NORMAL),
    ]
    assert tracker.state == TrackerState(run=2, lap_count=3)


def test_drop_during_the_first_lap_does_not_start_a_new_run():
    tracker = LapTracker()
    events = feed(tracker, [(0, None), (1, None), (0, None), (1, None), (2, 85_000)])
    assert summary(events) == [(1, 1, 85_000, KIND_START)]
    assert tracker.run == 1


def test_state_round_trips_through_every_phase():
    tracker = LapTracker()
    assert LapTracker(tracker.state).state == TrackerState()
    feed(tracker, [(5, 90_000), (2, None)])
    assert tracker.state == TrackerState(run=1, lap_count=2, reset_from=5)
    assert LapTracker(tracker.state).state == tracker.state


def test_restored_tracker_in_the_same_lap_records_nothing():
    restored = LapTracker(TrackerState(run=1, lap_count=6))
    assert feed(restored, [(6, 91_000), (6, 91_000)]) == []


def test_restored_tracker_records_a_lap_finished_while_it_was_away():
    restored = LapTracker(TrackerState(run=1, lap_count=6))
    (event,) = restored.process(build_sample(50_000, 7, last_lap=92_000))
    assert (event.lap_number, event.duration_ms, event.boundary_observed) == (6, 92_000, False)

    (later,) = restored.process(build_sample(55_000, 8, last_lap=91_500))
    assert (later.lap_number, later.boundary_observed) == (7, True)


def test_restored_tracker_records_several_laps_finished_while_it_was_away():
    restored = LapTracker(TrackerState(run=1, lap_count=6))
    events = restored.process(build_sample(90_000, 9, last_lap=92_000))
    assert summary(events) == [
        (1, 6, None, KIND_NORMAL), (1, 7, None, KIND_NORMAL), (1, 8, 92_000, KIND_NORMAL),
    ]


def test_restored_tracker_keeps_a_pending_drop():
    restored = LapTracker(TrackerState(run=1, lap_count=0, reset_from=5))
    events = feed(restored, [(0, None), (1, None), (2, 84_000)])
    assert summary(events) == [(2, 1, 84_000, KIND_START)]


def test_stream_restart_marks_the_boundary_as_not_observed():
    tracker = LapTracker()
    tracker.process(build_sample(100, 3))
    (event,) = tracker.process(build_sample(5, 4, last_lap=91_000, restarted=True))
    assert event.boundary_observed is False


def test_lap_events_carry_the_packet_count_of_a_cleanly_observed_lap():
    tracker = LapTracker()
    tracker.process(build_sample(999, 0))
    tracker.process(build_sample(1000, 1))
    (first,) = tracker.process(build_sample(5553, 2, last_lap=75_934))
    (second,) = tracker.process(build_sample(10_673, 3, last_lap=85_340))
    assert (first.ticks, second.ticks) == (4553, 5120)
    assert tracker.current_lap_ticks(10_673 + 600) == 600


def test_packet_count_is_withheld_when_either_end_of_the_lap_was_not_seen_exactly():
    tracker = LapTracker()
    tracker.process(build_sample(100, 3))
    (unseen_start,) = tracker.process(build_sample(5000, 4, last_lap=90_000))
    (gap_at_end,) = tracker.process(build_sample(10_400, 5, last_lap=90_000, missed=4))
    (gap_at_start,) = tracker.process(build_sample(15_800, 6, last_lap=90_000))
    (clean,) = tracker.process(build_sample(21_200, 7, last_lap=90_000))
    assert [e.ticks for e in (unseen_start, gap_at_end, gap_at_start, clean)] == [
        None, None, None, 5400]

    restored = LapTracker(TrackerState(run=1, lap_count=6))
    (late,) = restored.process(build_sample(50_000, 7, last_lap=92_000))
    (next_lap,) = restored.process(build_sample(55_500, 8, last_lap=91_700))
    assert (late.ticks, next_lap.ticks) == (None, None)
    assert restored.current_lap_ticks(100) is None


def test_current_lap_estimate_counts_ticks_of_1001_over_60_ms():
    tracker = LapTracker()
    assert tracker.current_lap_elapsed_ms(1) is None
    feed(tracker, [(1, None), (2, 83_900)], start_id=806_834)
    assert tracker.current_lap_elapsed_ms(806_835) == 0
    assert tracker.current_lap_elapsed_ms(806_835 + 5_455) == 91_007
    assert tracker.current_lap_elapsed_ms(806_835 + 60) == 1_001


def test_current_lap_estimate_is_unknown_when_the_lap_start_was_not_seen():
    tracker = LapTracker()
    tracker.process(build_sample(100, 4))
    assert tracker.current_lap_elapsed_ms(200) is None

    restored = LapTracker(TrackerState(run=1, lap_count=6))
    restored.process(build_sample(50_000, 7, last_lap=92_000))
    assert restored.current_lap_elapsed_ms(50_100) is None
