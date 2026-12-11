# PhotoDock

A local-first photography workstation for macOS on Apple Silicon. PhotoDock
receives photos from the camera over the local network, imports memory cards,
verifies and archives the originals, keeps a second copy on a NAS, lets you
browse and rate pictures with Lightroom Classic XMP kept in sync, and builds
multi-frame composites such as computational long exposures.

Everything runs on your own Mac. PhotoDock does not upload photos by default
and does not use them for training. The included Margin frame tool has
optional AI framing, which is off by default; only when you turn it on does it
send thumbnails of the photos you frame to the model you choose.

[中文说明](README.zh-CN.md)

> **Status: pre-release.** There is no signed or notarized build yet. You can
> run it from source. Read [Feature status](#feature-status) before trusting it
> with photos you do not have a backup of.

## Features

- **Wireless receiving.** A built-in FTP receiver accepts JPEG, RAW and video
  from cameras that support FTP transfer, resumes after dropped connections and
  removes duplicates.
- **Card import.** Fast, read-only card copy with a fixed file selection, pause
  and resume, re-mount detection and full SHA-256 verification. RAW files keep
  their existing XMP sidecars.
- **Archive and backup.** Originals go to a folder you choose, sorted by date
  and type, with an optional second copy on a mounted NAS. Moved originals can
  be relinked by size and checksum.
- **Culling.** Library grid, loupe at 100%, keyboard navigation, side-by-side
  compare, star ratings, flags and colour labels. Ratings are written to
  Lightroom Classic XMP sidecars without touching the RAW file or its
  existing edits.
- **Shoot reconciliation report.** Export a per-shoot CSV listing what has been
  archived, what has a verified second copy and what still needs attention.
- **Computational darkroom.** Long exposure from a handheld or tripod burst
  (automatic alignment, exposure and white-balance matching, full-size 16-bit
  TIFF output), manual brush and rectangle masks, and group-photo rescue that
  finds closed eyes with Apple Vision and swaps in a better face per person.
  Inputs can be JPEG, PNG, TIFF, HEIF or Sony ARW.
- **Framing (Margin, being merged).** Add borders, film frames and Chinese
  watermarks, then batch-export copies; originals are untouched. Margin now
  lives under `margin/` with its full history and still builds as its own app.

## Feature status

| Area | Status |
|---|---|
| FTP receiving, card import, archive, ratings, XMP | Working. Tested with a Sony A7M5 and generated test cards. Real NAS over SMB and a full real-card reconciliation are still pending. |
| Long exposure (smooth water, clouds, night) | Limited beta. Tested on public RAW bursts. |
| Group-photo closed-eye rescue | Limited beta. Tested on frames from public group videos, not real bursts. |
| Automatic passer-by and shadow removal | **Experimental, not ready.** It fails the project's own 53-target test (0/53). |
| Sony camera SDK card scan | Requires Sony's SDK, which you obtain separately. Not tested on hardware. |
| Canon, Nikon FTP | Connection guides and simulated tests only. |

## Requirements

- Apple Silicon Mac, macOS 14 or later
- Python 3.12
- Xcode command-line tools (for the native folder picker and Vision helper)

Parts of the code run on Linux for testing, but the app targets macOS.

## Run from source

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-raw.txt
sh native/build-folder-picker.sh

# Use a throwaway data folder while you try it out
pd_data=$(mktemp -d)
.venv/bin/python app.py --data "$pd_data" --port 0
```

Open the `http://127.0.0.1:…` address the process prints. Do not point a test
run at your real photo library.

Run the tests:

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests
```

Tests that need the person-segmentation model, the macOS folder picker or a
licensed Sony SDK are skipped or fail without them.

## Models and SDKs that are not included

This repository contains no model weights and no camera vendor SDK.

- **Person segmentation (DeepLabV3 MobileNetV3, torchvision).** Used by the
  experimental passer-by removal. Convert the official weights yourself with
  `qa/export_person_model_v0423.py`; see [models/README.md](models/README.md).
  Redistribution terms for these weights have not been confirmed, so PhotoDock
  does not ship them.
- **Small-person detection (YOLOX-S, OpenCV Zoo, Apache-2.0).** Optional.
  Download the pinned file listed in
  [models/yolox-provenance.json](models/yolox-provenance.json).
- **Sony Camera Remote SDK.** Obtain it from Sony under their terms, then build
  the read-only helper with `sdk/build_helper.py --sdk-zip …`.

## Building a macOS app

See [packaging/BUILD.md](packaging/BUILD.md). Use `--without-person-models` for
a build that can be shared.

## Project layout

- `app.py`: local HTTP server and API (binds to 127.0.0.1 only)
- `receiver.py`, `core.py`: FTP receiver and library database
- `card_import.py`, `import_service.py`: card scanning and import
- `backup.py`, `xmp_*.py`: NAS copy and Lightroom XMP
- `imaging.py`, `stacking.py` and related modules: composition
- `web/`: the user interface (HTML, CSS, plain JavaScript)
- `desktop/`, `native/`, `sdk/`: Swift host app, folder picker, Sony helper
- `packaging/`: macOS build, dependency pins and third-party notices
- `tests/`: unit and contract tests with generated fixtures
- `qa/`: acceptance records and research notes
- `research/`: research tools kept out of the runtime
- `docs/handoff/`: frozen baseline hashes and source-export records
- `site/`: the public showcase page, deployed to GitHub Pages
- `margin/`: Margin, the photo frame and watermark tool (Svelte + Tauri/Rust),
  brought in with its full history. It still builds as its own app for
  Apple Silicon and Intel Macs and Windows; see [margin/README.md](margin/README.md).
  It is being folded into Photo Quay as a framing workspace in later steps.

Engineering history and agent handoff notes are in
[CLAUDE_HANDOFF.md](CLAUDE_HANDOFF.md) and [CHANGELOG.md](CHANGELOG.md). Most of
these are written in Chinese.

## Contributing

Issues and pull requests are welcome. Never commit photos, RAW files, model
weights, vendor SDK files, credentials or signing material. The `.gitignore`
blocks most of them. Test with generated fixtures or public media whose
license you have checked.

## Security

See [SECURITY.md](SECURITY.md). The FTP receiver uses plain FTP, so use it
only on a network you trust.

## License

PhotoDock's own code, including Margin's own code under `margin/`, is licensed
under the [Apache License 2.0](LICENSE).
Third-party components keep their own licenses; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
