"""All original large connected subjects, not newly chosen successful probes."""
from pathlib import Path
import sys,json,time,resource,hashlib,collections
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(W),str(Q)]
import cv2,numpy as np
from PIL import Image
from brush_mask import rasterize_frame
from imaging import warp_exclusion_mask,encode
from overlap_surfaces_batch import plan,REVISION,BudgetExceeded
cv2.setNumThreads(1);key=sys.argv[1];start=time.monotonic()
dest=Path(sys.argv[2]).expanduser().resolve() if len(sys.argv)>2 else Q/'same-scene-batch'/key
if not dest.resolve().is_relative_to(Q.resolve()):raise ValueError('benchmark output must stay in this QA directory')
dest.mkdir(parents=True,exist_ok=False)
C=W/'qa/v0607-cohort-continuity';T=W/'qa/v0610-instance-ownership';O=W/'qa/v0608-region-cohorts';P=W/'qa/v0611-evidence-contract'
meta=json.loads((C/'cache'/key/'meta.json').read_text());ox,oy,right,bottom=meta['box'];pixels=np.load(C/'cache'/key/'pixels.npy',mmap_mode='r')
old=np.load(T/'whole-instance-candidate'/key/'eligible.npy',mmap_mode='r');visible=np.asarray(np.load(P/'visibility-candidate'/key/'completed-background-visible.npy',mmap_mode='r'))&old
manual=np.load(O/'plans-local'/key/'protected.npy',mmap_mode='r');keep=np.zeros(old.shape[1:],bool);required=np.asarray(manual)&old
constraints=np.load(P/'generic-parity'/key/'inputs/protected.npy',mmap_mode='r')
votes=np.load(T/'ownership'/key/'votes.npy',mmap_mode='r');initial=np.load(O/'plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r')
params=json.loads((W/'qa/v0530-public-track'/key/'manual-corrected-request.json').read_text());n,h,w=old.shape
assert params.get('protect_roi') is None
acc=np.zeros(pixels.shape[1:],np.float32)
for i in range(n):acc+=np.where(old[i,...,None],pixels[i],0)
base=acc/np.maximum(old.sum(0,dtype=np.int16),1)[...,None]
roster=json.loads((P/'whole-visible-background-coverage-audit.json').read_text());expected=[v for v in roster if v['scene']==key]
accepted_union=np.zeros((h,w),bool);reports=[]
def reduced(result):
    return {k:v for k,v in result.items() if k not in ('output','donors','nodes','proposed_output')}
def bounded(*args,**kwargs):
    started=time.monotonic()
    try:result=plan(*args,**kwargs,max_seconds=20)
    except BudgetExceeded as error:
        result={'accepted':False,'reason':'cooperative_resource_budget_exhausted','phase':error.phase,'node_index':error.index,'output':args[3],'donors':None,'records':[]}
    result['elapsed_seconds']=time.monotonic()-started
    return result
for i in range(24):
    masks=[]
    for folder in [W/'qa/v0604-temporal-completion/reobserved',P/'context-observation']:
        mask=np.array(Image.open(folder/key/f'{i:02d}.png'))>0
        mask=rasterize_frame(params['remove_brush'],params['ids'][i],mask.shape,base=mask)
        matrix=meta['recipe']['transforms'][i]
        masks.append(warp_exclusion_mask(mask,None if matrix is None else np.asarray(matrix),mask.shape)[oy:bottom,ox:right])
    _,labels,stats,_=cv2.connectedComponentsWithStats((masks[0]&masks[1]).astype(np.uint8),8)
    for label in range(1,len(stats)):
        x,y,ww,hh,area=(int(v) for v in stats[label])
        if area<1000:continue
        c=labels[y:y+hh,x:x+ww]==label
        source_scope={'source_index':i,'pixels':area,'world_box':[x+ox,y+oy,x+ww+ox,y+hh+oy]}
        assert any(r['source_index']==i and r['world_box']==source_scope['world_box'] and r['whole_component_pixels']==area for r in expected)
        if x==0 or y==0 or x+ww==w or y+hh==h:
            source_scope.update(accepted=False,reason='original_unknown_ROI_boundary')
        elif (constraints[i,y:y+hh,x:x+ww]&c).any():
            source_scope.update(accepted=False,reason='original_source_background_or_manual_constraint')
        elif ((votes[i,y:y+hh,x:x+ww]>=2)&~initial[i,y:y+hh,x:x+ww]&c).sum()<3:
            source_scope.update(accepted=False,reason='original_selected_instance_core_missing')
        else:
            sx=max(0,((x-4)//32)*32);sy=max(0,((y-4)//32)*32);ex=min(w,((x+ww+4+31)//32)*32);ey=min(h,((y+hh+4+31)//32)*32)
            domain=np.zeros((ey-sy,ex-sx),bool);domain[y-sy:y+hh-sy,x-sx:x+ww-sx]=c
            result=bounded(pixels[:,sy:ey,sx:ex],visible[:,sy:ey,sx:ex],domain,base[sy:ey,sx:ex],protected=keep[sy:ey,sx:ex],required_sources=required[:,sy:ey,sx:ex])
            source_scope.update(reduced(result));source_scope['frozen_processing_box']=[sx+ox,sy+oy,ex+ox,ey+oy]
            if result['accepted']:
                accepted_union[sy:ey,sx:ex]|=domain
                np.save(dest/f'{i:02d}-{label}-accepted-donors.npy',result['donors'])
            if 'proposed_output' in result:
                Image.fromarray(encode(result['proposed_output'])).save(dest/f'{i:02d}-{label}-rejected-output.png')
            del result
        reports.append(source_scope);print(key,i,'whole',area,source_scope['reason'],flush=True)
assert len(reports)==len(expected)
combined=bounded(pixels,visible,accepted_union,base,protected=keep,required_sources=required) if accepted_union.any() else {'accepted':False,'reason':'no_individually_certified_whole_subject','output':base,'donors':None}
sampling=np.array(old)
if combined['accepted']:sampling[:,accepted_union]=combined['donors'][:,accepted_union]
np.save(dest/'sampling.npy',sampling);np.save(dest/'requested-union.npy',accepted_union)
if not combined['accepted']:assert np.array_equal(sampling,old)
result_RGB=np.array(Image.open(T/'composed-whole'/key/'output.png'));result_RGB[oy:bottom,ox:right]=encode(combined['output'])
Image.fromarray(result_RGB).save(dest/'replay-only-preview.png')
result={'scene':key,'algorithm':REVISION,'algorithm_sha256':hashlib.sha256((Q/'overlap_surfaces_batch.py').read_bytes()).hexdigest(),'all_original_large_subjects_attempted':len(reports),
    'same_original_main_order_brush_manual_geometry':True,'reports':reports,'combined':reduced(combined),
    'sampling_byte_equal_QA0610':bool(np.array_equal(sampling,old)),
    'foreground_classification_not_rewritten_by_background_sampler':True,'full_subject_and_shadow_quality_not_accepted':True,
    'decisions':dict(collections.Counter(r['reason'] for r in reports)),
    'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k not in ('reports','combined')}),flush=True)
