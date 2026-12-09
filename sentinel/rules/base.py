"""Rule plugin interface and registry.

Adding a rule type = one class + @register_rule("name"). The engine never
imports rule classes directly; it builds them from config through the registry.
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from abc import ABC, abstractmethod
from typing import ClassVar

from sentinel.types import Event, FrameTime, Track

log = logging.getLogger(__name__)

RULE_REGISTRY: dict[str, type["Rule"]] = {}


def register_rule(rule_type: str):
    def deco(cls: type[Rule]) -> type[Rule]:
        if rule_type in RULE_REGISTRY:
            raise ValueError(f"rule type {rule_type!r} registered twice")
        cls.type = rule_type
        RULE_REGISTRY[rule_type] = cls
        return cls

    return deco


class Rule(ABC):
    type: ClassVar[str]

    def __init__(self, cfg, camera_id: str, tz: str = "UTC"):
        self.cfg = cfg
        self.camera_id = camera_id
        self.tz = tz
        self.classes = set(getattr(cfg, "classes", []) or [])

    @abstractmethod
    def update(self, tracks: list[Track], t: FrameTime) -> list[Event]:
        """Called once per analysed frame with every live track. Must not do I/O."""

    def gc(self, live_track_ids: set[int]) -> None:
        """Drop state for tracks that no longer exist. Keeps memory bounded."""

    # ---- helpers for subclasses -----------------------------------------
    def wants(self, track: Track) -> bool:
        return not self.classes or track.object_class in self.classes

    def make_event(self, track: Track, t: FrameTime, **extra) -> Event:
        return Event(
            event_id=new_event_id(t.capture_ts),
            camera_id=self.camera_id,
            event_type=self.type,
            track_id=track.track_id,
            object_class=track.object_class,
            timestamp=t.capture_ts,
            zone_or_line=self.cfg.id,
            confidence=round(track.smoothed_conf or track.confidence, 4),
            bbox=tuple(round(v, 1) for v in track.bbox),
            extra=extra,
        )


def new_event_id(ts: float) -> str:
    """Time-ordered UUID (v7 layout): sorts by time, unique, safe to replay."""
    ms = int(ts * 1000) & ((1 << 48) - 1)
    rand = int.from_bytes(os.urandom(10), "big")
    value = (ms << 80) | (0x7 << 76) | ((rand >> 62) & 0xFFF) << 64 | (0b10 << 62) | (rand & ((1 << 62) - 1))
    return str(uuid.UUID(int=value))


class GuardedRule:
    """Wraps a rule with a circuit breaker: a buggy rule cannot crash the camera."""

    def __init__(self, rule: Rule, max_errors: int = 3, cooldown_s: float = 60.0):
        self.rule = rule
        self.max_errors = max_errors
        self.cooldown_s = cooldown_s
        self.errors = 0
        self.open_until = 0.0  # breaker open = rule skipped until this mono time

    @property
    def tripped(self) -> bool:
        return time.monotonic() < self.open_until

    def update(self, tracks: list[Track], t: FrameTime) -> list[Event]:
        if self.tripped:
            return []
        try:
            events = self.rule.update(tracks, t)
            self.errors = 0
            return events
        except Exception:
            self.errors += 1
            log.exception("rule %s failed (%d in a row)", self.rule.cfg.id, self.errors)
            if self.errors >= self.max_errors:
                self.open_until = time.monotonic() + self.cooldown_s
                self.errors = 0
                log.error("rule %s tripped for %.0fs", self.rule.cfg.id, self.cooldown_s)
            return []


def build_rules(camera_cfg) -> list[GuardedRule]:
    # Import plugins so their decorators register them.
    from sentinel.rules import line, loiter, zone  # noqa: F401

    rules = []
    for rc in camera_cfg.rules:
        if not rc.enabled:
            continue
        cls = RULE_REGISTRY.get(rc.type)
        if cls is None:
            raise ValueError(f"no rule registered for type {rc.type!r}")
        rules.append(GuardedRule(cls(rc, camera_cfg.camera_id, tz=camera_cfg.timezone)))
    return rules
