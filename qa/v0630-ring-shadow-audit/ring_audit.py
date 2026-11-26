"""QA0630: inside the QA0603 dilation ring, can a rule that does not use the judged frame's RGB separate
RGB-agreeing (positive) from RGB-contradicting (negative) visibility-only pairs?  See CLEAN-CRITERION.md.

Non-RGB features per (gap pixel p, frame i):
  dist_fg     chessboard distance to the QA0626 native foreground footprint of frame i (warped to main)
  cos_shadow  cosine between (p - nearest footprint pixel) and frame i's shadow direction, estimated ONLY from
              QA0613 shadow proposals of other frames j != i (mean unit vector footprint-centroid -> proposal-centroid)
  dist_shadow Euclidean distance to frame i's own QA0613 shadow proposal (pairs inside it are excluded by
              definition of visibility-only, so this is >0)
Descriptive only (uses frame i RGB, never in a rule): luminance change and rg-chromaticity shift vs the mean of
currently eligible frames, in sRGB codes. Diagnosis only; no eligibility changes.
"""
from pathlib import Path
import itertools,json,resource,sys,time
import cv2,numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1];OLD=W/'qa/v0626-visible-background-layers'
A28=W/'qa/v0628-source-exclusion-audit';A29=W/'qa/v0629-visibility-mask-mechanism'
sys.path[:0]=[str(W),str(W/'qa/v0613-shared-surfaces')]
from imaging import warp_exclusion_mask
from conditional_sampler import codes
clock=time.monotonic();plan=json.loads((OLD/'real-observations/frozen-background-observations-before-fit.json').read_text())
BIT_VIS=4;out={'scenes':{}}
def rule_search(F,names,label,fit,hold):
 """Axis-aligned thresholds on <=2 features, directions both ways; maximise fit recall s.t. fit precision>=.95."""
 qs=np.linspace(0,1,21);best=None
 cands=[]
 for k in range(F.shape[1]):
  for t in np.unique(np.quantile(F[fit,k],qs)):
   for sgn in (1,-1):cands.append(((k,t,sgn),))
 single=list(cands)
 for a,b in itertools.combinations(range(len(single)),2):
  if single[a][0][0]!=single[b][0][0]:cands.append(single[a]+single[b])
 def predict(rule,idx):
  m=np.ones(idx.sum(),bool)
  for k,t,sgn in rule:m&=(F[idx,k]>=t) if sgn>0 else (F[idx,k]<=t)
  return m
 def pr(rule,idx):
  m=predict(rule,idx);y=label[idx];tp=int((m&y).sum());p=int(m.sum())
  return (tp/p if p else 0.),(tp/max(int(y.sum()),1)),p
 for rule in cands:
  prec,rec,n=pr(rule,fit)
  if prec>=.95 and n>0 and (best is None or rec>best[1]):best=(rule,rec,prec)
 # Also the best-precision rule at recall>=.5 on fit, to show the frontier.
 frontier=None
 for rule in cands:
  prec,rec,n=pr(rule,fit)
  if rec>=.5 and (frontier is None or prec>frontier[2]):frontier=(rule,rec,prec)
 def describe(r):
  if r is None:return None
  rule=r[0];hp,hr,hn=pr(rule,hold)
  return {'rule':[{'feature':names[k],'op':'>=' if s>0 else '<=','threshold':float(t)} for k,t,s in rule],
          'fit_precision':r[2],'fit_recall':r[1],'holdout_precision':hp,'holdout_recall':hr,'holdout_admitted_pairs':hn}
 return {'best_recall_at_fit_precision_95':describe(best),'best_precision_at_fit_recall_50':describe(frontier)}
