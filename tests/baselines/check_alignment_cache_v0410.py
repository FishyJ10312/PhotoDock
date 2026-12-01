"""Generated alignment sequence benchmark; fixed baseline, no real photos."""
import argparse,hashlib,json,resource,statistics,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(Path(__file__).resolve().parent))
import cv2
import numpy as np
from reproduce_long_v04 import scene,endpoint_error
from stacking import AlignmentReference,estimate_alignment
from alignment_baseline_v049 import estimate_alignment as previous


def sequence(seed,kind,count=9):
    ref=scene(seed,(960,720));h,w=ref.shape[:2]
    if kind=='faint':ref=np.rint(120+(ref.astype(np.float32)-120)*.15).astype(np.uint8)
    roi=[.3,.25,.65,.65] if kind=='roi' else None
    pairs=[]
    for i in range(1,count):
        transform=cv2.getRotationMatrix2D((w/2,h/2),.06*i,1)
        transform[:,2]+=[.47*i,-.36*i]
        image=cv2.warpAffine(ref,transform,(w,h),borderMode=cv2.BORDER_REFLECT)
        pairs.append((image,cv2.invertAffineTransform(transform)))
    return ref,roi,pairs


def worker(method,kind,seed):
    ref,roi,pairs=sequence(seed,kind);digest=hashlib.sha256();reports=[];errors=[]
    cv2.setRNGSeed(9973);start=time.monotonic()
    cache=AlignmentReference(ref,roi) if method=='v0410' else None
    for im,truth in pairs:
        matrix,report=estimate_alignment(ref,im,roi,reference_cache=cache) if cache is not None else previous(ref,im,roi)
        warped=cv2.warpAffine(im,matrix,(ref.shape[1],ref.shape[0]))
        digest.update(warped.tobytes());reports.append(report);errors.append(endpoint_error(matrix,truth,ref.shape))
    seconds=time.monotonic()-start
    return {'method':method,'kind':kind,'seconds':seconds,'warped_pixel_sha':digest.hexdigest(),'reports':reports,
            'max_endpoint_error_px':max(errors),'reference_extractions':len(cache.features) if cache else sum(2 if r['low_contrast_retry'] else 1 for r in reports),
            'peak_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/(1024**2 if sys.platform=='darwin' else 1024)}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--worker',choices=['v049','v0410']);parser.add_argument('--kind');parser.add_argument('--seed',type=int,default=9901);args=parser.parse_args()
    if args.worker:print(json.dumps(worker(args.worker,args.kind,args.seed)));return
    rows=[];summary=[]
    for kind in ['normal','faint','roi']:
        for rep in range(3):
            for method in (('v049','v0410') if rep%2==0 else ('v0410','v049')):
                r=json.loads(subprocess.check_output([sys.executable,__file__,'--worker',method,'--kind',kind],text=True));r['repeat']=rep+1;rows.append(r)
                print(kind,method,round(r['seconds'],3),flush=True)
        group=[r for r in rows if r['kind']==kind]
        assert len({r['warped_pixel_sha'] for r in group})==1
        assert all(r['reports']==group[0]['reports'] for r in group)
        old=statistics.median(r['seconds'] for r in group if r['method']=='v049');new=statistics.median(r['seconds'] for r in group if r['method']=='v0410')
        summary.append({'kind':kind,'old_seconds':round(old,4),'new_seconds':round(new,4),'reduction_percent':round((1-new/old)*100,2),'pixels_and_reports_identical':True,
                        'old_reference_extractions':next(r['reference_extractions'] for r in group if r['method']=='v049'),'new_reference_extractions':next(r['reference_extractions'] for r in group if r['method']=='v0410'),
                        'old_peak_rss_mib':statistics.median(r['peak_rss_mib'] for r in group if r['method']=='v049'),'new_peak_rss_mib':statistics.median(r['peak_rss_mib'] for r in group if r['method']=='v0410')})
    result={'scope':'Generated 9-frame 960x720 sequences; each version in separate child processes, 3 alternating runs per scene. Timing includes reference setup, estimation and RGB warp, excludes fixture construction and full Composer decode/fusion/export. Peak includes imports/fixtures/processing. Extraction counts derived from retry reports or cache entries; actual detector calls tested separately. No training or real-photo accuracy claim.', 'summary':summary,'rows':rows}
    (ROOT/'qa/v0410-alignment-cache-benchmark.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(summary,indent=2))
if __name__=='__main__':main()
