"""QA0627: where could the mesh add support at all, and all 26 fixed windows at native 100%."""
from pathlib import Path
import json,resource,sys,time
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];OLD=W/'qa/v0626-visible-background-layers';clock=time.monotonic()
def js(p):return json.loads(Path(p).read_text())
def save(path,value):
 path=Path(path);assert not path.exists(),path;path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
plan=js(OLD/'real-observations/frozen-background-observations-before-fit.json');lock=js(Q/'lock-result.json')
windows=js(W/'qa/v0610-instance-ownership/whole-instance-candidate-fixed-windows.json');assert len(windows)==26
audit={}
for scene in 'ab':
 x,y,r,b=plan['scenes'][scene]['box'];OT=OLD/'real-rgb-trial'/scene
 domain=np.load(W/'qa/v0614-stable-geometry/exact-selection'/scene/'domain.npy')
 cam=np.load(OT/'same-camera-baseline-allowed.npy').sum(0);cand=np.load(OT/'candidate-allowed.npy').sum(0);cond=np.load(OT/'conditional-allowed.npy').sum(0)
 gap=domain&(cam<3)
 audit[scene]={'camera_unsupported_domain_pixels':int(gap.sum()),
  'of_which_mesh_proposal_count_ge3_ignoring_required_sources':int((gap&(cand>=3)).sum()),
  'of_which_conditional_geometry_count_ge3_ignoring_required_sources':int((gap&(cond>=3)).sum()),
  'camera_gap_count_histogram':{str(k):int((gap&(cam==k)).sum()) for k in range(3)},
  'mesh_proposal_count_in_gap_histogram':{str(k):int((gap&(np.minimum(cand,3)==k)).sum()) for k in range(4)},
  'mesh_supported_where_camera_supported':int((domain&(cam>=3)&(cand>=3)).sum()),
  'camera_supported_where_mesh_proposal_lacks_three':int((domain&(cam>=3)&(cand<3)).sum())}
 print(scene,json.dumps(audit[scene]),flush=True)
save(Q/'mesh-support-gap-audit.json',{'scenes':audit,'note':'counts of eligible original sources per pixel from frozen QA0626 stacks; not quality'})
dest=Q/'comparisons';dest.mkdir(exist_ok=False);records=[];fontpath='/System/Library/Fonts/STHeiti Medium.ttc';font=ImageFont.truetype(fontpath,15)
def lines(text,width):
 out=[];word=''
 for ch in text:
  if word and font.getlength(word+ch)>width:out.append(word);word=ch
  else:word+=ch
 return out+([word] if word else [])
for scene in 'ab':
 x,y,r,b=plan['scenes'][scene]['box'];OT=OLD/'real-rgb-trial'/scene
 original=np.asarray(Image.open(W/'qa/v0610-instance-ownership/composed-whole'/scene/'output.png').convert('RGB'))
 before=original.copy();mesh=original.copy();after=original.copy()
 before[y:b,x:r]=np.asarray(Image.open(OT/'camera-only-before.png'));mesh[y:b,x:r]=np.asarray(Image.open(OT/'background-layers-proposal-REJECTED.png'))
 after[y:b,x:r]=np.asarray(Image.open(Q/scene/'strict-locked.png'))
 for index,row in enumerate(windows):
  if row['scene']!=scene:continue
  box=row['box'];crops=[Image.fromarray(v).crop(box) for v in (before,mesh,after)];wd,ht=crops[0].size
  tf=ImageFont.truetype(fontpath,min(17,max(10,wd//8)))
  text=[f'{scene.upper()} · {row["window"]} · 原生100% · 同一固定位置',
   '左：原相机映射；中：QA0626背景网格候选（已拒绝）；右：QA0627选择锁定。右图与左图逐码相同，网格没有可采用的新支持。',
   '同24帧、主图0、掩膜和流水处理；无羽化、模糊、修色或生成补景。不是清除通过。']
  cap=[l for t in text for l in lines(t,max(1,wd*3-14))]
  page=Image.new('RGB',(wd*3,ht+36+len(cap)*21+10),'#191b1e');d=ImageDraw.Draw(page)
  for k,(c,title,col) in enumerate(zip(crops,['原相机映射','网格候选(拒绝)','选择锁定'],['white','#eabb7b','#9fd4a8'])):
   page.paste(c,(k*wd,30));d.text((k*wd+5,5),title,font=tf,fill=col)
  for i,t in enumerate(cap):d.text((6,ht+36+i*21),t,font=font,fill='#d4d8df')
  path=dest/f'{index:02d}-{scene}-{row["window"]}-100pct.png';page.save(path)
  bv,mv,av=(np.asarray(c).astype(float) for c in crops)
  records.append({'scene':scene,'window':row['window'],'box':box,'native_display_scale':1,'path':str(path.relative_to(Q)),
   'locked_vs_camera_changed_pixels':int(np.any(av!=bv,-1).sum()),'locked_vs_camera_max_code':float(np.abs(av-bv).max()),
   'mesh_vs_camera_changed_pixels_not_accuracy':int(np.any(mv!=bv,-1).sum()),'mesh_vs_camera_max_code_not_quality':float(np.abs(mv-bv).max())})
assert len(records)==26
save(dest/'all26-fixed-window-records.json',{'records':records,'not_full_cleanup_pass':True})
print(json.dumps({'windows':len(records),'locked_changed_total':sum(r['locked_vs_camera_changed_pixels'] for r in records),
 'seconds':round(time.monotonic()-clock,1),'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}),flush=True)
