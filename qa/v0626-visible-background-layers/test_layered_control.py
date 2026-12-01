"""Conditional geometry+RGB control: perfect visible labels, no empty input."""
from pathlib import Path
import argparse,json,hashlib,sys
import cv2,numpy as np
from PIL import Image,ImageDraw
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path[:0]=[str(Q),str(W),str(W/'qa/v0625-real-dense-correspondence')]
from background_layers import VisibleBackgroundLayers
from dense_evidence import sample,footprint_clear
from imaging import linear,encode
cv2.setNumThreads(1);rng=np.random.default_rng(62601)
protocol=json.loads((Q/'protocol-before-controls.json').read_text())
parser=argparse.ArgumentParser();parser.add_argument('--output',default='controls-expanded');args=parser.parse_args()
correction=json.loads((Q/'knot-coverage-correction.json').read_text())
assert correction['method_SHA256']==hashlib.sha256((Q/'background_layers.py').read_bytes()).hexdigest()
dest=Q/args.output;assert dest.parent==Q;dest.mkdir(exist_ok=False)
h,w=384,640;yy,xx=np.mgrid[:h,:w]
texture=rng.integers(35,220,(h,w,3),dtype=np.uint8)
texture=cv2.GaussianBlur(texture,(3,3),0) # Generated scene texture, not an output operation.
car=(xx>=40)&(xx<340)&(yy>=30)&(yy<160)
water=(xx>=430)&(xx<615)&(yy>=35)&(yy<190)
layer=np.where(car,1,2);shifts=[{1:0,2:0},{1:3,2:1},{1:-3,2:2},{1:4,2:-1}]
actors=[(270,245),(65,250),(470,265),(550,260)]
frames=[];blocked=[];objects=[];shadows=[]
for i,(cx,cy) in enumerate(actors):
 source=texture.copy()
 for k in [1,2]:
  dx=shifts[i][k];warped=np.roll(texture,dx,axis=1);source[layer==k]=warped[layer==k]
 wave=(130+80*np.sin(xx/8+i*1.6)+20*np.cos(yy/12+i)).clip(0,255).astype(np.uint8)
 source[water]=np.stack([wave,wave,np.minimum(wave.astype(int)+20,255)],-1)[water]
 mask=np.zeros((h,w),np.uint8)
 # Complete visible body, two legs, bicycle/stroller frame and thin wheels.
 cv2.circle(mask,(cx,cy-40),10,1,-1);cv2.rectangle(mask,(cx-12,cy-29),(cx+12,cy+12),1,-1)
 cv2.line(mask,(cx-8,cy+10),(cx-21,cy+63),1,6);cv2.line(mask,(cx+8,cy+10),(cx+22,cy+60),1,6)
 cv2.circle(mask,(cx-27,cy+57),23,1,3);cv2.circle(mask,(cx+30,cy+57),23,1,3)
 for p0,p1 in [((cx-27,cy+57),(cx+7,cy+21)),((cx+7,cy+21),(cx+30,cy+57)),((cx-27,cy+57),(cx+30,cy+57))]:cv2.line(mask,p0,p1,1,3)
 shadow=np.zeros((h,w),np.uint8);cv2.ellipse(shadow,(cx+12,cy+80),(62,10),0,0,360,1,-1)
 source[shadow>0]=(source[shadow>0].astype(float)*.45).astype(np.uint8);source[mask>0]=[185,45,40]
 frames.append(source);objects.append(mask>0);shadows.append(shadow>0);blocked.append((mask|shadow)>0)
 Image.fromarray(source).save(dest/f'input-{i}.png')
