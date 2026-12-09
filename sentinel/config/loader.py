"""Load, validate and atomically save the engine config."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import yaml

from sentinel.config.models import EngineConfig


def load_config(path: str | Path) -> EngineConfig:
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return EngineConfig.model_validate(raw)


def save_config(config: EngineConfig, path: str | Path) -> None:
    """Write to a temp file, then rename: a crash mid-write never leaves a broken file."""
    path = Path(path)
    data = config.model_dump(mode="json", exclude_defaults=False)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".cameras-", suffix=".yaml")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, sort_keys=False)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
