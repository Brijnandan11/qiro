#!/usr/bin/env bash
# Build the qiro AppImage in a Docker container.
#
#   ./packaging/appimage/build.sh
#   dist/qiro-x86_64.AppImage
#
# Docker is needed only to build. The finished AppImage runs without Docker.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMAGE="qiro-appimage:latest"

command -v docker >/dev/null 2>&1 || {
    echo "build.sh: docker is required to build the AppImage" >&2
    exit 1
}

echo "==> building the build image (first run takes a while)"
docker build -t "$IMAGE" "$ROOT/packaging/appimage"

echo "==> assembling the AppImage"
docker run --rm \
    --user "$(id -u):$(id -g)" \
    -e HOME=/tmp \
    -e SRC=/src \
    -v "$ROOT:/src" \
    -w /src \
    "$IMAGE" bash packaging/appimage/build-in-container.sh

echo ""
echo "AppImage: $ROOT/dist/qiro-x86_64.AppImage"
echo "Run it:   $ROOT/dist/qiro-x86_64.AppImage"
