"""All26fixed native windows, entire scopes and full failed stencil retained."""
from pathlib import Path
import hashlib,json,sys
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(W),str(W/'qa/v0625-real-dense-correspondence')]
from dense_evidence import sample,project
from imaging import linear,encode
plan=json.loads((Q/'real-observations/frozen-background-observations-before-fit.json').read_text())
trial=json.loads((Q/'real-rgb-trial/result.json').read_text());windows=json.loads((W/'qa/v0610-instance-ownership/whole-instance-candidate-fixed-windows.json').read_text())
dest=Q/'comparisons';dest.mkdir(exist_ok=False);records=[]
fontpath='/System/Library/Fonts/STHeiti Medium.ttc';font=ImageFont.truetype(fontpath,15)
def lines(text,font,width):
 out=[];word=''
 for char in text:
  if word and font.getlength(word+char)>width:out.append(word);word=char
  else:word+=char
 if word:out.append(word)
 return out
for scene in 'ab':
 x,y,r,b=plan['scenes'][scene]['box'];root=Q/'real-rgb-trial'/scene
 original=np.asarray(Image.open(W/'qa/v0610-instance-ownership/composed-whole'/scene/'output.png').convert('RGB'))
 before=original.copy();after=original.copy()
 before[y:b,x:r]=np.asarray(Image.open(root/'camera-only-before.png'));after[y:b,x:r]=np.asarray(Image.open(root/'background-layers-proposal-REJECTED.png'))
 for index,row in enumerate(windows):
  if row['scene']!=scene:continue
  box=row['box'];a=Image.fromarray(before).crop(box);c=Image.fromarray(after).crop(box);width,height=a.size
  titlefont=ImageFont.truetype(fontpath,min(17,max(10,width//8)))
  descriptions=[f'{scene.upper()} · {row["window"]} · 原生100% · 同一固定位置',
   '同24帧、主图0、帧序和选区。候选未采用，完整腿脚轮架、阴影和接缝仍未过门。',
   '两侧使用相同掩膜与时间融合，仅比较原相机映射和可见背景网格。没有羽化或模糊输出。']
  caption=[]
  for description in descriptions:caption.extend(lines(description,font,max(1,width*2-14)))
  page=Image.new('RGB',(width*2,height+36+len(caption)*21+10),'#191b1e');d=ImageDraw.Draw(page)
  d.text((5,5),'原相机映射',font=titlefont,fill='white');d.text((width+5,5),'背景网格候选',font=titlefont,fill='#eabb7b')
  page.paste(a,(0,30));page.paste(c,(width,30))
  for i,text in enumerate(caption):d.text((6,height+36+i*21),text,font=font,fill='#eabb7b' if i==1 else '#d4d8df')
  path=dest/f'{index:02d}-{scene}-{row["window"]}-100pct.png';page.save(path)
  av=np.asarray(a).astype(float);cv=np.asarray(c).astype(float)
  records.append({'scene':scene,'window':row['window'],'box':box,'native_display_scale':1,
   'path':str(path.relative_to(Q)),'changed_pixels_not_accuracy':int(np.any(av!=cv,axis=-1).sum()),
   'max_code_difference_not_quality':float(np.abs(av-cv).max()),'mean_code_difference_not_quality':float(np.abs(av-cv).mean())})
assert len(records)==26
(dest/'all26-fixed-window-records.json').write_text(json.dumps({'records':records,'not_full_cleanup_pass':True},indent=2)+'\n')

# Whole original fixed B23 window, including every unsupported pixel.
box=[180,470,440,665];x,y,r,b=box;h,w=b-y,r-x;yy,xx=np.mgrid[y:b,x:r];grid=np.column_stack([xx.ravel(),yy.ravel()])
old=Q.parent/'v0625-real-dense-correspondence';oldplan=json.loads((old/'fixed-plan-before-inference.json').read_text());H=np.asarray(oldplan['scenes']['b']['frames']['23']['base_source_to_main'])
source=np.asarray(Image.open(plan['scenes']['b']['rows'][0]['RGB']).convert('RGB'))
reference=np.asarray(Image.open(plan['scenes']['b']['rows'][23]['RGB']).convert('RGB'))
rawref=project(np.linalg.inv(H),grid)
flow=np.load(old/'dense-first/b-23-00/forward.npz')['flow'];delta,_=sample(flow,rawref);fgmap=rawref+delta
values,_=sample(linear(source),fgmap);fgimage=Image.fromarray(encode(values).reshape(h,w,3))
new=np.load(Q/'stroller-exclusive-background-map.npz');mapping=new['mapping'];support=new['supported']
values,valid=sample(linear(source),mapping.reshape(-1,2));values=np.nan_to_num(values);pixel=encode(values).reshape(h,w,3)
known=support&valid.reshape(h,w);checker=np.where(((xx//9+yy//9)%2)[...,None],np.array([65,56,43]),np.array([30,32,36]))
pixel[~known]=checker[~known]
refvalues,_=sample(linear(reference),rawref);refimage=Image.fromarray(encode(refvalues).reshape(h,w,3))
page=Image.new('RGB',(w*3,h+105),'#191b1e');d=ImageDraw.Draw(page)
for i,(im,title) in enumerate([(refimage,'验证参考23'),(fgimage,'上轮人物光流：已拒绝'),(Image.fromarray(pixel),'本轮背景网格：未知区保留')]):
 page.paste(im,(i*w,28));d.text((i*w+5,5),title,font=font,fill='white')
d.text((5,h+37),f'原窗口50,700px；网格有支持 {int(known.sum()):,}px；未知 {int((~known).sum()):,}px，不以空白冒称清除。',font=font,fill='#eabb7b')
d.text((5,h+59),'100%主图0坐标格。仅比较同一来源的运动映射，不是最终清除成片。',font=font,fill='white')
d.text((5,h+81),'没有把未知区裁掉，也没有靠模糊、羽化或生成背景补齐。',font=font,fill='white')
page.save(dest/'b23-whole-stencil-flow-vs-background-100pct.png')
gyx,gxx=np.gradient(mapping[...,0]);gyy,gxy=np.gradient(mapping[...,1]);det=gxx*gyy-gyx*gxy;defined=np.isfinite(det)&known
oldm=fgmap.reshape(h,w,2);dyx,dxx=np.gradient(oldm[...,0]);dyy,dxy=np.gradient(oldm[...,1]);old_det=dxx*dyy-dyx*dxy
audit={'box':box,'full_pixels':h*w,'old_dense_nonpositive_Jacobian':int((old_det<=0).sum()),
 'new_mapping_supported':int(known.sum()),'new_mapping_unknown':int((~known).sum()),'new_J_defined_supported':int(defined.sum()),
 'new_nonpositive_J_on_defined_support':int(((det<=0)&defined).sum()),
 'full_window_success':False,'unknown_pixels_are_not_deleted_or_claimed_as_correct':True}
(dest/'stencil-before-after-audit.json').write_text(json.dumps(audit,indent=2)+'\n')
print(json.dumps({'native_windows':len(records),'whole_stencil':audit},indent=2))
