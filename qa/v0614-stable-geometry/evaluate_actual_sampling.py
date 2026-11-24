"""All real B scopes and every internal/external joint; no partial adoption."""
from pathlib import Path
import argparse, collections, hashlib, json, resource, sys, time
Q = Path(__file__).resolve().parent; W = Q.parents[1]; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(OLD), str(W)]
import numpy as np
from PIL import Image
from shared_surfaces import colour_mean
from conditional_sampler import joint_gate
from imaging import encode
from verified_inputs import verify_scene, verify_file
from completion_contract import validate_complete_transport
clock = time.monotonic(); key = 'b'; selection = Q / 'exact-selection' / key
parser = argparse.ArgumentParser(); parser.add_argument('--transport', type=Path, default=Q / 'verified-transport/b')
parser.add_argument('--output', type=Path, default=Q / 'verified-sampling')
args = parser.parse_args(); dest = args.output.resolve(); transport = args.transport.resolve()
assert dest.is_relative_to(Q) and transport.is_relative_to(Q) and not dest.exists()
dest.mkdir(parents=True)
input_before = verify_scene(key, compiled=True)
complete = json.loads((transport / 'result.json').read_text())
payloads = validate_complete_transport(complete, key, input_before['fingerprint'])
for name, expected in payloads.items():
    verify_file(transport / name, expected)
pixels = np.load(transport / 'pixels.npy', mmap_mode='r')
allowed = np.load(transport / 'eligible.npy'); required = np.load(transport / 'required.npy')
support = np.load(selection / 'support.npy', mmap_mode='r'); domain = np.load(selection / 'domain.npy'); halo = np.load(selection / 'halo.npy')
groups = json.loads((selection / 'result.json').read_text())['shared_groups']
donors = np.zeros_like(allowed); group_reports = []
for group in groups:
    indices = group['sources']; planes = group['planes']; region = halo.copy()
    for i, plane in zip(indices, planes):
        region &= support[i] == plane
    actual = region.copy()
    for i in indices:
        actual &= allowed[i]
    for i in indices:
        donors[i] |= actual
    group_reports.append(dict(group, actual_existing_background_RGB_pixels=int((actual & domain).sum())))
count = donors.sum(0, dtype=np.int16)
prior_pixels = np.load(W / 'qa/v0607-cohort-continuity/cache' / key / 'pixels.npy', mmap_mode='r')
prior_eligible = np.load(W / 'qa/v0610-instance-ownership/whole-instance-candidate' / key / 'eligible.npy', mmap_mode='r')
prior_sha = hashlib.sha256(prior_eligible.tobytes()).hexdigest()
prior_count = prior_eligible.sum(0, dtype=np.int16)
baseline = np.zeros(pixels.shape[1:], np.float32)
for i in range(24):
    baseline += np.where(prior_eligible[i, ..., None], prior_pixels[i], 0)
baseline /= np.maximum(prior_count, 1)[..., None]
meta = json.loads((W / 'qa/v0607-cohort-continuity/cache' / key / 'meta.json').read_text())
x, y, r, b = meta['box']; original_export = np.array(Image.open(W / 'qa/v0610-instance-ownership/composed-whole' / key / 'output.png'))[y:b, x:r]
assert np.array_equal(encode(baseline), original_export), 'Baseline must reproduce the actual frozen export, not a PNG-derived stand-in'
acc = np.zeros_like(baseline)
for i in range(24):
    acc += np.where(donors[i, ..., None], pixels[i], 0)
diagnostic = baseline.copy(); enough = (count >= 3) & domain
diagnostic[enough] = (acc / np.maximum(count, 1)[..., None])[enough]
# This diagnostic intentionally remains invalid where evidence is missing.
# The whole-domain gate must count every gap, never hide it in a denominator.
whole_colour = colour_mean(pixels, donors, domain, baseline, required=required)
whole_joint = joint_gate(pixels, donors, domain, diagnostic)
accepted = bool(whole_colour['accepted'] and whole_joint['accepted'])
final = whole_colour['output'] if accepted else baseline.copy()
scope_rows = json.loads((selection / 'whole-scopes.json').read_text()); scopes = []
for index, row in enumerate(scope_rows):
    mask = np.load(selection / f'scope-{index:02d}.npy')
    colour = colour_mean(pixels, donors, mask, baseline, required=required)
    case = baseline.copy(); case[mask & enough] = diagnostic[mask & enough]
    joint = joint_gate(pixels, donors, mask, case)
    scopes.append(dict(row, colour_accepted=colour['accepted'], colour_reason=colour['reason'],
                       actual_three_colour_pixels=int((enough & mask).sum()),
                       required_source_unavailable_pixels=int((required & mask & ~donors).sum()),
                       joint=joint, accepted=bool(colour['accepted'] and joint['accepted'])))
input_after = verify_scene(key, compiled=True)
assert input_before == input_after, 'Frozen inputs changed before final candidate decision'
(dest / 'input-contract-before.json').write_text(json.dumps(input_before, indent=2) + '\n')
(dest / 'input-contract-after.json').write_text(json.dumps(input_after, indent=2) + '\n')
np.save(dest / 'actual-donors.npy', donors); np.save(dest / 'actual-source-count.npy', count)
np.save(dest / 'diagnostic-partial-linear.npy', diagnostic); np.save(dest / 'final-linear.npy', final)
Image.fromarray(encode(baseline)).save(dest / 'before.png')
Image.fromarray(encode(diagnostic)).save(dest / 'diagnostic-partial-rejected.png')
Image.fromarray(encode(final)).save(dest / 'final-keeps-prior.png')
np.save(dest / 'b21-contribution.npy', donors[21] & domain)
assert hashlib.sha256(prior_eligible.tobytes()).hexdigest() == prior_sha
report = {'scene': key, 'all_original_scopes': len(scopes),
          'input_contract_before_after_equal': True, 'input_contract_fingerprint': input_before['fingerprint'],
          'whole_scope_colour_and_joint_passes': sum(r['accepted'] for r in scopes),
          'accepted': accepted, 'whole_colour_reason': whole_colour['reason'], 'whole_joint': whole_joint,
          'original_domain_pixels': int(domain.sum()), 'actual_three_colour_domain_pixels': int(enough.sum()),
          'pixels_missing_three_actual_sources': int((domain & ~enough).sum()),
          'B21_actual_contributing_pixels_in_domain': int((donors[21] & domain).sum()),
          'B21_partial_diagnostic_contribution_not_a_whole_adoptable_removal': True,
          'existing_background_proposals_not_independent_no_shadow_truth': True,
          'joint_maximum_not_a_valid_quality_estimate_when_missing_edges': whole_joint['missing_three_view_edges'] > 0,
          'final_RGB_bit_exact_prior_actual_export': bool(np.array_equal(encode(final), original_export)),
          'final_sampling_unchanged_prior_when_whole_rejected': not accepted,
          'blur_feather_generated_or_colour_adjusted_RGB': False,
          'source_classification_unchanged': True, 'groups': group_reports, 'scopes': scopes,
          'seconds': time.monotonic() - clock, 'peak_MiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576}
(dest / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({k: v for k, v in report.items() if k not in ['groups', 'scopes']}, indent=2))
if not accepted:
    sys.exit(2)
