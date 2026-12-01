from pathlib import Path
import json,hashlib,time
import numpy as np
from PIL import Image
from image_control import run
Q=Path(__file__).resolve().parent;protocol=json.loads((Q/'independent-protocol-before-images.json').read_text())
assert hashlib.sha256((Q/'shared_surfaces.py').read_bytes()).hexdigest()==protocol['method_source_sha256']
dest=Q/'independent-generated';dest.mkdir(exist_ok=False);rows=[]
encode=lambda v:np.clip(np.rint(np.where(v<=.0031308,v*12.92,1.055*np.clip(v,0,1)**(1/2.4)-.055)*255),0,255).astype(np.uint8)
for seed in protocol['heldout_generated_seeds']:
    start=time.monotonic();result,reports,domain,truth,before,allowed,rgb,fg=run(seed)
    passed=result['accepted'] and float(np.abs(result['output'][domain]-truth[domain]).max())<1e-6
    row={'seed':seed,'passed':bool(passed),'accepted_colour_sources':result['accepted'],'all_inputs_contain_occluders':bool(fg.any((1,2)).all()),
         'requested_pixels':int(domain.sum()),'minimum_actual_colour_sources':int(allowed.sum(0)[domain].min()),
         'models':[{'source':r['index'],'supported':r['supported_target'],'models':r['fields'].get('models',[])} for r in reports],
         'seconds':time.monotonic()-start,'not_a_real_photo_result':True,'source_sha256':protocol['method_source_sha256']}
    Image.fromarray(encode(result['output'])).save(dest/f'{seed}-output.png');Image.fromarray(encode(before)).save(dest/f'{seed}-before.png')
    rows.append(row);print(seed,passed,row['minimum_actual_colour_sources'],flush=True)
(dest/'first-results.json').write_text(json.dumps(rows,indent=2)+'\n');assert all(r['passed'] for r in rows),'Keep failed independent result, do not tune or replace it'
