"""Show the worst false-consistent case, keeping the whole-field score intact."""
from pathlib import Path
import json,numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;e=np.load(Q/'spring-first-error-fields.npz');forward=np.load(Q/'dense-flow-first/forward.npz')['flow']
eligible=e['false_trusted']&(e['phase_spread']<=.1);assert eligible.any()
flat=np.argmax(np.where(eligible,e['min_error'],-1));y,x=np.unravel_index(flat,e['min_error'].shape);h,w=e['min_error'].shape
case={'selection_rule':'maximum independent GT min4 error among cycle<=0.3 supported predictions with four GT phases agreeing within0.1px',
    'source_pixel':[int(x),int(y)],'prediction_vector_native_px':forward[y,x].tolist(),'actual_cycle_px':float(e['cycle'][y,x]),
    'GT_min4_error_px':float(e['min_error'][y,x]),'GT_max4_error_px':float(e['max_error'][y,x]),'GT_phase_spread_px':float(e['phase_spread'][y,x]),
    'not_used_to_tune_model_or_gate':True,'confidence_does_not_equal_independent_correctness':True}
p=Q/'worst-false-consistency-case.json';assert not p.exists();p.write_text(json.dumps(case,indent=2)+'\n')
rgb=np.asarray(Image.open(Q/'public-data/spring-first-pair/frames/0001.png').convert('RGB'));marked=rgb.copy();marked[e['false_trusted']]=[240,65,60]
x0=max(0,min(w-512,int(x)-256));y0=max(0,min(h-320,int(y)-160));box=(x0,y0,x0+512,y0+320)
page=Image.new('RGB',(1024,710),(25,27,30));d=ImageDraw.Draw(page);font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',12)
for j,(pixels,label) in enumerate([(rgb,'Rendered source / fixed first pair'),(marked,'RED:low cycle but wrong independent GT')]):
    image=Image.fromarray(pixels);overview=image.copy();overview.thumbnail((512,288));page.paste(overview,(j*512,25));crop=image.crop(box);dc=ImageDraw.Draw(crop);px,py=int(x)-x0,int(y)-y0;dc.rectangle((px-5,py-5,px+5,py+5),outline=(245,195,55),width=1);page.paste(crop,(j*512,350));d.text((j*512+5,5),label,font=font,fill='white')
d.text((5,320),f'Worst false-consistent case / native100%{box} / GT phases agree / no cropped error omitted',font=font,fill='white')
d.text((5,680),f'Pixel({x},{y}):cycle {case["actual_cycle_px"]:.3f}px; GT error {case["GT_min4_error_px"]:.3f}px; not cleaned RGB',font=font,fill='white')
p=Q/'false-consistency-risk.png';assert not p.exists();page.save(p);print(json.dumps(case,indent=2))
