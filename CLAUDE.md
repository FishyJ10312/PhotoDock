# PhotoDock agent instructions

1. **Read [CLAUDE_HANDOFF.md](CLAUDE_HANDOFF.md) first.** It contains the current baseline, product decisions, safety invariants, exact acceptance criteria, and next implementation task.
2. For release readiness, read [packaging/RELEASE_GOALS.md](packaging/RELEASE_GOALS.md) and [packaging/BETA_ACCEPTANCE.md](packaging/BETA_ACCEPTANCE.md). Distinguish simulated and physical tests.
3. For composition research, read the latest QA0626 RESULTS, DATA-SCOPE, NEXT-STAGE, and REPLAY under qa/v0626-visible-background-layers before choosing a new hypothesis.
4. Use an isolated generated library and random local port. Preserve originals, credentials, configuration, ratings, drafts, existing edits, source-card selection and completed files. Keep the first failed test, then verify the fix and update evidence.
5. The next task is batch reconciliation report export, described in the handoff. Ordinary development and testing are authorized; public release, destructive actions, physical equipment and credentials need the owner's participation.
6. Commit audited source/tests/docs only. Never add data, binaries, private media, model weights, vendor SDK, account tokens or signing material. Own code is Apache-2.0 (LICENSE). Making the repository public, publishing builds or redistributing models still needs the owner's explicit approval.
