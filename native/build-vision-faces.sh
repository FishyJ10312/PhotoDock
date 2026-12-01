#!/bin/sh
# Build the on-demand Vision face analysis helper (system frameworks only, no model files).
set -eu
NATIVE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BUILD=$(mktemp -d)
trap 'rm -rf "$BUILD"' EXIT HUP INT TERM
xcrun swiftc -O -target arm64-apple-macos13.0 "$NATIVE_DIR/VisionFaces.swift" -o "$BUILD/arm64"
xcrun swiftc -O -target x86_64-apple-macos13.0 "$NATIVE_DIR/VisionFaces.swift" -o "$BUILD/x86_64"
lipo -create "$BUILD/arm64" "$BUILD/x86_64" -output "$NATIVE_DIR/PhotoDockVisionFaces"
codesign --force --sign - --timestamp=none "$NATIVE_DIR/PhotoDockVisionFaces"
codesign --verify --strict "$NATIVE_DIR/PhotoDockVisionFaces"
