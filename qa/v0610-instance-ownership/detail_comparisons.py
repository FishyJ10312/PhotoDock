"""Unscaled identical crops from real exports; include known failures."""
from pathlib import Path
import json
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1]
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',16)
rows=[]
for key,box,name,description in [
    ('a',[2507,930,2667,1090],'a-previous-dominant-seam','原最大接缝位置；局部改善，整段仍失败'),
    ('a',[2201,684,2361,844],'a-remaining-dominant-seam','本轮剩余最大接缝；未隐藏失败'),
    ('b',[420,494,580,654],'b-remaining-dominant-seam','原裤脚接缝改善；其它位置仍失败')]:
    before=Image.open(W/'qa/v0609-surface-consensus/composed-visibility'/key/'output.png').convert('RGB').crop(box)
    after=Image.open(Q/'composed-whole'/key/'output.png').convert('RGB').crop(box)
    width=max(310,before.width);out=Image.new('RGB',(2*width,before.height+105),'#191919');d=ImageDraw.Draw(out)
    for i,(image,label) in enumerate([(before,'上一轮 · QA0609'),(after,'候选 · QA0610 实际导出')]):
        out.paste(image,(i*width+(width-image.width)//2,28));d.text((i*width+6,4),label,fill='white',font=font)
    d.text((6,before.height+39),'100% 原像素 · '+description,fill='white',font=font)
    d.text((6,before.height+66),'相同24帧 / 主图0 / 笔画 / 对齐；未模糊或羽化',fill='#aaaaaa',font=font)
    path=Q/'comparisons'/(name+'.png');out.save(path)
    rows.append({'scene':key,'world_box':box,'file':str(path.relative_to(Q)),
                 'scale':1,'old_and_new_same_crop':True,'not_a_new_tuning_or_quality_window':True})
(Q/'detail-comparisons.json').write_text(json.dumps(rows,indent=2)+'\n')
