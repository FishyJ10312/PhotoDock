"""Explain whole-instance rejection without replacing it by local success counts."""
from pathlib import Path
import json,sys
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W))
import cv2,numpy as np
from PIL import Image
from brush_mask import rasterize_frame
from imaging import warp_exclusion_mask
out=[]
for key in 'ab':
    C=W/'qa/v0607-cohort-continuity';meta=json.loads((C/'cache'/key/'meta.json').read_text());x,y,r,b=meta['box']
    params=json.loads((W/'qa/v0530-public-track'/key/'manual-corrected-request.json').read_text())
    views=np.load(Q/'visibility-candidate'/key/'completed-background-visible.npy',mmap_mode='r')
    for i in range(24):
        masks=[]
        for folder in [W/'qa/v0604-temporal-completion/reobserved',Q/'context-observation']:
            mask=np.array(Image.open(folder/key/f'{i:02d}.png'))>0
            mask=rasterize_frame(params['remove_brush'],params['ids'][i],mask.shape,base=mask)
            matrix=meta['recipe']['transforms'][i]
            masks.append(warp_exclusion_mask(mask,None if matrix is None else np.asarray(matrix),mask.shape)[y:b,x:r])
        _,labels,stats,_=cv2.connectedComponentsWithStats((masks[0]&masks[1]).astype(np.uint8),8)
        for label in range(1,len(stats)):
            xx,yy,ww,hh,area=(int(v) for v in stats[label])
            if area<1000:continue
            region=labels[yy:yy+hh,xx:xx+ww]==label
            visible=np.asarray(views[:,yy:yy+hh,xx:xx+ww])[:,region].copy();visible[i]=False
            count=visible.sum(0)
            out.append({'scene':key,'source_index':i,'whole_component_pixels':area,
                        'world_box':[xx+x,yy+y,xx+ww+x,yy+hh+y],
                        'same_whole_clear_views':np.flatnonzero(visible.all(1)).tolist(),
                        'minimum_individual_pixel_clear_views':int(count.min()),
                        'pixels_without_three_measured_clear_views':int((count<3).sum()),
                        'pixels_without_even_one_measured_clear_view':int((count==0).sum()),
                        'not_proof_background_never_appeared_only_no_qualified_witness':True})
(Q/'whole-visible-background-coverage-audit.json').write_text(json.dumps(out,indent=2)+'\n')
for key in 'ab':
    rows=[r for r in out if r['scene']==key];failed=[r for r in rows if len(r['same_whole_clear_views'])<3]
    print(key,'large components',len(rows),'without common three',len(failed),
          'with some unobserved-qualified pixels',sum(r['pixels_without_even_one_measured_clear_view']>0 for r in failed),flush=True)
