"""Fine structure and lower-region failures stay separate from total IoU."""
from pathlib import Path
import sys,json,hashlib
import cv2,numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path.insert(0,str(W/'qa/v0620-component-validation'))
from baseline_components import metrics
mode,split=sys.argv[1:];assert mode in ['part-memory','peak-part-memory','native-temporal','native-temporal-observed','native-temporal-rgb','native-temporal-provenance'] and split in ['development','protection','holdout']
seqs=['stroller','bike-packing'] if split=='development' else ['scooter-black'] if split=='protection' else ['motorbike']
out=Q/f'{mode}-{split}-first-evaluation.json';assert not out.exists();summaries={}
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
for seq in seqs:
 if seq in ['stroller','bike-packing']:
  root=W/'qa/v0611-evidence-contract/external-evaluation'/seq;base=W/'qa/v0611-evidence-contract/memory-observation'/seq
 elif seq=='scooter-black':root=W/'qa/v0620-component-validation/holdout-sources/davis';base=W/'qa/v0620-component-validation/holdout-forward'
 else:root=Q/'sources'/seq;base=Q/'predictions/union'/seq
 pred=Q/'predictions'/mode/seq;frozen=json.loads((pred/'frozen-predictions.json').read_text());assert len(frozen['predictions'])==24
 records=[]
 def extra(mask,t):
  fg=(t>0)&(t<255);opened=cv2.morphologyEx(fg.astype('uint8'),cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(7,7))).astype(bool)
  slim=fg&~opened;lower=np.zeros_like(fg)
  for oid in np.unique(t):
   if oid in (0,255):continue
   obj=t==oid;yy,xx=np.nonzero(obj)
   if len(yy):lower[max(int(yy.min()),int(yy.max()-(yy.max()-yy.min()+1)*.35)):,:]|=obj[max(int(yy.min()),int(yy.max()-(yy.max()-yy.min()+1)*.35)):,:]
  return {'slim_FG_pixels':int(slim.sum()),'slim_FN':int((slim&~mask).sum()),'lower_FG_pixels':int(lower.sum()),'lower_FN':int((lower&~mask).sum())}
 for rec in frozen['predictions']:
  i=rec['index'];p=pred/f'{i:05d}.png';assert sha(p)==rec['prediction_sha256']
  t=np.asarray(Image.open(root/'evaluation-only-labels'/f'{i:05d}.png'));a=np.asarray(Image.open(p))>0;b=np.asarray(Image.open(base/f'{i:05d}.png'))>0
  records.append({'frame':i,'baseline':{**metrics(b,t),**extra(b,t)},'candidate':{**metrics(a,t),**extra(a,t)}})
 def summary(key):
  rows=[r[key] for r in records[1:]]
  return {**{name:sum(r[name] for r in rows) for name in ['FN','FP','slim_FN','lower_FN','slim_FG_pixels','lower_FG_pixels']},
    'mean_IoU':float(np.mean([r['IoU'] for r in rows])),'mean_boundary2px_recall':float(np.mean([r['thin_recall'] for r in rows])),
    'min_boundary2px_recall':min(r['thin_recall'] for r in rows),'frames_missing_FG':sum(r['FN']>0 for r in rows)}
 before,after=summary('baseline'),summary('candidate')
 gate=(after['FN']<before['FN'] and after['FP']<=before['FP'] and after['slim_FN']<=before['slim_FN'] and after['lower_FN']<=before['lower_FN'] and after['mean_boundary2px_recall']>=before['mean_boundary2px_recall'] and after['min_boundary2px_recall']>=before['min_boundary2px_recall'])
 summaries[seq]={'baseline':before,'candidate':after,'component_gate':gate,
  'frames_with_any_more_foreground_missed':[r['frame'] for r in records[1:] if r['candidate']['FN']>r['baseline']['FN']],
  'frames_with_more_geometric_thin_FG_missed':[r['frame'] for r in records[1:] if r['candidate']['slim_FN']>r['baseline']['slim_FN']],
  'strict_whole_annotated_visible_FG_retained':all(r['candidate']['FN']==0 for r in records),'rows':records,
  'geometric_thin_and_bottom_proxies_not_semantic_leg_wheel_labels':True,'no_shadow_or_final_RGB_or_unobserved_part_claim':True}
 print(seq,mode,json.dumps({k:v for k,v in summaries[seq].items() if k!='rows'}),flush=True)
 font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',12)
 for i in [8,16,23]:
  rgb=np.asarray(Image.open(root/'frames'/f'{i:05d}.jpg').convert('RGB'));t=np.asarray(Image.open(root/'evaluation-only-labels'/f'{i:05d}.png'));fg=(t>0)&(t<255)
  b=np.asarray(Image.open(base/f'{i:05d}.png'))>0;a=np.asarray(Image.open(pred/f'{i:05d}.png'))>0;yy,xx=np.nonzero(fg)
  h,w=fg.shape;x0=max(0,min(w-512,int((xx.min()+xx.max())/2)-256));y0=max(0,min(h-320,int(yy.max())-240));box=(x0,y0,x0+512,y0+320)
  panels=[Image.fromarray(rgb)]
  for p in [b,a]:
   v=rgb.copy();v[fg&~p]=[240,65,60];v[p&~fg&(t!=255)]=[65,145,240];panels.append(Image.fromarray(v))
  page=Image.new('RGB',(1536,670),(25,27,30));draw=ImageDraw.Draw(page)
  for j,(p,label) in enumerate(zip(panels,['Source','Union baseline: redFN / blueFP',mode+': redFN / blueFP'])):
   overview=p.copy();overview.thumbnail((512,288));page.paste(overview,(j*512,25));page.paste(p.crop(box),(j*512,345));draw.text((j*512+6,6),label,fill='white',font=font)
  draw.text((6,320),f'{seq} frame{i} / native100% {box} / no shadow GT / same seed union',fill='white',font=font);page.save(pred/f'{i:05d}-comparison.png')
out.write_text(json.dumps({'mode':mode,'split':split,'sequences':summaries,'later_labels_used_for_evaluation_only':True},indent=2)+'\n')
