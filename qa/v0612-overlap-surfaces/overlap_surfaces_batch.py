"""Experimental overlap-certified sampling of actual background observations.

Classification and sampling are separate: background samples omitted from a
cohort are not labelled foreground. Each core uses >=3 original observations;
overlap bands use the set UNION of neighbour cohorts, with equal 0/1 sample
membership. There is no spatial convolution, RGB correction or feather alpha.
Every domain pixel and every internal join keeps at least three observations.
The entire requested domain is rejected on any missing/ambiguous evidence.
"""
from collections import deque
from itertools import combinations
import hashlib
import time
import cv2
import numpy as np

REVISION='overlapping-observed-cohorts-v1'

class Cancelled(Exception):pass
class BudgetExceeded(Exception):
    def __init__(self,phase,index):
        super().__init__('whole-domain sampling budget reached')
        self.phase=phase;self.index=index

def codes(value):
    value=np.clip(value,0,1)
    return np.where(value<=.0031308,value*12.92,1.055*value**(1/2.4)-.055)*255

def linear(value):
    value=np.asarray(value,np.float32)/255
    return np.where(value<=.04045,value/12.92,((value+.055)/1.055)**2.4)

def _geometry(a,b,support):
    """Image evidence only. Search/holdout never warps the exported RGB."""
    # Derivatives use neighbouring pixels and translation checks sample up to
    # one pixel away. Unknown/occluded neighbours cannot create fake texture
    # or break an otherwise ambiguous correspondence at the support boundary.
    support=cv2.erode(np.asarray(support,np.uint8),np.ones((5,5),np.uint8),
                      borderType=cv2.BORDER_CONSTANT,borderValue=0)>0
    support[:2]=False;support[-2:]=False;support[:,:2]=False;support[:,-2:]=False
    yy,xx=np.where(support)
    if len(xx)<24:return False,{'reason':'insufficient_2D_overlap_observations'}
    train=(xx+2*yy)%3!=0;test=~train
    if train.sum()<12 or test.sum()<6:return False,{'reason':'spatial_holdout_missing'}
    ag=cv2.cvtColor(np.asarray(a,np.float32),cv2.COLOR_RGB2GRAY)
    bg=cv2.cvtColor(np.asarray(b,np.float32),cv2.COLOR_RGB2GRAY)
    gy,gx=np.gradient(ag);g=np.column_stack((gx[yy[train],xx[train]],gy[yy[train],xx[train]]))
    eig=np.linalg.eigvalsh(g.T@g/max(len(g),1))
    if eig[0]<1:return False,{'reason':'one_dimensional_or_untextured_surface','minimum_texture_eigenvalue':float(eig[0])}
    ids=np.flatnonzero(train);ids=ids[np.linspace(0,len(ids)-1,min(128,len(ids)),dtype=int)]
    px=xx[ids].astype(np.float32).reshape(1,-1);py=yy[ids].astype(np.float32).reshape(1,-1)
    def search(first,second):
        shifts=[(dx,dy) for dy in (-1.,-.5,0.,.5,1.) for dx in (-1.,-.5,0.,.5,1.)]
        dx=np.asarray([s[0] for s in shifts],np.float32)[:,None]
        dy=np.asarray([s[1] for s in shifts],np.float32)[:,None]
        sampled=cv2.remap(second,px+dx,py+dy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
        errors=np.mean(np.abs(sampled-first[yy[ids],xx[ids]][None]),axis=1)
        values=[(float(error),sx,sy) for error,(sx,sy) in zip(errors,shifts)]
        values.sort();best=values[0]
        competing=min(v[0] for v in values if np.hypot(v[1]-best[1],v[2]-best[2])>=1.)
        return best,competing
    f,other=search(ag,bg);r,back_other=search(bg,ag)
    if np.hypot(f[1],f[2])>.5 or np.hypot(r[1],r[2])>.5 or np.hypot(f[1]+r[1],f[2]+r[2])>.3:
        return False,{'reason':'measured_surface_not_at_frozen_correspondence','forward':f,'reverse':r}
    if other<f[0]+.5 or back_other<r[0]+.5:
        return False,{'reason':'ambiguous_surface_correspondence'}
    # Both training and full untouched spatial holdout must agree at the
    # actual frozen coordinates; accepting a shifted fit cannot hide parallax.
    error=np.max(np.abs(a-b),axis=-1)
    if float(error[yy[test],xx[test]].max())>6 or float(error[yy[train],xx[train]].max())>6:
        return False,{'reason':'original_coordinate_photometric_evidence_failed'}
    return True,{'reason':'two_dimensional_correspondence_and_spatial_holdout','forward':f,'reverse':r}

def plan(pixels,visible,domain,baseline,*,protected=None,required_sources=None,core=32,minimum_core=4,halo=4,max_candidates=16,max_seconds=20,cancel=None,progress=None):
    start=time.monotonic()
    if type(max_seconds) not in (int,float) or not 0<max_seconds<=300:
        raise ValueError('finite cooperative processing budget required')
    p=np.asarray(pixels);v=np.asarray(visible,bool);d=np.asarray(domain,bool);base=np.asarray(baseline)
    if p.dtype!=np.float32 or p.shape!=v.shape+(3,) or d.shape!=v.shape[1:] or base.shape!=d.shape+(3,):
        raise ValueError('matching frozen linear RGB, visibility and source geometry required')
    if not 3<=len(p)<=64 or not 4<=minimum_core<=core<=64 or not 2<=halo<=16 or not 1<=max_candidates<=16:
        raise ValueError('unsupported bounded sampling geometry')
    if not np.isfinite(p).all() or not np.isfinite(base).all():raise ValueError('finite observations required')
    keep=np.zeros_like(d) if protected is None else np.asarray(protected,bool)
    if keep.shape!=d.shape:raise ValueError('protected output shape changed')
    required=np.zeros_like(v) if required_sources is None else np.asarray(required_sources,bool)
    if required.shape!=v.shape:raise ValueError('source-specific keep shape changed')
    reports=[];nodes=[];attempts=0;geometry_cache={}
    def checkpoint(phase=None,index=None):
        if phase is not None and progress:progress(phase,index)
        if cancel is not None and cancel.is_set():raise Cancelled()
        if time.monotonic()-start>max_seconds:raise BudgetExceeded(phase,index)
    def reject(reason,**extra):
        return {'accepted':False,'reason':reason,'records':reports,'algorithm':REVISION,
                'whole_domain_rollback':True,'output':base,'donors':None,'nodes':nodes,**extra}
    if not d.any():return reject('empty_requested_domain')
    if (d&keep).any():return reject('original_manual_keep_intersects_whole_domain')
    if (required&~v&d).any():return reject('required_source_not_certified_background')
    count=v.sum(0)
    if (count[d]<3).any():return reject('fewer_than_three_original_background_views',missing_pixels=int((count[d]<3).sum()))
    h,w=d.shape
    def geometry(a,b,support):
        digest=hashlib.sha256(a.tobytes()+b.tobytes()+support.tobytes()).digest()
        if digest not in geometry_cache:geometry_cache[digest]=_geometry(a,b,support)
        return geometry_cache[digest]
    def split(x,y,r,b):
        checkpoint('partition',len(nodes))
        region=d[y:b,x:r]
        if not region.any():return True
        if len(nodes)>4096:raise BudgetExceeded('node_limit',len(nodes))
        sx,sy,ex,ey=max(0,x-halo),max(0,y-halo),min(w,r+halo),min(h,b+halo)
        wanted=d[sy:ey,sx:ex]
        ids=np.flatnonzero(np.all(v[:,sy:ey,sx:ex][:,wanted],axis=1))
        possible=[];failures={}
        if len(ids)>=3:
            raw=p[:,sy:ey,sx:ex];rgb=codes(raw)
            yy,xx=np.where(wanted);sample=np.linspace(0,len(xx)-1,min(64,len(xx)),dtype=int)
            guide=np.median(rgb[ids][:,yy[sample],xx[sample]],axis=0)
            must=np.flatnonzero(np.any(required[:,y:b,x:r][:,region],axis=1)).tolist()
            options=[] if not set(must).issubset(ids) else sorted({tuple(sorted(set(cohort)|set(must))) for cohort in combinations(ids.tolist(),3)})
            if len(ids)>3 and set(must).issubset(ids):options.append(tuple(ids))
            ranked=[]
            # Rank the identical frozen source sets in bounded vector batches.
            # Index the 64 scoring locations first, avoiding thousands of
            # repeated full-patch copies and Python gamma conversions.
            sample_linear=raw[:,yy[sample],xx[sample]]
            by_size={}
            for cohort in options:by_size.setdefault(len(cohort),[]).append(cohort)
            for group in by_size.values():
                for start in range(0,len(group),128):
                    checkpoint();batch=group[start:start+128]
                    means=codes(sample_linear[np.asarray(batch)].mean(1,dtype=np.float32))
                    scores=np.max(np.abs(means-guide[None]),axis=(1,2))
                    ranked.extend((float(score),cohort) for score,cohort in zip(scores,batch))
            ranked.sort(key=lambda row:(row[0],-len(row[1]),row[1]))
            for score,cohort in ranked[:max_candidates]:
                checkpoint()
                support=np.all(v[list(cohort),sy:ey,sx:ex],axis=0)
                mean=codes(raw[list(cohort)].mean(0,dtype=np.float32));proof=[];ok=True
                for i in cohort:
                    valid,record=geometry(rgb[i],mean,support);proof.append(record)
                    if not valid:
                        failures[record['reason']]=failures.get(record['reason'],0)+1;ok=False;break
                if ok:possible.append({'sources':list(cohort),'score':score,'geometry':proof})
        if possible:
            nodes.append({'core':[x,y,r,b],'evidence':[sx,sy,ex,ey],'candidates':possible})
            return True
        if max(r-x,b-y)<=minimum_core:
            reports.append({'box':[x,y,r,b],'reason':'no_three_view_overlap_surface','available_whole_patch_views':ids.tolist(),'geometry_failures':failures})
            return False
        if r-x>=b-y:
            mid=(x+r)//2
            return split(x,y,mid,b)&split(mid,y,r,b)
        mid=(y+b)//2
        return split(x,y,r,mid)&split(x,mid,r,b)
    # Native grid placement is frozen independently of any failed diagnostic.
    covered=True
    for y in range(0,h,core):
        for x in range(0,w,core):covered=split(x,y,min(w,x+core),min(h,y+core))&covered
    if not covered:return reject('whole_domain_lacks_certified_overlapping_surfaces')
    owner=np.full((h,w),-1,np.int32)
    for i,node in enumerate(nodes):
        x,y,r,b=node['core'];owner[y:b,x:r][d[y:b,x:r]]=i
    edges=set()
    for a,b in [(owner[:,:-1],owner[:,1:]),(owner[:-1],owner[1:])]:
        mask=(a>=0)&(b>=0)&(a!=b)
        edges.update(tuple(sorted((int(i),int(j)))) for i,j in zip(a[mask],b[mask]))
    def mean_at(node,candidate,box):
        x,y,r,b=box
        return codes(p[candidate['sources'],y:b,x:r].mean(0,dtype=np.float32))
    compatibility={};neighbors=[set() for _ in nodes]
    for a,b in sorted(edges):
        checkpoint('overlap',len(compatibility));aa,bb=nodes[a],nodes[b]
        x=max(aa['evidence'][0],bb['evidence'][0]);y=max(aa['evidence'][1],bb['evidence'][1]);r=min(aa['evidence'][2],bb['evidence'][2]);bottom=min(aa['evidence'][3],bb['evidence'][3]);box=[x,y,r,bottom]
        mask=d[y:bottom,x:r];allowed=np.zeros((len(aa['candidates']),len(bb['candidates'])),bool)
        for i,ca in enumerate(aa['candidates']):
            ma=mean_at(aa,ca,box)
            for j,cb in enumerate(bb['candidates']):
                mb=mean_at(bb,cb,box)
                if np.max(np.abs(ma-mb)[mask])>2:continue
                support=np.all(v[list(set(ca['sources'])|set(cb['sources'])),y:bottom,x:r],axis=0)
                allowed[i,j]=geometry(ma,mb,support)[0]
        compatibility[a,b]=allowed;compatibility[b,a]=allowed.T;neighbors[a].add(b);neighbors[b].add(a)
    def consistent(domains):
        queue=deque(compatibility)
        while queue:
            checkpoint();a,b=queue.popleft();matrix=compatibility[a,b]
            reduced=[i for i in domains[a] if any(matrix[i,j] for j in domains[b])]
            if not reduced:return None
            if len(reduced)!=len(domains[a]):
                domains[a]=reduced
                queue.extend((c,a) for c in neighbors[a] if c!=b)
        return domains
    solver_limited=False
    def solve(domains,depth=0):
        nonlocal attempts
        nonlocal solver_limited
        attempts+=1;checkpoint()
        if attempts>5000 or depth>256:
            solver_limited=True;return None
        domains=consistent(domains)
        if domains is None:return None
        # An all-compatible default does not require one recursive level per
        # image tile. This also keeps ordinary large flat constraint graphs
        # from exhausting Python recursion or copying thousands of domains.
        if all(matrix[domains[a][0],domains[b][0]] for (a,b),matrix in compatibility.items()):
            return [[choices[0]] for choices in domains]
        uncertain=[i for i,choices in enumerate(domains) if len(choices)>1]
        if not uncertain:return domains
        i=min(uncertain,key=lambda j:(len(domains[j]),-len(neighbors[j]),j))
        for choice in domains[i]:
            branch=[list(v) for v in domains];branch[i]=[choice]
            result=solve(branch,depth+1)
            if result is not None:return result
        return None
    choices=solve([list(range(len(n['candidates']))) for n in nodes])
    if choices is None:return reject('solver_budget_exhausted' if solver_limited else 'no_jointly_certified_overlap_assignment',solver_states=attempts,edges=len(edges))
    take=np.zeros_like(v)
    selected=[]
    for node,choice in zip(nodes,choices):
        checkpoint('sampling',len(selected));candidate=node['candidates'][choice[0]];x,y,r,b=node['evidence'];mask=d[y:b,x:r]
        # Equal-weight UNION of real cohorts on their whole overlap support.
        # This makes common source membership >=3 on both sides of any join.
        for i in candidate['sources']:take[i,y:b,x:r]|=mask
        selected.append({'core':node['core'],'evidence':node['evidence'],'sources':candidate['sources']})
    if (take&~v).any():raise AssertionError('unobserved source entered sampling')
    if (required&d&~take).any():raise AssertionError('source-specific photographer keep was omitted')
    total=take.sum(0,dtype=np.int16)
    if (total[d]<3).any():raise AssertionError('source floor weakened')
    output=base.copy();acc=np.zeros_like(base,np.float32)
    for i in range(len(p)):acc+=np.where(take[i,...,None],p[i],0)
    output[d]=(acc/np.maximum(total,1)[...,None])[d]
    # Evaluate every internal AND external domain edge with actual common
    # original photons. Missing joint evidence rejects rather than disappears
    # from the denominator. No chosen discontinuity can be hidden by labels.
    result_codes=codes(output);maximum=0.;where=None;missing=0;edge_count=0
    for axis in (0,1):
        aa=(slice(None,-1),slice(None)) if axis==0 else (slice(None),slice(None,-1))
        bb=(slice(1,None),slice(None)) if axis==0 else (slice(None),slice(1,None))
        active=d[aa]|d[bb];common=take[(slice(None),)+aa]&take[(slice(None),)+bb]
        # At an outside boundary the same certified cohort is still observed
        # in the halo, though the original baseline is deliberately retained.
        for i in range(len(p)):
            common[i]|=active&~(d[aa]&d[bb])&v[(i,)+aa]&v[(i,)+bb]
        count=common.sum(0,dtype=np.int16);missing+=int((active&(count<3)).sum());edge_count+=int(active.sum())
        ca=codes(np.where(common[...,None],p[(slice(None),)+aa],0).sum(0)/np.maximum(count,1)[...,None])
        cb=codes(np.where(common[...,None],p[(slice(None),)+bb],0).sum(0)/np.maximum(count,1)[...,None])
        score=np.max(np.abs((result_codes[bb]-result_codes[aa])-(cb-ca)),-1)
        score[~active]=0;yy,xx=np.unravel_index(score.argmax(),score.shape)
        if float(score[yy,xx])>maximum:maximum=float(score[yy,xx]);where={'axis':axis,'xy':[int(xx),int(yy)]}
    if missing:return reject('joint_lacks_three_original_views',missing_edges=missing)
    if maximum>2:return reject('actual_joint_exceeds_original_two_code_gate',maximum_join_codes=maximum,worst=where,selected=selected,proposed_output=output)
    checkpoint('ready',len(selected))
    return {'accepted':True,'reason':'whole_domain_with_observed_overlapping_cohorts','algorithm':REVISION,
            'records':reports,'nodes':selected,'output':output,'donors':take,'minimum_sources':int(total[d].min()),
            'maximum_join_codes':maximum,'joint_edges_measured':edge_count,'solver_states':attempts,
            'blur_feather_generated_or_adjusted_RGB':False,'foreground_classification_unchanged':True,
            'outside_requested_domain_unchanged':bool(np.array_equal(output[~d],base[~d]))}
