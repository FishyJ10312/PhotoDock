from pathlib import Path
import sys,json,time,resource,functools,collections
Q=Path(__file__).resolve().parent;W=Q.parents[1];O=W/'qa/v0608-region-cohorts';P=W/'qa/v0609-surface-consensus';sys.path[:0]=[str(W),str(Q)]
import numpy as np,cv2
from PIL import Image
from imaging import warp_exclusion_mask,encode
from region_motion import verify_region
cv2.setNumThreads(1);key=sys.argv[1];start=time.monotonic();dest=Q/'region-motion-candidate'/key;dest.mkdir(parents=True,exist_ok=False)
meta=json.loads((W/'qa/v0607-cohort-continuity/cache'/key/'meta.json').read_text());ox,oy,r,b=meta['box']
p=np.load(W/'qa/v0607-cohort-continuity/cache'/key/'pixels.npy',mmap_mode='r');rgb=np.load(O/'plans-local'/key/'rgb.npy',mmap_mode='r');before=np.load(O/'plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r');baseline=np.load(Q/'whole-instance-candidate'/key/'eligible.npy',mmap_mode='r')
witness=np.load(P/'novelty'/key/'witness.npy',mmap_mode='r');nov=np.load(P/'novelty'/key/'third-distance.npy',mmap_mode='r');semantic=np.load(P/'semantic-motion'/key/'semantic.npy',mmap_mode='r');votes=np.load(Q/'ownership'/key/'votes.npy',mmap_mode='r');cores=np.load(Q/'ownership'/key/'original-cores.npy',mmap_mode='r');protected=np.load(O/'plans-local'/key/'protected.npy',mmap_mode='r');views=np.asarray(witness)&~semantic
@functools.lru_cache(maxsize=2)
def vectors(lo):
    with np.load(W/'qa/v0607-cohort-continuity/deform-vectors'/key/('%02d-%02d.npz'%(lo,lo+1))) as z:return np.array(z['forward']),np.array(z['backward'])
after=np.array(baseline);extra=np.zeros(before.shape,bool);reports=[];h,w=before.shape[1:]
for i in range(24):
    info=json.loads((W/'qa/v0607-cohort-continuity/model-inputs'/key/('%02d.json'%i)).read_text());sh,sw=info['shape'];matrix=meta['recipe']['transforms'][i];matrix=None if matrix is None else np.asarray(matrix,float);markers=np.zeros((sh,sw),bool)
    for point,label in zip(info['points'],info['labels']):
        if label==0:markers[point[1]+info['crop'][1],point[0]+info['crop'][0]]=True
    constraints=warp_exclusion_mask(markers,matrix,(sh,sw))[oy:b,ox:r]|protected[i]
    active=before[i]&(nov[i]>6)&(nov[i]<300);contact=cv2.dilate((~before[i]).astype(np.uint8),np.ones((3,3),np.uint8))>0
    _,labels,stats,_=cv2.connectedComponentsWithStats(active.astype(np.uint8),8);strong=cores[i]&(votes[i]>=2);frame=[]
    for label in np.unique(labels[contact&active]):
        if label==0:continue
        x,y,ww,hh,area=(int(v) for v in stats[label]);box=(slice(y,y+hh),slice(x,x+ww));c=labels[box]==label
        if not (baseline[(i,)+box]&c).any():continue
        neighbour_reports=[];clear=[]
        if x==0 or y==0 or x+ww==w or y+hh==h:reason='whole_extent_reaches_unknown_ROI_boundary'
        elif (constraints[box]&c).any():reason='original_background_or_manual_constraint'
        else:
            clear=np.flatnonzero(np.all(views[(slice(None),)+box][:,c],axis=1));clear=clear[clear!=i].tolist()
            if len(clear)<3:reason='three_whole_clear_views_unavailable'
            elif i in (0,23):reason='two_other_local_motion_views_unavailable'
            else:
                pad=max(8,round(max(ww,hh)*.5)+2);left=max(0,x-pad);right=min(w,x+ww+pad);top=max(0,y-pad);bottom=min(h,y+hh+pad)
                ay,ax=np.nonzero(strong[top:bottom,left:right]);anchors=np.c_[ax+left,ay+top];cy,cx=np.nonzero(c);component=np.c_[cx+x,cy+y]
                if len(anchors)<12:reason='twelve_instance_anchors_unavailable'
                else:
                    for j in (i-1,i+1):
                        f,back=vectors(min(i,j));f,back=(f,back) if i<j else (back,f)
                        ok,proof=verify_region(rgb[i],rgb[j],component,anchors,f,back,cores[j],semantic[j]|~before[j]);neighbour_reports.append({'index':j,'accepted':bool(ok),'proof':proof})
                    reason='two_independent_local_instance_motion_views' if all(v['accepted'] for v in neighbour_reports) else 'whole_boundary_local_correspondence_unknown'
        accepted=reason=='two_independent_local_instance_motion_views'
        if accepted:extra[(i,)+box]|=c
        frame.append({'world_box':[x+ox,y+oy,x+ox+ww,y+oy+hh],'pixels':area,'accepted':accepted,'reason':reason,'whole_clear_views':clear,'neighbours':neighbour_reports})
    after[i]&=~extra[i];reports.append({'index':i,'components':frame});print(key,i,int(extra[i].sum()),dict(collections.Counter(v['reason'] for v in frame)),flush=True)
count=after.sum(0,dtype=np.int16);assert (count>=3).all();np.save(dest/'eligible.npy',after);np.save(dest/'extra.npy',np.asarray(before)&~after);np.save(dest/'region-extra.npy',extra)
acc=np.zeros(p.shape[1:],np.float32)
for i in range(24):acc+=np.where(after[i,...,None],p[i],0)
image=np.array(Image.open(O/'composed-pinned'/key/'output.png'));image[oy:b,ox:r]=encode(acc/np.maximum(count,1)[...,None]);Image.fromarray(image).save(dest/'replay-only-preview.png')
result={'scene':key,'frames':reports,'new_source_exclusions':int(extra.sum()),'source_RGB_or_background_geometry_modified':False,'model_calls_or_flow_recomputations':0,'minimum_real_sources':int(count.min()),'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='frames'}))
