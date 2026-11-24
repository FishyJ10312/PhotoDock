# Collaboration source verification · 2026-11-24

The original build473 package was verified against all 115 frozen runtime source SHA-256 values and had 963/963 software tests passing. The original running PhotoDock instance was not changed. This document records the separate source-export checks; it does not certify real camera, NAS, signing, or a public release.

| Check | Observed result |
|---|---|
| Original frozen source build473 | 963 tests, 449.003s, OK |
| Source-only clean copy, core workflows | 111 tests, 69.943s, OK (card, RAW/XMP, NAS XMP, import selection, file details, reliability, automatic/manual XMP) |
| Initial complete clean-copy run, before restoring optional inputs | 961 discovered, 448.053s; 6 failures, 20 errors including one module import error and one subtest pair, 1 SDK skip |
| Portable native picker and generated MP4 tests after adding source plist and exact 1.2KB fixture | 21 tests, 7.808s, OK |
| All initially failing cases rerun with restored test fixture/baseline, rebuilt folder picker, and checksum-verified locally existing person model files | 27 tests, 30.646s, OK |

The initial clean-copy failures were traced to optional model absence, the unbuilt native picker, the missing four-frame generated MP4, and the missing qa.resize_baseline_v041 module. The portable plist/build recipe, generated MP4 and old baseline are included in the repository. The locally existing models were restored only inside a separate disposable test copy, not the GitHub checkout or archive. The private SDK helper intentionally remains absent and its hardware-related test skips.

This is not a second full 963-test clean-clone pass: the original full regression and the new targeted evidence are reported separately. A new collaborator should build the native picker and run the entire suite; enable actual person-model integration only when the pinned artifacts can be provided locally under applicable terms. Base operation must honestly disable unavailable automatic person detection.

Exact commands for the 111 core tests:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=tests .venv/bin/python -m unittest -v \
  test_card_import test_card_xmp_import test_nas_xmp_backup \
  test_import_selection test_asset_details test_reliability test_xmp_auto test_xmp_sync
```

Rebuild and verify the portability fixtures:

```sh
sh native/build-folder-picker.sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=tests .venv/bin/python -m unittest -v \
  test_native_picker test_media_metadata test_resize_memory
```

The original logs are retained locally at qa/collaboration-export-20261124/clean-source-test.log, base-workflows.log, portable-fixtures.log, native-build.log and recovered-dependencies.log. Raw logs are intentionally not published. [Frozen hashes](BASELINE_SHA256.json) · [Recorded baseline measurements](QA_BASELINE_EVIDENCE.json).
