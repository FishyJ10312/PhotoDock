"""Separate evaluator; predictions must be fully sealed before later GT opens."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
from PIL import Image,ImageDraw,ImageFont
import baseline_components as common
Q=Path(__file__).resolve().parent;W=Q.parents[1]
mode,split=sys.argv[1:];assert mode in ('native','motion-native','crop-memory') and split in ('development','holdout')
seqs=['stroller','bike-packing'] if split=='development' else ['scooter-black']
out=Q/f'{mode}-{split}-evaluation.json';assert not out.exists();summaries={}
for seq in seqs:
 root=W/'qa/v0611-evidence-contract/external-evaluation'/seq if split=='development' else Q/'holdout-sources/davis'
 base=W/'qa/v0611-evidence-contract/memory-observation'/seq if split=='development' else Q/'holdout-forward'
 pred=Q/'predictions'/mode/seq;frozen=json.loads((pred/'frozen-predictions.json').read_text());assert len(frozen['predictions'])==24
 rows=[];baseline=[]
 for rec in frozen['predictions']:
  i=rec['index'];p=pred/f'{i:05d}.png';assert hashlib.sha256(p.read_bytes()).hexdigest()==rec['prediction_sha256']
  truth=np.asarray(Image.open(root/'evaluation-only-labels'/f'{i:05d}.png'));mask=np.asarray(Image.open(p))>0;b=np.asarray(Image.open(base/f'{i:05d}.png'))>0
  rows.append({'frame':i,**common.metrics(mask,truth)});baseline.append({'frame':i,**common.metrics(b,truth)})
 def summary(a):return {'FN':sum(r['FN'] for r in a[1:]),'FP':sum(r['FP'] for r in a[1:]),'mean_IoU':float(np.mean([r['IoU'] for r in a[1:]])),
  'mean_thin_recall':float(np.mean([r['thin_recall'] for r in a[1:]])),'frames_missing_foreground':sum(r['FN']>0 for r in a[1:])}
 before,after=summary(baseline),summary(rows);reduction=1-(after['FN']+after['FP'])/max(before['FN']+before['FP'],1)
 summaries[seq]={'baseline':before,'candidate':after,'error_reduction_fraction':reduction,
  'component_adoption_gate':reduction>=.1 and after['mean_thin_recall']>=before['mean_thin_recall'] and after['FP']<=before['FP'],
  'whole_annotation_exact_foreground_pass':all(r['FN']==0 for r in rows),
  'not_official_DAVIS_competition_score_or_shadow_or_removal_certification':True,'rows':rows,'baseline_rows':baseline}
 print(seq,mode,json.dumps({k:v for k,v in summaries[seq].items() if not k.endswith('rows')}),flush=True)
 # Predeclared fixed frame indices, full native image overview plus same 100% detail crop.
 font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',12)
 for i in [8,16,23]:
  rgb=np.asarray(Image.open(root/'frames'/f'{i:05d}.jpg').convert('RGB'));truth=np.asarray(Image.open(root/'evaluation-only-labels'/f'{i:05d}.png'));fg=(truth>0)&(truth<255)
  b=np.asarray(Image.open(base/f'{i:05d}.png'))>0;a=np.asarray(Image.open(pred/f'{i:05d}.png'))>0
  yy,xx=np.nonzero(fg);cx=int((xx.min()+xx.max())/2);bottom=int(yy.max())
  h,w=fg.shape;x0=max(0,min(w-512,cx-256));y0=max(0,min(h-320,bottom-240));box=(x0,y0,x0+512,y0+320)
  panels=[]
  for p in [b,a]:
   visual=rgb.copy();visual[fg&~p]=[240,65,60];visual[p&~fg&(truth!=255)]=[65,145,240];panels.append(Image.fromarray(visual))
  page=Image.new('RGB',(1536,670),(25,27,30));draw=ImageDraw.Draw(page)
  for j,(p,label) in enumerate(zip([Image.fromarray(rgb),*panels],['Source','Forward baseline: red FN / blue FP',mode+': red FN / blue FP'])):
   overview=p.copy();overview.thumbnail((512,288));page.paste(overview,(j*512,25));page.paste(p.crop(box),(j*512,345));draw.text((j*512+6,6),label,fill='white',font=font)
  draw.text((6,320),f'{seq} frame{i}; fixed rule bottom-center 512x320 crop at native100% {box}; no shadow GT',fill='white',font=font)
  page.save(pred/f'{i:05d}-comparison.png')
out.write_text(json.dumps({'mode':mode,'split':split,'sequences':summaries,'later_labels_evaluation_only':True},ensure_ascii=False,indent=2)+'\n')
