"""Deterministic generated shadows, texture and noise; no photographic data."""
import hashlib,json,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(Path(__file__).resolve().parent))
import numpy as np
from imaging import linear,encode
from stacking import TemporalStack
from fusion_baseline_v047 import TemporalStack as Previous
from check_fusion_fallback_v046 import fuse


def ShadowStack(*args,**kwargs):
    return TemporalStack(*args,shadow_cleanup=True,**kwargs)


def scene(seed, noise=0, count=9, transient=True, level=16):
    rng=np.random.default_rng(seed);h,w=96,192
    texture=rng.integers(-3,4,(h,w,1));truth=np.clip(np.array([level,level+4,level+8])+texture,0,255).astype(np.uint8)
    frames=[];affected=np.zeros((h,w),bool)
    for i in range(count):
        rgb=np.clip(truth.astype(float)+rng.normal(0,noise,truth.shape),0,255).round().astype(np.uint8)
        if transient:
            x=5+i*18;region=(slice(30,60),slice(x,x+12))
            rgb[region]=np.minimum(truth[region].astype(int)+14,255).astype(np.uint8);affected[region]=True
        frames.append(linear(rgb))
    return truth,frames,affected


def measure(seed,**kwargs):
    truth,frames,affected=scene(seed,**kwargs);rows={}
    for name,cls in [('v047',Previous),('v048',ShadowStack)]:
        pixels,report=fuse(cls,frames);rgb=encode(pixels).astype(float)
        error=rgb-truth.astype(float)
        rows[name]={'rmse_codes':float(np.sqrt(np.mean(error**2))),
                    'affected_mae_codes':float(np.abs(error[affected]).mean()) if affected.any() else 0,
                    'static_rmse_codes':float(np.sqrt(np.mean(error[~affected]**2))),
                    'rejected_fraction':report['rejected_fraction']}
    return {'seed':seed,**kwargs,**rows}


def main():
    ghosts=[measure(seed,noise=noise,level=level) for seed in [8101,8111,8123] for level in [4,16,32] for noise in [0,1]]
    noise=[measure(seed,noise=sigma,transient=False,level=level,count=count)
           for seed in [8209,8219] for level in [8,32,96,200] for sigma in [1,3,6] for count in [5,9]]
    for row in ghosts:
        assert row['v048']['affected_mae_codes'] < row['v047']['affected_mae_codes']*.3
        if row['noise']==0:assert row['v048']['rmse_codes']==0
    summary={'ghost_mae_old':float(np.mean([r['v047']['affected_mae_codes'] for r in ghosts])),
             'ghost_mae_new':float(np.mean([r['v048']['affected_mae_codes'] for r in ghosts])),
             'worst_static_noise_rmse_increase_codes':max(r['v048']['rmse_codes']-r['v047']['rmse_codes'] for r in noise)}
    # Diagnostic contact sheet; display boost and error gain are explicitly labelled.
    from PIL import Image,ImageDraw
    truth,frames,affected=scene(8101,noise=1)
    old,_=fuse(Previous,frames);new,_=fuse(ShadowStack,frames)
    canvas=Image.new('RGB',(1152,470),'#eeeeee');draw=ImageDraw.Draw(canvas)
    draw.text((12,8),'GENERATED SHADOWS | top: sRGB values x4 for inspection | bottom: absolute error x32',fill='black')
    for i,(label,rgb) in enumerate([('Known background',truth),('Standard clean',encode(old)),('Shadow priority (opt-in)',encode(new))]):
        draw.text((i*384+12,32),label,fill='black')
        boosted=np.clip(rgb.astype(int)*4,0,255).astype(np.uint8)
        error=np.clip(np.abs(rgb.astype(int)-truth.astype(int))*32,0,255).astype(np.uint8)
        canvas.paste(Image.fromarray(boosted).resize((384,192),Image.Resampling.NEAREST),(i*384,54))
        canvas.paste(Image.fromarray(error).resize((384,192),Image.Resampling.NEAREST),(i*384,266))
    canvas.save(ROOT/'qa/v048-shadow-comparison.png')
    result={'summary':summary,'scope':'Opt-in shadow mode versus unchanged default. Generated 8-bit sRGB sequences only. No real-photo quality, model training, or universal deghosting claim. Both versions share float16 cache and full RGB rejection. Pixel metrics after 8-bit encode.', 'ghosts':ghosts,'noise_controls':noise}
    (ROOT/'qa/v048-shadow-benchmark.json').write_text(json.dumps(result,indent=2)+'\n')
    print('ghost MAE old/new',[(round(r['v047']['affected_mae_codes'],3),round(r['v048']['affected_mae_codes'],3)) for r in ghosts])
    print('worst noise RMSE increase',max(((r['v048']['rmse_codes']-r['v047']['rmse_codes'],r) for r in noise),key=lambda x:x[0]))
if __name__=='__main__':main()
