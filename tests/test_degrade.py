from sentinel.orchestrator.degrade import DegradeState, control_tick


def test_steps_down_after_three_bad_readings():
    s = DegradeState()
    assert not control_tick(s, 1.5)
    assert not control_tick(s, 1.5)
    assert control_tick(s, 1.5)
    assert s.level == 1


def test_steps_up_only_after_ten_good_readings():
    s = DegradeState(level=2)
    for _ in range(9):
        assert not control_tick(s, 0.5)
    assert control_tick(s, 0.5)
    assert s.level == 1


def test_middle_band_holds_level():
    s = DegradeState(level=1)
    for _ in range(20):
        control_tick(s, 0.85)
    assert s.level == 1
