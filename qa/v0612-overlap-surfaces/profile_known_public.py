"""Resource diagnosis after the first independent result; no new blind claim."""
from pathlib import Path
import cProfile,pstats,io,json,hashlib,time
import numpy as np
from PIL import Image
from overlap_surfaces import plan,linear,BudgetExceeded
Q=Path(__file__).resolve().parent;root=Q/'public-independent';protocol=json.loads((Q/'independent-protocol-final-before-images.json').read_text())
assert hashlib.sha256((Q/'overlap_surfaces.py').read_bytes()).hexdigest()==protocol['algorithm_source_sha256']
rgb=np.stack([np.array(Image.open(root/'inputs/input'/f'{i:02d}.jpg').convert('RGB')) for i in range(24)])
labels=np.stack([np.array(Image.open(root/'inputs/groundtruth'/f'{i:02d}.png')) for i in range(24)])
p=linear(rgb);v=labels==0;d=np.any(np.isin(labels,[50,170,255]),axis=0)&np.all(labels!=85,axis=0);base=p.mean(0,dtype=np.float32)
prof=cProfile.Profile();last={};start=time.monotonic();terminal={}
def progress(phase,index):last.update(phase=phase,index=index)
prof.enable()
try:
    r=plan(p,v,d,base,max_seconds=20,progress=progress);terminal={'accepted':r['accepted'],'reason':r['reason']}
except BudgetExceeded as error:terminal={'accepted':False,'reason':'cooperative_resource_budget_exhausted','last_progress':last}
finally:prof.disable()
prof.dump_stats(str(Q/'known-public-profile.prof'));output=io.StringIO();pstats.Stats(prof,stream=output).sort_stats('cumulative').print_stats(18)
(Q/'known-public-profile.txt').write_text(output.getvalue())
(Q/'known-public-resource-diagnosis.json').write_text(json.dumps({'after_first_result_not_independent_again':True,
    'same_frozen_method_no_threshold_changes':True,'terminal':terminal,'seconds':time.monotonic()-start,
    'purpose':'profile repeated source-cohort geometry and partition work, not rerun a quality success'},indent=2)+'\n')
print(output.getvalue(),flush=True)
