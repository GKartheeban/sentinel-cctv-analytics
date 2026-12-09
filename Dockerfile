# ---- Stage 1: export YOLO11n to ONNX ------------------------------------
# PyTorch + Ultralytics are needed only to export the model, so they stay in
# this stage and never reach the runtime image.
FROM python:3.11-slim-bookworm AS model
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir ultralytics onnx
WORKDIR /model
# dynamic=True allows any batch size, which the batcher needs.
RUN python -c "from ultralytics import YOLO; YOLO('yolo11n.pt').export(format='onnx', imgsz=640, dynamic=True, simplify=False)"

# ---- Stage 2: runtime -----------------------------------------------------
FROM python:3.11-slim-bookworm
# ffmpeg CLI is used by the clip recorder; PyAV wheels bundle their own libs.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --from=model /model/yolo11n.onnx /app/models/yolo11n.onnx
COPY sentinel/ sentinel/
COPY configs/ configs/

ENV PYTHONUNBUFFERED=1
EXPOSE 8000
# The Orchestrator is PID 1: if it dies, the container exits and Docker restarts it.
CMD ["python", "-m", "sentinel", "--config", "configs/cameras.yaml"]
