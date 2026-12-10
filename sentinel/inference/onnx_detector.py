"""YOLO11n person/vehicle detector on ONNX Runtime.

Uses the CUDA execution provider when available, otherwise CPU. The model is
exported with a dynamic batch axis, so several frames can be run in one call.

YOLO11 ONNX output: (B, 84, N) = 4 box values (cx, cy, w, h) + 80 class
scores per candidate, with no separate objectness score.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import cv2
import numpy as np

log = logging.getLogger(__name__)

# COCO class ids we keep, and their names
COCO_KEEP = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
_KEEP_IDS = np.array(sorted(COCO_KEEP), dtype=np.int64)


@dataclass(slots=True)
class Detections:
    xyxy: np.ndarray  # (n, 4) float32, source-image pixels
    confidence: np.ndarray  # (n,) float32
    class_id: np.ndarray  # (n,) int64, COCO ids

    @staticmethod
    def empty() -> "Detections":
        return Detections(np.zeros((0, 4), np.float32), np.zeros(0, np.float32), np.zeros(0, np.int64))

    def __len__(self) -> int:
        return len(self.confidence)


def letterbox(img: np.ndarray, size: int = 640) -> tuple[np.ndarray, float, tuple[int, int]]:
    """Resize keeping aspect ratio, pad to size x size with grey. Returns (img, scale, (pad_x, pad_y))."""
    h, w = img.shape[:2]
    r = min(size / h, size / w)
    nh, nw = int(round(h * r)), int(round(w * r))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    pad_x, pad_y = (size - nw) // 2, (size - nh) // 2
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    canvas[pad_y : pad_y + nh, pad_x : pad_x + nw] = resized
    return canvas, r, (pad_x, pad_y)


def nms(boxes: np.ndarray, scores: np.ndarray, iou_threshold: float) -> np.ndarray:
    """Plain greedy NMS. boxes (n, 4) xyxy. Returns kept indices, best first."""
    if len(boxes) == 0:
        return np.zeros(0, dtype=np.int64)
    x1, y1, x2, y2 = boxes.T
    areas = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    order = scores.argsort()[::-1]
    keep = []
    while order.size:
        i = order[0]
        keep.append(i)
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-9)
        order = order[1:][iou <= iou_threshold]
    return np.array(keep, dtype=np.int64)


def decode(
    pred: np.ndarray,
    scale: float,
    pad: tuple[int, int],
    img_shape: tuple[int, int],
    conf_threshold: float,
    iou_threshold: float,
) -> Detections:
    """pred: (84, N) for one image. Returns detections in source-image pixels."""
    p = pred.T  # (N, 84)
    class_scores = p[:, 4:]
    cls = class_scores.argmax(axis=1)
    conf = class_scores[np.arange(len(p)), cls]
    mask = (conf >= conf_threshold) & np.isin(cls, _KEEP_IDS)
    if not mask.any():
        return Detections.empty()

    cx, cy, w, h = p[mask, :4].T
    boxes = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)
    boxes[:, [0, 2]] -= pad[0]
    boxes[:, [1, 3]] -= pad[1]
    boxes /= scale
    H, W = img_shape
    boxes[:, [0, 2]] = boxes[:, [0, 2]].clip(0, W)
    boxes[:, [1, 3]] = boxes[:, [1, 3]].clip(0, H)
    conf, cls = conf[mask], cls[mask]

    # Class-aware NMS: shift each class far apart so boxes of different classes never suppress each other.
    offset = cls[:, None].astype(np.float32) * 10_000.0
    keep = nms(boxes + offset, conf, iou_threshold)
    return Detections(boxes[keep].astype(np.float32), conf[keep].astype(np.float32), cls[keep].astype(np.int64))


class OnnxDetector:
    def __init__(
        self,
        model_path: str,
        conf_threshold: float = 0.25,
        iou_threshold: float = 0.5,
        imgsz: int = 640,
        device: str = "auto",  # auto | cpu | cuda
        intra_op_threads: int | None = None,
    ):
        import onnxruntime as ort

        ort.set_default_logger_severity(3)  # hide harmless warnings, e.g. GPU probing on VMs
        self.conf_threshold, self.iou_threshold, self.imgsz = conf_threshold, iou_threshold, imgsz
        available = ort.get_available_providers()
        if device == "cpu" or "CUDAExecutionProvider" not in available:
            providers = ["CPUExecutionProvider"]
        else:
            providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        opts = ort.SessionOptions()
        if intra_op_threads:
            opts.intra_op_num_threads = intra_op_threads
        self.session = ort.InferenceSession(model_path, sess_options=opts, providers=providers)
        self.input_name = self.session.get_inputs()[0].name
        self.device = "cuda" if self.session.get_providers()[0].startswith("CUDA") else "cpu"
        log.info("detector loaded %s on %s", model_path, self.device)

    def detect_batch(self, images: list[np.ndarray]) -> list[Detections]:
        if not images:
            return []
        prepped, metas = [], []
        for img in images:
            boxed, r, pad = letterbox(img, self.imgsz)
            prepped.append(cv2.cvtColor(boxed, cv2.COLOR_BGR2RGB))
            metas.append((r, pad, img.shape[:2]))
        batch = np.stack(prepped).astype(np.float32).transpose(0, 3, 1, 2) / 255.0
        out = self.session.run(None, {self.input_name: batch})[0]  # (B, 84, N)
        return [
            decode(out[i], r, pad, shape, self.conf_threshold, self.iou_threshold)
            for i, (r, pad, shape) in enumerate(metas)
        ]
