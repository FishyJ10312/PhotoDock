"""Same registered native crops; no upscaling, blur or output RGB cleaning."""
from pathlib import Path
import json
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',12)
page=Image.new('RGB',(1024,1120),(25,27,30));draw=ImageDraw.Draw(page)
dev=json.loads((Q/'native-temporal-provenance-development-first-evaluation.json').read_text())
for k,seq in enumerate(['bike-packing','stroller']):
    cmp=Image.open(Q/'predictions/native-temporal-provenance'/seq/'00016-comparison.png');top=k*365
    row=dev['sequences'][seq]['rows'][16];a,b=row['candidate'],row['baseline']
    draw.text((6,top+5),f'{seq} / frame16 / same native100% / red:missed body, blue:background misselected',font=font,fill='white')
    for j,side in enumerate(['baseline','candidate']):
        r=row[side];draw.text((j*512+6,top+25),f'{side}: FN{r["FN"]} / FP{r["FP"]} / slimFN{r["slim_FN"]}',font=font,fill='white')
        page.paste(cmp.crop(((j+1)*512,345,(j+2)*512,665)),(j*512,top+45))
root=Q/'sources/soba-7722331';i=10;rgb=np.asarray(Image.open(root/'frames'/f'{i:05d}.jpg').convert('RGB'))
obj=np.asarray(Image.open(root/'derived/object-inputs'/f'{i:05d}.png'))>0
target=(np.asarray(Image.open(root/'derived/evaluation-only-shadow'/f'{i:05d}.png'))>0)&~obj
prediction=np.asarray(Image.open(Q/'predictions/shadow-fixed/soba-7722331'/f'{i:05d}.png'))>0
before=rgb.copy();before[target]=[235,65,60];after=rgb.copy();after[target&~prediction]=[235,65,60];after[target&prediction]=[60,205,125];after[prediction&~(target|obj)]=[65,145,240]
top=730;draw.text((6,top+5),'Independent shadow source / frame10 / body selection given / green:correct extra shadow',font=font,fill='white')
draw.text((6,top+25),'Body-only baseline: all annotated shadow missed',font=font,fill='white');draw.text((518,top+25),'Fixed model: greenTP / redFN / blueFP',font=font,fill='white')
for j,panel in enumerate([before,after]):page.paste(Image.fromarray(panel).crop((100,318,612,638)),(j*512,top+45))
draw.text((6,1104),'MASK DIAGNOSTICS ONLY. These are NOT cleaned photographs. All candidates remain unadopted.',font=font,fill='white')
p=Q/'same-input-before-after.png';assert not p.exists();page.save(p)
