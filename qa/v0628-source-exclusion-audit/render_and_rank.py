"""QA0628: reason-coloured overlay on all 26 fixed windows at native 100%, and per-target ranking."""
from pathlib import Path
import json,resource,sys,time
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];OLD=W/'qa/v0626-visible-background-layers';clock=time.monotonic()
def js(p):return json.loads(Path(p).read_text())
def save(path,value):
 path=Path(path);assert not path.exists(),path;path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
plan=js(OLD/'real-observations/frozen-background-observations-before-fit.json');audit=js(Q/'exclusion-audit.json')
REASONS=audit['reasons'];BIT={r:1<<k for k,r in enumerate(REASONS)}
windows=js(W/'qa/v0610-instance-ownership/whole-instance-candidate-fixed-windows.json');assert len(windows)==26
# Category per gap pixel. Colours are diagnostic overlays only.
CAT={'visibility_rgb_evidence':(60,220,90),'visibility_rgb_contradicted_or_unknown':(240,200,40),'shadow_only':(255,120,30),
     'needs_two_or_more_reasons':(220,60,220)}
fontpath='/System/Library/Fonts/STHeiti Medium.ttc';font=ImageFont.truetype(fontpath,14)
OUT=sys.argv[1] if len(sys.argv)>1 else 'comparisons';FIRST=OUT=='comparisons';dest=Q/OUT;dest.mkdir(exist_ok=False);records=[];category_counts={};ranking=[]
for scene in 'ab':
 x,y,r,b=plan['scenes'][scene]['box'];z=np.load(Q/scene/'gap-exclusion-bits.npz');e=np.load(Q/scene/'rgb-evidence.npz')
 gy,gx,bits,eligible=z['gy'],z['gx'],z['bits'],z['eligible'];rgbfp=e['rgb_false_positive_evidence'];n=eligible.sum(0)
 vis=bits==BIT['visibility'];sh=bits==BIT['shadow']
 vis_ok=(n+vis.sum(0))>=3;vis_ev=(n+(vis&rgbfp).sum(0))>=3;sh_ok=(n+sh.sum(0))>=3
 cat=np.full(len(gy),'needs_two_or_more_reasons',object)
 cat[sh_ok&~vis_ok]='shadow_only';cat[vis_ok]='visibility_rgb_contradicted_or_unknown';cat[vis_ev]='visibility_rgb_evidence'
 category_counts[scene]={k:int((cat==k).sum()) for k in CAT}
 canvas=np.zeros(Image.open(W/'qa/v0610-instance-ownership/composed-whole'/scene/'output.png').size[::-1]+(3,),np.uint8);hit=np.zeros(canvas.shape[:2],bool)
 for k,col in CAT.items():
  m=cat==k;canvas[gy[m]+y,gx[m]+x]=col;hit[gy[m]+y,gx[m]+x]=True
 full=np.asarray(Image.open(W/'qa/v0610-instance-ownership/composed-whole'/scene/'output.png').convert('RGB')).copy()
 full[y:b,x:r]=np.asarray(Image.open(OLD/'real-rgb-trial'/scene/'camera-only-before.png'))
 over=full.copy();over[hit]=(0.35*full[hit]+0.65*canvas[hit]).astype(np.uint8)
 for index,row in enumerate(windows):
  if row['scene']!=scene:continue
  box=row['box'];a=Image.fromarray(full).crop(box);c=Image.fromarray(over).crop(box);wd,ht=a.size
  hx=hit[box[1]:box[3],box[0]:box[2]];cw=canvas[box[1]:box[3],box[0]:box[2]]
  counts={k:int((hx&np.all(cw==np.array(v),-1)).sum()) for k,v in CAT.items()}
  PW=max(wd*2,760);top=48 if not FIRST else 28
  page=Image.new('RGB',(PW,ht+top+2+5*19+10),'#191b1e');d=ImageDraw.Draw(page)
  if FIRST:
   d.text((5,5),f'{scene.upper()} {row["window"]} 原相机前图 100%',font=font,fill='white');d.text((wd+5,5),'缺三来源像素：排除原因（诊断叠加）',font=font,fill='#eabb7b')
  else:
   d.text((5,4),f'{scene.upper()} · {row["window"]} · 原生100%',font=font,fill='white');d.text((5,25),'左：原相机前图　右：缺三来源像素的排除原因（诊断叠加）',font=font,fill='#eabb7b')
  page.paste(a,(0,top));page.paste(c,(wd,top));ht=ht+top-28
  labels=[('visibility_rgb_evidence','仅可见性排除，RGB与全部合格帧一致可达3源'),('visibility_rgb_contradicted_or_unknown','仅可见性排除可达3源，但RGB证据不足或矛盾'),
          ('shadow_only','仅阴影建议排除可达3源'),('needs_two_or_more_reasons','需两种以上原因同时为误报')]
  for i,(k,t) in enumerate(labels):
   yy=ht+34+i*19;d.rectangle([6,yy+3,18,yy+15],fill=CAT[k]);d.text((24,yy),f'{t}：{counts[k]}px',font=font,fill='#d4d8df')
  d.text((6,ht+34+4*19),'仅诊断，未改变任何资格；不是清除通过。',font=font,fill='#eabb7b')
  path=dest/f'{index:02d}-{scene}-{row["window"]}-reasons-100pct.png';page.save(path)
  records.append({'scene':scene,'window':row['window'],'box':box,'native_display_scale':1,'path':str(path.relative_to(Q)),'gap_pixels_by_category':counts})
 # Per-target ranking with RGB-evidence-backed counts.
 for t in audit['scenes'][scene]['targets']:
  ranking.append({**{k:t[k] for k in ('scene','source','world_box','pixels','gap_pixels','gap_with_1_eligible','gap_with_2_eligible','best_single_reason','remaining_after_best_single_reason')},
   'resolved_if_visibility_false_positive':t['resolved_if_single_reason_false_positive']['visibility'],
   'resolved_if_shadow_false_positive':t['resolved_if_single_reason_false_positive']['shadow']})
assert len(records)==26
save(dest/('all26-reason-overlay-records.json'),{'records':records,'category_counts':category_counts,'diagnosis_only':True})
ranking.sort(key=lambda t:(t['gap_pixels']>0,t['remaining_after_best_single_reason'],t['gap_pixels']))
if FIRST:save(Q/'target-ranking.json',{'targets':ranking,'note':'gap_pixels=0 means full three-source candidate coverage only, not cleanup acceptance; 0/53 accepted'})
print(json.dumps({'category_counts':category_counts,'windows':len(records),'seconds':round(time.monotonic()-clock,1),
 'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}),flush=True)
