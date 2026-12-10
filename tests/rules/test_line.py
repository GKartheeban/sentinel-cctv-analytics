import random

from sentinel.config.models import LineCrossingRule
from sentinel.rules.line import LineCrossing
from tests.rules.helpers import run, track

# Horizontal line from A=(100, 300) to B=(500, 300). Looking from A to B on
# screen, "right" is below (larger y), "left" is above.
LINE = [[100, 300], [500, 300]]
ABOVE, BELOW = (300, 200), (300, 400)


def make(in_side="left", **kw):
    cfg = LineCrossingRule(id="gate", type="line_crossing", line=LINE, in_side=in_side,
                           classes=["person", "car"], **kw)
    return LineCrossing(cfg, "cam1")


def test_counts_in_and_out_by_direction():
    rule = make(in_side="left")  # above = IN side
    events = run(rule, [
        (0.0, [track(1, BELOW)]),
        (1.0, [track(1, ABOVE)]),   # below -> above: IN
        (5.0, [track(1, BELOW)]),   # above -> below: OUT
    ])
    assert [e.extra["direction"] for e in events] == ["IN", "OUT"]
    assert (rule.count_in, rule.count_out) == (1, 1)
    assert events[-1].extra["count_out"] == 1


def test_in_side_right_flips_direction():
    rule = make(in_side="right")
    events = run(rule, [(0.0, [track(1, BELOW)]), (1.0, [track(1, ABOVE)])])
    assert events[0].extra["direction"] == "OUT"


def test_jitter_inside_dead_band_never_counts():
    rule = make(band_px=6)
    frames = [(i * 0.1, [track(1, (300, 300 + (3 if i % 2 else -3)))]) for i in range(50)]
    assert run(rule, frames) == []


def test_walking_around_end_of_line_does_not_count():
    rule = make()
    events = run(rule, [(0.0, [track(1, (600, 400))]), (1.0, [track(1, (600, 200))])])
    assert events == []


def test_one_big_jump_at_low_fps_still_counts():
    rule = make()
    events = run(rule, [(0.0, [track(1, (300, 50))]), (0.33, [track(1, (300, 550))])])
    assert len(events) == 1


def test_crossing_via_dead_band_frames_counts_once():
    rule = make(band_px=6)
    path = [(300, 250), (300, 298), (300, 302), (300, 299), (300, 350)]  # middle frames in band
    events = run(rule, [(i * 0.1, [track(1, p)]) for i, p in enumerate(path)])
    assert len(events) == 1


def test_cooldown_suppresses_wobble_recount():
    rule = make(band_px=0, cooldown_s=1.5)
    events = run(rule, [
        (0.0, [track(1, BELOW)]), (0.1, [track(1, ABOVE)]),  # IN
        (0.2, [track(1, BELOW)]),                             # OUT
        (0.3, [track(1, ABOVE)]),                             # IN again within 1.5 s: suppressed
    ])
    assert [e.extra["direction"] for e in events] == ["IN", "OUT"]


def test_separate_tracks_counted_separately_and_class_filter():
    rule = make()
    events = run(rule, [
        (0.0, [track(1, BELOW), track(2, BELOW, cls="car"), track(3, BELOW, cls="truck")]),
        (1.0, [track(1, ABOVE), track(2, ABOVE, cls="car"), track(3, ABOVE, cls="truck")]),
    ])
    assert sorted(e.track_id for e in events) == [1, 2]


def test_random_paths_net_count_matches_net_displacement():
    """IN - OUT must equal (ends on IN side) - (started on IN side) for each track."""
    rng = random.Random(42)
    for trial in range(200):
        rule = make(band_px=0, cooldown_s=0)
        ys = [rng.choice([100, 200, 400, 500]) for _ in range(rng.randint(2, 15))]
        run(rule, [(i * 0.1, [track(1, (300, y))]) for i, y in enumerate(ys)])
        start_in = ys[0] < 300
        end_in = ys[-1] < 300
        assert rule.count_in - rule.count_out == int(end_in) - int(start_in), (trial, ys)


def test_labels_on_cam1_walkway_line():
    """cam1's vertical walkway line: walking towards screen-right is 'L->R', back is 'R->L'."""
    from pathlib import Path

    from sentinel.config.loader import load_config

    cfg = load_config(Path(__file__).resolve().parents[2] / "configs" / "cameras.yaml")
    line_cfg = next(r for r in cfg.cameras[0].rules if r.id == "walkway_line")
    rule = LineCrossing(line_cfg, "cam1")
    x0 = line_cfg.line[0][0]
    y = (line_cfg.line[0][1] + line_cfg.line[1][1]) / 2
    events = run(rule, [
        (0.0, [track(1, (x0 - 60, y))]),
        (1.0, [track(1, (x0 + 60, y))]),   # moved to the right of the screen
        (5.0, [track(1, (x0 - 60, y))]),   # and back
    ])
    assert [e.extra["label"] for e in events] == ["L->R", "R->L"]
    assert events[0].extra["in_label"] == "L->R" and events[1].extra["count_out"] == 1


def test_default_labels_are_in_and_out():
    rule = make()
    events = run(rule, [(0.0, [track(1, BELOW)]), (1.0, [track(1, ABOVE)])])
    assert events[0].extra["label"] == "IN"
