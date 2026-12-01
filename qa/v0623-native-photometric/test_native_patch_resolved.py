"""Keep first alias failure; add exact observation precision and physical controls."""
from pathlib import Path
import sys,json,hashlib,importlib.util
import cv2,numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path.insert(0,str(W/'qa/v0616-visible-background-surfaces'));from photometric_observations import _inside,_distance
from native_visible_patch import measure,sample
cv2.setNumThreads(1);rows=[];rng=np.random.default_rng(62301)
im=rng.integers(70,180,(96,128),dtype=np.uint8);v=np.ones(im.shape,bool);v[:,:44]=False;p=np.float32([[52,40],[52,56]])
old=_inside(p,_distance(v));q,valid,r=measure(im,im,p,p,v,v);assert not old.any() and valid.all();rows.append({'case':'actual15patch_footprint_vs_old12padding','old':0,'new':2})
# Test the interpolation defect directly, without an image-quality proxy.
ramp=np.broadcast_to(np.arange(128,dtype=float),(96,128)).copy();point=np.array([[52.01,40.]])
table=cv2.remap(ramp,point[:,0].astype(np.float32),point[:,1].astype(np.float32),cv2.INTER_LINEAR).ravel()[0]
exact=sample(ramp,point,np.zeros((1,2)))[0,0];assert abs(table-52.01)>.005 and abs(exact-52.01)<1e-10
rows.append({'case':'native_interpolation_precision','table_error':float(abs(table-52.01)),'exact_error':float(abs(exact-52.01))})
y,x=np.mgrid[:96,:128];f=lambda x,y:120+25*np.sin(.21*x+.08*y)+18*np.cos(.19*y-.07*x)+12*np.sin(.31*x-.23*y)
ref=np.rint(f(x,y)).astype(np.uint8);src=np.rint(.7*f(x-.25,y+.125)+11).astype(np.uint8);points=np.float32([[45,35],[80,35],[45,60],[80,60]]);visible=np.ones(ref.shape,bool)
spec=importlib.util.spec_from_file_location('first_quantized',Q/'native_visible_patch_quantized_first.py');first=importlib.util.module_from_spec(spec);spec.loader.exec_module(first)
before,ok0,info0=first.measure(ref,src,points,points,visible,visible);q,ok,r=measure(ref,src,points,points,visible,visible)
error=np.linalg.norm(q-(points+np.float32([.25,-.125])),axis=1);assert not ok0.any() and ok.all() and error.max()<.15 and r['heldout_center_error_codes'].max()<2
rows.append({'case':'same_analytic_native_gain_offset_subpixel_control','before_converged':int(ok0.sum()),'after_converged':int(ok.sum()),'max_native_error':float(error.max()),'max_heldout_codes':float(r['heldout_center_error_codes'].max())})
# Preserve the originally failing high-frequency, double-resampled fixture.
pts=np.float32([[45,35],[80,35],[45,60],[80,60]]);target=np.rint(cv2.warpAffine(im,np.float32([[1,0,.25],[0,1,-.125]]),(128,96))*.7+11).astype(np.uint8)
q,ok,r=measure(im,target,pts,pts,visible,visible);accepted=ok&(r['heldout_center_error_codes']<=2)&(r['gradient_agreement']>=.92)
assert not accepted.all();rows.append({'case':'first_alias_noise_fixture_retained_not_full_success','accepted':int(accepted.sum()),'queries':4,'full_quality_passed':False,'center_error_codes':r['heldout_center_error_codes'].tolist()})
changed=ref.copy();changed[46:49,62:65]=250;center=np.float32([[63,47]]);q,ok,r=measure(ref,changed,center,center,visible,visible);assert r['heldout_center_error_codes'][0]>2
rows.append({'case':'opaque_center_not_certified_by_surrounding_texture','center_error_codes':float(r['heldout_center_error_codes'][0]),'rejected':True})
blocked=visible.copy();blocked[35:60,40:85]=False;q,ok,r=measure(ref,ref,center,center,visible,blocked);assert not ok.any();rows.append({'case':'real_patch_occlusion_not_relabelled_as_visible','accepted':0})
p=Q/'native-controls-resolved-first.json';assert not p.exists();p.write_text(json.dumps({'rows':rows,'first_control_failure_and_fixture_retained':True,'thresholds_unchanged':True,'generated_not_real_quality':True,'helper_SHA256':hashlib.sha256((Q/'native_visible_patch.py').read_bytes()).hexdigest()},indent=2)+'\n');print(json.dumps(rows,indent=2))
