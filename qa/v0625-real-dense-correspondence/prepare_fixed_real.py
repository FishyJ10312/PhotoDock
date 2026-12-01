"""Freeze real RGB and independent observation identities before dense inference."""
from pathlib import Path
import datetime, hashlib, json, sys
import numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W))
import cv2
from brush_mask import rasterize_frame
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(name,data):
 p=Q/name;assert not p.exists();p.write_text(json.dumps(data,indent=2)+'\n')
def matrix(m):
 a=np.eye(3) if m is None else np.asarray(m,float)
 return np.vstack([a,[0,0,1]]) if a.shape==(2,3) else a
def project(H,p):return cv2.perspectiveTransform(np.asarray(p,np.float64).reshape(1,-1,2),H)[0]

assert (Q/'preservation-before.json').exists()
old=Q.parent/'v0624-independent-correspondence'
checkpoint=old/'weights/raft_large_C_T_V2-1bb1363a.pth'
assert sha(checkpoint)==json.loads((old/'weight-download.json').read_text())['SHA256']
plan={'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
 'purpose':'one fixed native real regression of new dense candidate and independent observation challenge; not a final removal run',
 'known_development_real_video_frames_not_blind_or_RAW_burst':True,
 'pairs_fixed_before_any_dense_predictions':[ ['a',0,1],['a',0,12],['a',0,23],['b',23,0],['b',23,12],['b',23,22] ],
 'composition_reference_remains0_original24frames_order_brush_masks_transforms_scopes_unchanged':True,
 'method':{'checkpoint':str(checkpoint),'checkpoint_SHA256':sha(checkpoint),'torchvision':'0.20.1','tile_side':512,'core_side':256,'updates':12,'seed':62401,'no_resize_or_flow_blending':True,'max_observed_RSS_or_MPS_driver_MiB':3072},
 'fixed_gates':{'independent_observation_px':.5,'actual_cycle_px':.3,'actual_unshadowed_sources':3,'full_join_codes':2},
 'independent_evidence':'frozen prior classical image observations, all original query indices and two directions; not physical geometry GT or proof of no shadow',
 'all_measured_errors_and_missing_comparisons_retained_no_RANSAC_or_tail_removal':True,
 'do_not_fit_or_tune_on_observations_or_expand_source_list_after_results':True,
 'hypotheses':[
  'Native dense features may follow local depth variation missed by the fixed camera model: lower independent observation errors, including high tails.',
  'Dense flow may follow the moving person instead of the revealed background: mapped samples intersect foreground exclusions despite low cycles.',
  'Repeated texture or changing illumination may create mutually consistent wrong flow: low cycles fail independent observations.',
  'Three frames may be available but body-shadow-free support still unproven: do not convert candidate masks into visibility truth.' ],
 'no_training_or_private_RGB_or_camera_NAS_or_runtime_change':True,'scenes':{},'pairs':[]}
for scene in ['a','b']:
 meta_path=W/'qa/v0607-cohort-continuity/cache'/scene/'meta.json'
 meta=json.loads(meta_path.read_text());scene_rows={}
 frames=[0,1,12,23] if scene=='a' else [0,12,22,23]
 request=W/'qa/v0608-region-cohorts/composed-pinned'/scene/'request.json'
 params=json.loads(request.read_text());brush=params['remove_brush']
 for i in frames:
  row=meta['sources'][i];path=Path(row['path']);assert sha(path)==row['sha256']
  shape=Image.open(path).size[::-1];asset=params['ids'][i]
  base=W/'qa/v0608-region-cohorts/composed-pinned'/scene/'library/brush-tracks'/brush['tracking']['id']/(asset+'.mask.png')
  paths=[base,W/'qa/v0604-temporal-completion/reobserved'/scene/f'{i:02d}.png',W/'qa/v0611-evidence-contract/context-observation'/scene/f'{i:02d}.png']
  excluded=np.zeros(shape,bool)
  for p in paths:excluded|=rasterize_frame(brush,asset,shape,base=np.asarray(Image.open(p))>0)
  keep=~rasterize_frame(brush,asset,shape,base=np.ones(shape,bool))
  output=Q/f'{scene}-{i:02d}-exclusion.npz';assert not output.exists()
  np.savez_compressed(output,foreground=excluded,manual_keep=keep)
  scene_rows[str(i)]={'path':str(path),'SHA256':row['sha256'],'size':[shape[1],shape[0]],'base_source_to_main':matrix(meta['recipe']['transforms'][i]).tolist(),
   'exclusion':str(output),'exclusion_SHA256':sha(output),'original_mask_inputs':{str(p):sha(p) for p in paths}}
 plan['scenes'][scene]={'box':meta['box'],'metadata_path':str(meta_path),'metadata_SHA256':sha(meta_path),'request_path':str(request),'request_SHA256':sha(request),'frames':scene_rows}

