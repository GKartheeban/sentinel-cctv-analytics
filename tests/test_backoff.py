import random

from sentinel.orchestrator.backoff import Backoff, RestartBreaker


def test_backoff_doubles_and_caps():
    b = Backoff(base=1, cap=30, jitter=0)
    assert [b.next_delay() for _ in range(7)] == [1, 2, 4, 8, 16, 30, 30]
    b.reset()
    assert b.next_delay() == 1


def test_backoff_jitter_stays_in_range():
    b = Backoff(base=4, cap=4, jitter=0.2, rng=random.Random(0))
    for _ in range(100):
        assert 3.2 <= b.next_delay() <= 4.8


def test_breaker_trips_after_too_many_restarts_in_window():
    now = [0.0]
    br = RestartBreaker(max_restarts=5, window_s=300, clock=lambda: now[0])
    for _ in range(5):
        assert not br.record_restart()
        now[0] += 10
    assert br.record_restart()  # 6th within 300 s


def test_breaker_forgets_old_restarts():
    now = [0.0]
    br = RestartBreaker(max_restarts=5, window_s=300, clock=lambda: now[0])
    for _ in range(5):
        br.record_restart()
        now[0] += 100  # spread over 500 s
    assert not br.record_restart()
