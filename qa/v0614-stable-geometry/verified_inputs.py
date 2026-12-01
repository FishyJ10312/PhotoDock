"""Historical input identity gates for research drivers, not product state."""
from pathlib import Path
import hashlib, json
Q = Path(__file__).resolve().parent; W = Q.parents[1]
HISTORY = ['v0604-temporal-completion/artifact-lock.json', 'v0608-region-cohorts/frozen-files.json',
           'v0610-instance-ownership/frozen-files.json', 'v0611-evidence-contract/frozen-files.json',
           'v0612-overlap-surfaces/frozen-files.json', 'v0613-shared-surfaces/frozen-files.json']


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def verify_file(path, expected):
    actual = sha(path)
    if actual != expected:
        raise ValueError('frozen research input changed: ' + str(path))
    return actual


def verify_scene(scene, *, compiled=False):
    manifests = []
    for name in HISTORY:
        path = W / 'qa' / name; data = json.loads(path.read_text())
        manifests.append((path, data.get('files', data)))
    verified = {}
    def frozen(path):
        path = Path(path).resolve(); entries = []
        for manifest, records in manifests:
            keys = [str(path.relative_to(W))]
            if path.is_relative_to(manifest.parent):
                keys.append(str(path.relative_to(manifest.parent)))
            for key in set(keys):
                if key in records:
                    record = records[key]; expected = record if isinstance(record, str) else record['sha256']
                    entries.append((manifest, expected))
        if not entries:
            raise ValueError('no historical identity for research input: ' + str(path))
        for _, expected in entries:
            verify_file(path, expected)
        verified[str(path.relative_to(W))] = {'sha256': entries[0][1],
            'historical_manifests': [str(p.relative_to(W)) for p, _ in entries]}
        return path
    c = W / 'qa/v0607-cohort-continuity/cache' / scene
    meta = json.loads(frozen(c / 'meta.json').read_text())
    upstream = json.loads(frozen(W / 'qa/v0612-overlap-surfaces/source-and-first-result-integrity.json').read_text())
    cache_sha = next(r['canonical_cache_SHA256_now'] for r in upstream['original_sources'] if r['scene'] == scene)
    verify_file(c / 'pixels.npy', cache_sha)
    verified[str((c / 'pixels.npy').relative_to(W))] = {'sha256': cache_sha, 'historical_manifests': ['QA0612 frozen source-and-first-result-integrity.json']}
    for source in meta['sources']:
        verify_file(source['path'], source['sha256'])
        verified[str(Path(source['path']).relative_to(W))] = {'sha256': source['sha256'], 'historical_manifests': ['frozen canonical meta.json']}
    o = W / 'qa/v0608-region-cohorts'
    params = json.loads(frozen(o / 'composed-pinned' / scene / 'request.json').read_text())
    recipe = json.loads(frozen(o / 'composed-pinned' / scene / 'recipe.json').read_text())
    if params['ids'] != recipe['ids'] or params['remove_brush'] != recipe['remove_brush']:
        raise ValueError('original brush request and frozen actual recipe differ')
    track = o / 'composed-pinned' / scene / 'library/brush-tracks' / params['remove_brush']['tracking']['id']
    result = frozen(track / 'result.json'); verify_file(result, recipe['brush_tracking_manifest_sha256'])
    for asset in params['ids']:
        frozen(track / (asset + '.mask.png'))
    frozen(o / 'plans-local' / scene / 'protected.npy')
    frozen(W / 'qa/v0610-instance-ownership/whole-instance-candidate' / scene / 'eligible.npy')
    frozen(W / 'qa/v0611-evidence-contract/visibility-candidate' / scene / 'completed-background-visible.npy')
    for i in range(24):
        frozen(W / 'qa/v0604-temporal-completion/reobserved' / scene / f'{i:02d}.png')
        frozen(W / 'qa/v0611-evidence-contract/context-observation' / scene / f'{i:02d}.png')
    old = W / 'qa/v0613-shared-surfaces/probe' / scene
    for name in ['domain.npy', 'unknown-shadow-proposals.npy', 'reference-anchors.npz', 'all-original-scope-coverage.json']:
        frozen(old / name)
    for i in range(1, 24):
        frozen(old / f'{i:02d}-fields.json'); frozen(old / f'{i:02d}-measurements.npz')
    if compiled:
        manifest = json.loads((Q / 'selection-frozen.json').read_text())
        for name, expected in manifest['files'].items():
            if name.startswith('exact-selection/' + scene + '/') or '/' not in name:
                verify_file(Q / name, expected)
                verified['qa/' + Q.name + '/' + name] = {'sha256': expected, 'historical_manifests': ['selection-frozen.json']}
    fingerprint = hashlib.sha256(json.dumps(verified, sort_keys=True).encode()).hexdigest()
    return {'scene': scene, 'fingerprint': fingerprint, 'files': verified,
            'native_masks_brush_protected_metadata_visibility_raw_and_compiled_identity_checked': True}
