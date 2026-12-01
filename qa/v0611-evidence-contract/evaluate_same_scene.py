"""Original complete trajectories and protection windows, never moved to successes."""
from pathlib import Path
import sys,json,hashlib,time
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W))
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from seam_repair import codes
from imaging import encode
T=W/'qa/v0610-instance-ownership';C=W/'qa/v0607-cohort-continuity'
windows=json.loads((W/'qa/v0604-temporal-completion/final-fixed-windows.json').read_text())
prior=json.loads((T/'whole-instance-full-trajectory.json').read_text())
out=Q/'same-scene-comparisons-verified';out.mkdir(exist_ok=False);font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',15)
reports=[];fixed=[];audits=[]
def sheet(a,b,box,path,label,scale=1.):
    parts=[Image.fromarray(v).crop(tuple(box)) for v in (a,b)]
    if scale!=1:parts=[p.resize((round(p.width*scale),round(p.height*scale))) for p in parts]
    ww=max(340,parts[0].width);hh=parts[0].height
    page=Image.new('RGB',(ww*2,hh+83),'#191919');d=ImageDraw.Draw(page)
    for i,(p,title) in enumerate(zip(parts,['上轮 · QA0610','QA0611 · 固定范围重读候选'])):
        page.paste(p,(i*ww+(ww-p.width)//2,27));d.text((i*ww+4,4),title,font=font,fill='white')
    d.text((4,hh+34),f'{round(scale*100)}% 原像素 · {label}',font=font,fill='white')
    d.text((4,hh+57),'原24帧 / 主图0 / 同对齐；完整主体、阴影及接缝仍未通过',font=font,fill='#b5b5b5')
    page.save(path)
for key in 'ab':
    meta=json.loads((C/'cache'/key/'meta.json').read_text());ox,oy,rr,bb=meta['box']
    p=np.load(C/'cache'/key/'pixels.npy',mmap_mode='r');e0=np.load(T/'whole-instance-candidate'/key/'eligible.npy',mmap_mode='r')
    e=np.load(Q/'context-candidate'/key/'eligible.npy',mmap_mode='r');n,h,w=e.shape
    before=np.array(Image.open(T/'composed-whole'/key/'output.png'))
    actual=Q/('composed-dual' if key=='a' else 'composed-context')/key/'output.png'
    after=np.array(Image.open(actual));acc=np.zeros((h,w,3),np.float32)
    for i in range(n):acc+=np.where(e[i,...,None],p[i],0)
    counts=e.sum(0,dtype=np.int16)
    assert np.array_equal(encode(acc/np.maximum(counts,1)[...,None]),after[oy:bb,ox:rr])
    outside=before!=after;outside[oy:bb,ox:rr]=False;assert not outside.any()
    same=np.array_equal(e,e0)
    base_result=next(v for v in prior if v['scene']==key)['results'][-1]
    if same:
        metric=dict(base_result);metric['reused_because_all_eligible_and_source_pixels_are_bit_exact']=True
        assert np.array_equal(before,after)
    else:
        base=codes(acc/np.maximum(counts,1)[...,None]);maximum=0;where=None;above=observed_count=0
        for axis in (0,1):
            for y in range(0,h-1 if axis==0 else h,32):
                end=min(h-1 if axis==0 else h,y+32)
                a=(slice(y,end),slice(None)) if axis==0 else (slice(y,end),slice(None,-1))
                b=(slice(y+1,end+1),slice(None)) if axis==0 else (slice(y,end),slice(1,None))
                common=e[(slice(None),)+a]&e[(slice(None),)+b];count=common.sum(0,dtype=np.int16)
                ca=codes(np.where(common[...,None],p[(slice(None),)+a],0).sum(0)/np.maximum(count,1)[...,None])
                cb=codes(np.where(common[...,None],p[(slice(None),)+b],0).sum(0)/np.maximum(count,1)[...,None])
                score=np.max(np.abs((base[b]-base[a])-(cb-ca)),-1);observed=count>=3;score[~observed]=0
                above+=int((score>2).sum());observed_count+=int(observed.sum());yy,xx=np.unravel_index(score.argmax(),score.shape)
                if float(score[yy,xx])>maximum:maximum=float(score[yy,xx]);where={'axis':axis,'world_xy':[int(xx+ox),int(yy+y+oy)]}
        metric={'maximum_common_source_step_codes':maximum,'worst':where,'edges_above_original_two_code_gate':above,
                'observed_edges':observed_count,'original_gate_pass':maximum<=2}
    metric['version']='QA0611 contextual observation';reports.append({'scene':key,'ROI':meta['box'],'before':base_result,'after':metric})
    for row in [v for v in windows if v['scene']==key]:
        x,y,r,b=row['box'];delta=np.abs(before[y:b,x:r].astype(int)-after[y:b,x:r])
        sx,sy,ex,ey=max(x,ox),max(y,oy),min(r,rr),min(b,bb)
        eligible_changed=int((e[:,sy-oy:ey-oy,sx-ox:ex-ox]!=e0[:,sy-oy:ey-oy,sx-ox:ex-ox]).sum()) if ex>sx and ey>sy else 0
        fixed.append({'scene':key,'window':row['window'],'box':row['box'],'changed_RGB_pixels':int((delta.max(-1)>0).sum()),
            'max_RGB_change':int(delta.max()),'mean_RGB_change':float(delta.mean()),'changed_source_eligibility_samples':eligible_changed})
        if row['window'] in ('whole','whole_parked_white_SUV','left_water_existing_expanded','continuous_water_plume'):
            scale=.25 if key=='a' and row['window']=='whole' else .5 if row['window']=='whole' else 1.
            sheet(before,after,row['box'],out/(key+'-'+row['window']+'.png'),row['window'],scale)
    boxes=[('complete-rider-trajectory',meta['box'],.5),('complete-later-wheel-frame',[2420,1190,2525,1685],1.)] if key=='a' else [('complete-stroller-trajectory',meta['box'],.75),('complete-legs-wheels',[180,590,440,665],1.),('complete-main-frame',[555,485,715,580],1.)]
    for label,box,scale in boxes:sheet(before,after,box,out/(key+'-'+label+'.png'),label,scale)
    audits.append({'scene':key,'actual_output':str(actual),'actual_RGB_equals_original_linear_float_source_replay':True,
        'original_source_scope_reference_geometry_preserved':True,'outside_original_ROI_unchanged':True,
        'RGB_bit_exact_previous':bool(np.array_equal(before,after)),'new_denied_source_samples':int((e0&~e).sum()),
        'minimum_real_sources':int(e.sum(0).min())})
water=[v for v in fixed if v['scene']=='b' and v['window'] in ('continuous_water_plume','water_jets_right','left_water_existing_core','left_water_existing_expanded')]
assert len(water)==4 and all(v['changed_RGB_pixels']==v['changed_source_eligibility_samples']==0 for v in water)
assert next(v for v in fixed if v['window']=='whole_parked_white_SUV')['changed_RGB_pixels']==0
(Q/'same-scene-full-trajectory.json').write_text(json.dumps(reports,indent=2)+'\n')
(Q/'same-scene-fixed-windows.json').write_text(json.dumps(fixed,indent=2)+'\n')
(Q/'same-scene-actual-audit.json').write_text(json.dumps(audits,indent=2)+'\n')
gate={'complete_removal_quality_passed':False,'candidate_not_promoted':True,'whole_subject_truth_not_available_in_old_A_B':True,
    'complete_real_shadows_not_qualified':True,'original_two_code_join_gate_passed':all(v['after']['original_gate_pass'] for v in reports),
    'four_original_water_windows_RGB_and_eligibility_preserved':True,'parked_SUV_fixed_window_RGB_preserved':True,
    'extra_changes_not_a_complete_removal_success':True}
(Q/'quality-gate.json').write_text(json.dumps(gate,indent=2)+'\n');print(json.dumps({'gate':gate,'audits':audits,'trajectories':reports},indent=2))
