# macOS local test package

The user-facing installer contains a real, relocatable CPython runtime, the
backend, UI and model files. It never copies `.venv`, a photo library or user
settings. Build on an Apple Silicon Mac with the Apple command-line tools.
End users do not need those tools, Python, Homebrew or pip.

The runtime asset URL, size and official digest are pinned in
`python-runtime.json`. Wheel/source origin URLs and SHA-256 values are recorded
in `dependency-provenance.json`; tested wheel filenames and hashes are in
`wheels-macos-arm64.json` and the hash-locked requirements file. Fetch the
recorded downloads into `packaging/cache/` first. The exact pyftpdlib wheel was
built locally from its official source archive; rebuilding a wheel may produce
a different ZIP hash and requires a new reviewed lock, rather than bypassing
hash validation.

Prepare a **new** directory; this does not modify any existing environment:

```sh
python3 packaging/prepare_runtime.py \
  --archive packaging/cache/cpython-3.12.14-arm64.tar.gz \
  --output packaging/cache/my-runtime \
  --dependency-profile no-ffmpeg
```

For the base candidate without experimental person models, omit all SDK
options and add `--without-person-models`:

```sh
python3 packaging/build_macos.py \
  --runtime packaging/cache/my-runtime/python \
  --output build/my-local-package \
  --build-number 474 --dependency-profile no-ffmpeg --without-person-models
```

Every new package requires an explicit internal `--build-number` (1–9999).
Choose a number greater than the previous package's `CFBundleVersion`; do not
reuse it for different contents or editions. Application version and build
number are separate: the first release-preparation base candidate is 0.4.61,
build 461. Earlier private packages accidentally kept build 458 even when their
display version changed. Existing packages are preserved, not rewritten.

The number and edition (`base` or `private-sony-sdk`) are bound in both
`Info.plist` and `build-manifest.json`. Check the actual resulting app:

```sh
python3 packaging/verify_identity.py \
  --app build/my-local-package/PhotoDock.app \
  --expected-version 0.4.61 --expected-build 463 --edition base
```

This is a read-only identity check, not a release approval. A base package
omits the Sony vendor runtime/helper; it retains the FTP receiver, mounted-folder
storage, card import, desktop host and current composition code. SDK card scanning
is unavailable in that edition. Dependencies/models still need their separate
distribution review, and all packages built by this script remain ad-hoc signed.

For the private Sony test package, first build the project's own helper into a
new directory using already licensed local SDK headers/libraries:

```sh
python3 sdk/build_helper.py --output-dir packaging/cache/my-sony-helper
```

This build explicitly targets `arm64-apple-macos14.0`; its health request loads
the library but does not initialize, enumerate or connect to cameras. Keep a
reviewed external build receipt with complete compiler arguments, source/output
hashes, arm64/minOS inspection, unchanged vendor hashes and load-only health.
The app includes only portable receipt identifiers and its external SHA, never
host paths or the full build command. The verified v0.4.58 local recipe was:

```sh
python3 packaging/build_macos.py --private-sdk \
  --sdk-build packaging/cache/sdk-macos14 \
  --sdk-receipt qa/v0458-sdk-deployment-build.json \
  --runtime packaging/cache/repro-runtime-v0458/python \
  --output dist/PhotoDock-0.4.58-AppleSilicon
```

That command records the historical v0.4.58 builder. With the current builder,
use a new output directory and a new explicit `--build-number`; do not overwrite
that recorded package or reuse build 461 for a private SDK edition.

The builder checks exact dependency versions and wheel hashes, copies only
allowed source/resources, removes external build-machine `LC_RPATH`s from the
two affected JPEG libraries and locally re-signs them, compiles the Swift host,
and inspects every arm64 native component's actual deployment target. It then
applies local ad-hoc signing and verifies the bundle. The independent package
scanner additionally checks resources, links, source identities, native loading
paths and licensing inventory. No structural scan proves compatibility with an
unavailable older physical Mac.

Put a copy of `安装说明.txt` and an `Applications -> /Applications` link beside
the app, then create a compressed DMG with `hdiutil create`. Verify it, mount it
read-only at a different path containing spaces, and run generated-only
composition plus actual worker/load smoke tests using the bundled interpreter.
All backend/UI integration tests must explicitly choose **temporary** library
paths and test ports; do not launch the real photo library as a smoke test.

