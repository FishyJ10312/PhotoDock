"""Research-only reusable background correspondence, separate from clean RGB.

Native anchors are measured once per source/reference. Discovery planes never
see spatial holdout residuals. All accepted models require the original .5px
correspondence / .3px measured-cycle limits. This is not automatic proof that
an occluded region is planar or that its colours are unshadowed background.
"""
import hashlib,json
import cv2
import numpy as np

REVISION='shared-background-anchor-fields-v1'

def signature(source_id,source_sha,reference_id,base_matrix,delta_matrix,mask_sha):
    value={'algorithm':REVISION,'source':source_id,'source_sha256':source_sha,'reference':reference_id,
           'base':np.asarray(base_matrix).tolist(),'delta':np.asarray(delta_matrix).tolist(),'mask_sha256':mask_sha}
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def _homogeneous(matrix):
    if matrix is None:return np.eye(3,dtype=np.float64)
    m=np.asarray(matrix,np.float64)
    if m.shape==(2,3):m=np.vstack((m,[0,0,1]))
    if m.shape!=(3,3) or not np.isfinite(m).all() or abs(np.linalg.det(m))<1e-10:raise ValueError('invalid frozen source geometry')
    return m

def apply(matrix,points):
    return cv2.perspectiveTransform(np.asarray(points,np.float64).reshape(1,-1,2),_homogeneous(matrix))[0]

def observe(rgb,visible,unknown_shadow):
    if rgb.dtype!=np.uint8 or rgb.ndim!=3 or rgb.shape[-1]!=3 or visible.shape!=rgb.shape[:2] or unknown_shadow.shape!=visible.shape:
        raise ValueError('native RGB and separately bound background/unknown masks required')
    valid=np.asarray(visible,bool)&~np.asarray(unknown_shadow,bool)
    gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    distance=cv2.distanceTransform(np.pad(valid.astype(np.uint8),1),cv2.DIST_L2,5)[1:-1,1:-1]
    detector=cv2.SIFT_create(nfeatures=6000,contrastThreshold=.02,edgeThreshold=10,sigma=1.6)
    keys,descriptors=detector.detectAndCompute(gray,valid.astype(np.uint8)*255)
    keep=[]
    for i,k in enumerate(keys):
        x,y=np.rint(k.pt).astype(int);radius=int(np.ceil(8*k.size+4))
        if 0<=x<rgb.shape[1] and 0<=y<rgb.shape[0] and distance[y,x]>radius+1:keep.append(i)
    points=np.asarray([keys[i].pt for i in keep],np.float32).reshape(-1,2)
    return {'gray':gray,'points':points,'descriptors':None if descriptors is None else descriptors[keep],
            'visible':valid,'footprints':np.asarray([int(np.ceil(8*keys[i].size+4)) for i in keep],np.int32),
            'detected':len(keys),'retained':len(keep),'no_shadow_truth_inferred_from_registration':True}

