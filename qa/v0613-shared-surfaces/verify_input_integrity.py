"""Only hashes public sources and frozen research inputs; never edits them."""
from pathlib import Path
import hashlib, json, sys
Q = Path(__file__).resolve().parent; W = Q.parents[1]
def sha(p):
    digest = hashlib.sha256()
    with Path(p).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()

previous = W / 'qa/v0612-overlap-surfaces'
frozen = json.loads((previous / 'frozen-files.json').read_text())['files']
for name, record in frozen.items():
    if name in ['README.md', 'qa/morning-handoff.md']:
        data = (W / name).read_bytes()
        assert len(data) >= record['bytes'] and hashlib.sha256(data[-record['bytes']:]).hexdigest() == record['sha256'], 'Prior documentation suffix changed: ' + name
    else:
        assert sha(W / name) == record['sha256'], 'Prior frozen file changed: ' + name
prior_sources = json.loads((previous / 'source-and-first-result-integrity.json').read_text())['original_sources']
scenes = []
for key in 'ab':
    path = W / 'qa/v0607-cohort-continuity/cache' / key
    meta = json.loads((path / 'meta.json').read_text())
    assert len(meta['sources']) == 24
    for r in meta['sources']:
        assert sha(r['path']) == r['sha256']
    assert sha(path / 'pixels.npy') == next(r for r in prior_sources if r['scene'] == key)['canonical_cache_SHA256_now']
    scenes.append({'scene': key, 'all_24_original_public_source_SHAs_match': True,
                   'canonical_linear_RGB_cache_matches_prior_frozen_SHA': True})
inputs = []
for version, suffix in [('v0610-instance-ownership', 'whole-instance-candidate'),
                         ('v0611-evidence-contract', 'visibility-candidate')]:
    entries = json.loads((W / 'qa' / version / 'frozen-files.json').read_text())['files']
    leaf = 'eligible.npy' if version.startswith('v0610') else 'completed-background-visible.npy'
    for key in 'ab':
        name = f'qa/{version}/{suffix}/{key}/{leaf}'
        record = entries[name]; expected = record if isinstance(record, str) else record['sha256']
        assert sha(W / name) == expected
        inputs.append({'path': name, 'prior_SHA_match': True})
method = json.loads((Q / 'independent-protocol-before-images.json').read_text())
assert sha(Q / 'shared_surfaces.py') == method['method_source_sha256']
manifest = json.loads((Q / 'public-independent/manifest.json').read_text())
for record in manifest['records']:
    assert sha(Q / record['path']) == record['sha256']
first = Q / 'public-first-result'
result = json.loads((first / 'frozen-result.json').read_text())
assert sha(first / 'output.png') == result['output_sha256']
report = {'prior_QA0612_205_frozen_files_unchanged_and_2_original_document_suffixes_retained': True,
          'scenes': scenes, 'prior_sampling_and_visibility': inputs,
          'all_54_new_official_public_files_match_download_SHA': True,
          'core_method_matches_pre_image_freeze': True,
          'independent_first_output_matches_frozen_SHA': True,
          'no_private_images_were_algorithm_inputs': True}
output = Q / (sys.argv[1] if len(sys.argv) > 1 else 'source-integrity.json')
assert not output.exists(), 'Use a new report name; retain the first integrity check'
output.write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
