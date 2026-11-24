"""All 24 sources / full frozen trajectory, no diagnostic-point exceptions."""
from pathlib import Path
import json,sys,time,resource,collections
Q=Path(__file__).resolve().parent;W=Q.parents[1];O=W/'qa/v0608-region-cohorts';P=W/'qa/v0609-surface-consensus'
sys.path[:0]=[str(W),str(Q)]
import cv2,numpy as np
from PIL import Image
from imaging import warp_exclusion_mask,encode
from instance_regions import whole_region_evidence
cv2.setNumThreads(1);key=sys.argv[1];start=time.monotonic();dest=Q/'whole-instance-candidate'/key;dest.mkdir(parents=True,exist_ok=False)
meta=json.loads((W/'qa/v0607-cohort-continuity/cache'/key/'meta.json').read_text());ox,oy,r,b=meta['box']
pixels=np.load(W/'qa/v0607-cohort-continuity/cache'/key/'pixels.npy',mmap_mode='r')
before=np.load(O/'plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r')
baseline=np.load(P/'temporal-return-fast-candidate'/key/'eligible.npy',mmap_mode='r')
prior_semantic=np.load(P/'semantic-visibility-candidate'/key/'semantic-extra.npy',mmap_mode='r')
witness=np.load(P/'novelty'/key/'witness.npy',mmap_mode='r')
novelty=np.load(P/'novelty'/key/'third-distance.npy',mmap_mode='r')
semantic=np.load(P/'semantic-motion'/key/'semantic.npy',mmap_mode='r')
ownership=np.load(Q/'ownership'/key/'votes.npy',mmap_mode='r')
protected=np.load(O/'plans-local'/key/'protected.npy',mmap_mode='r')
clear_views=np.asarray(witness)&~semantic
after=np.array(baseline);added=np.zeros(before.shape,bool);kept=np.zeros(before.shape,bool);reports=[]
rows=[v for v in json.loads((O/'conditioned-all-inputs.json').read_text()) if v['scene']==key]
for row in rows:
    i=row['index'];info=json.loads((W/'qa/v0607-cohort-continuity/model-inputs'/key/('%02d.json'%i)).read_text())
    sh,sw=info['shape'];matrix=meta['recipe']['transforms'][i];matrix=None if matrix is None else np.asarray(matrix,float)
    markers=np.zeros((sh,sw),bool)
    for point,label in zip(info['points'],info['labels']):
        if label==0:markers[point[1]+info['crop'][1],point[0]+info['crop'][0]]=True
    constraints=warp_exclusion_mask(markers,matrix,(sh,sw))[oy:b,ox:r]|protected[i]
    owned=np.asarray(ownership[i])>=2;views=clear_views.copy();views[i]=False
    kept[i],old_report=whole_region_evidence(np.asarray(prior_semantic[i]),constraints,views,ownership=owned)
    # A semantic miss in this frame may be recovered from two other frozen
    # research foreground cores through reliable material correspondences.
    new=(np.asarray(novelty[i])>6)&(np.asarray(novelty[i])<300)&before[i]
    added[i],new_report=whole_region_evidence(new,constraints,views,seeds=owned)
    after[i]&=~(kept[i]|added[i])
    reports.append({'index':i,'retained_previous_semantic_components':old_report,'new_instance_owned_components':new_report})
    print(key,i,'keep',int(kept[i].sum()),'new',int(added[i].sum()),dict(collections.Counter(v['reason'] for v in new_report)),flush=True)
assert not (after&~before).any();count=after.sum(0,dtype=np.int16);assert (count>=3).all()
np.save(dest/'eligible.npy',after);np.save(dest/'extra.npy',np.asarray(before)&~after)
np.save(dest/'instance-extra.npy',added);np.save(dest/'kept-semantic.npy',kept)
acc=np.zeros(pixels.shape[1:],np.float32)
for i in range(len(after)):acc+=np.where(after[i,...,None],pixels[i],0)
image=np.array(Image.open(O/'composed-pinned'/key/'output.png'));image[oy:b,ox:r]=encode(acc/np.maximum(count,1)[...,None])
Image.fromarray(image).save(dest/'replay-only-preview.png')
result={'scene':key,'frames':reports,'all_24_original_frames_and_frozen_ROI':True,'new_model_calls':0,'RGB_modified':False,
        'minimum_real_sources':int(count.min()),'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='frames'}))