for scene,ref,src in plan['pairs_fixed_before_any_dense_predictions']:
 rows=plan['scenes'][scene]['frames'];off=np.array(plan['scenes'][scene]['box'][:2]);meta=plan['scenes'][scene]
 inputs=[]
 if scene=='a':
  p=W/'qa/v0613-shared-surfaces/probe/a'/f'{src:02d}-measurements.npz';a=np.load(p);inputs.append(p)
  start=np.concatenate([a['reverse_ref'],a['ref']])+off;end=np.concatenate([a['reverse_src'],a['src']])+off
  ids=np.tile(a['reference_indices'],2);groups=np.repeat([0,1],len(a['src']))
  missing=[];scope='all frozen A source observations, two independently measured directions, original ROI origin'
 elif src in [0,22]:
  p=W/'qa/v0616-visible-background-surfaces/real-minimum-converged'/f'ref-23-source-{src:02d}'/'measurements.npz'
  a=np.load(p);inputs.append(p)
  start=np.concatenate([a['reverse_ref'],a['ref']]);end=np.concatenate([a['reverse_src'],a['src']])
  ids=np.tile(a['reference_indices'],2);groups=np.repeat([0,1],len(a['src']))
  missing=[];scope='all frozen B full-frame observations, two directions; prior observations not calibrated geometry GT'
 else:
  p1=W/'qa/v0613-shared-surfaces/probe/b/23-measurements.npz';p2=W/'qa/v0613-shared-surfaces/probe/b/12-measurements.npz'
  a=np.load(p1);b=np.load(p2);inputs.extend([p1,p2])
  ids0,ia,ib=np.intersect1d(a['reference_indices'],b['reference_indices'],return_indices=True)
  start=np.concatenate([a['src'][ia],a['reverse_src'][ia]])+off
  end=np.concatenate([b['src'][ib],b['reverse_src'][ib]])+off
  ids=np.tile(ids0,2);groups=np.repeat([0,1],len(ids0))
  missing=sorted(set(a['reference_indices'].tolist())|set(b['reference_indices'].tolist())-set(ids0.tolist()))
  # Explicitly retain all unmatched IDs; chained observations have extra uncertainty.
  missing=sorted((set(a['reference_indices'].tolist())|set(b['reference_indices'].tolist()))-set(ids0.tolist()))
  scope='common original reference0 anchors chain observations23->0->12; unmatched IDs unknown, not erased'
 start=project(np.linalg.inv(np.array(rows[str(ref)]['base_source_to_main'])),start)
 end=project(np.linalg.inv(np.array(rows[str(src)]['base_source_to_main'])),end)
 p=Q/f'{scene}-{ref:02d}-{src:02d}-independent-observations.npz';assert not p.exists()
 np.savez_compressed(p,start=start,end=end,reference_indices=ids,group=groups)
 plan['pairs'].append({'id':f'{scene}-{ref:02d}-{src:02d}','scene':scene,'reference':ref,'source':src,
  'observation_path':str(p),'observation_SHA256':sha(p),'observation_count':len(start),'scope':scope,
  'unmatched_reference_ids_retained_unknown':missing,'original_observation_inputs':{str(p):sha(p) for p in inputs}})
plan['scopes_and_windows']={}
for name in ['qa/v0610-instance-ownership/whole-instance-candidate-fixed-windows.json','qa/v0624-independent-correspondence/dense-flow-first/frozen-predictions-before-GT.json']:
 p=W/name;plan['scopes_and_windows'][name]=sha(p)
write('fixed-plan-before-inference.json',plan)
print(json.dumps({'pairs':[(p['id'],p['observation_count'],len(p['unmatched_reference_ids_retained_unknown'])) for p in plan['pairs']],
 'original_A_B_frames':{s:len(x['frames']) for s,x in plan['scenes'].items()},'no_model_run_yet':True},indent=2))
