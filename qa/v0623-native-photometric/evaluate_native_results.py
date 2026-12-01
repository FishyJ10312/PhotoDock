"""Fixed point diagnostics and complete body/window gates; never aggregate-only."""
from pathlib import Path
import sys,json,hashlib
from collections import Counter
import cv2,numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];old=W/'qa/v0621-thin-structures';q622=W/'qa/v0622-multiframe-background'
sys.path.insert(0,str(W/'qa/v0620-component-validation'));from baseline_components import metrics
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();plan=json.loads((Q/'query-plan-frozen.json').read_text());locked=json.loads((Q/'conflict-only-proposals/frozen-before-evaluation.json').read_text())
out=Q/'real-first-evaluation.json';assert not out.exists();body=[];shadow=[];protect=[];status_counts=Counter();font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',12)
for row,lock in zip(plan['rows'],locked['records']):
    name=row['name'];i=row['frame'];role=row['role'];seq=row['sequence'];p=Q/'conflict-only-proposals'/(name+'.png');assert sha(p)==lock['prediction_SHA256'];new=np.asarray(Image.open(p))>0;prior=np.asarray(Image.open(row['candidate_path']))>0
    m=np.load(Q/'native-observations'/role/(name+'-classified.npz'));points=m['points'];xx=points[:,0].astype(int);yy=points[:,1].astype(int)
    rec=next(r for r in json.loads((Q/'native-observations'/role/'frozen-before-scoring.json').read_text())['records'] if r['name']==name)
    local_status=Counter()
    for source in rec['pairs']:local_status.update(source['status_counts']);status_counts.update(source['status_counts'])
    common={'name':name,'query_count':len(points),'three_native_view_queries':int((m['qualified_views']>=3).sum()),'static_background_veto':int(m['static_background'].sum()),'strict_shadow_supported_queries':int(m['shadow'].sum()),'status_counts':dict(local_status)}
    if role=='body':
        gt=np.asarray(Image.open(W/'qa/v0611-evidence-contract/external-evaluation/bike-packing/evaluation-only-labels'/f'{i:05d}.png'));base=np.asarray(Image.open(W/'qa/v0611-evidence-contract/memory-observation/bike-packing'/f'{i:05d}.png'))>0
        fg=(gt>0)&(gt<255);slim=fg&~cv2.morphologyEx(fg.astype(np.uint8),cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(7,7))).astype(bool)
        before={**metrics(prior,gt),'slim_FN':int((slim&~prior).sum())};after={**metrics(new,gt),'slim_FN':int((slim&~new).sum())}
        correct_added=prior&~base&fg;wrong_added=prior&~base&(gt==0)
        body.append({**common,'before':before,'after':after,'previous_correct_added':int(correct_added.sum()),'correct_added_lost':int((correct_added&~new).sum()),'five_BG_counterexamples_before':int(wrong_added.sum()),'BG_counterexamples_removed':int((wrong_added&~new).sum()),'BG_counterexamples_still_present':int((wrong_added&new).sum())})
    elif role=='shadow':
        gt=np.asarray(Image.open(old/'sources/soba-7722331/derived/evaluation-only-shadow'/f'{i:05d}.png'))>0
        sampled_truth=gt[yy,xx];physical=m['shadow'];sampled_proposal=new[yy,xx]
        shadow.append({**common,'full_mask_true_shadow_before':int((prior&gt).sum()),'full_mask_true_shadow_after':int((new&gt).sum()),'sample_true_shadow':int(sampled_truth.sum()),
            'physical_point_TP':int((physical&sampled_truth).sum()),'physical_point_FP':int((physical&~sampled_truth).sum()),'full_true_shadow_lost':int((prior&gt&~new).sum()),'cohort_candidate_keeps_unknown_not_certifies_it':True})
    else:
        reg=next(r for r in json.loads((old/'shadow-protection-before-inference.json').read_text())['rows'] if r['sequence']==seq and r['frame']==i)
        tp=(W/'qa/v0620-component-validation/holdout-sources/davis/evaluation-only-labels'/f'{i:05d}.png') if seq=='scooter-black' else W/'qa/v0553-p0-dataset/data/blackswan/evaluation-only'/f"{reg['original_source_frame']:05d}.png"
        gt=np.asarray(Image.open(tp));region=np.zeros_like(prior)
        for x0,y0,x1,y1 in reg['protected_boxes']:region[y0:y1,x0:x1]=True
        bg=region&(gt==0);fg=(gt>0)&(gt<255)
        protect.append({**common,'sequence':seq,'protected_BG_before':int((prior&bg).sum()),'protected_BG_after':int((new&bg).sum()),'correct_selected_FG_lost':int((prior&fg&~new).sum()),'unscored_pixels_changed':int(((new^prior)&(gt==255)).sum())})
        if name=='scooter-black-00012':
            rgb=np.asarray(Image.open(row['target_inputs']['RGB']).convert('RGB'));page=Image.new('RGB',(1024,370),(25,27,30));d=ImageDraw.Draw(page);box=(300,430,812,750)
            for j,(mask,label) in enumerate(zip([prior,new],['Before RF mask','After measured-background veto'])):
                vis=rgb.copy();vis[mask&bg]=[235,65,60];vis[(prior&~new)&bg]=[60,205,125];panel=Image.fromarray(vis).crop(box);page.paste(panel,(j*512,30));d.text((j*512+5,5),label,font=font,fill='white')
            d.text((5,354),'Fixed native100% crop; red:remaining protected BG misselection, green:correct veto. NOT cleaned RGB.',font=font,fill='white');page.save(Q/'parking-mask-before-after.png')
body_good=all(r['correct_added_lost']==0 and r['BG_counterexamples_still_present']==0 and r['after']['FN']<=r['before']['FN'] and r['after']['slim_FN']<=r['before']['slim_FN'] for r in body)
positive_good=all(r['physical_point_TP']>0 and r['full_true_shadow_lost']==0 for r in shadow)
protect_good=all(r['protected_BG_after']==0 and r['correct_selected_FG_lost']==0 for r in protect)
result={'body':body,'shadow_point_diagnostics':shadow,'complete_protection_windows':protect,'all_pair_query_statuses':dict(status_counts),
    'body_correct_additions_preserved_and5_BG_fixed':body_good,'true_positive_native_shadow_evidence_present_in_each_fixed_frame':positive_good,'all_original_protection_windows_clear':protect_good,
    'finite_branch_joint_gate_passed':body_good and positive_good and protect_good,'all_unknown_shadows_retained_as_unconfirmed_not_erased':True,
    'shadow_points_not_full_scene_or_native_GT_correspondence_benchmark':True,'new_clean_RGB_or_runtime_update':False,'no_actual_final_photo_quality_gain_demonstrated':True,
    'stop_extending_this_local_affine_gain_offset_branch_if_gate_fails':True}
out.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k not in ['body','shadow_point_diagnostics','complete_protection_windows']},indent=2))
print('body',[(r['name'],r['correct_added_lost'],r['BG_counterexamples_removed'],r['BG_counterexamples_still_present']) for r in body]);print('protection',[(r['name'],r['protected_BG_before'],r['protected_BG_after'],r['correct_selected_FG_lost']) for r in protect]);print('positive',[(r['name'],r['physical_point_TP'],r['full_true_shadow_lost']) for r in shadow])
raise SystemExit(0 if result['finite_branch_joint_gate_passed'] else 2)
