from pathlib import Path
import json,sys,time,resource,collections
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(W),str(Q)]
import cv2,numpy as np
from PIL import Image
from imaging import warp_exclusion_mask,encode
from brush_mask import rasterize_frame
from dual_scale_regions import qualify
from background_visibility_completion import complete
cv2.setNumThreads(1);key=sys.argv[1];C=W/'qa/v0607-cohort-continuity';O=W/'qa/v0608-region-cohorts';T=W/'qa/v0610-instance-ownership'
dest=Q/'visibility-candidate'/key;dest.mkdir(parents=True,exist_ok=False);start=time.monotonic()
meta=json.loads((C/'cache'/key/'meta.json').read_text());x,y,r,b=meta['box']
old=np.load(T/'whole-instance-candidate'/key/'eligible.npy',mmap_mode='r');initial=np.load(O/'plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r')
constraints=np.load(Q/'generic-parity'/key/'inputs/protected.npy',mmap_mode='r')
votes=np.load(T/'ownership'/key/'votes.npy',mmap_mode='r');witness=np.load(W/'qa/v0609-surface-consensus/novelty'/key/'witness.npy',mmap_mode='r')
semantic=np.array(np.load(W/'qa/v0609-surface-consensus/semantic-motion'/key/'semantic.npy',mmap_mode='r'))
params=json.loads((W/'qa/v0530-public-track'/key/'manual-corrected-request.json').read_text());observations=[]
for i in range(24):
    a=np.array(Image.open(W/'qa/v0604-temporal-completion/reobserved'/key/f'{i:02d}.png'))>0
    c=np.array(Image.open(Q/'context-observation'/key/f'{i:02d}.png'))>0
    a=rasterize_frame(params['remove_brush'],params['ids'][i],a.shape,base=a)
    c=rasterize_frame(params['remove_brush'],params['ids'][i],c.shape,base=c)
    matrix=meta['recipe']['transforms'][i];matrix=None if matrix is None else np.asarray(matrix)
    first=warp_exclusion_mask(a,matrix,a.shape)[y:b,x:r];second=warp_exclusion_mask(c,matrix,c.shape)[y:b,x:r]
    observations.append((first,second));semantic[i]|=first|second
rgb=np.load(O/'plans-local'/key/'rgb.npy',mmap_mode='r')
original_clear=witness&~semantic
completed,visibility_report=complete(rgb,original_clear,semantic|~initial)
np.save(dest/'completed-background-visible.npy',completed)
(dest/'visibility-report.json').write_text(json.dumps(visibility_report,indent=2)+'\n')
after=np.array(old);reports=[];available=old.sum(0,dtype=np.int16)
for i,(a,c) in enumerate(observations):
    views=completed.copy();views[i]=False
    core=(votes[i]>=2)&~initial[i]
    proposal,report=qualify(a,c,core,constraints[i],views,np.ones_like(a))
    # Sequential preservation of the original three-real-source floor.
    for rec in report:
        if not rec['accepted']:continue
        xx,yy,rr,bb=rec['box'];box=(slice(yy,bb),slice(xx,rr))
        delta=proposal[box]&after[(i,)+box]
        if ((available[box]-delta)<np.minimum(available[box],3))[delta].any():
            proposal[box]=False;rec.update(accepted=False,reason='original_real_source_floor')
    delta=proposal&after[i];after[i]&=~proposal;available-=delta
    reports.append({'index':i,'components':report,'new_denied':int(delta.sum())});print(key,i,int(delta.sum()),flush=True)
np.save(dest/'eligible.npy',after);np.save(dest/'extra.npy',initial&~after)
pixels=np.load(C/'cache'/key/'pixels.npy',mmap_mode='r');acc=np.zeros(pixels.shape[1:],np.float32)
for i in range(24):acc+=np.where(after[i,...,None],pixels[i],0)
im=np.array(Image.open(T/'composed-whole'/key/'output.png'));im[y:b,x:r]=encode(acc/np.maximum(after.sum(0,dtype=np.int16),1)[...,None]);Image.fromarray(im).save(dest/'replay-only-preview.png')
result={'scene':key,'newly_denied':int((old&~after).sum()),'same_core_bg_markers_and_manual_constraints':True,
    'proposal_identity_uses_two_correlated_model_scales_not_independent_truth':True,
    'complete_shadow_not_validated':True,'rgb_blur_or_feather':False,'frames':reports,
    'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(key,'done',result['newly_denied'],flush=True)
