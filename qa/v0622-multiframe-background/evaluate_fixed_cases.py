"""Full fixed-window/part scoring only after every stage-one output was frozen."""
from pathlib import Path
import sys,json,hashlib
import cv2,numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];old=W/'qa/v0621-thin-structures'
sys.path.insert(0,str(W/'qa/v0620-component-validation'));from baseline_components import metrics
variant=sys.argv[1] if len(sys.argv)>1 else 'mapfix';assert variant in ['mapfix','mixed-cohort']
root=Q/('predictions-mapfix' if variant=='mapfix' else 'predictions-mixed-cohort');result_path=Q/f'{variant}-stage1-first-evaluation.json';assert not result_path.exists()
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',12)
for mode,seq in [('structure','bike-packing'),('shadow','soba-7722331'),('shadow','scooter-black'),('shadow','blackswan')]:assert (root/mode/seq/'frozen-predictions.json').exists()
structure=[];shadows=[];protection=[]
def extra(mask,t):
    fg=(t>0)&(t<255);opened=cv2.morphologyEx(fg.astype(np.uint8),cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(7,7))).astype(bool)
    lower=np.zeros_like(fg)
    for oid in np.unique(t):
        if oid in [0,255]:continue
        obj=t==oid;yy,xx=np.nonzero(obj)
        if len(yy):start=max(int(yy.min()),int(yy.max()-(yy.max()-yy.min()+1)*.35));lower[start:]|=obj[start:]
    return {'slim_FN':int((fg&~opened&~mask).sum()),'lower_FN':int((lower&~mask).sum())}
for mode,seq in [('structure','bike-packing'),('shadow','soba-7722331'),('shadow','scooter-black'),('shadow','blackswan')]:
    pred=root/mode/seq;frozen=json.loads((pred/'frozen-predictions.json').read_text());plan=json.loads((pred/'before-predictions.json').read_text())
    for rec in frozen['predictions']:
        i=rec['index'];p=pred/f'{i:05d}.png';assert sha(p)==rec['prediction_SHA256'];new=np.asarray(Image.open(p))>0
        rgb=np.asarray(Image.open(plan['inputs'][i]['RGB']).convert('RGB'));objpath=Path(plan['inputs'][i]['object'])
        obj=(np.load(objpath)['masks'].any(0) if objpath.suffix=='.npz' else np.asarray(Image.open(objpath))>0)
        evidence=np.load(pred/f'{i:05d}-evidence.npz');diagnostic={'pair_observations':len(rec['reports']),'accepted_camera_pairs':sum(r['status']=='measured' for r in rec['reports']),
            'min3_static_texture_pixels':int((evidence['static_texture_views']>=3).sum()),'min3_clear_colour_pixels':int((evidence['clear_views']>=3).sum()),
            'shadow_supported_pixels':int(evidence['shadow'].sum()),'new_pixels':int(new.sum())}
        if mode=='structure':
            t=np.asarray(Image.open(W/'qa/v0611-evidence-contract/external-evaluation/bike-packing/evaluation-only-labels'/f'{i:05d}.png'))
            before=np.asarray(Image.open(old/'predictions/native-temporal-provenance/bike-packing'/f'{i:05d}.png'))>0
            fg=(t>0)&(t<255);r={'frame':i,'baseline':{**metrics(obj,t),**extra(obj,t)},'QA0621':{**metrics(before,t),**extra(before,t)},'candidate':{**metrics(new,t),**extra(new,t)},
                'existing_selected_pixels_removed':int((obj&~new).sum()),'new_true_foreground':int((new&~obj&fg).sum()),'new_background_misselection':int((new&~obj&(t==0)).sum()),'new_unknown_void_selection':int((new&~obj&(t==255)).sum()),'evidence':diagnostic}
            structure.append(r)
        elif seq=='soba-7722331':
            t=np.asarray(Image.open(old/'sources/soba-7722331/derived/evaluation-only-shadow'/f'{i:05d}.png'))>0
            before=np.asarray(Image.open(old/'predictions/shadow-fixed/soba-7722331'/f'{i:05d}.png'))>0
            target=t&~obj;fg=target
            def score(m):
                tp=int((m&target).sum());fn=int((~m&target).sum());fp=int((m&~(t|obj)).sum())
                return {'TP':tp,'FN':fn,'FP':fp,'precision':tp/max(1,tp+fp),'recall':tp/max(1,tp+fn)}
            shadows.append({'frame':i,'QA0621':score(before),'candidate':score(new),'evidence':diagnostic})
        else:
            reg=next(r for r in json.loads((old/'shadow-protection-before-inference.json').read_text())['rows'] if r['sequence']==seq and r['frame']==i)
            gtpath=(W/'qa/v0620-component-validation/holdout-sources/davis/evaluation-only-labels'/f'{i:05d}.png') if seq=='scooter-black' else W/'qa/v0553-p0-dataset/data/blackswan/evaluation-only'/f"{reg['original_source_frame']:05d}.png"
            t=np.asarray(Image.open(gtpath));before=np.asarray(Image.open(old/'predictions/shadow-fixed/protection'/f'{seq}-{i:05d}.png'))>0;fg=(t>0)&(t<255)
            region=np.zeros(new.shape,bool)
            for x0,y0,x1,y1 in reg['protected_boxes']:region[y0:y1,x0:x1]=True
            protect=region&(t==0)
            protection.append({'sequence':seq,'frame':i,'QA0621_protected_extra':int((before&protect).sum()),'candidate_protected_extra':int((new&protect).sum()),
                'QA0621_all_extra':int(before.sum()),'candidate_all_extra':int(new.sum()),'evidence':diagnostic})
        # Same lower foreground/shadow crop, not selected by candidate changes.
        yy,xx=np.nonzero(fg);h,w=fg.shape;x0=max(0,min(w-512,int((xx.min()+xx.max())/2)-256));y0=max(0,min(h-320,int(yy.max())-240));box=(x0,y0,x0+512,y0+320)
        panels=[]
        for m in [before,new]:
            v=rgb.copy()
            if seq not in ['scooter-black','blackswan']:v[fg&~m]=[235,65,60]
            v[m&~fg&(t!=255)]=[65,145,240]
            v[m&(t==255)]=[225,175,55];panels.append(Image.fromarray(v).crop(box))
        page=Image.new('RGB',(1024,370),(25,27,30));draw=ImageDraw.Draw(page)
        for j,(panel,label) in enumerate(zip(panels,['QA0621 red:missed / blue:BG / amber:void','New multiframe red:missed / blue:BG / amber:void'])):page.paste(panel,(j*512,30));draw.text((j*512+5,5),label,font=font,fill='white')
        draw.text((5,354),f'{seq} frame{i} native100% {box}; MASK comparison, not cleaned RGB',font=font,fill='white');page.save(pred/f'{i:05d}-comparison.png')
