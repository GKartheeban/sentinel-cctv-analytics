from pathlib import Path

import pytest
from pydantic import ValidationError

from sentinel.config.loader import load_config, save_config
from sentinel.config.models import CameraConfig, EngineConfig

ROOT = Path(__file__).resolve().parents[1]


def test_example_config_is_valid():
    cfg = load_config(ROOT / "configs" / "cameras.yaml")
    assert [c.camera_id for c in cfg.cameras] == ["cam1", "cam2"]
    types = {r.type for r in cfg.cameras[0].rules}
    assert types == {"zone_intrusion", "line_crossing", "loitering"}


def test_rejects_polygon_with_two_points():
    with pytest.raises(ValidationError):
        CameraConfig(
            camera_id="c",
            source="x.mp4",
            rules=[{"id": "z", "type": "zone_intrusion", "polygon": [[0, 0], [1, 1]]}],
        )


def test_rejects_bad_time_window_and_unknown_rule_type():
    with pytest.raises(ValidationError):
        CameraConfig(
            camera_id="c",
            source="x.mp4",
            rules=[{"id": "z", "type": "zone_intrusion", "polygon": [[0, 0], [1, 0], [1, 1]],
                    "time_window": {"start": "25:00", "end": "06:00"}}],
        )
    with pytest.raises(ValidationError):
        CameraConfig(camera_id="c", source="x.mp4", rules=[{"id": "q", "type": "teleport"}])


def test_rejects_duplicate_camera_ids():
    with pytest.raises(ValidationError):
        EngineConfig(cameras=[{"camera_id": "a", "source": "x"}, {"camera_id": "a", "source": "y"}])


def test_save_then_load_round_trip(tmp_path):
    cfg = load_config(ROOT / "configs" / "cameras.yaml")
    out = tmp_path / "cameras.yaml"
    save_config(cfg, out)
    assert load_config(out) == cfg


def test_save_keeps_file_permissions(tmp_path):
    import os
    import stat

    out = tmp_path / "cameras.yaml"
    out.write_text("cameras: []\n")
    os.chmod(out, 0o644)
    save_config(load_config(ROOT / "configs" / "cameras.yaml"), out)
    assert stat.S_IMODE(out.stat().st_mode) == 0o644  # not the temp file's 0600
