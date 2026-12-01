# PhotoDock

Local-first desktop photography workflow (macOS Apple Silicon). Receive camera files, import cards, verify and archive originals, keep a second NAS copy, browse and rate photographs, preserve Lightroom XMP, and create multi-frame photographic composites.

**Current collaboration baseline:** 0.4.62 / base build473, 2026-11-24. This is a private development source snapshot, not a signed or public release. The owner has not selected a public source-code license.

## Start here

- [Complete Claude handoff](CLAUDE_HANDOFF.md): product decisions, feature status, safety contracts, architecture, current evidence, release gates and next task.
- [Release goals](packaging/RELEASE_GOALS.md) and [hardware acceptance](packaging/BETA_ACCEPTANCE.md).
- [Build instructions](packaging/BUILD.md), [third-party status](packaging/THIRD_PARTY_STATUS.md).
- [Source export boundary](docs/handoff/EXPORT_NOTES.md).
- [Frozen runtime source hashes](docs/handoff/BASELINE_SHA256.json) and [recorded candidate measurements](docs/handoff/QA_BASELINE_EVIDENCE.json).
- [Clean-copy validation and local-only dependencies](docs/handoff/CLEAN_CLONE_VALIDATION.md).

For local development on macOS, use Python 3.12 and Node:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-raw.txt
sh native/build-folder-picker.sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -v -s tests
```

For an isolated test server:

```sh
pd_qa_dir=$(mktemp -d)
.venv/bin/python app.py --data "$pd_qa_dir" --port 0 --desktop-control
```

Use the localhost URL printed by the process. Do not use a production photo library as test data. The source snapshot excludes private media, models, SDK vendor binaries, runtime caches and DMGs. Some historical research records point to files retained only in the owner's original workspace. Do not assume those artifacts are present in the Git repository.
