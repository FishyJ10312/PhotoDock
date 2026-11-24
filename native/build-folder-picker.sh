#!/bin/sh
# Rebuild just the on-demand system folder chooser, not the PhotoDock installer.
set -eu
NATIVE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
mkdir -p "$NATIVE_DIR/PhotoDockFolderPicker.app/Contents/MacOS"
cp "$NATIVE_DIR/FolderPicker-Info.plist" "$NATIVE_DIR/PhotoDockFolderPicker.app/Contents/Info.plist"
PICKER_BUILD=$(mktemp -d)
trap 'rm -rf "$PICKER_BUILD"' EXIT HUP INT TERM
xcrun swiftc -O -target arm64-apple-macos13.0 "$NATIVE_DIR/FolderPicker.swift" -o "$PICKER_BUILD/arm64"
xcrun swiftc -O -target x86_64-apple-macos13.0 "$NATIVE_DIR/FolderPicker.swift" -o "$PICKER_BUILD/x86_64"
lipo -create "$PICKER_BUILD/arm64" "$PICKER_BUILD/x86_64" -output "$NATIVE_DIR/PhotoDockFolderPicker.app/Contents/MacOS/PhotoDockFolderPicker"
codesign --force --sign - --timestamp=none "$NATIVE_DIR/PhotoDockFolderPicker.app"
codesign --verify --strict "$NATIVE_DIR/PhotoDockFolderPicker.app"
