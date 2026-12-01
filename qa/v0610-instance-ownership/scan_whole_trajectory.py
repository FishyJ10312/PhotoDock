"""Stream every edge of the full frozen trajectory ROI, not only foot probes."""
from pathlib import Path
import sys,json,time,resource
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W))
import numpy as np
from seam_repair import codes
reports=[];water=[];windows=json.loads((W/'qa/v0604-temporal-completion/final-fixed-windows.json').read_text())
for key in ('a','b'):
    start=time.monotonic();cache=W/'qa/v0607-cohort-continuity/cache'/key;meta=json.loads((cache/'meta.json').read_text());ox,oy,rr,bb=meta['box'];p=np.load(cache/'pixels.npy',mmap_mode='r');n,h,w=p.shape[:3];e0=np.load(W/'qa/v0609-surface-consensus/semantic-visibility-candidate'/key/'eligible.npy',mmap_mode='r');e1=np.load(Q/'whole-instance-candidate'/key/'eligible.npy',mmap_mode='r');stage=[]
    for name,e in [('QA0609',e0),('QA0610',e1)]:
        acc=np.zeros((h,w,3),np.float32)
        for i in range(n):acc+=np.where(e[i,...,None],p[i],0)
        base=codes(acc/np.maximum(e.sum(0,dtype=np.int16),1)[...,None]);maximum=0;where=None;above=0;edges=0
        for axis in (0,1):
            for y in range(0,h-1 if axis==0 else h,32):
                end=min(h-1 if axis==0 else h,y+32)
                if axis==0:a=(slice(y,end),slice(None));b=(slice(y+1,end+1),slice(None))
                else:a=(slice(y,end),slice(None,-1));b=(slice(y,end),slice(1,None))
                common=e[(slice(None),)+a]&e[(slice(None),)+b];count=common.sum(0,dtype=np.int16);v0=np.asarray(p[(slice(None),)+a]);v1=np.asarray(p[(slice(None),)+b]);ca=codes(np.where(common[...,None],v0,0).sum(0)/np.maximum(count,1)[...,None]);cb=codes(np.where(common[...,None],v1,0).sum(0)/np.maximum(count,1)[...,None]);score=np.max(np.abs((base[b]-base[a])-(cb-ca)),-1);observed=count>=3;score[~observed]=0;above+=int((score>2).sum());edges+=int(observed.sum());yy,xx=np.unravel_index(score.argmax(),score.shape);value=float(score[yy,xx])
                if value>maximum:maximum=value;where={'axis':axis,'world_xy':[int(xx+ox),int(yy+y+oy)]}
        stage.append({'version':name,'maximum_common_source_step_codes':maximum,'worst':where,'edges_above_original_two_code_gate':above,'observed_edges':edges,'original_gate_pass':maximum<=2})
    reports.append({'scene':key,'same_frozen_full_trajectory_ROI':meta['box'],'results':stage,'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,'scope_is_not_whole_sensor_frame_or_geometry_accuracy':True})
    if key=='b':
        for row in windows:
            if row['scene']!=key or row['window'] not in ('continuous_water_plume','water_jets_right','left_water_existing_core','left_water_existing_expanded'):continue
            x,y,r,b=row['box'];x=max(x,ox);y=max(y,oy);r=min(r,rr);b=min(b,bb);changed=int((e0[:,y-oy:b-oy,x-ox:r-ox]!=e1[:,y-oy:b-oy,x-ox:r-ox]).sum()) if r>x and b>y else 0;water.append({'window':row['window'],'changed_source_eligibility_samples':changed,'outside_analysis_ROI_unchanged_by_construction':True})
    p._mmap.close();e0._mmap.close();e1._mmap.close()
(Q/'whole-instance-full-trajectory.json').write_text(json.dumps(reports,indent=2)+'\n');(Q/'whole-water-source-eligibility.json').write_text(json.dumps(water,indent=2)+'\n');print(json.dumps({'trajectories':reports,'water_sources':water},indent=2))
