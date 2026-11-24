from pathlib import Path
import json
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1]
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',15)
rows=[]
for key,i,box in [('b',20,[380,420,620,650]),('b',22,[150,360,400,560]),('b',23,[150,360,400,560]),('a',8,[2500,930,2670,1100])]:
    meta=json.loads((W/'qa/v0607-cohort-continuity/cache'/key/'meta.json').read_text());ox,oy,_,_=meta['box'];x,y,r,b=box;local=(slice(y-oy,b-oy),slice(x-ox,r-ox))
    rgb=np.load(W/'qa/v0608-region-cohorts/plans-local'/key/'rgb.npy',mmap_mode='r');e=np.load(W/'qa/v0608-region-cohorts/plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r');sem=np.load(W/'qa/v0609-surface-consensus/semantic-motion'/key/'semantic.npy',mmap_mode='r')
    source=np.array(rgb[(i,)+local]);selected=~np.array(e[(i,)+local]);semantic=np.array(sem[(i,)+local]);parts=[source,source.copy(),source.copy()]
    for arr,mask,color in [(parts[1],selected,[255,80,80]),(parts[2],semantic,[60,220,255])]:
        arr[mask]=(arr[mask].astype(float)*.65+np.array(color)*.35).astype(np.uint8)
    h,w=source.shape[:2];page=Image.new('RGB',(3*w,h+60),'#191919');d=ImageDraw.Draw(page)
    for index,(part,title) in enumerate(zip(parts,['原帧 '+str(i),'旧实际排除范围','独立自动语义'])):
        page.paste(Image.fromarray(part),(index*w,28));d.text((index*w+4,4),title,fill='white',font=font)
    d.text((4,h+34),f'{key.upper()} / {box} / 100% / 仅诊断叠层',fill='white',font=font)
    path=Q/('%s-%02d-inputs.png'%(key,i));page.save(path);rows.append(str(path.relative_to(Q)))
(Q/'input-review.json').write_text(json.dumps(rows,indent=2)+'\n')
