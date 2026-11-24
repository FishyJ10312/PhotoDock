"""Generated, known-ground-truth benchmark; never uses the user's photographs."""
import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import cv2
import numpy as np
from PIL import Image, ImageDraw
from imaging import align_to, linear, encode
from stacking import TemporalStack
from alignment_baseline_v031 import align_to as baseline


def scene(seed, size=(640,480)):
    rng = np.random.default_rng(seed)
    w,h=size
    noise = rng.integers(25,210,(h,w,3),dtype=np.uint8)
    image = Image.fromarray(cv2.GaussianBlur(noise,(7,7),1.3))
    draw=ImageDraw.Draw(image)
    for k in range(170):
        x,y=rng.integers(12,w-30),rng.integers(12,h-30)
        color=tuple(map(int,rng.integers(25,220,3)))
        if k%2: draw.ellipse((x,y,x+int(rng.integers(3,24)),y+int(rng.integers(3,24))),outline=color,width=2)
        else: draw.line((x,y,x+20,y+13),fill=color,width=2)
    draw.text((24,24),f'PHOTODOCK TEST CHART {seed}',fill='white')
    return np.array(image)


def endpoint_error(matrix, expected, shape):
    h,w=shape[:2]
    p=np.float32([[20,20],[w-21,20],[20,h-21],[w-21,h-21],[w/2,h/2]])[None]
    return float(np.linalg.norm(cv2.transform(p,np.array(matrix))-cv2.transform(p,expected),axis=-1).mean())


def run(output):
    output.mkdir(parents=True,exist_ok=True)
    rows=[]
    # Seeds and perturbations fixed independently of estimator internals.
    for seed in (11,29,67,101):
        base=scene(seed)
        h,w=base.shape[:2]
        for angle,dx,dy,gain in ((0,7,-5,1),(.45,2.4,-3.6,1),(-.8,-5.2,4.7,.8)):
            transform=cv2.getRotationMatrix2D((w/2,h/2),angle,1)
            transform[:,2]+=[dx,dy]
            other=cv2.warpAffine(base,transform,(w,h),flags=cv2.INTER_LINEAR)
            other=np.clip(other.astype(float)*gain,0,255).astype(np.uint8)
            row={'case':f'static-{seed}-{angle}','expected':cv2.invertAffineTransform(transform).tolist()}
            for name,fn in [('old',baseline),('new',align_to)]:
                try:
                    _,_,mat=fn(base,other)
                    row[name]={'error_px':endpoint_error(mat,np.array(row['expected']),base.shape)}
                except ValueError as e: row[name]={'rejected':str(e)}
            rows.append(row)
    for seed in (203,307,409,503):
        base=scene(seed)
        h,w=base.shape[:2]
        # A textured foreground moves independently; its ROI is user supplied.
        rng=np.random.default_rng(seed)
        patch=rng.integers(0,256,(240,330,3),dtype=np.uint8)
        base[110:350,150:480]=patch
        transform=np.float32([[1,0,3.3],[0,1,-2.4]])
        other=cv2.warpAffine(scene(seed),transform,(w,h))
        other[121:361,131:461]=patch
        row={'case':f'moving-subject-{seed}','expected':cv2.invertAffineTransform(transform).tolist()}
        for name,fn in [('old',baseline),('new',align_to)]:
            try:
                kw={'exclude_roi':[.19,.20,.77,.79]} if name=='new' else {}
                _,_,mat=fn(base,other,**kw)
                row[name]={'error_px':endpoint_error(mat,np.array(row['expected']),base.shape)}
            except ValueError as e: row[name]={'rejected':str(e)}
        rows.append(row)
    rejection=[]
    for name,a,b in [('flat',np.full((480,640,3),100,np.uint8),np.full((480,640,3),110,np.uint8)),
                      ('unrelated',scene(191),scene(919))]:
        try:
            align_to(a,b);rejection.append({'case':name,'rejected':False})
        except ValueError as e: rejection.append({'case':name,'rejected':True,'reason':str(e)})
    # Nine shots of a static scene with noise and transient objects, including one
    # in the reference. Every location is uncovered in at least 8 / 9 frames.
    truth=scene(881)
    rng=np.random.default_rng(887)
    frames=[]
    for i in range(9):
        f=np.clip(linear(truth)+rng.normal(0,.003,truth.shape),0,1).astype(np.float32)
        x=35+i*60
        f[185:260,x:x+38]=[.9,.07,.02]
        frames.append(f)
    mean=np.mean(frames,axis=0)
    with tempfile.TemporaryDirectory() as tmp:
        stack=TemporalStack(tmp,len(frames),truth.shape)
        try:
            for i,f in enumerate(frames): stack.add(i,f,np.ones(truth.shape[:2],bool))
            clean,report=stack.finish()
        finally: stack.close()
    mse=lambda f:float(np.mean((f-linear(truth))**2))
    fusion={'plain_mean_mse_linear':mse(mean),'clean_mse_linear':mse(clean),**report}
    for name,arr in [('truth',truth),('reference',encode(frames[0])),('smooth',encode(mean)),('clean',encode(clean))]:
        Image.fromarray(arr).save(output/(name+'.png'))
    # A clearly labelled chart, with real algorithm outputs and no real photos.
    sheet=Image.new('RGB',(1280,1020),'#f0f1eb');draw=ImageDraw.Draw(sheet)
    for (label,name),(x,y) in zip([('Ground truth','truth'),('Reference: transient object','reference'),('Plain linear average','smooth'),('Temporal outlier removal','clean')],[(0,0),(640,0),(0,510),(640,510)]):
        draw.text((x+14,y+8),label,fill='#24392b');sheet.paste(Image.open(output/(name+'.png')),(x,y+30))
    sheet.save(output/'comparison.jpg',quality=92)
    summary={}
    for name in ('old','new'):
        values=[r[name]['error_px'] for r in rows if 'error_px' in r[name]]
        summary[name]={'accepted':len(values),'total':len(rows),'median_error_px':float(np.median(values)),
                       'max_error_px':max(values),'accepted_under_1px':sum(v<1 for v in values)}
    result={'scope':'Generated charts only; not real photography, not model training, not a Photoshop comparison.',
            'alignment_summary':summary,'alignment_cases':rows,'rejection_checks':rejection,'fusion':fusion}
    (output/'results.json').write_text(json.dumps(result,indent=2,ensure_ascii=False))
    print(json.dumps({'alignment':summary,'rejection':rejection,'fusion':fusion},indent=2,ensure_ascii=False))
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    run(parser.parse_args().output)