def measurements(reference,source):
    a,b=reference['descriptors'],source['descriptors']
    empty={'src':np.empty((0,2),np.float32),'ref':np.empty((0,2),np.float32),
           'reverse_src':np.empty((0,2),np.float32),'reverse_ref':np.empty((0,2),np.float32),
           'reference_indices':np.empty(0,np.int32),'cycles':np.empty(0,np.float32)}
    if a is None or b is None or min(len(a),len(b))<2:return empty,{'mutual':0,'measured':0}
    matcher=cv2.BFMatcher(cv2.NORM_L2)
    def nearest(first,second):
        return {m.queryIdx:m.trainIdx for row in matcher.knnMatch(first,second,k=2) if len(row)==2 for m,n in [row] if m.distance<.7*n.distance}
    ab,ba=nearest(a,b),nearest(b,a);pairs=sorted((i,j) for i,j in ab.items() if ba.get(j)==i)
    if not pairs:return empty,{'mutual':0,'measured':0}
    ra=np.asarray([reference['points'][i] for i,j in pairs],np.float32).reshape(-1,1,2)
    sb=np.asarray([source['points'][j] for i,j in pairs],np.float32).reshape(-1,1,2)
    options=dict(winSize=(15,15),maxLevel=0,criteria=(cv2.TERM_CRITERIA_COUNT|cv2.TERM_CRITERIA_EPS,40,.001),flags=cv2.OPTFLOW_USE_INITIAL_FLOW,minEigThreshold=1e-4)
    f,fs,fe=cv2.calcOpticalFlowPyrLK(source['gray'],reference['gray'],sb,ra.copy(),**options)
    back,bs,be=cv2.calcOpticalFlowPyrLK(reference['gray'],source['gray'],f,sb.copy(),**options)
    r,rs,re=cv2.calcOpticalFlowPyrLK(reference['gray'],source['gray'],ra,sb.copy(),**options)
    again,ss,se=cv2.calcOpticalFlowPyrLK(source['gray'],reference['gray'],r,ra.copy(),**options)
    cycles=np.maximum(np.linalg.norm(back[:,0]-sb[:,0],axis=1),np.linalg.norm(again[:,0]-ra[:,0],axis=1))
    good=(fs[:,0]>0)&(bs[:,0]>0)&(rs[:,0]>0)&(ss[:,0]>0)&np.isfinite(cycles)&(cycles<=.3)
    good&=(np.linalg.norm(f[:,0]-ra[:,0],axis=1)<=2)&(np.linalg.norm(r[:,0]-sb[:,0],axis=1)<=2)
    # Refinement uses native patches; no pyramid blur can read across unknown
    # masks. Check all refined endpoints against the original footprint margin.
    for obs,coords in [(reference,f[:,0]),(source,back[:,0]),(source,r[:,0]),(reference,again[:,0])]:
        dist=cv2.distanceTransform(np.pad(obs['visible'].astype(np.uint8),1),cv2.DIST_L2,5)[1:-1,1:-1]
        x=np.clip(np.rint(coords[:,0]).astype(int),0,dist.shape[1]-1);y=np.clip(np.rint(coords[:,1]).astype(int),0,dist.shape[0]-1)
        good&=(coords[:,0]>=0)&(coords[:,1]>=0)&(coords[:,0]<dist.shape[1])&(coords[:,1]<dist.shape[0])&(dist[y,x]>12)
    idx=np.flatnonzero(good)
    return ({'src':sb[idx,0],'ref':f[idx,0],'reverse_src':r[idx,0],'reverse_ref':ra[idx,0],
             'reference_indices':np.asarray([pairs[i][0] for i in idx],np.int32),'cycles':cycles[idx]},
            {'mutual':len(pairs),'measured':len(idx),'rejected_before_plane_fit':int((~good).sum())})

def _two_dimensional(points):
    if len(points)<3:return False
    p=np.asarray(points,np.float64);eig=np.linalg.eigvalsh(np.cov(p.T))
    return eig[0]>=1 and eig[0]/max(eig[1],1e-12)>=.04 and cv2.contourArea(cv2.convexHull(p.astype(np.float32)))>=256

def _label_points(points,training,labels,hulls):
    if len(training)<3:return np.full(len(points),-1,np.int32)
    p=np.asarray(points,np.float32);result=np.full(len(p),-1,np.int32)
    # Exact two-dimensional search; no all-pixels x all-anchors distance cube.
    # A single tree with checks=-1 performs exact lookup in the pinned OpenCV.
    tree=cv2.flann_Index(np.asarray(training,np.float32),dict(algorithm=1,trees=1))
    for start in range(0,len(p),4096):
        piece=p[start:start+4096];nearest,distance=tree.knnSearch(piece,min(4,len(training)),params={'checks':-1})
        lab=labels[nearest[:,:3]]
        agreed=(lab[:,0]>=0)&np.all(lab==lab[:,:1],axis=1)
        if nearest.shape[1]>3:
            tied=np.abs(distance[:,2]-distance[:,3])<=1e-6
            agreed&=~(tied&(labels[nearest[:,3]]!=lab[:,0]))
        for row in np.flatnonzero(agreed):
            j=int(lab[row,0]);xy=piece[row]
            if cv2.pointPolygonTest(hulls[j],(float(xy[0]),float(xy[1])),False)>=0:result[start+row]=j
    return result

