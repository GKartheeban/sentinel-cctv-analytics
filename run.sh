#!/usr/bin/env bash
# Start Sentinel from the run-kit (macOS / Linux). Windows: use run.ps1.
#   ./run.sh          load images if needed, start, wait until ready
#   ./run.sh stop     stop everything (keeps results)
#   ./run.sh clean    stop and delete results and images
set -euo pipefail
cd "$(dirname "$0")"

VERSION="$(cat VERSION 2>/dev/null || echo 1.0)"
export SENTINEL_VERSION="$VERSION"
PORT="${SENTINEL_PORT:-8000}"
IMAGES="sentinel-images-${VERSION}.tar.gz"

command -v docker >/dev/null 2>&1 || { echo "Docker is not installed: https://docs.docker.com/get-docker/"; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker is installed but not running. Start Docker Desktop and try again."; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "Docker Compose v2 is required ('docker compose', not 'docker-compose')."; exit 1; }

case "${1:-start}" in
  stop)
    docker compose down
    echo "Stopped. Results are kept; ./run.sh starts again."
    exit 0 ;;
  clean)
    docker compose down -v
    docker rmi "sentinel-engine:$VERSION" "sentinel-streamer:$VERSION" "sentinel-mediamtx:$VERSION" 2>/dev/null || true
    echo "Removed containers, results and images."
    exit 0 ;;
esac

if ! docker image inspect "sentinel-engine:$VERSION" >/dev/null 2>&1; then
  [ -f "$IMAGES" ] || { echo "Missing $IMAGES in this folder."; exit 1; }
  echo "Loading images from $IMAGES (about a minute, only the first time)..."
  docker load -i "$IMAGES"
fi

docker compose up -d

echo -n "Waiting for Sentinel to start"
for _ in $(seq 1 60); do
  if curl -fs "http://localhost:$PORT/health" >/dev/null 2>&1; then
    echo
    echo "Sentinel is running."
    echo "  Dashboard:  http://localhost:$PORT"
    echo "  API docs:   http://localhost:$PORT/docs"
    echo "Cameras connect within about 30 seconds; events appear as people cross lines and enter zones."
    exit 0
  fi
  echo -n "."
  sleep 2
done
echo
echo "Sentinel did not answer on port $PORT within 2 minutes. Check: docker compose logs engine"
exit 1
