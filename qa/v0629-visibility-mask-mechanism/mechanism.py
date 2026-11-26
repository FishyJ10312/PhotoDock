"""QA0629 step 1: how QA0611 'completed-background-visible' excludes frames at the QA0628 gap pixels.

QA0611 run_visibility_plan.py / background_visibility_completion.complete():
  completed[i] = original_clear[i] | added[i]
  original_clear[i] = witness[i] (QA0609 novelty) & ~semantic[i]
  semantic[i]       = QA0609 semantic-motion[i] | warp(reobserved_i + brush) | warp(context-observation_i + brush)
  added[i] = ~original_clear[i] & ~occupied[i] & observable[i] & votes[i] >= 3
  occupied[i]       = semantic[i] | ~initial[i]  (QA0608 plans-coverage-pinned eligible)
  observable[i]     = min eigenvalue of 5x5 box-filtered Sobel structure tensor (scale 1/8) >= 1.0
  votes[i]          = #j!=i with trusted[j] (3x3 erosion of original_clear[j]) and a 3x3 patch where
                      max |rgb_i - rgb_j| <= 3 codes
This script recomputes completed exactly (asserted against the frozen file) and, for every visibility-only
excluded (gap pixel, frame) pair from QA0628, records which of these terms failed. Read-only diagnosis.
"""
from pathlib import Path
import hashlib,json,resource,sys,time
import cv2,numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1];V=W/'qa/v0611-evidence-contract';A28=W/'qa/v0628-source-exclusion-audit'
sys.path[:0]=[str(W),str(V)]
from imaging import warp_exclusion_mask
from brush_mask import rasterize_frame
from background_visibility_completion import complete
cv2.setNumThreads(1);clock=time.monotonic()
def sha(p):
 with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def save(path,value):
 path=Path(path);assert not path.exists(),path;path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