body_no_trade=all(r['candidate']['FN']<=r['baseline']['FN'] and r['candidate']['slim_FN']<=r['baseline']['slim_FN'] and r['candidate']['lower_FN']<=r['baseline']['lower_FN'] and r['candidate']['FP']<=r['baseline']['FP'] and all(r['candidate']['per_instance_recall'][k]>=v for k,v in r['baseline']['per_instance_recall'].items()) for r in structure)
true_new=sum(r['new_true_foreground'] for r in structure);background_new=sum(r['new_background_misselection'] for r in structure)
unknown_new=sum(r['new_unknown_void_selection'] for r in structure)
shadow_improvement=all(r['candidate']['FN']<=r['QA0621']['FN'] and r['candidate']['FP']<=r['QA0621']['FP'] for r in shadows) and sum(r['candidate']['TP'] for r in shadows)>0
protect_ok=all(r['candidate_protected_extra']==0 for r in protection)
passed=body_no_trade and true_new>0 and unknown_new==0 and shadow_improvement and protect_ok
result={'variant':variant,'fixed_red_structure_rows':structure,'known_shadow_positive_rows':shadows,'known_protection_rows':protection,
    'structure_every_frame_and_instance_no_trade_vs_original_baseline':body_no_trade,'new_true_foreground_pixels':true_new,'new_background_misselection':background_new,'new_unknown_void_selection':unknown_new,
    'shadow_no_recall_trade_vs_fixed_RF':shadow_improvement,'protection_windows_no_extra':protect_ok,
    'stage1_complete_positive_and_negative_component_gate':passed,'empty_shadow_masks_not_a_quality_improvement':True,
    'stage1_is_not_original_full_scene_or_clean_RGB_qualification':True,'full_goal_or_runtime_updated':False}
result_path.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if not k.endswith('_rows')},indent=2))
print('shadow',[(r['frame'],r['QA0621'],r['candidate'],r['evidence']) for r in shadows]);print('protection',[(r['sequence'],r['frame'],r['QA0621_protected_extra'],r['candidate_protected_extra']) for r in protection])
raise SystemExit(0 if passed else 2)
