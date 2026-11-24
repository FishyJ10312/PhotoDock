"""Whole cast-shadow candidates: light field + ground geometry + light motion."""
from pathlib import Path
import sys,json,time,resource,collections
Q=Path(__file__).resolve().parent;W=Q.parents[1];O=W/'qa/v0608-region-cohorts';P=W/'qa/v0609-surface-consensus'
sys.path[:0]=[str(W),str(Q),str(P),str(W/'qa/v0604-temporal-completion'),str(W/'qa/v0606-instance-surface')]
import numpy as np,cv2
from PIL import Image
from imaging import warp_exclusion_mask,encode
from shadow_observations import observed_illumination
from shadow_field import qualify_shadow_field
from shadow_motion import illumination_motion
cv2.setNumThreads(1);key=sys.argv[1];start=time.monotonic();dest=Q/'shadow-observation-candidate'/key;dest.mkdir(parents=True,exist_ok=False)
meta=json.loads((W/'qa/v0607-cohort-continuity/cache'/key/'meta.json').read_text());ox,oy,r,b=meta['box']
p=np.load(W/'qa/v0607-cohort-continuity/cache'/key/'pixels.npy',mmap_mode='r');before=np.load(O/'plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r');baseline=np.load(Q/'region-motion-candidate'/key/'eligible.npy',mmap_mode='r')
witness=np.load(P/'novelty'/key/'witness.npy',mmap_mode='r');nov=np.load(P/'novelty'/key/'third-distance.npy',mmap_mode='r');sem=np.load(P/'semantic-motion'/key/'semantic.npy',mmap_mode='r');cores=np.load(Q/'ownership'/key/'original-cores.npy',mmap_mode='r');protected=np.load(O/'plans-local'/key/'protected.npy',mmap_mode='r');views=np.asarray(witness)&~sem
n,h,w=before.shape;fields=np.lib.format.open_memmap(dest/'attenuation.npy',mode='w+',dtype=np.float32,shape=before.shape);valid=np.lib.format.open_memmap(dest/'measured-ground.npy',mode='w+',dtype=bool,shape=before.shape);background=np.lib.format.open_memmap(dest/'background.npy',mode='w+',dtype=np.float32,shape=p.shape[1:])
for y in range(0,h,32):
    end=min(h,y+32);f,v,bg=observed_illumination(p[:,y:end],views[:,y:end],cores[:,y:end]);fields[:,y:end]=f;valid[:,y:end]=v;background[y:end]=bg