def fit_fields(measured,shape):
    src,ref=np.asarray(measured['src'],np.float32),np.asarray(measured['ref'],np.float32)
    n=len(src);empty={'models':[],'source_measurements':n,'accepted':False,'reason':'insufficient_observed_anchors'}
    if n<18:return empty
    # Fixed reference-only checkerboard, before inspecting model residuals.
    fixed_ref=np.asarray(measured['reverse_ref'],np.float32)
    discovery=((np.floor(fixed_ref[:,0]/64)+np.floor(fixed_ref[:,1]/64)).astype(int)%2)==0
    train=np.flatnonzero(discovery);held=np.flatnonzero(~discovery)
    if len(train)<12 or len(held)<6:return {**empty,'reason':'spatial_discovery_or_holdout_missing','discovery':len(train),'holdout':len(held)}
    remaining=train.copy();labels=np.full(len(train),-1,np.int32);models=[];hulls=[]
    for attempt in range(4):
        if len(remaining)<12:break
        cv2.setRNGSeed(0)
        matrix,inliers=cv2.estimateAffine2D(src[remaining],ref[remaining],method=cv2.RANSAC,ransacReprojThreshold=.25,maxIters=5000,confidence=.999,refineIters=10)
        if matrix is None:break
        ids=remaining[inliers[:,0]>0]
        if len(ids)<12 or not _two_dimensional(ref[ids]):break
        # Refit BOTH directions using discovery observations only. The cycle
        # also includes independently remeasured native LK loops, not merely
        # inversion of one fitted transform.
        affine=lambda a,b:np.linalg.lstsq(np.column_stack((a,np.ones(len(a)))),b,rcond=None)[0].T
        forward=affine(src[ids],ref[ids]);reverse=affine(np.asarray(measured['reverse_ref'])[ids],np.asarray(measured['reverse_src'])[ids])
        j=len(models);local=np.isin(train,ids);labels[local]=j
        hull=cv2.convexHull(fixed_ref[ids].astype(np.float32));hulls.append(hull)
        models.append({'matrix':forward.tolist(),'reverse':reverse.tolist(),'discovery_indices':ids.tolist(),
                       'discovery_reference_ids':np.asarray(measured['reference_indices'])[ids].tolist(),'accepted':False})
        remaining=remaining[~np.isin(remaining,ids)]
    if not models:return {**empty,'reason':'no_two_dimensional_discovery_surface'}
    assigned=_label_points(fixed_ref[held],fixed_ref[train],labels,hulls)
    for j,model in enumerate(models):
        ids=held[assigned==j];forward=np.asarray(model['matrix']);reverse=np.asarray(model['reverse']);model['holdout_indices']=ids.tolist()
        model['heldout_not_filtered_by_model_error']=True
        if len(ids)<6 or not _two_dimensional(ref[ids]):model['reason']='surface_spatial_holdout_missing';continue
        error=np.linalg.norm(apply(forward,src[ids])-ref[ids],axis=1)
        reverse_error=np.linalg.norm(apply(reverse,np.asarray(measured['reverse_ref'])[ids])-np.asarray(measured['reverse_src'])[ids],axis=1)
        cycle=np.linalg.norm(apply(reverse,apply(forward,src[ids]))-src[ids],axis=1)
        observed=np.asarray(measured['cycles'])[ids]
        model.update(maximum_holdout_px=float(max(error.max(),reverse_error.max())),
                     maximum_roundtrip_px=float(max(cycle.max(),observed.max())),
                     before_holdout_px=float(np.linalg.norm(src[ids]-ref[ids],axis=1).max()))
        f=np.vstack((forward,[0,0,1]));scales=np.linalg.svd(f[:2,:2],compute_uv=False)
        angle=abs(np.degrees(np.arctan2(f[1,0]-f[0,1],f[0,0]+f[1,1])))
        corners=np.array([[0,0],[shape[1]-1,0],[0,shape[0]-1],[shape[1]-1,shape[0]-1]],float)
        if (scales.min()<.98 or scales.max()>1.02 or scales.max()/scales.min()>1.035 or angle>1.5 or
                np.linalg.norm(apply(f,corners)-corners,axis=1).max()>32):model['reason']='original_geometry_limits_exceeded'
        elif model['maximum_holdout_px']>.5:model['reason']='unfiltered_holdout_exceeds_half_pixel'
        elif model['maximum_roundtrip_px']>.3:model['reason']='observed_cycle_exceeds_point_three'
        else:model.update(accepted=True,reason='discovery_surface_and_untouched_spatial_holdout_agree')
    return {'accepted':any(m['accepted'] for m in models),'reason':'measured_surface_candidates',
            'models':models,'source_measurements':n,'training_points':fixed_ref[train].tolist(),
            'training_labels':labels.tolist(),'hulls':[h[:,0].tolist() for h in hulls],
            'discovery':len(train),'holdout':len(held),'complete_removal_quality_accepted':False}

