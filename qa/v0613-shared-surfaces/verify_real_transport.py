"""A preregistered real B21 candidate: one native resampling and both masks."""
from pathlib import Path
import sys,json,hashlib
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(W),str(Q)]
import numpy as np,cv2
from PIL import Image
from imaging import read_rgb,linear,warp_exclusion_mask,encode
from brush_mask import rasterize_frame
from shared_surfaces import warp_source,signature,apply
key='b';index=21;meta=json.loads((W/'qa/v0607-cohort-continuity/cache'/key/'meta.json').read_text());ox,oy,r,b=meta['box']
record=json.loads((Q/'probe'/key/f'{index:02d}-fields.json').read_text());models=[(j,m) for j,m in enumerate(record['fields'].get('models',[])) if m['accepted']]
assert models,'No accepted candidate for the preregistered B21; do not silently swap source'
j,model=models[0];raw=read_rgb(meta['sources'][index]['path'],4000);native=linear(raw);source_sha=hashlib.sha256(Path(meta['sources'][index]['path']).read_bytes()).hexdigest();assert source_sha==meta['sources'][index]['sha256']
old=W/'qa/v0608-region-cohorts/composed-pinned'/key;params=json.loads((old/'request.json').read_text());aid=params['ids'][index];tid=params['remove_brush']['tracking']['id']
p=old/'library/brush-tracks'/tid/(aid+'.mask.png');mask=np.array(Image.open(p))>0;mask=rasterize_frame(params['remove_brush'],aid,raw.shape,base=mask)
keep=~rasterize_frame(params['remove_brush'],aid,raw.shape,base=np.ones(raw.shape[:2],bool))
base=meta['recipe']['transforms'][index];delta=np.asarray(model['matrix'],float);base=None if base is None else np.asarray(base,float)
before,bmask,bkeep,bvalid,oldmatrix=warp_source(native,mask,keep,base,np.eye(3),raw.shape[:2],(ox,oy))
old_cached=np.load(W/'qa/v0607-cohort-continuity/cache'/key/'pixels.npy',mmap_mode='r')
assert np.array_equal(before[oy:b,ox:r],old_cached[index]),'Identity residual must reproduce old actual RGB exactly before any new geometry'
binding=signature(aid,source_sha,params['ids'][0],oldmatrix,delta,hashlib.sha256(mask.tobytes()).hexdigest())
dest=Q/'native-transport'/binding;dest.mkdir(parents=True,exist_ok=False)
after,amask,akeep,avalid,combined=warp_source(native,mask,keep,base,delta,raw.shape[:2],(ox,oy))
expected=warp_exclusion_mask(mask,combined,raw.shape)
assert np.array_equal(amask,expected) and np.array_equal(akeep,warp_exclusion_mask(keep,combined,raw.shape))
np.save(dest/'rgb.npy',after[oy:b,ox:r]);np.save(dest/'excluded.npy',amask[oy:b,ox:r]);np.save(dest/'manual-keep.npy',akeep[oy:b,ox:r]);np.save(dest/'valid.npy',avalid[oy:b,ox:r])
Image.fromarray(encode(before[oy:b,ox:r])).save(dest/'before-geometry.png');Image.fromarray(encode(after[oy:b,ox:r])).save(dest/'after-geometry.png')
measured=np.load(Q/'probe'/key/f'{index:02d}-measurements.npz');ids=model['holdout_indices'];a=np.linalg.norm(measured['src'][ids]-measured['ref'][ids],axis=1);c=np.linalg.norm(apply(delta,measured['src'][ids])-measured['ref'][ids],axis=1)
report={'scene':key,'source_index':index,'plane':j,'binding':binding,'identity_residual_RGB_bit_exact_prior_actual_cache':True,
    'RGB_exclusion_and_manual_keep_use_identical_composed_native_matrix':True,'mask_includes_every_positive_interpolation_contribution':True,
    'RGB_resampled_from_original_once_not_from_prior_aligned_cache':True,'base_matrix':oldmatrix.tolist(),'delta_local':delta.tolist(),'composed':combined.tolist(),
    'heldout_points':len(ids),'before_max_px':float(a.max()),'after_max_px':float(c.max()),'before_RMSE':float(np.sqrt((a*a).mean())),
    'after_RMSE':float(np.sqrt((c*c).mean())),'observed_cycle_max_px':model['maximum_roundtrip_px'],
    'output_is_registration_diagnostic_not_a_cleared_photo':True,'unshadowed_RGB_truth_not_available':True,
    'old_geometry_cache_not_overwritten':True,'raw_source_sha256_unchanged':hashlib.sha256(Path(meta['sources'][index]['path']).read_bytes()).hexdigest()==source_sha}
(dest/'report.json').write_text(json.dumps(report,indent=2)+'\n');(Q/'native-transport-index.json').write_text(json.dumps({'path':str(dest),'report':report},indent=2)+'\n');print(json.dumps(report,indent=2))
