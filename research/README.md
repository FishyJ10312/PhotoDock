# Research modules

Code here is used by research scripts under `qa/` and by tests, but is not imported by the
running app. `packaging/build_macos.py` only bundles root-level `*.py`, so files in this
folder stay out of the DMG.

- `evidence_review.py`: generic evidence review contract (QA v0611). Used by
  `qa/v0611-evidence-contract/` and `tests/test_evidence_review.py`.
