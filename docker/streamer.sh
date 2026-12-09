#!/usr/bin/env bash
# Simulated cameras: publishes one RTSP stream per name in $CAMERAS to MediaMTX.
# /clips/<name>.mp4 is looped if present; otherwise a synthetic test pattern.
# Each publisher retries forever, so streams come back after MediaMTX restarts.
set -u

RTSP_HOST="${RTSP_HOST:-mediamtx:8554}"
CAMERAS="${CAMERAS:-cam1}"

publish() {
  local name="$1"
  local clip="/clips/${name}.mp4"
  while true; do
    if [[ -f "$clip" ]]; then
      echo "[streamer] ${name} <- ${clip}"
      ffmpeg -hide_banner -loglevel warning -re -stream_loop -1 -i "$clip" \
        -map 0:v:0 -c:v copy -an \
        -f rtsp -rtsp_transport tcp "rtsp://${RTSP_HOST}/${name}"
    else
      echo "[streamer] ${name} <- test pattern (no ${clip})"
      ffmpeg -hide_banner -loglevel warning -re -f lavfi -i "testsrc2=size=1280x720:rate=25" \
        -c:v libx264 -preset veryfast -tune zerolatency -g 50 -pix_fmt yuv420p \
        -f rtsp -rtsp_transport tcp "rtsp://${RTSP_HOST}/${name}"
    fi
    echo "[streamer] ${name} stopped (exit $?), retrying in 2 s"
    sleep 2
  done
}

for cam in $CAMERAS; do
  publish "$cam" &
done
wait