def support_map(fields,shape):
    if not any(m['accepted'] for m in fields.get('models',[])):return np.full(shape,-1,np.int16)
    yy,xx=np.indices(shape);points=np.column_stack((xx.ravel(),yy.ravel())).astype(np.float32)
    labels=_label_points(points,np.asarray(fields['training_points'],np.float32),np.asarray(fields['training_labels']),
                         [np.asarray(h,np.float32).reshape(-1,1,2) for h in fields['hulls']])
    accepted={i for i,m in enumerate(fields['models']) if m['accepted']};labels[~np.isin(labels,list(accepted))]=-1
    return labels.reshape(shape).astype(np.int16)

def support_at(fields,points):
    if not any(m['accepted'] for m in fields.get('models',[])):return np.full(len(points),-1,np.int16)
    labels=_label_points(np.asarray(points,np.float32),np.asarray(fields['training_points'],np.float32),np.asarray(fields['training_labels']),
                         [np.asarray(h,np.float32).reshape(-1,1,2) for h in fields['hulls']])
    accepted={i for i,m in enumerate(fields['models']) if m['accepted']};labels[~np.isin(labels,list(accepted))]=-1
    return labels.astype(np.int16)

def warp_source(rgb_linear,excluded,manual_keep,base_matrix,delta_matrix,shape,origin=(0,0)):
    """One raw-RGB resampling; exactly the same matrix transports both masks."""
    if rgb_linear.dtype!=np.float32 or excluded.dtype!=np.bool_ or manual_keep.dtype!=np.bool_ or rgb_linear.shape[:2]!=excluded.shape or excluded.shape!=manual_keep.shape:
        raise ValueError('matching raw linear RGB and original source masks required')
    ox,oy=origin;t=np.array([[1,0,ox],[0,1,oy],[0,0,1]],float)
    combined=t@_homogeneous(delta_matrix)@np.linalg.inv(t)@_homogeneous(base_matrix)
    h,w=shape
    affine=np.array_equal(combined[2],[0,0,1])
    warp=cv2.warpAffine if affine else cv2.warpPerspective;matrix=combined[:2] if affine else combined
    warped=warp(rgb_linear,matrix,(w,h),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    project=lambda a:warp(a.astype(np.float32),matrix,(w,h),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    valid=project(np.ones(excluded.shape,np.float32))>.999999
    return warped,project(excluded)>0,project(manual_keep)>0,valid,combined

def colour_mean(samples,eligible,domain,baseline,*,required=None):
    """Observed geometry does not substitute for three clean colour donors."""
    p=np.asarray(samples);e=np.asarray(eligible,bool);d=np.asarray(domain,bool)
    if p.dtype!=np.float32 or p.shape!=e.shape+(3,) or d.shape!=e.shape[1:] or baseline.shape!=d.shape+(3,):raise ValueError('matching separately certified source colours required')
    keep=np.zeros_like(e) if required is None else np.asarray(required,bool)
    if keep.shape!=e.shape:raise ValueError('source-specific keep shape mismatch')
    count=e.sum(0,dtype=np.int16)
    if (keep&d&~e).any():return {'accepted':False,'reason':'required_source_unavailable','output':baseline}
    if (count[d]<3).any():return {'accepted':False,'reason':'fewer_than_three_clean_colour_sources','output':baseline}
    if not np.isfinite(p[e]).all():raise ValueError('nonfinite observed source colour')
    result=baseline.copy();acc=np.zeros_like(baseline,np.float32)
    for i in range(len(p)):acc+=np.where(e[i,...,None],p[i],0)
    result[d]=(acc/np.maximum(count,1)[...,None])[d]
    return {'accepted':True,'reason':'actual_unadjusted_source_mean','output':result,'minimum_sources':int(count[d].min()),
            'complete_removal_quality_accepted':False,'original_two_code_gate_still_required':True}
