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
    """Write to a temp file, then rename: a crash mid-write never leaves a broken file.

    The new file keeps the old file's owner and permissions. Temp files are created
    owner-only (0600), and the engine runs as root in Docker, so without this the
    host user could no longer read cameras.yaml (git: "Permission denied").
    """
    path = Path(path)
    data = config.model_dump(mode="json", exclude_defaults=False)
    try:
        st = path.stat()
        mode, owner = st.st_mode & 0o777, (st.st_uid, st.st_gid)
    except FileNotFoundError:
        mode, owner = 0o644, None
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".cameras-", suffix=".yaml")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, sort_keys=False)
        os.chmod(tmp, mode)
        if owner is not None:
            try:
                os.chown(tmp, *owner)
            except PermissionError:
                pass  # not root: the file is ours anyway
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