fields.flush();valid.flush();background.flush()
flow=json.loads((W/'qa/v0606-instance-surface/refined-v3'/key/'report.json').read_text())['frames'];after=np.array(baseline);extra=np.zeros(before.shape,bool);reports=[]
for i in range(24):
    info=json.loads((W/'qa/v0607-cohort-continuity/model-inputs'/key/('%02d.json'%i)).read_text());sh,sw=info['shape'];matrix=meta['recipe']['transforms'][i];matrix=None if matrix is None else np.asarray(matrix,float);markers=np.zeros((sh,sw),bool)
    for point,label in zip(info['points'],info['labels']):
        if label==0:markers[point[1]+info['crop'][1],point[0]+info['crop'][0]]=True
    constraints=warp_exclusion_mask(markers,matrix,(sh,sw))[oy:b,ox:r]|protected[i]
    selected=~np.asarray(before[i]);yy,xx=np.nonzero(selected);lower=selected.copy()
    if len(yy):lower[:round((yy.min()+yy.max())/2)]=False
    margin=max(4,round((np.ptp(yy)+1)*.06)) if len(yy) else 4
    contact=cv2.dilate(lower.astype(np.uint8),np.ones((2*margin+1,2*margin+1),np.uint8))>0
    current=np.asarray(p[i]);bg=np.asarray(background);energy=np.sum(bg*bg,-1);gain=np.sum(current*bg,-1)/np.maximum(energy,1e-6);error=np.sqrt(np.sum((current-gain[...,None]*bg)**2,-1)/np.maximum(energy,1e-6))
    active=before[i]&(nov[i]>6)&(nov[i]<300)&(gain>=.35)&(gain<=.98)&(error<=.035)&~cores[i]
    _,labels,stats,_=cv2.connectedComponentsWithStats(active.astype(np.uint8),8);frame=[]
    for label in np.unique(labels[contact&active]):
        if label==0:continue
        x,y,ww,hh,area=(int(v) for v in stats[label]);box=(slice(y,y+hh),slice(x,x+ww));c=labels[box]==label
        if not (baseline[(i,)+box]&c).any():continue
        ids=[];field=None;motion=[]
        if area<36 or ww<3 or hh<3:reason='whole_two_dimensional_field_unavailable'
        elif x==0 or y==0 or x+ww==w or y+hh==h:reason='whole_extent_reaches_unknown_ROI_boundary'
        elif (constraints[box]&c).any():reason='original_background_or_manual_constraint'
        else:
            ids=np.flatnonzero(np.all(views[(slice(None),)+box][:,c],axis=1));ids=ids[ids!=i]
            if len(ids)<3:reason='three_whole_clear_ground_views_unavailable'
            else:
                pad=16;left=max(0,x-pad);right=min(w,x+ww+pad);top=max(0,y-pad);bottom=min(h,y+hh+pad);region=np.zeros((bottom-top,right-left),bool);region[y-top:y-top+hh,x-left:x-left+ww]=c
                values=np.array(p[:,top:bottom,left:right]);ok,field=qualify_shadow_field(values[i],values[ids[:3]],region)
                if not ok:reason='whole_ground_field_or_geometry_unknown'
                else:
                    for neighbour in flow[i]['flows']:
                        j=neighbour['neighbour'];velocity=np.asarray(neighbour['relative_subject_velocity'])*neighbour['flow_to_native_scale']
                        ok,proof=illumination_motion(np.asarray(fields[i,top:bottom,left:right]),np.asarray(fields[j,top:bottom,left:right]),region,velocity,np.asarray(valid[i,top:bottom,left:right]),np.asarray(valid[j,top:bottom,left:right]))
                        motion.append({'neighbour':j,'accepted':bool(ok),'proof':proof})
                    reason='whole_ground_field_and_measured_illumination_motion' if any(v['accepted'] for v in motion) else 'illumination_motion_unknown'
        accepted=reason=='whole_ground_field_and_measured_illumination_motion'
        if accepted:extra[(i,)+box]|=c
        frame.append({'world_box':[x+ox,y+oy,x+ox+ww,y+oy+hh],'pixels':area,'accepted':accepted,'reason':reason,'same_whole_ground_views':[int(v) for v in ids],'field':field,'motion':motion})
    after[i]&=~extra[i];reports.append({'index':i,'components':frame});print(key,i,int(extra[i].sum()),dict(collections.Counter(v['reason'] for v in frame)),flush=True)
count=after.sum(0,dtype=np.int16);assert (count>=3).all();np.save(dest/'eligible.npy',after);np.save(dest/'extra.npy',np.asarray(before)&~after);np.save(dest/'shadow-extra.npy',extra);acc=np.zeros(p.shape[1:],np.float32)
for i in range(24):acc+=np.where(after[i,...,None],p[i],0)
image=np.array(Image.open(O/'composed-pinned'/key/'output.png'));image[oy:b,ox:r]=encode(acc/np.maximum(count,1)[...,None]);Image.fromarray(image).save(dest/'replay-only-preview.png')
result={'scene':key,'frames':reports,'whole_shadow_components_passing_field_geometry_and_motion':sum(v['accepted'] for row in reports for v in row['components']),'new_shadow_exclusions':int(extra.sum()),'model_calls':0,'source_RGB_modified':False,'independent_real_shadow_truth':False,'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='frames'}))
