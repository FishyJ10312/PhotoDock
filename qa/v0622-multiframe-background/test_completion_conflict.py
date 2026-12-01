"""Selection intent, thin proposals and measured background contradictions."""
from pathlib import Path
import json,hashlib
import numpy as np
from completion_conflict import complete_with_conflicts
Q=Path(__file__).resolve().parent
base=np.zeros((12,16),bool);base[2:11,4]=True;proposal=base.copy();proposal[3:10,8]=True;static=np.zeros_like(base);static[3:7,8]=True
saved=[a.copy() for a in (base,proposal,static)]
r,report=complete_with_conflicts(base,proposal,static)
assert np.array_equal(r[base],np.ones(base.sum(),bool)) and not r[3:7,8].any() and r[7:10,8].all()
for a,b in zip((base,proposal,static),saved):assert np.array_equal(a,b)
# Even background conflict cannot silently delete a user's existing thin leg.
r,_=complete_with_conflicts(base,np.zeros_like(base),np.ones_like(base));assert np.array_equal(r,base)
# Absence of three extra FG-motion votes is not invented clean-background proof.
r,report=complete_with_conflicts(base,proposal,np.zeros_like(base));assert np.array_equal(r,proposal) and report['confirmation_required']
keep=np.zeros_like(base);keep[:,8]=True;r,_=complete_with_conflicts(base,proposal,np.zeros_like(base),keep);assert np.array_equal(r,base)
try:complete_with_conflicts(base,proposal,static.astype(np.uint8));raise AssertionError('bad evidence type accepted')
except ValueError:pass
p=Q/'completion-conflict-controls-first.json';assert not p.exists();p.write_text(json.dumps({'original_thin_mask_kept':True,'measured_static_conflicts_only_veto_new_proposals':True,'unknown_not_auto_clean_RGB':True,'explicit_user_protection_kept':True,'input_arrays_unchanged':True,'malformed_evidence_rejected':True,'generated_not_real_quality':True,'helper_SHA256':hashlib.sha256((Q/'completion_conflict.py').read_bytes()).hexdigest()},indent=2)+'\n');print('All selection/proposal/background-conflict controls passed')
