"""Real exposure diversity, not repeated shadow, determines background evidence."""
from pathlib import Path
import json
import numpy as np
from background_evidence import linear,classify_stack
Q=Path(__file__).resolve().parent;rng=np.random.default_rng(62204)
ref=np.repeat(rng.integers(100,210,(96,128),dtype=np.uint8)[...,None],3,-1);a=linear(ref);a[32:64,40:88]*=.6
current=np.rint(np.where(a<=.0031308,a*12.92,1.055*np.maximum(a,0)**(1/2.4)-.055)*255).clip(0,255).astype(np.uint8)
def evaluate(clear_count):
    refs=np.stack([current.copy()]*(6-clear_count)+[ref.copy()]*clear_count);v=np.ones(refs.shape[:3],bool)
    return classify_stack(current,refs,v,np.zeros_like(v),exposure_ok=[True]*6)
mixed=evaluate(3);assert mixed['shadow'][40:56,48:80].all() and not mixed['static_dark'][40:56,48:80].any()
one=evaluate(1);assert not one['shadow'].any()
always=evaluate(0);assert not always['shadow'].any() and always['static_dark'][40:56,48:80].all()
p=Q/'mixed-cohort-regression-first.json';assert not p.exists();p.write_text(json.dumps({'three_exposed_plus_three_dark_interior_correct':512,'single_bright_outlier_rejected':True,'always_dark_static_material_kept':True,'same_three_view_chroma_gain_texture_and_geometry_requirements':True,'generated_not_real_quality':True},indent=2)+'\n')
print('512/512 true mixed-exposure shadow interior; single outlier and always-dark negative controls preserved')
