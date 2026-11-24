"""Actual isolated Composer; canonical source exclusions verified at add()."""
from pathlib import Path
import sys,json,time,uuid,shutil,resource
Q=Path(__file__).resolve().parent;W=Q.parents[1];O=W/'qa/v0608-region-cohorts';sys.path.insert(0,str(W))
import numpy as np,cv2
from PIL import Image
from core import Library,digest
import people_motion
cv2.setNumThreads(1);cv2.setRNGSeed(0);key=sys.argv[1];old=O/'composed-pinned'/key;params=json.loads((old/'request.json').read_text());meta=json.loads((W/'qa/v0607-cohort-continuity/cache'/key/'meta.json').read_text());x,y,r,b=meta['box'];before=np.load(O/'plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r');after=np.load(Q/'whole-instance-candidate'/key/'eligible.npy',mmap_mode='r');extra=np.load(Q/'whole-instance-candidate'/key/'extra.npy',mmap_mode='r');consumption=[];original=people_motion.PersonExcludedMean
class VerifiedWholeParts(original):
    def add(self,index,pixels,valid,exclude,**kwargs):
        assert np.array_equal((valid&~exclude)[y:b,x:r],before[index]),'Actual pre-correction source mask differs from frozen baseline'
        updated=exclude.copy();updated[y:b,x:r]|=extra[index];assert np.array_equal((valid&~updated)[y:b,x:r],after[index]);consumption.append({'frame':index,'new_denied_observations':int(extra[index].sum()),'actual_RGB_input_verified_native_mask_and_canonical_plan':True})
        return super().add(index,pixels,valid,updated,**kwargs)
people_motion.PersonExcludedMean=VerifiedWholeParts
from imaging import Composer
oldtid=params['remove_brush']['tracking']['id'];original_tracks={p:digest(p) for p in (old/'library/brush-tracks'/oldtid).iterdir() if p.is_file()};record=json.loads((old/'library/brush-tracks'/oldtid/'result.json').read_text());dest=Q/'composed-whole'/key;dest.mkdir(parents=True,exist_ok=False);lib=Library(dest/'library');comp=Composer(lib);start=time.monotonic();result=None
try:
    for aid,row in zip(params['ids'],meta['sources']):
        p=Path(row['path']);assert digest(p)==row['sha256'];lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',(aid,row['sha256'],p.name,str(p),p.stat().st_size,'','','public QA0609 '+key,'photo','disabled'))
    tid=uuid.uuid4().hex;target=lib.root/'brush-tracks'/tid;target.mkdir(parents=True)
    for entry in record['frames']:
        aid=entry['id']
        for kind in ['mask','uncertain']:shutil.copyfile(old/'library/brush-tracks'/oldtid/(aid+'.'+kind+'.png'),target/(aid+'.'+kind+'.png'))
        entry.update(mask_url=f'/brush-track-mask/{tid}/{aid}/mask',uncertain_url=f'/brush-track-mask/{tid}/{aid}/uncertain',review_required=True)
    record.update(id=tid,original_tracking_id=oldtid,qa_candidate_only=True,method='QA0608 native masks unchanged; QA0609 QA0610 selected-instance multi-hop ownership, whole connected residual completion and revalidation of semantic extras; same original native masks and geometry; no training or RGB correction');(target/'result.json').write_text(json.dumps(record,sort_keys=True,separators=(',',':')))
    params['remove_brush']['tracking']['id']=tid;(dest/'request.json').write_text(json.dumps(params,indent=2)+'\n');jid=comp.submit(params);deadline=time.monotonic()+600
    while time.monotonic()<deadline:
        job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
        if job['status'] in ('done','error') and not comp.busy.locked():break
        time.sleep(.1)
    (dest/'job.json').write_text(json.dumps(job,indent=2)+'\n');assert job['status']=='done',job['error'];path=Path(job['output']);shutil.copyfile(path,dest/'output.png');shutil.copyfile(path.with_suffix('.json'),dest/'recipe.json');recipe=json.loads((dest/'recipe.json').read_text());assert recipe['transforms']==meta['recipe']['transforms'];assert recipe['alignment']==meta['recipe']['alignment'];assert recipe['ids']==meta['recipe']['ids'];assert len(consumption)==24
    actual=np.array(Image.open(dest/'output.png'));preview=np.array(Image.open(Q/'whole-instance-candidate'/key/'replay-only-preview.png'));assert np.array_equal(actual,preview),'Actual Composer differs from real-photon replay'
    assert all(digest(row['path'])==row['sha256'] for row in meta['sources']);assert all(digest(p)==sha for p,sha in original_tracks.items());(dest/'source-consumption.json').write_text(json.dumps(consumption,indent=2)+'\n')
    result={'scene':key,'status':'done','actual_Composer_output_equals_frozen_source_reconstruction':True,'same_originals_main_order_manual_and_global_alignment':True,'old_native_masks_byte_identical':True,'training':False,'RGB_blur_feather_or_exposure_adjustment':False,'canonical_extra_sha256':digest(Q/'whole-instance-candidate'/key/'extra.npy'),'seconds':time.monotonic()-start,'main_peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,'production_updated':False,'background_cohort_and_plate_failures_not_applied':True}
finally:
    closed=lib.close(timeout=30)
    if result:result['closed']=closed;(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result),flush=True)
