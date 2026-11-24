"""Finite native point observations; no future labels, tuning or output RGB."""
from pathlib import Path
import sys,json,hashlib,time,resource
from collections import Counter
import cv2,numpy as np
from PIL import Image
from native_visible_patch import measure,sample,bounded
Q=Path(__file__).resolve().parent;W=Q.parents[1];cv2.setNumThreads(1)
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Offline fixed public experiment')
    if event=='open' and isinstance(args[0],(str,bytes)) and any(s in str(args[0]) for s in ['evaluation-only','training-inputs','soba-annotation-metadata/test.json']):raise RuntimeError('Evaluation labels forbidden in measurement')
sys.addaudithook(guard);sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
group=sys.argv[1];assert group in ['body','shadow','protection']
plan=json.loads((Q/'query-plan-frozen.json').read_text());poses=json.loads((Q/'camera-poses/frozen-poses.json').read_text());out=Q/'native-observations'/group;out.mkdir(parents=True,exist_ok=False)
def load(row):
    p=Path(row['RGB']);m=Path(row['object']);assert sha(p)==row['RGB_SHA256'] and sha(m)==row['object_SHA256']
    return np.asarray(Image.open(p).convert('RGB')),np.load(m)['masks'].any(0) if m.suffix=='.npz' else np.asarray(Image.open(m))>0
def project(H,points):return cv2.perspectiveTransform(np.asarray(points,np.float64)[None],H)[0]
def linear(a):
    a=a.astype(np.float64)/255.;return np.where(a<=.04045,a/12.92,((a+.055)/1.055)**2.4)
def rgb_at(image,points):
    zero=np.zeros((1,2));return np.column_stack([sample(image[...,c],points,zero)[:,0] for c in range(3)])
def linear_texture(a,b,p,q,av,bv):
    yy,xx=np.mgrid[-7:8,-7:8];offset=np.column_stack([xx.ravel(),yy.ravel()]);n=len(p)
    A=linear(np.stack([sample(a[...,c],p,offset) for c in range(3)],axis=-1)) @ np.array([.2126,.7152,.0722])
    B=linear(np.stack([sample(b[...,c],q,offset) for c in range(3)],axis=-1)) @ np.array([.2126,.7152,.0722])
    mask=(sample(av.astype(np.float32),p,offset)>.999)&(sample(bv.astype(np.float32),q,offset)>.999)
    mask[:,(np.abs(offset[:,0])<=1)&(np.abs(offset[:,1])<=1)]=False
    A=A.reshape(n,15,15);B=B.reshape(n,15,15);mask=mask.reshape(n,15,15)
    ax=(A[:,1:-1,2:]-A[:,1:-1,:-2])*.5;ay=(A[:,2:,1:-1]-A[:,:-2,1:-1])*.5
    bx=(B[:,1:-1,2:]-B[:,1:-1,:-2])*.5;by=(B[:,2:,1:-1]-B[:,:-2,1:-1])*.5
    m=mask[:,1:-1,1:-1]&mask[:,1:-1,2:]&mask[:,1:-1,:-2]&mask[:,2:,1:-1]&mask[:,:-2,1:-1]
    aa=((ax*ax+ay*ay)*m).sum((1,2));bb=((bx*bx+by*by)*m).sum((1,2));ab=((ax*bx+ay*by)*m).sum((1,2));corr=ab/np.maximum(np.sqrt(aa*bb),1e-12)
    corr[(aa<.003**2*np.maximum(m.sum((1,2)),1))|(bb<.003**2*np.maximum(m.sum((1,2)),1))]=np.nan
    return corr
