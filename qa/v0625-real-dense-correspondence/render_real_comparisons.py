"""Fixed real-source geometry diagnostics, explicitly not cleaned photographs."""
from pathlib import Path
import argparse,hashlib,json,sys
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W))
from dense_evidence import sample,project,footprint_clear
from imaging import linear,encode
plan=json.loads((Q/'fixed-plan-before-inference.json').read_text())
result=json.loads((Q/'real-corrected-evaluation/result.json').read_text())
windows=json.loads((W/'qa/v0610-instance-ownership/whole-instance-candidate-fixed-windows.json').read_text())
parser=argparse.ArgumentParser();parser.add_argument('--chart-only',action='store_true');args=parser.parse_args()
dest=Q/'comparisons-corrected'
if args.chart_only:assert dest.is_dir()
else:dest.mkdir(exist_ok=False)
font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',12)
small=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',11)
title=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',16)
chart=Image.new('RGB',(1320,720),'#191b1e');d=ImageDraw.Draw(chart)
d.text((20,15),'All SIX fixed real pairs / same independent observations / lower is better',font=title,fill='white')
colors=['#80b5dd','#f1b66a']
for col,(metric,limit,label) in enumerate([('mean',.32,'Mean disagreement (native px)'),('max',2.7,'Maximum disagreement (native px)')]):
 left=95+col*650;top=85;bottom=520;width=560
 d.text((left,53),label,font=title,fill='white')
 for tick in range(5):
  value=limit*tick/4;y=bottom-int((bottom-top)*value/limit)
  d.line((left,y,left+width,y),fill='#383c43');d.text((left-62,y-7),f'{value:.3f}',font=small,fill='#b8bec8')
 for i,row in enumerate(result['pairs']):
  x=left+i*92+17
  values=[row['original_camera_vs_independent_observations'][metric],row['dense_vs_independent_observations'][metric]]
  label_top=bottom-int((bottom-top)*max(values)/limit)
  for j,value in enumerate(values):
   h=int((bottom-top)*value/limit);x0=x+j*28
   d.rectangle((x0,bottom-h,x0+22,bottom),fill=colors[j]);d.text((x0-1,label_top-(34 if j==0 else 15)),f'{value:.3f}',font=small,fill=colors[j])
  d.text((x-10,bottom+12),row['id'],font=small,fill='white')
 d.rectangle((left,565,left+18,579),fill=colors[0]);d.text((left+25,562),'Original frozen camera mapping',font=font,fill='white')
 d.rectangle((left,590,left+18,604),fill=colors[1]);d.text((left+25,587),'New dense candidate (REJECTED)',font=font,fill='white')
d.text((20,635),'32,880 prior observation challenges;277 low-cycle conflicts; no absolute geometry GT.',font=title,fill='white')
d.text((20,664),'B group worse on every pair. Zero complete observation gates. NO cleanup or release pass.',font=title,fill='#f1b66a')
chart_path=dest/'all-six-real-comparison-final.png';assert not chart_path.exists();chart.save(chart_path)
if args.chart_only:sys.exit(0)

# Original named windows, fixed before this model; no best-window search.
requests=[('a-00-23','both_legs_and_feet'),('a-00-23','parked_white_SUV_rear_wheel'),
 ('b-23-00','B23_complete_stroller_legs'),('b-23-22','left_water_existing_expanded'),
 ('b-23-22','static_right_pavilion')]
records=[]
for pid,name in requests:
 pair=next(p for p in plan['pairs'] if p['id']==pid);meta=plan['scenes'][pair['scene']];rows=meta['frames']
 frame0=rows[str(pair['reference'])];frame1=rows[str(pair['source'])]
 ref=np.asarray(Image.open(frame0['path']).convert('RGB'));src=np.asarray(Image.open(frame1['path']).convert('RGB'))
 box=next(r['box'] for r in windows if r['scene']==pair['scene'] and r['window']==name)
 x,y,r,b=box;hh,ww=b-y,r-x;yy,xx=np.mgrid[y:b,x:r];grid=np.column_stack([xx.ravel(),yy.ravel()])
 Href=np.asarray(frame0['base_source_to_main']);Hs=np.asarray(frame1['base_source_to_main'])
 start=project(np.linalg.inv(Href),grid);old=project(np.linalg.inv(Hs),grid)
 with np.load(Q/'dense-first'/pid/'forward.npz') as f:delta,ok=sample(f['flow'],start)
 new=start+delta
 rendered=[]
 for rgb,pts in [(ref,start),(src,old),(src,new)]:
  value,valid=sample(linear(rgb),pts);rendered.append(Image.fromarray(encode(value).reshape(hh,ww,3)))
 with np.load(frame1['exclusion']) as a:blocked=a['foreground']|a['manual_keep']
 oldhit=~footprint_clear(blocked,old);newhit=~footprint_clear(blocked,new)
 canvas=Image.new('RGB',(ww*3,hh+104),'#191b1e');draw=ImageDraw.Draw(canvas)
 for j,(im,label) in enumerate(zip(rendered,['Verification reference','Original camera sample','Dense sample / REJECTED'])):
  canvas.paste(im,(j*ww,25));draw.text((j*ww+4,6),label,font=small,fill='white')
 draw.text((5,hh+34),f'{pid} / {name}',font=small,fill='white')
 draw.text((5,hh+52),'100% main0 grid. Geometry diagnostic; NOT a cleanup.',font=small,fill='white')
 draw.text((5,hh+70),f'Excluded-source footprint hits old/new:{int(oldhit.sum())}/{int(newhit.sum())}',font=small,fill='#f1b66a')
 draw.text((5,hh+87),'Same24frames, brush, main0; no blur or final change.',font=small,fill='white')
 p=dest/(pid+'-'+name+'.png');canvas.save(p)
 records.append({'pair':pid,'fixed_window':name,'box':box,'display_scale':1,'main0_grid':True,
  'new_source_samples_not_authorized_for_removal':True,'source_exclusion_footprint_old':int(oldhit.sum()),
  'source_exclusion_footprint_new':int(newhit.sum()),'path':str(p.relative_to(Q))})
(dest/'fixed-window-records.json').write_text(json.dumps({'all_windows_fixed_before_model':True,'not_cleaned_photographs':True,'records':records},indent=2)+'\n')
print(json.dumps(records,indent=2))
