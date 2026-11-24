"""Full observer execution catches coordinate API failures, not mask-only mocks."""
from pathlib import Path
import importlib.util,json,hashlib
import cv2,numpy as np
from observe_pairs import observe
Q=Path(__file__).resolve().parent;cv2.setNumThreads(1)
rng=np.random.default_rng(62203);source=rng.integers(40,210,(384,512,3),dtype=np.uint8)
target=cv2.warpAffine(source,np.float32([[1,0,1],[0,1,0]]),(512,384));mask=np.zeros((384,512),bool)
before=hashlib.sha256(source.tobytes()+target.tobytes()).hexdigest()
spec=importlib.util.spec_from_file_location('first_pair_observer',Q/'observe_pairs_first_map_error.py');old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
first_failed=False
try:old.observe(target,source,mask,mask,mask)
except cv2.error as e:
    assert 'remap' in str(e);first_failed=True
assert first_failed,'Exact first map-format defect must reproduce'
rgb,valid,foreground,moving,exposure,report=observe(target,source,mask,mask,mask)
assert valid.sum()>10000 and exposure and not moving.any() and not foreground.any()
assert hashlib.sha256(source.tobytes()+target.tobytes()).hexdigest()==before
out=Q/'pair-observation-regression-first.json';assert not out.exists();out.write_text(json.dumps({'first_map_error_reproduced':True,'fixed_full_observer_measures_static_camera_translation':True,'static_pixels':int(valid.sum()),'RGB_inputs_unchanged':True,'generated_not_real_quality':True,'observer_SHA256':hashlib.sha256((Q/'observe_pairs.py').read_bytes()).hexdigest(),'report':report},indent=2)+'\n')
print('RED reproduced; full original-pair observation GREEN:',int(valid.sum()),'measured static pixels; unchanged thresholds')
