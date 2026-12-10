from datetime import time

import pytest

from sentinel.config.models import ZoneIntrusionRule
from sentinel.rules.zone import ZoneIntrusion, window_active
from tests.rules.helpers import at, run, track

SQUARE = [[100, 100], [300, 100], [300, 300], [100, 300]]
IN, OUT = (200, 200), (500, 500)


def make(**kw):
    cfg = ZoneIntrusionRule(id="yard", type="zone_intrusion", polygon=SQUARE, **kw)
    return ZoneIntrusion(cfg, "cam1", tz="Asia/Kolkata")


def test_fires_once_after_min_dwell():
    rule = make(min_dwell_s=0.5)
    frames = [(i * 0.1, [track(1, IN)]) for i in range(20)]  # 2 s inside at 10 FPS
    events = run(rule, frames)
    assert len(events) == 1
    e = events[0]
    assert (e.event_type, e.track_id, e.zone_or_line, e.object_class) == ("zone_intrusion", 1, "yard", "person")
    assert e.extra["dwell_s"] >= 0.5


def test_brief_pass_through_shorter_than_dwell_does_not_fire():
    rule = make(min_dwell_s=0.5)
    frames = [(0.0, [track(1, IN)]), (0.2, [track(1, IN)]), (0.4, [track(1, OUT)]), (1.0, [track(1, OUT)])]
    assert run(rule, frames) == []


def test_step_out_shorter_than_grace_does_not_refire():
    rule = make(min_dwell_s=0.0, exit_grace_s=1.0)
    frames = [(0.0, [track(1, IN)]), (0.5, [track(1, OUT)]), (0.9, [track(1, OUT)]), (1.2, [track(1, IN)])]
    assert len(run(rule, frames)) == 1


def test_rearms_after_leaving_longer_than_grace():
    rule = make(min_dwell_s=0.0, exit_grace_s=1.0)
    frames = [(0.0, [track(1, IN)]), (1.0, [track(1, OUT)]), (2.5, [track(1, OUT)]), (3.0, [track(1, IN)])]
    assert len(run(rule, frames)) == 2


def test_ignores_classes_not_in_rule():
    rule = make(min_dwell_s=0.0)
    assert run(rule, [(0.0, [track(1, IN, cls="car")])]) == []


def test_low_confidence_waits_instead_of_firing():
    rule = make(min_dwell_s=0.0, min_conf=0.5)
    frames = [(0.0, [track(1, IN, conf=0.3)]), (0.1, [track(1, IN, conf=0.6)])]
    events = run(rule, frames)
    assert len(events) == 1 and events[0].confidence == pytest.approx(0.6)


def test_time_window_blocks_outside_hours():
    rule = make(min_dwell_s=0.0, time_window={"start": "22:00", "end": "06:00"})
    day = at(0.0, local="2026-12-09 14:00:00")
    assert run(rule, [(day, [track(1, IN)])]) == []


def test_person_entering_before_window_fires_when_window_opens():
    rule = make(min_dwell_s=0.5, time_window={"start": "22:00", "end": "06:00"})
    before = at(0.0, local="2026-12-09 21:59:59")  # mono 0, wall 21:59:59
    after = at(2.0, local="2026-12-09 21:59:59")   # mono 2, wall 22:00:01
    events = run(rule, [(before, [track(1, IN)]), (after, [track(1, IN)])])
    assert len(events) == 1


@pytest.mark.parametrize(
    "start,end,now,expected",
    [
        ("22:00", "06:00", time(23, 0), True),
        ("22:00", "06:00", time(3, 0), True),
        ("22:00", "06:00", time(6, 0), False),
        ("22:00", "06:00", time(12, 0), False),
        ("09:00", "17:00", time(12, 0), True),
        ("09:00", "17:00", time(17, 0), False),
        ("00:00", "00:00", time(12, 0), True),
    ],
)
def test_window_active(start, end, now, expected):
    assert window_active(start, end, now) is expected


def test_gc_drops_dead_tracks():
    rule = make()
    run(rule, [(0.0, [track(1, IN), track(2, IN)])])
    rule.gc({2})
    assert set(rule.state) == {2}
