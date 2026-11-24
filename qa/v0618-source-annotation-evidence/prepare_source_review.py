"""Source-only review sheets, without any predicted masks or fitted residuals."""
from pathlib import Path
import json
from PIL import Image,ImageDraw,ImageFont
from verify_inputs import verify,sha
Q=Path(__file__).resolve().parent;W=Q.parents[1]
before=verify();protocol=json.loads((Q/'protocol-before-source-review.json').read_text())
plan=json.loads((W/'qa/public-v0471/source-b/source-plan.json').read_text())
dest=Q/'source-review';dest.mkdir(exist_ok=False)
roi=protocol['native_ROI_xyxy'];x,y,r,b=roi
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',16)
rows=[];contact=Image.new('RGB',((r-x)*2,(b-y+42)*2),'#191919');draw=ImageDraw.Draw(contact)
for j,index in enumerate(protocol['fixed_frame_indices']):
    source=next(p for p in plan['frames'] if p['index']==index);path=Path(source['path'])
    assert sha(path)==source['sha256']
    image=Image.open(path).convert('RGB');crop=image.crop(roi);crop.save(dest/f'{index:02d}-native-crop.png')
    enlarged=crop.resize(((r-x)*3,(b-y)*3),resample=Image.Resampling.NEAREST)
    grid=Image.new('RGB',(enlarged.width+70,enlarged.height+80),'#191919');grid.paste(enlarged,(60,40));d=ImageDraw.Draw(grid)
    for gx in range(x,r+1,20):
        px=60+(gx-x)*3;d.line((px,40,px,40+enlarged.height),fill='#5c6466',width=1);d.text((px-16,15),str(gx),font=font,fill='white')
    for gy in range(y,b+1,20):
        py=40+(gy-y)*3;d.line((60,py,60+enlarged.width,py),fill='#5c6466',width=1);d.text((6,py-10),str(gy),font=font,fill='white')
    d.text((65,enlarged.height+50),f'原帧{index} · 原生坐标 · 300%最近邻仅供检查，非提升分辨率',font=font,fill='white')
    grid.save(dest/f'{index:02d}-source-grid-300pct.png')
    ox,oy=(j%2)*(r-x),(j//2)*(b-y+42)
    contact.paste(crop,(ox,oy+34));draw.text((ox+6,oy+5),f'原帧{index} · 100% · 仅原图，未叠模型/误差',font=font,fill='white')
    rows.append({'index':index,'source_path':str(path),'source_sha256':source['sha256'],'source_seconds':source['source_seconds'],
                 'native_dimensions':list(image.size),'crop_roi_xyxy':roi,'native_crop_sha256':sha(dest/f'{index:02d}-native-crop.png')})
contact.save(dest/'source-only-contact-100pct.png')
record={'input_contract':before,'protocol_sha256':sha(Q/'protocol-before-source-review.json'),'sources':rows,
        'source_only_annotation_before_new_solver':True,'no_model_masks_residuals_or_composites_used_for_review':True,
        'not_blind_data_or_full_shadow_ground_truth':True}
assert before==verify()
(dest/'frozen-source-review.json').write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps({'frames':[r['index']for r in rows],'ROI':roi,'source_identity_verified':True},indent=2))
