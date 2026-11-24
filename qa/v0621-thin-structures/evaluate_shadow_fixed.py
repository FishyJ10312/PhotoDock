"""First source-held-out score, after all 21 native predictions were sealed."""
from pathlib import Path
import json,hashlib
import cv2,numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;source=Q/'sources/soba-7722331';pred=Q/'predictions/shadow-fixed/soba-7722331'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
frozen=json.loads((pred/'frozen-predictions.json').read_text());assert len(frozen['records'])==21
out=Q/'shadow-fixed-independent-first-evaluation.json';assert not out.exists();rows=[]
font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',12)
for rec in frozen['records']:
    i=rec['frame'];p=pred/f'{i:05d}.png';assert sha(p)==rec['prediction_SHA256']
    m=np.asarray(Image.open(p))>0;obj=np.asarray(Image.open(source/'derived/object-inputs'/f'{i:05d}.png'))>0
    truth=np.asarray(Image.open(source/'derived/evaluation-only-shadow'/f'{i:05d}.png'))>0
    target=truth&~obj;neg=~(truth|obj)
    tp=int((m&target).sum());fn=int((target&~m).sum());fp=int((m&neg).sum())
    n,labels,stats,_=cv2.connectedComponentsWithStats(target.astype(np.uint8),8)
    comps=[{'component':key,'area':int(stats[key,4]),'missed':int((~m&(labels==key)).sum())}
           for key in range(1,n) if stats[key,4]>=16]
    rows.append({'frame':i,'raw_shadow_pixels':int(truth.sum()),'shadow_object_overlap':int((truth&obj).sum()),
        'target_shadow_outside_supplied_object':int(target.sum()),'TP':tp,'FN':fn,'FP_outside_annotation':fp,
        'precision':tp/max(tp+fp,1),'recall':tp/max(tp+fn,1),'whole_components':comps})
    if i in [0,10,20]:
        rgb=np.asarray(Image.open(source/'frames'/f'{i:05d}.jpg').convert('RGB'))
        gt=rgb.copy();gt[target]=[235,190,65];visual=rgb.copy();visual[target&~m]=[235,65,60];visual[m&target]=[60,205,125];visual[m&neg]=[65,145,240]
        yy,xx=np.nonzero(obj|target);h,w=obj.shape;x0=max(0,min(w-512,int((xx.min()+xx.max())/2)-256));y0=max(0,min(h-320,int(yy.max())-270));box=(x0,y0,x0+512,y0+320)
        page=Image.new('RGB',(1536,690),(25,27,30));draw=ImageDraw.Draw(page)
        for j,(im,label) in enumerate(zip([rgb,gt,visual],['Source / body-only: no extra shadow exclusion','Official shadow outside body / gold','Fixed model: greenTP / redFN / blueFP'])):
            panel=Image.fromarray(im);overview=panel.copy();overview.thumbnail((512,288));page.paste(overview,(j*512,26));page.paste(panel.crop(box),(j*512,350));draw.text((j*512+5,6),label,fill='white',font=font)
        draw.text((5,322),f'Independent source30 frame{i} native100%{box}; mask diagnostic, RGB was not cleaned',fill='white',font=font)
        draw.text((5,673),f'TP {tp} / missed {fn} / outside annotation FP {fp}; target body oracle supplied in all frames',fill='white',font=font)
        page.save(pred/f'{i:05d}-comparison.png')
total={key:sum(r[key] for r in rows) for key in ['raw_shadow_pixels','shadow_object_overlap','target_shadow_outside_supplied_object','TP','FN','FP_outside_annotation']}
total['precision']=total['TP']/max(1,total['TP']+total['FP_outside_annotation']);total['recall']=total['TP']/max(1,total['TP']+total['FN'])
result={'source':'SOBA-VID source30, Pexels7722331-segm1 tortoise, 1280x720 resized publication frames','frames':21,
    'baseline':'supplied object mask alone: zero extra shadow exclusions, not a B7 physical-head head-to-head',
    'baseline_extra_shadow_TP':0,'baseline_extra_shadow_FP':0,'baseline_shadow_FN':total['target_shadow_outside_supplied_object'],
    'candidate':total,'rows':rows,'first_source_level_project_holdout_score':True,'not_official_dataset_split_score':True,
    'model_frozen_SHA256':frozen['model_SHA256'],'hard_soft_not_separately_labeled':True,
    'hard_edges_source_qualified_only_on_frames':[0,10,20],'body_oracle_every_frame':True,
    'unannotated_area_not_certified_universally_shadow_free':True,
    'strict_complete_shadow_and_no_background_overexclusion_passed':total['FN']==0 and total['FP_outside_annotation']==0,
    'no_clean_RGB_or_background_visibility_claim':True,'production_integration':False}
out.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='rows'},indent=2))
