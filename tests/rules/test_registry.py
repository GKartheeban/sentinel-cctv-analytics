from pathlib import Path

from sentinel.config.loader import load_config
from sentinel.rules.base import RULE_REGISTRY, GuardedRule, Rule, build_rules
from sentinel.types import FrameTime

ROOT = Path(__file__).resolve().parents[2]


def test_all_three_rule_types_registered_and_built():
    cfg = load_config(ROOT / "configs" / "cameras.yaml")
    rules = build_rules(cfg.cameras[0])
    assert {"zone_intrusion", "line_crossing", "loitering"} <= set(RULE_REGISTRY)
    assert len(rules) == 3


class _Boom(Rule):
    type = "boom"

    def update(self, tracks, t):
        raise RuntimeError("bug in rule")


class _Cfg:
    id = "boom_rule"


def test_guarded_rule_trips_after_three_errors_and_never_raises():
    g = GuardedRule(_Boom(_Cfg(), "cam"), max_errors=3, cooldown_s=60)
    t = FrameTime(0.0, 0.0)
    for _ in range(3):
        assert g.update([], t) == []
    assert g.tripped
