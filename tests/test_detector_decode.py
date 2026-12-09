import numpy as np

from sentinel.inference.onnx_detector import decode, letterbox, nms


def _pred(cands, n=100):
    """Build a YOLO11-style (84, n) output. cands: list of (cx, cy, w, h, cls, score)."""
    p = np.zeros((84, n), dtype=np.float32)
    for i, (cx, cy, w, h, cls, score) in enumerate(cands):
        p[:4, i] = (cx, cy, w, h)
        p[4 + cls, i] = score
    return p


def test_letterbox_scale_and_padding():
    img = np.zeros((576, 768, 3), np.uint8)
    boxed, r, (px, py) = letterbox(img, 640)
    assert boxed.shape == (640, 640, 3)
    assert r == 640 / 768
    assert (px, py) == (0, (640 - 480) // 2)


def test_decode_maps_back_to_source_pixels_and_filters_classes():
    # Source 768x576 -> scale 0.8333, pad_y 80
    r, pad = 640 / 768, (0, 80)
    # A person box at source (100, 100)-(200, 300): in model space x*r, y*r + 80
    cx, cy = 150 * r, 200 * r + 80
    w, h = 100 * r, 200 * r
    pred = _pred([
        (cx, cy, w, h, 0, 0.9),      # person: kept
        (cx, cy, w, h, 16, 0.95),    # dog: not a class we keep
        (300, 300, 50, 50, 2, 0.1),  # car below threshold
    ])
    det = decode(pred, r, pad, (576, 768), conf_threshold=0.25, iou_threshold=0.5)
    assert len(det) == 1 and det.class_id[0] == 0
    np.testing.assert_allclose(det.xyxy[0], [100, 100, 200, 300], atol=0.5)


def test_class_aware_nms_keeps_overlapping_person_and_car():
    pred = _pred([
        (300, 300, 100, 100, 0, 0.9),
        (302, 301, 100, 100, 0, 0.8),  # duplicate person: suppressed
        (300, 300, 100, 100, 2, 0.7),  # car in the same place: kept
    ])
    det = decode(pred, 1.0, (0, 0), (640, 640), 0.25, 0.5)
    assert sorted(det.class_id.tolist()) == [0, 2]


def test_nms_basic():
    boxes = np.array([[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]], np.float32)
    keep = nms(boxes, np.array([0.9, 0.8, 0.7]), 0.5)
    assert keep.tolist() == [0, 2]
