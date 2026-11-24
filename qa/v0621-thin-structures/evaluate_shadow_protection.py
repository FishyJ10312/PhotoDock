"""Report fixed parking/water counterexamples, never select thresholds by them."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];old=W/'qa/v0553-p0-dataset'
plan=json.loads((Q/'shadow-protection-before-inference.json').read_text());out=Q/'predictions/shadow-fixed/protection'
frozen=json.loads((out/'frozen-predictions.json').read_text());sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();rows=[]
assert len(frozen['rows'])==len(plan['rows'])==6;font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',12)
for rec,lock in zip(plan['rows'],frozen['rows']):
    seq,i=rec['sequence'],rec['frame'];p=out/f'{seq}-{i:05d}.png';assert sha(p)==lock['prediction_SHA256']
    extra=np.asarray(Image.open(p))>0;rgb=np.asarray(Image.open(rec['RGB']).convert('RGB'));regions=np.zeros(extra.shape,bool)
    for x0,y0,x1,y1 in rec['protected_boxes']:regions[y0:y1,x0:x1]=True
    truth_path=(W/'qa/v0620-component-validation/holdout-sources/davis/evaluation-only-labels'/f'{i:05d}.png') if seq=='scooter-black' else old/'data/blackswan/evaluation-only'/f"{rec['original_source_frame']:05d}.png"
    t=np.asarray(Image.open(truth_path));protect=regions&(t==0)
    row={'sequence':seq,'frame':i,'extra_pixels':int(extra.sum()),'extra_outside_selected_official_FG':int((extra&(t==0)).sum()),
        'protected_window_background_pixels':int(protect.sum()),'extra_exclusion_inside_protected_background':int((extra&protect).sum()),
        'overlap_selected_FG':int((extra&(t>0)&(t<255)).sum()),'fixed_windows':rec['protected_boxes']};rows.append(row)
    if i==0:
        visual=rgb.copy();visual[extra]=[240,65,60];a=Image.fromarray(rgb);b=Image.fromarray(visual)
        for panel in [a,b]:
            d=ImageDraw.Draw(panel)
            for box in rec['protected_boxes']:d.rectangle(box,outline=(240,190,65),width=3)
        page=Image.new('RGB',(1536,470),(25,27,30));draw=ImageDraw.Draw(page)
        for j,(panel,label) in enumerate(zip([a,b],['Unchanged public source / fixed gold boxes','REJECT: red additional shadow exclusions'])):
            panel.thumbnail((768,432));page.paste(panel,(j*768,25));draw.text((j*768+5,5),label,fill='white',font=font)
        draw.text((5,455),f'{seq} frame0: {row["extra_exclusion_inside_protected_background"]} newly excluded protected background pixels; no RGB cleaning',fill='white',font=font)
        page.save(out/f'{seq}-00000-protection.png')
totals={seq:{'extra_in_fixed_protected_background':sum(r['extra_exclusion_inside_protected_background'] for r in rows if r['sequence']==seq),
             'all_extra_outside_selected_official_FG':sum(r['extra_outside_selected_official_FG'] for r in rows if r['sequence']==seq)} for seq in ['scooter-black','blackswan']}
result={'rows':rows,'totals':totals,'known_regressions_not_independent_holdout':True,'model_and_threshold_unchanged':True,
    'protected_regions_assistant_source_only_drafts_not_human_gold':True,'no_background_or_dynamic_water_safety_passed':all(v['extra_in_fixed_protected_background']==0 for v in totals.values()),
    'body_annotation_does_not_identify_all_scene_shadows':True,'rejected_if_any_protected_background_excluded':True,'adopted':False}
p=Q/'shadow-fixed-protection-first-evaluation.json';assert not p.exists();p.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k!='rows'},indent=2))
