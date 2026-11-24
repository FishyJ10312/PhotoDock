from pathlib import Path
import sys,json,time,resource,functools
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(Q))
import numpy as np,cv2
from instance_ownership import selected_core,instance_votes
cv2.setNumThreads(1);key=sys.argv[1];start=time.monotonic();dest=Q/'ownership'/key;dest.mkdir(parents=True,exist_ok=False)
rgb=np.load(W/'qa/v0608-region-cohorts/plans-local'/key/'rgb.npy',mmap_mode='r')
e=np.load(W/'qa/v0608-region-cohorts/plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r')
novelty=np.load(W/'qa/v0609-surface-consensus/novelty'/key/'third-distance.npy',mmap_mode='r')
cores=np.stack([selected_core(~np.asarray(e[i]),np.asarray(novelty[i])) for i in range(len(e))])
np.save(dest/'original-cores.npy',cores)
@functools.lru_cache(maxsize=6)
def vectors(lo):
    with np.load(W/'qa/v0607-cohort-continuity/deform-vectors'/key/('%02d-%02d.npz'%(lo,lo+1))) as z:return np.array(z['forward']),np.array(z['backward'])
def pair(i,j):
    f,r=vectors(min(i,j));return (f,r) if i<j else (r,f)
counts=np.lib.format.open_memmap(dest/'votes.npy',mode='w+',dtype=np.uint8,shape=e.shape);records=[]
for i in range(len(e)):
    count,directions=instance_votes(rgb,cores,i,pair);counts[i]=count
    records.append({'index':i,'two_other_original_core_views':int((count>=2).sum())})
    print(key,i,records[-1]['two_other_original_core_views'],flush=True)
counts.flush();result={'scene':key,'records':records,'maximum_other_views':6,'minimum_other_views':2,'hops_per_side':3,'new_inference_or_flow_computation':False,'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='records'}))
