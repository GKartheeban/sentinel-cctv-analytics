"""YOLO11n detector on ONNX Runtime. CUDA EP if available, else CPU EP.

TODO(day 1): letterbox to 640, run session, decode boxes, NMS, map COCO ids:
0 person, 1 bicycle, 2 car, 3 motorcycle, 5 bus, 7 truck.
On CUDA OOM: halve batch and retry; at batch 1, recreate session on CPU.
"""

from __future__ import annotations

COCO_KEEP = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}


class OnnxDetector:
    def __init__(self, model_path: str, conf_threshold: float = 0.25, iou_threshold: float = 0.5):
        self.model_path = model_path
        self.conf_threshold = conf_threshold
        self.iou_threshold = iou_threshold
        self.session = None  # TODO: onnxruntime.InferenceSession(model_path, providers=...)

    def detect_batch(self, images):
        raise NotImplementedError
