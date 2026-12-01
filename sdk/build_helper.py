"""Build PhotoDock's own read-only helper against a locally licensed Sony SDK.

No installation, camera discovery or SDK connection occurs during this build.
Sony's headers and libraries stay inside the ignored .local directory.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import zipfile


BASE = Path(__file__).resolve().parent


def extract_sdk(archive: Path) -> None:
    """Import only headers/runtime from a user-supplied official Mac package."""
    with zipfile.ZipFile(archive) as outer:
        inner = outer.read("RemoteCli.zip")
    with zipfile.ZipFile(io.BytesIO(inner)) as package:
        for item in package.infolist():
            name = item.filename
            if name.startswith("external/crsdk/"):
                relative = Path("runtime") / name.removeprefix("external/crsdk/")
            elif name.startswith("app/CRSDK/") and name.endswith(".h"):
                relative = Path("include") / name.removeprefix("app/CRSDK/")
            else:
                continue
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("SDK archive contains an unsafe path")
            target = BASE / ".local" / relative
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(package.read(item))
    (BASE / ".local" / "package.json").write_text(json.dumps({
        "name": archive.name,
        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "licensed_material": True,
    }, indent=2) + "\n")


def build(archive: Path | None = None, output_dir: Path | None = None) -> Path:
    if platform.system() != "Darwin":
        raise RuntimeError("The initial Sony helper build supports macOS only")
    if archive:
        extract_sdk(archive)
    local = BASE / ".local"
    runtime = local / "runtime"
    if not (local / "include" / "CameraRemote_SDK.h").is_file() or not (runtime / "libCr_Core.dylib").is_file():
        raise RuntimeError("Provide an official Mac SDK package with --sdk-zip first")
    output = (Path(output_dir).resolve() if output_dir is not None else BASE / "build") / "photodock_sony_readonly"
    output.parent.mkdir(parents=True, exist_ok=True)
    # Match Sony's macOS runtime layout, including dynamically loaded adapters.
    for library in runtime.glob("*.dylib"):
        shutil.copy2(library, output.parent / library.name)
    adapters = output.parent / "Contents" / "Frameworks" / "CrAdapter"
    shutil.copytree(runtime / "CrAdapter", adapters, dirs_exist_ok=True)
    subprocess.run([
        "xcrun", "clang++", "-target", "arm64-apple-macos14.0",
        "-std=c++17", "-fobjc-arc", "-O2", "-Wall", "-Wextra",
        "-Wno-unused-parameter", "-isystem", str(local / "include"),
        str(BASE / "sony_readonly.mm"), "-L", str(runtime), "-lCr_Core",
        "-framework", "Foundation", "-Wl,-rpath,@executable_path",
        "-Wl,-rpath,@executable_path/Contents/Frameworks/CrAdapter",
        "-o", str(output),
    ], check=True)
    # Version query loads the library but never calls Init or enumerates devices.
    health = subprocess.run([str(output)], input='{"action":"health"}\n', text=True,
                            capture_output=True, cwd=output.parent, timeout=15, check=True)
    print(health.stdout.strip())
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-zip", type=Path)
    parser.add_argument("--output-dir", type=Path, help="Build directory; defaults to sdk/build")
    args = parser.parse_args()
    build(args.sdk_zip, args.output_dir)
