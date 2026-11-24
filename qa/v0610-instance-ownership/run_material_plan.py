"""Whole residuals use corroborated instance materials, not hard flow cuts."""
from pathlib import Path
import sys,json,time,resource,collections
Q=Path(__file__).resolve().parent;W=Q.parents[1];O=W/'qa/v0608-region-cohorts';P=W/'qa/v0609-surface-consensus'
sys.path[:0]=[str(W),str(Q)]
import cv2,numpy as np
from PIL import Image
from imaging import warp_exclusion_mask,encode
from material_completion import observed_materials,whole_material_support
cv2.setNumThreads(1);key=sys.argv[1];start=time.monotonic();dest=Q/'material-candidate'/key;dest.mkdir(parents=True,exist_ok=False)
meta=json.loads((W/'qa/v0607-cohort-continuity/cache'/key/'meta.json').read_text());ox,oy,r,b=meta['box']
p=np.load(W/'qa/v0607-cohort-continuity/cache'/key/'pixels.npy',mmap_mode='r');rgb=np.load(O/'plans-local'/key/'rgb.npy',mmap_mode='r')
before=np.load(O/'plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r');baseline=np.load(Q/'whole-instance-candidate'/key/'eligible.npy',mmap_mode='r')
witness=np.load(P/'novelty'/key/'witness.npy',mmap_mode='r');novelty=np.load(P/'novelty'/key/'third-distance.npy',mmap_mode='r')
semantic=np.load(P/'semantic-motion'/key/'semantic.npy',mmap_mode='r');votes=np.load(Q/'ownership'/key/'votes.npy',mmap_mode='r');cores=np.load(Q/'ownership'/key/'original-cores.npy',mmap_mode='r')
protected=np.load(O/'plans-local'/key/'protected.npy',mmap_mode='r');views=np.asarray(witness)&~semantic
after=np.array(baseline);extra=np.zeros(before.shape,bool);reports=[]
for i in range(24):
    info=json.loads((W/'qa/v0607-cohort-continuity/model-inputs'/key/('%02d.json'%i)).read_text());sh,sw=info['shape'];matrix=meta['recipe']['transforms'][i];matrix=None if matrix is None else np.asarray(matrix,float)
    markers=np.zeros((sh,sw),bool)
    for point,label in zip(info['points'],info['labels']):
        if label==0:markers[point[1]+info['crop'][1],point[0]+info['crop'][0]]=True
    constraints=warp_exclusion_mask(markers,matrix,(sh,sw))[oy:b,ox:r]|protected[i]
    selected=~np.asarray(before[i]);contact=cv2.dilate(selected.astype(np.uint8),np.ones((3,3),np.uint8))>0
    strong=cores[i]&(votes[i]>=2);_,semantic_labels=cv2.connectedComponents(semantic[i].astype(np.uint8),8)
    active=before[i]&(novelty[i]>6)&(novelty[i]<300);_,labels,stats,_=cv2.connectedComponentsWithStats(active.astype(np.uint8),8)
    bank={};frame=[]
    for label in np.unique(labels[contact&active]):
        if label==0:continue
        x,y,ww,hh,area=(int(v) for v in stats[label]);box=(slice(y,y+hh),slice(x,x+ww));c=labels[box]==label
        if not (baseline[(i,)+box]&c).any():continue
        ids=[];proof=None
        if x==0 or y==0 or x+ww==active.shape[1] or y+hh==active.shape[0]:reason='whole_extent_reaches_unknown_ROI_boundary'
        elif (constraints[box]&c).any():reason='original_background_or_manual_constraint'
        else:
            visible=views[(slice(None),)+box][:,c];ids=np.flatnonzero(np.all(visible,axis=1));ids=ids[ids!=i]
            parent_ids=np.unique(semantic_labels[box][c]);parent_ids=parent_ids[parent_ids!=0]
            if len(ids)<3:reason='three_whole_clear_views_unavailable'
            elif not len(parent_ids):reason='no_attached_instance_semantics'
            else:
                name=tuple(int(v) for v in parent_ids)
                if name not in bank:
                    mask=strong&np.isin(semantic_labels,parent_ids)
                    bank[name]=observed_materials(np.asarray(p[i]),np.asarray(rgb[i]),mask)
                materials=bank[name]
                if len(materials)<3:reason='three_real_instance_material_samples_unavailable'
                else:
                    background=np.median(np.stack([np.asarray(p[j])[box][c] for j in ids]),axis=0)
                    ok,proof=whole_material_support(np.asarray(p[i])[box][c],background,materials)
                    reason='whole_material_boundary_with_independent_instance_anchors' if ok else 'entire_material_boundary_not_supported'
        accepted=reason=='whole_material_boundary_with_independent_instance_anchors'
        if accepted:extra[(i,)+box]|=c
        frame.append({'world_box':[x+ox,y+oy,x+ox+ww,y+oy+hh],'pixels':area,'accepted':accepted,'reason':reason,'whole_clear_views':[int(v) for v in ids],'mixture':proof})
    after[i]&=~extra[i];reports.append({'index':i,'components':frame});print(key,i,int(extra[i].sum()),dict(collections.Counter(v['reason'] for v in frame)),flush=True)
count=after.sum(0,dtype=np.int16);assert (count>=3).all();np.save(dest/'eligible.npy',after);np.save(dest/'extra.npy',np.asarray(before)&~after);np.save(dest/'material-extra.npy',extra)
acc=np.zeros(p.shape[1:],np.float32)
for i in range(24):acc+=np.where(after[i,...,None],p[i],0)
image=np.array(Image.open(O/'composed-pinned'/key/'output.png'));image[oy:b,ox:r]=encode(acc/np.maximum(count,1)[...,None]);Image.fromarray(image).save(dest/'replay-only-preview.png')
result={'scene':key,'frames':reports,'new_model_calls':0,'new_material_exclusions':int(extra.sum()),'source_RGB_modified':False,'alpha_only_classifies_masks_not_output_feathering':True,'minimum_real_sources':int(count.min()),'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='frames'}))
