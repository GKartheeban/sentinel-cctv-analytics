#!/usr/bin/env bash
# Build the reviewer run-kit: one zip with pre-built images, config, clips and start scripts.
#
#   scripts/make_release.sh            # version 1.0
#   scripts/make_release.sh 1.1        # another version
#
# Output: dist/sentinel-runkit-<version>.zip
#   sentinel-runkit-<version>/
#     sentinel-images-<version>.tar.gz   engine + streamer + mediamtx images (docker save)
#     docker-compose.yml                 from docker-compose.release.yml (no build steps)
#     configs/cameras.yaml
#     data/clips/cam1.mp4, cam2.mp4
#     RUN_ME.md, run.sh, run.ps1, VERSION
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="${1:-1.0}"
DIST="dist"
KIT_NAME="sentinel-runkit-${VERSION}"
KIT="${DIST}/${KIT_NAME}"
IMAGES_FILE="sentinel-images-${VERSION}.tar.gz"

echo "==> Checking clips"
for cam in cam1 cam2; do
  if [ ! -f "data/clips/${cam}.mp4" ]; then
    if [ "$cam" = "cam2" ] && [ -f data/clips/vtest.mp4 ]; then
      echo "    data/clips/cam2.mp4 missing: copying data/clips/vtest.mp4"
      cp data/clips/vtest.mp4 data/clips/cam2.mp4
    else
      echo "    WARNING: data/clips/${cam}.mp4 missing: ${cam} will show a test pattern"
    fi
  fi
done

echo "==> Building images"
docker compose build
docker image inspect bluenviron/mediamtx:latest >/dev/null 2>&1 || docker pull bluenviron/mediamtx:latest

echo "==> Tagging version ${VERSION}"
docker tag sentinel-engine:latest     "sentinel-engine:${VERSION}"
docker tag sentinel-streamer:latest   "sentinel-streamer:${VERSION}"
docker tag bluenviron/mediamtx:latest "sentinel-mediamtx:${VERSION}"

echo "==> Assembling ${KIT}"
rm -rf "$KIT" "${DIST}/${KIT_NAME}.zip"
mkdir -p "$KIT/configs" "$KIT/data/clips"
cp docker-compose.release.yml "$KIT/docker-compose.yml"
cp configs/cameras.yaml "$KIT/configs/"
for cam in cam1 cam2; do
  [ -f "data/clips/${cam}.mp4" ] && cp "data/clips/${cam}.mp4" "$KIT/data/clips/"
done
cp RUN_ME.md run.sh run.ps1 "$KIT/"
chmod +x "$KIT/run.sh"
echo "$VERSION" > "$KIT/VERSION"

echo "==> Saving images (a few minutes)"
docker save "sentinel-engine:${VERSION}" "sentinel-streamer:${VERSION}" "sentinel-mediamtx:${VERSION}" \
  | gzip > "$KIT/${IMAGES_FILE}"

echo "==> Zipping"
( cd "$DIST" && zip -r -0 -q "${KIT_NAME}.zip" "$KIT_NAME" )   # -0: the images are already gzipped

echo
echo "Done:"
ls -lh "$KIT/${IMAGES_FILE}" "${DIST}/${KIT_NAME}.zip"
echo
echo "Test it like a reviewer:"
echo "  docker compose down; cd ${KIT} && ./run.sh"
echo
echo "Publish it on GitHub (Releases):"
echo "  gh release create v${VERSION} ${DIST}/${KIT_NAME}.zip --title \"Sentinel ${VERSION}\" --notes-file RUN_ME.md"
