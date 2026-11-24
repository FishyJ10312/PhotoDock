"""Re-run into a new dedicated folder, never overwrite the sealed first run."""
from pathlib import Path
import argparse,json,hashlib,subprocess,sys
Q=Path(__file__).resolve().parent;W=Q.parents[1]
parser=argparse.ArgumentParser()
parser.add_argument('--scene',choices=['a','b'],required=True)
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--require-quality',action='store_true')
args=parser.parse_args();dest=args.output.expanduser().resolve()
if dest.exists() or not dest.is_relative_to(Q.resolve()):raise ValueError('choose a new benchmark folder under QA0612')
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for b in iter(lambda:stream.read(1048576),b''):h.update(b)
    return h.hexdigest()
protocol=json.loads((Q/'known-performance-protocol-before-rerun.json').read_text())
assert sha(Q/'overlap_surfaces_batch.py')==protocol['algorithm_source_sha256']
cache_record=next(r for r in json.loads((Q/'source-and-first-result-integrity.json').read_text())['original_sources'] if r['scene']==args.scene)
assert sha(W/'qa/v0607-cohort-continuity/cache'/args.scene/'pixels.npy')==cache_record['canonical_cache_SHA256_now']
subprocess.run([sys.executable,str(Q/'run_same_scene_batch.py'),args.scene,str(dest)],check=True)
r=json.loads((dest/'result.json').read_text());gate={'passed':False,'scope':'complete subject, cast shadow and original two-code whole-ROI quality',
 'complete_subject_and_shadow_truth_not_passed':True,'sampling_equal_original':r['sampling_byte_equal_QA0610'],
 'quality_gate_never_relaxed':True}
if r['sampling_byte_equal_QA0610']:
    prior=json.loads((W/'qa/v0610-instance-ownership/whole-instance-full-trajectory.json').read_text())
    metric=next(v for v in prior if v['scene']==args.scene)['results'][-1]
    gate.update(original_join_codes=metric['maximum_common_source_step_codes'],original_two_code_gate_passed=metric['original_gate_pass'],
                reused_only_because_frozen_pixels_and_all_sampling_memberships_equal=True)
else:gate['fresh_whole_ROI_and_ground_truth_audit_required']=True
(dest/'quality-gate.json').write_text(json.dumps(gate,indent=2)+'\n');print(json.dumps(gate),flush=True)
if args.require_quality and not gate['passed']:raise SystemExit(2)
