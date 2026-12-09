"""Degradation ladder L0-L4 with hysteresis (see design doc). TODO(day 3)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class DegradeState:
    level: int = 0
    bad: int = 0
    good: int = 0


def control_tick(state: DegradeState, pressure: float) -> bool:
    """Step down after 3 bad readings, up after 10 good ones. Returns True if level changed."""
    if pressure > 1.0:
        state.bad, state.good = state.bad + 1, 0
        if state.bad >= 3 and state.level < 4:
            state.level, state.bad = state.level + 1, 0
            return True
    elif pressure < 0.7:
        state.good, state.bad = state.good + 1, 0
        if state.good >= 10 and state.level > 0:
            state.level, state.good = state.level - 1, 0
            return True
    return False