frozen=[];overall=time.monotonic()
for row in [r for r in plan['rows'] if r['role']==group]:
    assert sha(Path(row['query_path']))==row['query_SHA256'];query=np.load(row['query_path']);points=query['points'];count=len(points);name=row['name'];start=time.monotonic()
    observations=[];source_colours=np.zeros((6,count,3),np.float64);qual=np.zeros((6,count),bool);source_shadow=np.zeros((6,count),bool);pair_records=[]
    pose_path=Q/'camera-poses'/(name+'.json');lock=next(r for r in poses['records'] if r['name']==name);assert sha(pose_path)==lock['SHA256'];camera=json.loads(pose_path.read_text())['records']
    if count:rgb,obj=load(row['target_inputs']);gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY);current=rgb_at(rgb,points)
    else:current=np.empty((0,3));obj=np.load(row['query_path'])['candidate_full']&False
    for slot,pose in enumerate(camera):
        j=pose['source'];status=np.full(count,pose['status'],dtype='U64');metrics={}
        if count and pose['status']=='camera_measured' and time.monotonic()-start<180:
            source,so=load(row['all_inputs'][j]);sg=cv2.cvtColor(source,cv2.COLOR_RGB2GRAY);H=np.asarray(pose['H_source_to_target']);B=np.asarray(pose['H_target_to_source_independently_fitted'])
            initial=project(np.linalg.inv(H),points);actual,fit,report=measure(gray,sg,points,initial,~obj,~so)
            reverse_initial=project(np.linalg.inv(B),actual);returned,reverse_fit,backreport=measure(sg,gray,actual,reverse_initial,~so,~obj)
            geometric=np.maximum(np.linalg.norm(actual-initial,axis=1),np.linalg.norm(project(H,actual)-points,axis=1));cycle=np.linalg.norm(returned-points,axis=1)
            texture=linear_texture(rgb,source,points,actual,~obj,~so);source_colours[slot]=rgb_at(source,actual)
            # A source classifier-positive shadow is only an exclusion. A low
            # model score never labels the source clean by itself.
            if row['sequence']=='soba-7722331':
                p=W/'qa/v0621-thin-structures/predictions/shadow-fixed/soba-7722331'/f'{j:05d}.png';sm=np.asarray(Image.open(p))>0
                source_shadow[slot]=sample(sm.astype(np.float32),actual,np.zeros((1,2)))[:,0]>.001
            gates=[('forward_'+str('fit'),fit),('reverse_fit',reverse_fit),('native_geometry',geometric<=.5),('native_reverse_cycle',cycle<=.3),
                   ('heldout_current_center',report['heldout_center_error_codes']<=2),('heldout_reverse_center',backreport['heldout_center_error_codes']<=2),
                   ('linear_texture',np.isfinite(texture)&(texture>=.92)),('exposure',np.full(count,pose['exposure_stable'],bool))]
            alive=np.ones(count,bool);status[:]='observed'
            for label,passed in gates:status[alive&~passed]=label+'_rejected';alive &=passed
            status[~fit]=np.array(['forward_'+str(s) for s in report['status'][~fit]],dtype='U64')
            qual[slot]=alive
            metrics={'actual_source_points':actual,'returned_reference_points':returned,'native_geometry_px':geometric,'cycle_px':cycle,'heldout_center_codes':report['heldout_center_error_codes'],
                     'reverse_heldout_center_codes':backreport['heldout_center_error_codes'],'linear_gradient_correlation':texture,'source_predicted_shadow':source_shadow[slot]}
        elif count and pose['status']=='camera_measured':status[:]='target_budget_exhausted'
        file=out/f'{name}-source{j:05d}.npz';np.savez_compressed(file,status=status,qualified=qual[slot],**metrics)
        record={'source':j,'status_counts':dict(Counter(map(str,status))),'qualified':int(qual[slot].sum()),'source_shadow_excluded_from_reference':int((qual[slot]&source_shadow[slot]).sum()),'path':file.name,'SHA256':sha(file)};pair_records.append(record)
        print(name,'source',j,'native_observed',record['qualified'],record['status_counts'],flush=True)
    background=np.zeros(count,bool);shadow=np.zeros(count,bool);cohort=np.zeros(count,np.uint8)
    if count:
        eligible=qual&~source_shadow;currlin=linear(current);reflin=linear(source_colours);weights=np.array([.2126,.7152,.0722]);cy=currlin@weights;ry=reflin@weights
        background=((np.max(np.abs(source_colours-current),axis=-1)<=6)&eligible).sum(0)>=3
        for j in range(6):
            group_mask=(np.max(np.abs(source_colours-source_colours[j]),axis=-1)<=6)&eligible;views=group_mask.sum(0);cohort=np.maximum(cohort,views.astype(np.uint8))
            gain=cy/np.maximum(ry[j],1e-9);chroma_now=currlin/np.maximum(currlin.sum(1,keepdims=True),1e-9);chroma_ref=reflin[j]/np.maximum(reflin[j].sum(1,keepdims=True),1e-9)
            shadow|=(views>=3)&eligible[j]&((source_colours[j]@weights-current@weights)>=8)&(gain>=.35)&(gain<=.9)&(np.max(np.abs(chroma_now-chroma_ref),axis=-1)<=.05)
        background &=~shadow
    p=out/(name+'-classified.npz');np.savez_compressed(p,points=points,flat_indices=query['flat_indices'],qualified_views=qual.sum(0),eligible_reference_views=(qual&~source_shadow).sum(0),coherent_colour_views=cohort,static_background=background,shadow=shadow)
    image_sha=None
    if group=='body':
        result=query['candidate_full'].copy();result.ravel()[query['flat_indices'][background]]=False
        ip=out/(name+'.png');Image.fromarray(result.astype(np.uint8)*255).save(ip);image_sha=sha(ip)
    frozen.append({'name':name,'frame':row['frame'],'role':group,'query_count':count,'classifications_SHA256':sha(p),'full_body_mask_SHA256':image_sha,'pairs':pair_records,'static_background_conflicts':int(background.sum()),'shadow_supported_queries':int(shadow.sum()),
        'native_three_view_queries':int((qual.sum(0)>=3).sum()),'seconds':time.monotonic()-start,'budget_exhausted':time.monotonic()-start>=180})
    print('DONE',name,count,'three_views',int((qual.sum(0)>=3).sum()),'BG',int(background.sum()),'shadow',int(shadow.sum()),flush=True)
(out/'frozen-before-scoring.json').write_text(json.dumps({'records':frozen,'seconds':time.monotonic()-overall,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,
    'helper_SHA256':sha(Q/'native_visible_patch.py'),'inference_SHA256':sha(Path(__file__)),'all_selected_queries_retained_with_failure_status':True,
    'point_only_shadow_diagnostics_not_complete_RGB_or_clean_source_certification':True,'no_new_training_or_GT_inference':True},indent=2)+'\n')
