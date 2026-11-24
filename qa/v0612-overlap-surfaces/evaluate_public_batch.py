"""Only now open the sealed donor-independent clean reference frames."""
from pathlib import Path
import json,hashlib
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;root=Q/'public-independent';dest=Q/'public-batch-result'
frozen=json.loads((dest/'frozen-result.json').read_text());assert frozen['known_validation_after_first_result'] and frozen['not_a_second_blind_test']
assert hashlib.sha256((dest/'output.png').read_bytes()).hexdigest()==frozen['output_sha256']
manifest=json.loads((root/'manifest.json').read_text());expected={str((Q/r['path']).resolve()):r['sha256'] for r in manifest['records']}
out=np.array(Image.open(dest/'output.png').convert('RGB'));before=np.array(Image.open(dest/'before.png').convert('RGB'));domain=np.load(dest/'domain.npy')
reports=[]
for i,source in enumerate(manifest['references_evaluation_only']):
    p=root/'evaluation-only/input'/f'{i:02d}.jpg';g=root/'evaluation-only/groundtruth'/f'{i:02d}.png'
    assert hashlib.sha256(p.read_bytes()).hexdigest()==expected[str(p.resolve())]
    assert hashlib.sha256(g.read_bytes()).hexdigest()==expected[str(g.resolve())]
    rgb=np.array(Image.open(p).convert('RGB'));labels=np.array(Image.open(g));clean=(labels==0)&domain
    reports.append({'source_frame':source,'clean_reference_pixels_in_original_domain':int(clean.sum()),
       'RGB8_MAE_before':float(np.abs(before.astype(float)-rgb)[clean].mean()),
       'RGB8_MAE_after':float(np.abs(out.astype(float)-rgb)[clean].mean()),
       'reference_has_own_time_lighting_not_exact_clean_long_exposure_truth':True})
summary={'frozen_output_matches_record':True,'output_RGB_equal_baseline':bool(np.array_equal(before,out)),
         'donor_independent_references_never_supplied_to_planner':True,'results':reports,
         'no_whole_subject_or_shadow_detection_accuracy_claim':True,'known_sampler_check_rejected':not frozen['accepted'],'not_a_second_blind_test':True}
(dest/'reference-evaluation.json').write_text(json.dumps(summary,indent=2)+'\n')
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',15)
first=np.array(Image.open(root/'inputs/input/00.jpg').convert('RGB'));parts=[first,before,out]
canvas=Image.new('RGB',(out.shape[1]*3,out.shape[0]+94),'#191919');d=ImageDraw.Draw(canvas)
for j,(im,label) in enumerate(zip(parts,['首张原帧','普通平均 · 前','候选证据不足 · 保持原结果'])):
    canvas.paste(Image.fromarray(im),(j*out.shape[1],27));d.text((j*out.shape[1]+4,4),label,font=font,fill='white')
d.text((4,out.shape[0]+35),'CDNet bungalows / 原生360×240 / 已给真实静态、前景及阴影标注',font=font,fill='white')
d.text((4,out.shape[0]+61),'首次失败后的已知验证；证据不足，不能称清影成功。',font=font,fill='#bbbbbb')
canvas.save(dest/'first-real-comparison.png');print(json.dumps(summary,indent=2))