for key,radius in (('a',31),('b',15)):
 t0=time.monotonic();s=plan['scenes'][key];x,y,r,b=s['box']
 z=np.load(A28/key/'gap-exclusion-bits.npz');gy,gx,bits,eligible=z['gy'],z['gx'],z['bits'],z['eligible'];G=len(gy)
 ev=np.load(A28/key/'rgb-evidence.npz');pos_all,neg_all=ev['rgb_false_positive_evidence'],ev['disagree_with_eligible']
 terms=np.load(A29/f'{key}-mechanism-terms.npz')['terms']
 sem=np.load(W/'qa/v0609-surface-consensus/semantic-motion'/key/'semantic.npy',mmap_mode='r');shadow=np.load(s['unknown_shadow_path'],mmap_mode='r')
 cached=np.load(W/'qa/v0607-cohort-continuity/cache'/key/'pixels.npy',mmap_mode='r')
 h,w=b-y,r-x;fgs=[];cent=[];shc=[]
 for i in range(24):
  with np.load(s['rows'][i]['native_exclusions']) as e:fg=e['foreground']
  m=warp_exclusion_mask(fg,s['rows'][i]['base_source_to_main'],fg.shape)[y:b,x:r];fgs.append(m)
  yy,xx=np.nonzero(m);cent.append((xx.mean(),yy.mean()) if len(xx) else None)
  sy,sx=np.nonzero(np.asarray(shadow[i]));shc.append((sx.mean(),sy.mean()) if len(sx) else None)
 vec=[None if (cent[j] is None or shc[j] is None) else np.subtract(shc[j],cent[j]) for j in range(24)]
 unit=[None if v is None or np.linalg.norm(v)==0 else v/np.linalg.norm(v) for v in vec]
 dist_sem=np.full((24,G),np.inf,np.float32);dist_fg=np.full((24,G),np.inf,np.float32);cosd=np.full((24,G),np.nan,np.float32);dist_sh=np.full((24,G),np.inf,np.float32)
 shadow_dir={}
 for i in range(24):
  dist_sem[i]=cv2.distanceTransform(np.asarray(sem[i]).astype(np.uint8),cv2.DIST_C,3)[gy,gx]
  m=fgs[i]
  if m.any():
   d,lab=cv2.distanceTransformWithLabels((~m).astype(np.uint8),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
   zy,zx=np.nonzero(m);idx=lab[gy,gx]-1  # DIST_LABEL_PIXEL: label k = k-th footprint pixel in row-major order
   assert lab.max()==len(zy)
   nearest=np.column_stack([zx[idx],zy[idx]]).astype(np.float32)
   dist_fg[i]=cv2.distanceTransform((~m).astype(np.uint8),cv2.DIST_C,3)[gy,gx]
   others=[unit[j] for j in range(24) if j!=i and unit[j] is not None]
   if others:
    dvec=np.mean(others,0);dvec=dvec/np.linalg.norm(dvec);shadow_dir[i]=dvec.tolist()
    rel=np.column_stack([gx,gy]).astype(np.float32)-nearest;nr=np.linalg.norm(rel,axis=1)
    cosd[i]=np.where(nr>0,(rel@dvec)/np.maximum(nr,1e-6),0)
  sm=np.asarray(shadow[i])
  if sm.any():dist_sh[i]=cv2.distanceTransform((~sm).astype(np.uint8),cv2.DIST_L2,5)[gy,gx]
 sole=bits==BIT_VIS;ring=sole&terms[1]&(dist_sem<=radius+1)
 pos=ring&pos_all;neg=ring&neg_all;scored=pos|neg
 # Descriptive RGB (never used in rules).
 c=codes(np.nan_to_num(np.stack([np.asarray(cached[i])[gy,gx] for i in range(24)])))
 lum=c@np.array([.2126,.7152,.0722],np.float32);n_el=np.maximum(eligible.sum(0),1)
 lum_el=(lum*eligible).sum(0)/n_el;chroma=c[...,:2]/np.maximum(c.sum(-1,keepdims=True),1e-3)
 chroma_el=(chroma*eligible[...,None]).sum(0)/n_el[:,None]
 dl=lum-lum_el[None];dc=np.linalg.norm(chroma-chroma_el[None],axis=-1)
 def desc(sel):
  if not sel.any():return None
  q=lambda v:np.quantile(v[sel][np.isfinite(v[sel])],[.1,.5,.9]).round(3).tolist() if np.isfinite(v[sel]).any() else None
  return {'pairs':int(sel.sum()),'dist_fg_q10_50_90':q(dist_fg),'cos_shadow_q10_50_90':q(cosd),'dist_shadow_q10_50_90':q(dist_sh),
   'fraction_toward_shadow_dir_cos_gt_0.5':float((cosd[sel]>.5).mean()),'fraction_within_8px_of_own_shadow_proposal':float((dist_sh[sel]<=8).mean()),
   'luminance_change_codes_q10_50_90':q(dl),'fraction_darker_by_more_than_2':float((dl[sel]<-2).mean()),'fraction_brighter_by_more_than_2':float((dl[sel]>2).mean()),
   'rg_chromaticity_shift_q10_50_90':q(dc)}
 # Rule search on 64px checkerboard fit half, evaluated on holdout half.
 cell=(((gx+x)//64+(gy+y)//64)%2==0)[None].repeat(24,0)
 fi,fj=np.nonzero(scored);F=np.column_stack([dist_fg[fi,fj],np.nan_to_num(cosd[fi,fj],nan=0.),np.minimum(dist_sh[fi,fj],1e4)])
 label=pos[fi,fj];fit=cell[fi,fj];hold=~fit
 search=rule_search(F,['dist_fg','cos_shadow','dist_shadow'],label,fit,hold) if scored.sum()>=20 and label[fit].any() else None
 base_rate={'fit_positive_fraction':float(label[fit].mean()) if fit.any() else None,'holdout_positive_fraction':float(label[hold].mean()) if hold.any() else None}
 out['scenes'][key]={'ring_radius_px':radius,'ring_visibility_only_semantic_pairs':int(ring.sum()),'positive_agree':int(pos.sum()),'negative_contradict':int(neg.sum()),
  'unlabelled':int((ring&~scored).sum()),'positive':desc(pos),'negative':desc(neg),'shadow_direction_from_other_frames':shadow_dir,
  'base_rate':base_rate,'rule_search':search,'seconds':time.monotonic()-t0}
 print(key,json.dumps({k:out['scenes'][key][k] for k in ('ring_visibility_only_semantic_pairs','positive_agree','negative_contradict','base_rate','rule_search')}),flush=True)
 print(key,'POS',json.dumps(out['scenes'][key]['positive']),flush=True);print(key,'NEG',json.dumps(out['scenes'][key]['negative']),flush=True)
p=Q/'ring-audit.json';assert not p.exists()
p.write_text(json.dumps({**out,'criterion_file_SHA256':__import__('hashlib').sha256((Q/'CLEAN-CRITERION.md').read_bytes()).hexdigest(),
 'diagnosis_only':True,'seconds':time.monotonic()-clock,'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576},indent=2)+'\n')
