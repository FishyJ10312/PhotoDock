# Third-party notices

PhotoDock's own code is licensed under the Apache License 2.0 (see
[LICENSE](LICENSE)). The components below keep their own licenses. This file
is a summary. The license texts themselves are in the folders linked here.

## Included in this repository

| Component | Where | License | Notice |
|---|---|---|---|
| Basecoat (`basecoat.js`, `select.js`) | `web/vendor/` | MIT | [BASECOAT-LICENSE.txt](web/vendor/BASECOAT-LICENSE.txt) |
| Lucide icons (`lucide-*.svg`) | `web/vendor/` | ISC | [LUCIDE-LICENSE.txt](web/vendor/LUCIDE-LICENSE.txt) |
| Fraunces typeface (the "PhotoQuay" wordmark in `web/index.html`, outlined to SVG paths; no font file is shipped) | `web/index.html` | OFL-1.1 | [FRAUNCES-OFL.txt](web/vendor/FRAUNCES-OFL.txt) |

Pinned source URLs and SHA-256 values for these files are in
[web/vendor/sources.json](web/vendor/sources.json).

## Python dependencies (installed by pip, not stored here)

| Package | License |
|---|---|
| NumPy | BSD-3-Clause (bundles other permissive licenses in its wheels) |
| Pillow | MIT-CMU (HPND) |
| OpenCV (`opencv-python-headless`) | Apache-2.0 |
| rawpy | MIT; wraps LibRaw, which is LGPL-2.1 or CDDL-1.0 |
| pyftpdlib | MIT |
| pyasyncore, pyasynchat | PSF License |

Exact versions for the macOS build are pinned in
[packaging/requirements-macos-arm64.txt](packaging/requirements-macos-arm64.txt)
and [packaging/dependency-provenance.json](packaging/dependency-provenance.json).

## Bundled only in a built macOS app

A packaged app also carries CPython and its native libraries, LibRaw and the
libraries it links (IJG JPEG, JasPer, Little CMS) and a custom OpenCV build.
Their license texts and corresponding source references are kept in
[packaging/vendor-notices/](packaging/vendor-notices/) and
[packaging/distribution-notices/](packaging/distribution-notices/). The build
status of each component is tracked in
[packaging/THIRD_PARTY_STATUS.md](packaging/THIRD_PARTY_STATUS.md).

LibRaw is linked dynamically and is not modified. Anyone who receives a built
app keeps the right to replace it under the LGPL.

## Not included: models

No model weights are stored in this repository.

| Model | License | Notes |
|---|---|---|
| DeepLabV3 MobileNetV3 Large, torchvision | Code BSD-3-Clause ([torchvision-LICENSE](models/torchvision-LICENSE)) | Redistribution terms for the pretrained weights are not confirmed, so PhotoDock does not ship them. Convert them yourself; see [models/README.md](models/README.md). |
| YOLOX-S, OpenCV Zoo | Apache-2.0 ([yolox-LICENSE](models/yolox-LICENSE)) | Optional. Pinned in [models/yolox-provenance.json](models/yolox-provenance.json). |

Neither model grants any rights to the COCO or Pascal VOC images it was
trained on.

## Not included: Sony Camera Remote SDK

`sdk/` and `sony_sdk.py` contain only PhotoDock's own adapter code. Sony's
headers and libraries are not included. Get the SDK from Sony under its own
terms.

## Not included: test and research media

No photographs or videos are stored here apart from one generated four-frame
test MP4. Research notes under `qa/` link to public datasets (for example the
Google HDR+ burst dataset and Pexels videos). Those media keep their own terms
and must be downloaded from their sources.

Apple Vision, Foundation and other macOS frameworks are used through the
system and are not redistributed.
