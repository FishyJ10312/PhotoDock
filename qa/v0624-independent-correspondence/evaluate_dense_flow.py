"""Independent four-sample rendered flow scoring, only after prediction freeze."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from four_sample_evidence import gt_samples,errors
Q=Path(__file__).resolve().parent
sys.path.insert(0,str(Q/'decoder-libs'));import h5py
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();root=Q/'dense-flow-first'
frozen=json.loads((root/'frozen-predictions-before-GT.json').read_text());assert len(frozen['records'])==2
arrays={}
for r in frozen['records']:
    p=root/r['path'];assert sha(p)==r['SHA256'];arrays[r['direction']]=np.load(p)
forward=arrays['forward']['flow'];backward=arrays['backward']['flow'];h,w=forward.shape[:2]
with h5py.File(Q/'public-data/spring-first-pair/evaluation-only/forward.flo5','r') as f:gt=f['flow'][:]
samples=gt_samples(gt,(h,w));e=errors(forward,samples);zero=errors(np.zeros_like(forward),samples);valid=e['valid']
def stats(x,mask):
    a=x[mask&np.isfinite(x)]
    return {'pixels':int(len(a)),'mean':float(a.mean()) if len(a) else None,'median':float(np.median(a)) if len(a) else None,
        'p95':float(np.quantile(a,.95)) if len(a) else None,'p99':float(np.quantile(a,.99)) if len(a) else None,
        'max':float(a.max()) if len(a) else None,'fraction_le_0_5':float((a<=.5).mean()) if len(a) else None}
cycle=np.full((h,w),np.inf,np.float32);cycle_valid=np.zeros((h,w),bool);reverse_supported=np.zeros((h,w),bool)
for top in range(0,h,64):
    end=min(h,top+64);yy,xx=np.mgrid[top:end,:w];x=xx+forward[top:end,:,0];y=yy+forward[top:end,:,1]
    inside=np.isfinite(x)&np.isfinite(y)&(x>=0)&(x<w-1)&(y>=0)&(y<h-1)
    sx=np.clip(x,0,w-2);sy=np.clip(y,0,h-2);ix=np.floor(sx).astype(int);iy=np.floor(sy).astype(int);fx=(sx-ix)[...,None];fy=(sy-iy)[...,None]
    returned=(1-fy)*((1-fx)*backward[iy,ix]+fx*backward[iy,ix+1])+fy*((1-fx)*backward[iy+1,ix]+fx*backward[iy+1,ix+1])
    cycle[top:end]=np.where(inside,np.linalg.norm(returned+forward[top:end],axis=-1),np.inf)
    bs=arrays['backward']['tile_support'];reverse_supported[top:end]=inside&bs[iy,ix]&bs[iy,ix+1]&bs[iy+1,ix]&bs[iy+1,ix+1];cycle_valid[top:end]=inside
trust=valid&cycle_valid&arrays['forward']['tile_support']&reverse_supported&(cycle<=.3)
consistent=valid&(e['valid_phase_count']==4)&(e['spread']<=.1)
owner=arrays['forward']['owner'];seam=np.zeros((h,w),bool);seam[:,1:]|=owner[:,1:]!=owner[:,:-1];seam[1:]|=owner[1:]!=owner[:-1]
# Expand the diagnostic seam band only, never any flow or RGB output.
band=seam.copy()
for dy in range(-4,5):
    for dx in range(-4,5):
        y0=max(0,dy);y1=min(h,h+dy);x0=max(0,dx);x1=min(w,w+dx);band[y0:y1,x0:x1]|=seam[y0-dy:y1-dy,x0-dx:x1-dx]
false_trust=trust&(e['min_error']>.5);false_unique=trust&consistent&(e['max_error']>.5)
result={'dataset':'Spring rendered0001 left0001->0002, first fixed pair','native_RGB_shape':[h,w],'GT_shape':list(gt.shape),'GT_dtype':str(gt.dtype),
    'model':'torchvision0.20.1 RAFT Large C_T_V2; documented Chairs+Things only training','new_model_training':False,
    'official_style_min4':stats(e['min_error'],valid),'zero_flow_baseline_min4':stats(zero['min_error'],valid),'strict_all4_max':stats(e['max_error'],valid),
    'all4_consistent_spread_le_0_1':stats(e['max_error'],consistent),'tile_seam_min4':stats(e['min_error'],valid&band),'nonseam_min4':stats(e['min_error'],valid&~band),
    'cycle_le_0_3_supported':{'pixels':int(trust.sum()),'GT_error_gt_0_5':int(false_trust.sum()),'false_fraction':float(false_trust.sum()/trust.sum()) if trust.any() else None,
        'GT_error_among_consistent_phases':stats(e['max_error'],trust&consistent),'false_consistent_all4_gt_0_5':int(false_unique.sum())},
    'all_invalid_GT_pixels':int((~valid).sum()),'finite_GT_is_not_visibility_or_accuracy_certificate':True,'physical_GT_uncertainty_bound_established':False,
    'native_no_RGB_resize':True,'all_native_pixels_scored_no_bad_motion_or_seam_tail_removed':True,
    'one_rendered_pair_not_real_photographic_body_shadow_or_three_source_validation':True,'automatic_background_admission_safe':False,
    'improved_average_is_not_full_removal_or_release_pass':True,'full_goal_or_runtime_updated':False,
    'actual_inference':{k:frozen[k] for k in ['seconds','peak_RSS_MiB','peak_MPS_allocated_MiB','peak_MPS_driver_MiB']}}
p=Q/'spring-first-evaluation.json';assert not p.exists();p.write_text(json.dumps(result,indent=2)+'\n')
np.savez_compressed(Q/'spring-first-error-fields.npz',min_error=e['min_error'],max_error=e['max_error'],phase_spread=e['spread'],valid=valid,cycle=cycle,cycle_trusted=trust,false_trusted=false_trust,seam_band=band)
# Fixed centre crop and whole-image map. This is geometry evidence, not cleaning.
protocol=json.loads((root/'protocol-before-predictions.json').read_text());box=tuple(protocol['comparison_crop']);rgb=Image.open(Q/'public-data/spring-first-pair/frames/0001.png').convert('RGB')
def heat(x):
    t=np.clip(x/5,0,1);rgb=np.stack([np.minimum(t*2,1),np.maximum(1-np.abs(t-.5)*2,0),np.maximum(1-t*2,0)],-1);rgb[~valid]=.25
    return Image.fromarray((rgb*255).astype(np.uint8))
page=Image.new('RGB',(1536,710),(25,27,30));draw=ImageDraw.Draw(page);font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',12)
for j,(im,label) in enumerate([(rgb,'Spring rendered source / native RGB'),(heat(zero['min_error']),'Zero-flow baseline EPE / 0 blue -> >=5 red'),(heat(e['min_error']),'Dense feature flow EPE / same scale')]):
    whole=im.copy();whole.thumbnail((512,288));page.paste(whole,(j*512,25));page.paste(im.crop(box),(j*512,350));draw.text((j*512+5,5),label,font=font,fill='white')
draw.text((5,321),f'First fixed pair; GT closest of four phases; native100%{box}; NOT a cleaned photograph',font=font,fill='white')
draw.text((5,680),f'Cycle<=0.3 trusted:{int(trust.sum())}; GT error>0.5:{int(false_trust.sum())}; no automatic sampling admission',font=font,fill='white');page.save(Q/'spring-first-comparison.png')
print(json.dumps(result,indent=2))
