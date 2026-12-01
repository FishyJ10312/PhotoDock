"""New causal counterexamples, not reruns of the old general green suite."""
from pathlib import Path
import sys,json,hashlib
import cv2,numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path.insert(0,str(W/'qa/v0616-visible-background-surfaces'))
from photometric_observations import _inside,_distance
from native_visible_patch import measure
cv2.setNumThreads(1);rng=np.random.default_rng(62301)
image=rng.integers(70,180,(96,128),dtype=np.uint8);visible=np.ones(image.shape,bool);visible[:,:44]=False
points=np.float32([[52,40],[52,56]]);old=_inside(points,_distance(visible));assert not old.any()
q,v,r=measure(image,image,points,points,visible,visible)
assert v.all() and np.max(np.linalg.norm(q-points,axis=1))<.01 and np.max(r['heldout_center_error_codes'])<.1
rows=[{'case':'full15px_texture_observable_inside_old12px_padding','old_accepted':int(old.sum()),'new_measured':int(v.sum())}]
# Native point movement is measured; gain/offset do not force it to the pose.
points=np.float32([[45,35],[80,35],[45,60],[80,60]])
transformed=cv2.warpAffine(image,np.float32([[1,0,.25],[0,1,-.125]]),(128,96));transformed=np.rint(transformed*.7+11).astype(np.uint8)
q,v,r=measure(image,transformed,points,points,np.ones_like(visible),np.ones_like(visible));error=np.linalg.norm(q-(points+np.float32([.25,-.125])),axis=1)
assert v.all() and error.max()<.15 and np.max(r['heldout_center_error_codes'])<=2
rows.append({'case':'native_subpixel_translation_plus_gain_offset','measured':int(v.sum()),'maximum_position_error':float(error.max()),'max_center_error_codes':float(r['heldout_center_error_codes'].max())})
# Fitting visible surrounding ground must not certify an opaque centre pixel.
changed=image.copy();changed[46:49,62:65]=250;center=np.float32([[63,47]])
q,v,r=measure(image,changed,center,center,np.ones_like(visible),np.ones_like(visible));assert r['heldout_center_error_codes'][0]>2
rows.append({'case':'surrounding_background_cannot_prove_opaque_center','center_error_codes':float(r['heldout_center_error_codes'][0]),'rejected_by_unchanged2code_center_gate':True})
blocked=np.ones_like(visible);blocked[35:60,40:85]=False;q,v,r=measure(image,image,center,center,np.ones_like(visible),blocked);assert not v.any()
rows.append({'case':'actually_occluded_patch_remains_unknown','measured':int(v.sum())})
p=Q/'native-controls-first.json';assert not p.exists();p.write_text(json.dumps({'rows':rows,'generated_not_real_quality':True,'helper_SHA256':hashlib.sha256((Q/'native_visible_patch.py').read_bytes()).hexdigest()},indent=2)+'\n');print(json.dumps(rows,indent=2))
