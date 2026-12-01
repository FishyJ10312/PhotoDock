"""Generated ambiguous-color evidence and unchanged normal fusion controls."""
import json,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(Path(__file__).resolve().parent))
import numpy as np
from stacking import TemporalStack
from fusion_baseline_v045 import TemporalStack as Previous


def fuse(cls,frames,masks=None):
    with tempfile.TemporaryDirectory() as tmp:
        stack=cls(tmp,len(frames),frames[0].shape)
        try:
            for i,frame in enumerate(frames):
                stack.add(i,frame,np.ones(frame.shape[:2],bool) if masks is None else masks[i])
            return stack.finish()
        finally:stack.close()


def fixture(seed):
    rng=np.random.default_rng(seed)
    truth=rng.uniform(.1,.6,(96,128,3)).astype(np.float32)
    frames=[np.clip(truth+rng.normal(0,.002,truth.shape),0,1).astype(np.float32) for _ in range(5)]
    colors=np.array([[1,0,0],[1,0,0],[0,1,0],[0,1,0],[0,0,1]],np.float32)
    colors=colors[:,rng.permutation(3)]
    for i,frame in enumerate(frames):frame[24:56,40:80]=colors[i]
    return frames


def run():
    rows=[]
    for seed in (6101,6113,6121,6131):
        frames=fixture(seed);old,old_report=fuse(Previous,frames);new,report=fuse(TemporalStack,frames)
        region=np.zeros(frames[0].shape[:2],bool);region[24:56,40:80]=True
        source=frames[0].astype(np.float16).astype(np.float32)
        row={'seed':seed,'affected_pixels':int(region.sum()),'previous_unsupported_black_pixels':int((old[region]==0).all(axis=-1).sum()),
             'new_reference_max_error':float(np.abs(new[region]-source[region]).max()),'outside_region_max_change':float(np.abs(new[~region]-old[~region]).max()),'report':report}
        assert row['new_reference_max_error']==0 and row['outside_region_max_change']==0
        assert report['fallback_pixels']==int(region.sum());rows.append(row)
    rng=np.random.default_rng(6203);truth=np.full((320,480,3),[.1,.3,.6],np.float32)
    frames=[np.clip(truth+rng.normal(0,.003,truth.shape),0,1).astype(np.float32) for _ in range(9)]
    for i,frame in enumerate(frames):frame[100:140,10+i*45:30+i*45]=[.9,.02,.1]
    controls={}
    for label,cls in [('v045',Previous),('v046',TemporalStack)]:
        start=time.monotonic();pixels,report=fuse(cls,frames)
        controls[label]={'seconds':time.monotonic()-start,'report':report}
        if label=='v045':before=pixels
        else:assert np.array_equal(before,pixels)
    result={'scope':'Generated ambiguity/fallback validation only, no claim that discarded background was recovered; no training or real photos. Timings include temporary cache writes.', 'cases':rows,'ordinary_noise_and_transient_control':controls,'normal_control_pixels_unchanged':True}
    (ROOT/'qa/v046-fusion-benchmark.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))

if __name__=='__main__':run()
