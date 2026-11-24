# Shared source snapshot boundary

The original project contains approximately 90GB of local data, research material and build outputs. This export includes all 115 runtime sources identified and SHA-256 matched against build473, normal tests plus generated test helper dependency closure, first-party native and SDK-adapter code, packaging recipes/notices, and selected historical first-party research source and textual summaries. No production library was copied or changed.

See EXPORT_MANIFEST.json for selected-file count and the small list of portable adaptations. Historical absolute project-root references in selected research Markdown were replaced with PROJECT_ROOT. Two research guards now derive the local Pictures directory dynamically rather than refer to one home directory; the original research archive is unchanged. These changes do not affect the frozen 115 runtime source hashes.

Excluded intentionally:

- PhotoDock production data, SQLite databases, original photographs, sidecars, credentials, settings, drafts, ratings, and private Lightroom catalogs.
- Model checkpoints, ONNX weights, manufacturer SDK vendor libraries/headers/packages, signing keys, built applications, DMGs, runtime and download caches.
- Full QA media, raw logs and file-path dumps, historical build payloads, cached predictions, matrices and other large results. Historical evidence links to unshared artifacts are local-archive references; the original owner retains these files. Acquire public research media only from rights-verified sources using the dataset notes.

The 963-test pass is the original build473 frozen-source verification; a fresh clone must run its own tests. Research scripts with omitted input files need those inputs restored in isolation before execution. Never replace missing fixtures with private photographs.

No new public license is granted by this export. Existing vendored licenses and provenance are retained for their own components. No public release or binary/model/SDK redistribution is implied.
