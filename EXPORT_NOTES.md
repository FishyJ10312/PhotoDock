# Shared source snapshot boundary

The original project contains approximately 90GB of local data, research material and build outputs. This export includes all 115 runtime sources identified and SHA-256 matched against build473, normal tests plus generated test helper dependency closure, first-party native and SDK-adapter code, packaging recipes/notices, and selected historical first-party research source and textual summaries. No production library was copied or changed.

See EXPORT_MANIFEST.json for selected-file count and the small list of portable adaptations. Historical absolute project-root references in selected research Markdown were replaced with PROJECT_ROOT. Two research guards now derive the local Pictures directory dynamically rather than refer to one home directory; the original research archive is unchanged. These changes do not affect the frozen 115 runtime source hashes.

Excluded intentionally:

- PhotoDock production data, SQLite databases, original photographs, sidecars, credentials, settings, drafts, ratings, and private Lightroom catalogs.
- Model checkpoints, ONNX weights, manufacturer SDK vendor libraries/headers/packages, signing keys, built applications, DMGs, runtime and download caches.
- Full QA media, raw logs and file-path dumps, historical build payloads, cached predictions, matrices and other large results. Historical evidence links to unshared artifacts are local-archive references; the original owner retains these files. Acquire public research media only from rights-verified sources using the dataset notes.

The 963-test pass is the original build473 frozen-source verification; a fresh clone must run its own tests. Research scripts with omitted input files need those inputs restored in isolation before execution. Never replace missing fixtures with private photographs.

The sole binary fixture checked into the collaboration source is the original 1.2 KB, four-solid-color generated MP4 required by metadata and decoder tests; its SHA-256 is e7658786c8f9e78f86929a36fb987f85a339a90d9e0341fdcc9f3b6019d53979. The rehearsal script points to that same byte-identical fixture. The native folder picker bundle is rebuilt locally from Swift and the committed plist template by native/build-folder-picker.sh; the executable is ignored. The base source includes model provenance and the original offline conversion recipe, not model checkpoints.

The follow-up portabilization and actual fresh-copy results are in [CLEAN_CLONE_VALIDATION.md](CLEAN_CLONE_VALIDATION.md). The frozen runtime manifest and summarized evidence contain only approved checksums and generated-fixture measurements; none of the local operational logs are committed.

No new public license is granted by this export. Existing vendored licenses and provenance are retained for their own components. No public release or binary/model/SDK redistribution is implied.
