"""All original frames; shared evidence, no deployment or RGB adoption."""
from pathlib import Path
import json,sys,time,hashlib,resource,collections
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(W),str(Q)]
import numpy as np,cv2
from PIL import Image
from brush_mask import rasterize_frame
from imaging import warp_exclusion_mask
from shared_surfaces import observe,measurements,fit_fields,support_at,REVISION
cv2.setNumThreads(1);key=sys.argv[1];dest=Q/'probe'/key;dest.mkdir(parents=True,exist_ok=False);start=time.monotonic()
C=W/'qa/v0607-cohort-continuity';T=W/'qa/v0610-instance-ownership';P=W/'qa/v0611-evidence-contract';O=W/'qa/v0608-region-cohorts'
meta=json.loads((C/'cache'/key/'meta.json').read_text());ox,oy,rr,bb=meta['box'];rgb=np.load(O/'plans-local'/key/'rgb.npy',mmap_mode='r')
visible=np.asarray(np.load(P/'visibility-candidate'/key/'completed-background-visible.npy',mmap_mode='r'))&np.load(T/'whole-instance-candidate'/key/'eligible.npy',mmap_mode='r')
unknown=np.zeros(visible.shape,bool)
shadow=json.loads((T/'shadow-observation-candidate'/key/'result.json').read_text())
for row in shadow['frames']:
    for component in row['components']:
        if component['accepted']:continue
        x,y,r,b=component['world_box'];x=max(x,ox);y=max(y,oy);r=min(r,rr);b=min(b,bb)
        if r>x and b>y:unknown[row['index'],y-oy:b-oy,x-ox:r-ox]=True
params=json.loads((W/'qa/v0530-public-track'/key/'manual-corrected-request.json').read_text());roster=json.loads((Q/'frozen-failure-roster.json').read_text());domain=np.zeros(rgb.shape[1:3],bool);components=[]
for i in range(24):
    pair=[]
    for root in [W/'qa/v0604-temporal-completion/reobserved',P/'context-observation']:
        a=np.array(Image.open(root/key/f'{i:02d}.png'))>0;a=rasterize_frame(params['remove_brush'],params['ids'][i],a.shape,base=a)
        matrix=meta['recipe']['transforms'][i];pair.append(warp_exclusion_mask(a,None if matrix is None else np.asarray(matrix),a.shape)[oy:bb,ox:rr])
    _,labels,stats,_=cv2.connectedComponentsWithStats((pair[0]&pair[1]).astype(np.uint8),8)
    for j in range(1,len(stats)):
        x,y,w,h,area=(int(v) for v in stats[j])
        if area<1000:continue
        assert any(r['scene']==key and r['source_index']==i and r['world_box']==[x+ox,y+oy,x+w+ox,y+h+oy] and r['whole_component_pixels']==area for r in roster)
        domain|=labels==j;components.append({'source':i,'label':j,'box':[x,y,x+w,y+h],'mask':labels[y:y+h,x:x+w]==j})
np.save(dest/'domain.npy',domain);np.save(dest/'unknown-shadow-proposals.npy',unknown)
yy,xx=np.where(domain);points=np.column_stack((xx,yy)).astype(np.float32)
reference=observe(np.array(rgb[0]),visible[0],unknown[0]);np.savez(dest/'reference-anchors.npz',points=reference['points'])
records=[];support=np.full((24,*domain.shape),-1,np.int16)
for i in range(1,24):
    begun=time.monotonic();source=observe(np.array(rgb[i]),visible[i],unknown[i]);m,match=measurements(reference,source);fields=fit_fields(m,domain.shape)
    if fields['accepted']:support[i,yy,xx]=support_at(fields,points)
    np.savez(dest/f'{i:02d}-measurements.npz',**m)
    record={'source_index':i,'source_id':params['ids'][i],'raw_source_sha256':meta['sources'][i]['sha256'],
       'reference_retained':reference['retained'],'source_retained':source['retained'],'source_detected':source['detected'],
       'match':match,'fields':fields,'original_domain_supported_pixels':int((support[i,yy,xx]>=0).sum()),
       'anchor_shadow_proposals_removed':True,'real_shadow_truth_available':False,
       'seconds':time.monotonic()-begun}
    (dest/f'{i:02d}-fields.json').write_text(json.dumps(record,indent=2)+'\n');records.append(record)
    print(key,i,'anchors',source['retained'],'measured',match['measured'],'planes',sum(p['accepted'] for p in fields.get('models',[])),'supported',record['original_domain_supported_pixels'],flush=True)
np.save(dest/'support.npy',support)
# A shared reference feature identity is stronger than similar model names.
# Three target source views are required here, in addition to the reference.
nodes=[(r['source_index'],j,set(p['discovery_reference_ids'])) for r in records for j,p in enumerate(r['fields'].get('models',[])) if p['accepted']]
from itertools import combinations
groups=[];covered=np.zeros(domain.shape,bool)
for a,b,c in combinations(nodes,3):
    if len({a[0],b[0],c[0]})<3:continue
    common=a[2]&b[2]&c[2]
    if len(common)<6:continue
    pts=reference['points'][sorted(common)];cov=np.linalg.eigvalsh(np.cov(pts.T))
    if cov[0]<1 or cov[0]/max(cov[1],1e-12)<.04:continue
    region=domain&(support[a[0]]==a[1])&(support[b[0]]==b[1])&(support[c[0]]==c[1])
    if not region.any():continue
    covered|=region;groups.append({'sources':[a[0],b[0],c[0]],'planes':[a[1],b[1],c[1]],'common_reference_anchor_ids':sorted(common),'supported_pixels':int(region.sum())})
np.save(dest/'three-view-correspondence.npy',covered)
scope=[]
for row in components:
    x,y,r,b=row['box'];mask=row['mask'];n=int((covered[y:b,x:r]&mask).sum())
    scope.append({'source':row['source'],'world_box':[x+ox,y+oy,r+ox,b+oy],'pixels':int(mask.sum()),'three_view_correspondence_pixels':n,'whole_component_correspondence':n==int(mask.sum()),'clean_colour_or_shadow_not_certified':True})
(dest/'all-original-scope-coverage.json').write_text(json.dumps(scope,indent=2)+'\n')
result={'scene':key,'revision':REVISION,'records':[{k:v for k,v in r.items() if k!='fields'} for r in records],
    'shared_groups':groups,'all_original_large_scopes':len(scope),'entire_scopes_covered':sum(r['whole_component_correspondence'] for r in scope),
    'three_view_supported_pixels':int(covered.sum()),'original_domain_pixels':int(domain.sum()),
    'three_geometry_views_not_three_clean_colour_donors':True,'complete_removal_quality_accepted':False,
    'source_main_order_manual_global_matrix_unchanged':True,'old_geometry_cache_not_modified':True,
    'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(key,'done',result['three_view_supported_pixels'],result['entire_scopes_covered'],result['seconds'],flush=True)