# Declared before any fit: complete actor and hard shadow, plus separate static car and water controls.
box=[185,180,365,355];gx,gy=np.meshgrid(np.arange(box[0],box[2]),np.arange(box[1],box[3]));query=np.column_stack([gx.ravel(),gy.ravel()])
cx,cy=np.meshgrid(np.arange(75,305),np.arange(65,130));car_query=np.column_stack([cx.ravel(),cy.ravel()])
reports=[];donors=[]
for i in [1,2,3]:
 ay,ax=np.mgrid[12:h-12:12,12:w-12:12];p=np.column_stack([ax.ravel(),ay.ravel()]).astype(float)
 label=layer[p[:,1].astype(int),p[:,0].astype(int)];q=p.copy();q[:,0]+=[shifts[i][int(k)] for k in label]
 visible=footprint_clear(blocked[0]|water,p)&footprint_clear(blocked[i]|water,q)
 p,q=p[visible],q[visible];discovery=((np.floor(p[:,0]/64)+np.floor(p[:,1]/64)).astype(int)%2)==0
 np.savez_compressed(dest/f'anchors-source-{i}.npz',p=p,q=q,discovery=discovery)
 forward=VisibleBackgroundLayers(p,q,(h,w),discovery=discovery)
 reverse=VisibleBackgroundLayers(q,p,(h,w),discovery=discovery)
 a=forward.predict(query);b=reverse.predict(a['mapping']);expected=query+np.array([shifts[i][2],0])
 error=np.linalg.norm(a['mapping']-expected,axis=-1);cycle=np.linalg.norm(b['mapping']-query,axis=-1)
 ca=forward.predict(car_query);car_error=np.linalg.norm(ca['mapping']-(car_query+[shifts[i][1],0]),axis=-1)
 rgb,valid=sample(linear(frames[i]),a['mapping']);clear=footprint_clear(blocked[i],a['mapping'])
 record={'source':i,'visible_anchors':len(p),'layers':len(forward.models),'complete_target_supported':bool(a['supported'].all()),
  'reverse_target_supported':bool(b['supported'].all()),'max_native_error':float(np.nanmax(error)),
  'max_actual_cycle':float(np.nanmax(cycle)),'car_supported':bool(ca['supported'].all()),'car_max_error':float(np.nanmax(car_error)),
  'three_source_colour_footprint_clear':bool(clear.all()),'foreground_in_input':int(objects[i].sum()),'shadow_in_input':int(shadows[i].sum())}
 record['passed']=bool(a['supported'].all() and b['supported'].all() and np.isfinite(error).all() and error.max()<=.5 and cycle.max()<=.3
  and ca['supported'].all() and car_error.max()<=.5 and clear.all() and valid.all() and len(forward.models)>=2)
 reports.append(record);donors.append(rgb);print(json.dumps(record),flush=True)
 if not record['passed']:
  (dest/'first-failure.json').write_text(json.dumps({'reports':reports,'conditional_geometry_control_not_real_photo':True},indent=2)+'\n')
  raise AssertionError('First layered visible-background control failed; preserve it')
candidate=np.mean(donors,axis=0).reshape(box[3]-box[1],box[2]-box[0],3)
clean=linear(texture)[box[1]:box[3],box[0]:box[2]]
code_error=float(np.abs(encode(candidate).astype(float)-encode(clean).astype(float)).max())
assert code_error<=2
output=frames[0].copy();output[box[1]:box[3],box[0]:box[2]]=encode(candidate)
target=objects[0]|shadows[0];outside=np.ones((h,w),bool);outside[box[1]:box[3],box[0]:box[2]]=False
assert np.array_equal(output[outside],frames[0][outside])
assert all(np.any(v) for v in objects) and all(np.any(v) for v in shadows)
Image.fromarray(output).save(dest/'conditional-after.png')
canvas=Image.new('RGB',(w*2,h+46),'#191b1e');canvas.paste(Image.fromarray(frames[0]),(0,24));canvas.paste(Image.fromarray(output),(w,24))
draw=ImageDraw.Draw(canvas);draw.text((6,5),'GENERATED input / foreground and attached shadow',fill='white');draw.text((w+6,5),'Background-layer source sampling / conditional control',fill='white')
draw.text((6,h+28),'No empty input. Known labels/anchor geometry supplied. NOT a real-photo or trained-segmentation result.',fill='white');canvas.save(dest/'conditional-before-after.png')
result={'reports':reports,'max_export_code_error_in_complete_target':code_error,'outside_target_unchanged':True,
 'static_car_details_unchanged':bool(np.array_equal(output[car],frames[0][car])),
 'water_not_registered_or_reclassified_as_foreground':bool(np.array_equal(output[water],frames[0][water])),
 'perfect_visible_labels_and_analytical_anchor_locations_supplied':True,'not_end_to_end_segmentation_or_real_photo':True}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