The included installation notes must name the actual build and edition. For a
base edition, replace the private-SDK paragraph with an explicit SDK-not-included
statement; never promise SDK scanning from a base package. The build461 image's
notes record this distinction and retain the older private package for SDK tests.

Login launch uses `SMAppService.mainApp` only after the user clicks the menu
switch. Tests do not enable login launch. Native tests use `--no-receive`,
`--no-open`, `--data-root` and a separate port. `--exit-after` is restricted to
that explicit test combination. `--print-config` does not launch the backend.

This is **not a public release workflow**. No Developer ID signing,
notarization or publication occurs. The preserved `legacy` profile's upstream
OpenCV macOS wheel has GPLv3 FFmpeg binaries. The `no-ffmpeg` profile uses a
separate source-built wheel and is checked against the actual backend registry.
Other dependencies, model/data terms and private Sony runtime redistribution
still need review before external distribution. Full license texts remain in
the installed runtime/model directories, with component notices in the bundle.

## Source-built OpenCV profile

Use `--dependency-profile no-ffmpeg` on **both** preparation and packaging.
The default remains `legacy` for the existing reproduction workflow; never
reuse an old output directory or overwrite its dependency locks. Profile pins
live in `profiles/no-ffmpeg/`. A different local wheel hash requires a reviewed
new lock and a new package build number, even when upstream version is unchanged.

`opencv-build.json` pins the official source archive and all build-tool wheel
hashes. `build_opencv.py` requires Python 3.12 and a dedicated build venv. Fetch
the recorded source and build wheels into a separate cache first; the actual
compile then runs without a package-index lookup:

```sh
python3.12 packaging/build_opencv.py \
  --python /absolute/path/to/dedicated-build-venv/bin/python3 \
  --archive /absolute/path/to/opencv_python_headless-5.0.0.93.tar.gz \
  --tools /absolute/path/to/verified-build-wheels \
  --work /absolute/path/to/new-source-directory \
  --output /absolute/path/to/new-wheel-directory
```

The recipe disables FFmpeg/GStreamer and external AVIF discovery, keeps
AVFoundation decoding, and retains the image/alignment/DNN modules. Product
video import copies original bytes and parses container metadata; there is no
transcoding feature. Pillow's image support and rawpy remain unchanged. The
only upstream source edits are the explicit local wheel version and host-path
redaction in diagnostic build information, with compiler file-prefix mapping.
These changes are not model training or an algorithm-quality improvement.

Always inspect the actual binary dependencies and run relocated-package
tests. A build on a developer Mac can otherwise silently link to software that
is missing on the user's Mac. The first QA0563 attempt caught exactly that
external-library problem and was not admitted as a package candidate.


## build464 supplemental notices and release materials

The builder now validates `vendor-notices/manifest.json` before creating an app.
All four rawpy native inputs and original notice bytes must match; a changed
wheel fails until its versions and source notices are reviewed. This also
preserves the IJG license contained in README and its required acknowledgement.
Input runtime hashes and post-relocation bundled hashes are distinct.

After an independent package scan, run `prepare_release_materials.py --help`.
Specify the actual `--app`, `--scan`, verified `--source-cache` (rawpy native
sources), `--opencv-cache`, and a new `--output`. The tool works offline, checks
every app file/link against the scan and all archived source hashes, and writes
a new directory plus a `.zip` with the full version/build name preserved.
It never signs, uploads, installs, launches, or enables login items.
See `RELEASE_MATERIALS.md` for remaining scope and `SIGNING.md` for the later
Developer ID/notarization steps. The signed app must get its own fresh scan and
materials rather than reusing the ad-hoc candidate hashes.

## build467 runtime and model provenance

`distribution-notices/manifest.json` binds 23 retained notice/provenance files,
11 CPython/native inputs and six model/metadata inputs. This includes Tcl's
Itcl and Thread extensions, not only Tcl's own notice. Unknown native inputs,
changed model bytes or omitted notices reject a build before output creation.
The source grant review clears the pinned YOLOX artifact; DeepLab's separate
weight redistribution terms remain unresolved. No blanket clearance is asserted.

Release materials include an actual-component inventory and user-facing
signing, dependency-review and release notes. Material preparation rejects
unknown native packages before creating an output; zip hashes cover every
retained notice and source. Keep failed drafts and build466 as evidence, and
use a new output for each artifact.