C=W/'qa/v0607-cohort-continuity';O=W/'qa/v0608-region-cohorts';BIT_VIS=1<<2
TERMS=['witness_absent','semantic_motion','reobserved_mask','context_mask','initial_coverage_absent','low_texture','votes_below_3']
out={'terms':TERMS,'scenes':{}}
for key in 'ab':
 t0=time.monotonic();meta=json.loads((C/'cache'/key/'meta.json').read_text());x,y,r,b=meta['box']
 initial=np.load(O/'plans-coverage-pinned'/key/'eligible.npy');witness=np.load(W/'qa/v0609-surface-consensus/novelty'/key/'witness.npy')
 semantic_motion=np.array(np.load(W/'qa/v0609-surface-consensus/semantic-motion'/key/'semantic.npy'))
 params=json.loads((W/'qa/v0530-public-track'/key/'manual-corrected-request.json').read_text())
 first=np.zeros_like(semantic_motion);second=np.zeros_like(semantic_motion)
 for i in range(24):
  a=np.array(Image.open(W/'qa/v0604-temporal-completion/reobserved'/key/f'{i:02d}.png'))>0
  c=np.array(Image.open(V/'context-observation'/key/f'{i:02d}.png'))>0
  a=rasterize_frame(params['remove_brush'],params['ids'][i],a.shape,base=a);c=rasterize_frame(params['remove_brush'],params['ids'][i],c.shape,base=c)
  m=meta['recipe']['transforms'][i];m=None if m is None else np.asarray(m)
  first[i]=warp_exclusion_mask(a,m,a.shape)[y:b,x:r];second[i]=warp_exclusion_mask(c,m,c.shape)[y:b,x:r]
 semantic=semantic_motion|first|second
 rgb=np.load(O/'plans-local'/key/'rgb.npy')
 original_clear=witness&~semantic
 completed,_=complete(rgb,original_clear,semantic|~initial)
 frozen=np.load(V/'visibility-candidate'/key/'completed-background-visible.npy')
 reproduced=bool(np.array_equal(completed,frozen))
 if not reproduced:
  save(Q/f'mechanism-replay-FAILED-{key}.json',{'differing':int((completed!=frozen).sum())});raise SystemExit('QA0611 mask not reproduced exactly')
 # Per-term evaluation, mirroring complete() exactly.
 n,h,w=original_clear.shape;kernel=np.ones((3,3),np.uint8)
 trusted=np.stack([cv2.erode(v.astype(np.uint8),kernel,borderType=cv2.BORDER_CONSTANT,borderValue=0)>0 for v in original_clear])
 z=np.load(A28/key/'gap-exclusion-bits.npz');gy,gx,bits=z['gy'],z['gx'],z['bits'];G=len(gy)
 ev=np.load(A28/key/'rgb-evidence.npz')['rgb_false_positive_evidence'];eligible=z['eligible'];n_el=eligible.sum(0)
 terms=np.zeros((len(TERMS),24,G),bool);eig=np.zeros((24,G),np.float32);vote=np.zeros((24,G),np.uint8)
 for i in range(n):
  gray=cv2.cvtColor(rgb[i],cv2.COLOR_RGB2GRAY).astype(np.float32)
  sx=cv2.Sobel(gray,cv2.CV_32F,1,0,ksize=3,scale=1/8);sy=cv2.Sobel(gray,cv2.CV_32F,0,1,ksize=3,scale=1/8)
  xx=cv2.boxFilter(sx*sx,-1,(5,5));yy=cv2.boxFilter(sy*sy,-1,(5,5));xy=cv2.boxFilter(sx*sy,-1,(5,5))
  e=(xx+yy-np.sqrt((xx-yy)**2+4*xy*xy))*.5;eig[i]=e[gy,gx]
  v=np.zeros((h,w),np.uint8)
  for j in range(n):
   if j==i:continue
   d=np.max(np.abs(rgb[i].astype(np.int16)-rgb[j].astype(np.int16)),-1)
   v+=trusted[j]&(cv2.erode((d<=3).astype(np.uint8),kernel,borderType=cv2.BORDER_CONSTANT,borderValue=0)>0)
  vote[i]=v[gy,gx]
  terms[0,i]=~witness[i][gy,gx];terms[1,i]=semantic_motion[i][gy,gx];terms[2,i]=first[i][gy,gx];terms[3,i]=second[i][gy,gx]
  terms[4,i]=~initial[i][gy,gx];terms[5,i]=eig[i]<1.;terms[6,i]=vote[i]<3
  assert np.array_equal(completed[i][gy,gx],(~(terms[0,i]|terms[1,i]|terms[2,i]|terms[3,i]))|(~(terms[1,i]|terms[2,i]|terms[3,i]|terms[4,i])&~terms[5,i]&~terms[6,i]))
 sole=bits==BIT_VIS;green_pairs=sole&ev
 green_pixels=(n_el+green_pairs.sum(0))>=3
 def tally(sel):
  rows={t:int((terms[k]&sel).sum()) for k,t in enumerate(TERMS)}
  # Which completion path blocked: original path (witness/semantic) and added path (occupied/texture/votes).
  added_blockers={}
  for k in (1,2,3,4,5,6):added_blockers[TERMS[k]]=int((sel&terms[k]).sum())
  only={TERMS[k]:int((sel&terms[k]&~np.any(np.delete(terms[1:],k-1,0),0)).sum()) for k in (1,2,3,4,5,6)}
  combos={}
  for code,cnt in zip(*np.unique(np.packbits(terms[:,sel].T.astype(np.uint8),axis=1,bitorder='little')[:,0],return_counts=True)):
   combos['+'.join(TERMS[k] for k in range(len(TERMS)) if code>>k&1) or 'none']=int(cnt)
  return {'pairs':int(sel.sum()),'term_counts':rows,'added_path_sole_blocker':only,'term_combinations':dict(sorted(combos.items(),key=lambda kv:-kv[1]))}
 res={'mask_reproduced_exactly':reproduced,'gap_pixels':G,'green_pixels':int(green_pixels.sum()),
  'visibility_only_pairs':tally(sole),'green_pairs_rgb_evidence':tally(green_pairs),
  'green_pairs_eigen_quantiles':np.quantile(eig[green_pairs],[0,.1,.5,.9,1]).round(3).tolist() if green_pairs.any() else None,
  'green_pairs_votes_histogram':{str(k):int((vote[green_pairs]==k).sum()) for k in range(0,24) if (vote[green_pairs]==k).any()},
  'parameters':{'texture_min_eigen':1.0,'structure_window':'5x5 box','sobel':'3x3, scale 1/8','trusted_erosion':'3x3',
                'patch_erosion':'3x3','patch_max_code_difference':3,'votes_required':3},
  'inputs':{'witness':str(W/'qa/v0609-surface-consensus/novelty'/key/'witness.npy'),'semantic_motion':str(W/'qa/v0609-surface-consensus/semantic-motion'/key/'semantic.npy'),
            'initial':str(O/'plans-coverage-pinned'/key/'eligible.npy'),'rgb':str(O/'plans-local'/key/'rgb.npy'),'frozen_completed_SHA256':sha(V/'visibility-candidate'/key/'completed-background-visible.npy')},
  'seconds':time.monotonic()-t0}
 np.savez_compressed(Q/f'{key}-mechanism-terms.npz',terms=terms,eigen=eig,votes=vote,green_pairs=green_pairs,green_pixels=green_pixels)
 out['scenes'][key]=res;print(key,json.dumps({k:res[k] for k in ('mask_reproduced_exactly','gap_pixels','green_pixels','green_pairs_rgb_evidence','green_pairs_eigen_quantiles')},ensure_ascii=False),flush=True)
save(Q/'mechanism.json',{**out,'diagnosis_only':True,'seconds':time.monotonic()-clock,'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576})
