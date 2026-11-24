"""Score full fixed masks after sealing all compared shadow predictions."""
from pathlib import Path
import json,sys,hashlib
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];split=sys.argv[1];assert split in ['development','holdout','supplement']
modes=['exposure','consensus'] if split=='development' else ['baseline','consensus']
for mode in modes:
 p=Q/'shadow-predictions'/mode/split/'frozen-predictions.json';assert p.exists()
out=Q/f'shadow-{split}-evaluation.json';assert not out.exists();results={}
truth=[];images=[]
count=24 if split=='supplement' else 6
for i in range(count):
 root=W/'qa/v0619-public-data-feasibility/sample/development' if split=='development' else Q/('holdout-sources/cdnet-supplement' if split=='supplement' else 'holdout-sources/cdnet')
 p=root/'groundtruth'/f'{i:02d}.png' if split=='development' else root/'evaluation-only-labels'/f'{i:05d}.png'
 ip=root/'input'/f'{i:02d}.jpg' if split=='development' else root/'frames'/f'{i:05d}.jpg'
 truth.append(np.asarray(Image.open(p).convert('L')));images.append(np.asarray(Image.open(ip).convert('RGB')))
truth=np.stack(truth);enough=(truth==0).sum(0)>=3
if split=='development':modes=['saved-baseline',*modes]
for mode in modes:
 folder=Q/'baseline/cdnet-busStation' if mode=='saved-baseline' else Q/'shadow-predictions'/mode/split
 predictions=np.stack([np.asarray(Image.open(folder/f'{i:02d}.png'))>0 for i in range(count)])
 if mode!='saved-baseline':
  m=json.loads((folder/'frozen-predictions.json').read_text());assert all(hashlib.sha256((folder/f"{r['index']:02d}.png").read_bytes()).hexdigest()==r['SHA256'] for r in m['records'])
 sh=truth==50;st=truth==0;possible=sh&enough
 rows=[]
 for i,p in enumerate(predictions):
  rows.append({'index':i,'hard_shadow_pixels':int(sh[i].sum()),'TP':int((p&sh[i]).sum()),'FN':int((~p&sh[i]).sum()),'static_FP':int((p&st[i]).sum()),
   'supplied_foreground_or_unknown_extra_exclusions':int((p&np.isin(truth[i],[85,170,255])).sum())})
 results[mode]={'rows':rows,'hard_shadow_TP':int((predictions&sh).sum()),'hard_shadow_FN':int((~predictions&sh).sum()),'static_FP':int((predictions&st).sum()),
  'hard_shadow_samples_with_at_least3_official_static_views':int(possible.sum()),'TP_in_that_conditional_subset':int((predictions&possible).sum()),
  'conditional_static0_is_not_a_soft_shadow_free_certificate':True,'native_shape_hw':list(sh.shape[1:]),'no_end_to_end_or_full_shadow_recovery_claim':True}
 print(split,mode,{k:v for k,v in results[mode].items() if k!='rows'},flush=True)
out.write_text(json.dumps({'split':split,'methods':results,'all_predictions_sealed_before_opening_hard_shadow_evaluation_labels':True,'no_rule_or_parameter_changes_after_holdout':True},indent=2)+'\n')
font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',11)
for i in [2,3,5]:
 rgb=images[i];h,w=rgb.shape[:2];basefolder=Q/'baseline/cdnet-busStation' if split=='development' else Q/'shadow-predictions/baseline'/split
 b=np.asarray(Image.open(basefolder/f'{i:02d}.png'))>0;c=np.asarray(Image.open(Q/'shadow-predictions/consensus'/split/f'{i:02d}.png'))>0
 views=[rgb.copy(),rgb.copy(),rgb.copy()]
 for view,pred in zip(views[1:],[b,c]):view[(truth[i]==50)&~pred]=[235,165,35];view[(truth[i]==0)&pred]=[70,155,240]
 page=Image.new('RGB',(w*3,h+55),(25,27,30));d=ImageDraw.Draw(page)
 for j,(v,label) in enumerate(zip(views,['Native source','Baseline: amber missed shadow','Consensus: blue wrong static'])):page.paste(Image.fromarray(v),(j*w,22));d.text((j*w+3,4),label,fill='white',font=font)
 d.text((4,h+30),f'{split} frame-index {i}; supplied motion/unknown masks; native size; not RGB removal',fill='white',font=font)
 page.save(Q/f'shadow-{split}-{i:02d}-comparison.png')
