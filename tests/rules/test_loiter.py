import pytest

from sentinel.config.models import LoiteringRule
from sentinel.rules.loiter import Loitering
from tests.rules.helpers import run, track

ZONE = [[100, 100], [300, 100], [300, 300], [100, 300]]
IN, OUT = (200, 200), (500, 500)


def make(threshold_s=10.0, gap_grace_s=2.0):
    cfg = LoiteringRule(id="entrance", type="loitering", polygon=ZONE,
                        threshold_s=threshold_s, gap_grace_s=gap_grace_s)
    return Loitering(cfg, "cam1")


def test_fires_once_at_threshold_with_correct_dwell():
    rule = make(threshold_s=10)
    events = run(rule, [(i * 0.1, [track(1, IN)]) for i in range(151)])  # 15 s
    assert len(events) == 1
    assert events[0].extra["dwell_s"] == pytest.approx(10.0, abs=0.11)


def test_timing_is_independent_of_fps():
    for fps in (2, 5, 10, 25):
        rule = make(threshold_s=10)
        frames = [(i / fps, [track(1, IN)]) for i in range(int(12 * fps) + 1)]
        events = run(rule, frames)
        assert len(events) == 1
        assert events[0].extra["dwell_s"] == pytest.approx(10.0, abs=1 / fps + 1e-6)


def test_does_not_fire_before_threshold():
    rule = make(threshold_s=10)
    assert run(rule, [(i * 0.5, [track(1, IN)]) for i in range(19)]) == []  # 9 s


def test_short_occlusion_keeps_clock_running():
    rule = make(threshold_s=10, gap_grace_s=2)
    frames = [(t, [track(1, IN)]) for t in range(0, 6)]       # 0-5 s inside
    frames += [(6.5, [])]                                      # 1.5 s unseen (occluded)
    frames += [(t, [track(1, IN)]) for t in (7, 8, 9, 10)]
    events = run(rule, frames)
    assert len(events) == 1 and events[0].extra["dwell_s"] == pytest.approx(10.0)


def test_long_absence_resets_clock():
    rule = make(threshold_s=10, gap_grace_s=2)
    frames = [(t, [track(1, IN)]) for t in range(0, 6)]       # 5 s
    frames += [(t, [track(1, OUT)]) for t in range(6, 10)]    # left for 4 s
    frames += [(t, [track(1, IN)]) for t in range(10, 18)]    # back, 7 s
    assert run(rule, frames) == []


def test_fires_again_on_a_new_visit():
    rule = make(threshold_s=3, gap_grace_s=1)
    frames = [(t, [track(1, IN)]) for t in range(0, 5)]
    frames += [(t, [track(1, OUT)]) for t in range(5, 8)]
    frames += [(t, [track(1, IN)]) for t in range(8, 13)]
    assert len(run(rule, frames)) == 2


def test_id_switch_after_occlusion_keeps_the_clock():
    rule = make(threshold_s=10)
    frames = [(t, [track(1, IN)]) for t in range(0, 6)]        # id 1 for 0-5 s
    frames += [(6.0, [track(7, (210, 205))])]                  # tracker now calls them id 7
    frames += [(t, [track(7, (210, 205))]) for t in range(7, 11)]
    events = run(rule, frames)
    assert len(events) == 1
    assert events[0].track_id == 7 and events[0].extra["dwell_s"] == pytest.approx(10.0)


def test_far_away_new_track_is_not_stitched():
    rule = make(threshold_s=10)
    frames = [(t, [track(1, (120, 120))]) for t in range(0, 6)]
    frames += [(t, [track(7, (290, 290))]) for t in range(6, 11)]  # > 50 px away
    assert run(rule, frames) == []


def test_two_people_tracked_independently():
    rule = make(threshold_s=5)
    frames = [(t, [track(1, IN), track(2, (150, 150))]) for t in range(0, 7)]
    assert sorted(e.track_id for e in run(rule, frames)) == [1, 2]
