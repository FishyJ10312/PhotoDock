"""Reproduce caught export failures with generated images in isolated libraries."""
import errno,hashlib,json,sys,tempfile,time
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(Path(__file__).resolve().parent))
import numpy as np
from PIL import Image
from core import Library,digest
import imaging,export_bundle,export_baseline_v048


def run_case(module, fault=None, fmt='png', preview=False, seed=9103):
    with tempfile.TemporaryDirectory() as tmp:
        lib=Library(Path(tmp)/'data')
        try:
            rng=np.random.default_rng(seed)
            for i in range(2):
                p=lib.root/'inbox'/f'generated-{i}.png'
                Image.fromarray(rng.integers(30,180,(64,96,3),dtype=np.uint8)).save(p)
                lib.enqueue(p,p.name,'generated export failure fixture')
            lib.pending.join();assets=lib.rows('SELECT * FROM assets ORDER BY rowid');before=[digest(a['path']) for a in assets]
            save=Image.Image.save;calls=[0]
            def failing_save(image,stream,*args,**kwargs):
                calls[0]+=1
                if fault==('result' if calls[0]==1 else 'reference'):
                    stream.write(b'incomplete image');raise OSError(errno.ENOSPC,'injected disk full')
                return save(image,stream,*args,**kwargs)
            target=export_bundle if module is imaging else module
            writer=target.atomic_json
            def failing_recipe(path,data):
                if fault=='recipe':
                    path.with_suffix('.tmp').write_bytes(b'incomplete json');raise OSError(errno.ENOSPC,'injected disk full')
                return writer(path,data)
            comp=module.Composer(lib)
            with patch.object(Image.Image,'save',failing_save),patch.object(target,'atomic_json',failing_recipe):
                jid=comp.submit({'ids':[a['id'] for a in assets],'mode':'long','align':False,'format':fmt,'preview':preview})
                deadline=time.monotonic()+10
                while time.monotonic()<deadline:
                    job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                    if job['status'] in ('done','error') and not comp.busy.locked():break
                    time.sleep(.01)
                assert job['status']==('error' if fault else 'done'),job
                assert not comp.busy.locked()
            files=[p for p in (lib.root/'exports').rglob('*') if p.is_file()]
            row={'fault':fault,'format':fmt,'preview':preview,'status':job['status'],'remaining_files':len(files),'remaining_bytes':sum(p.stat().st_size for p in files),
                 'originals_unchanged':[digest(a['path']) for a in assets]==before,'compose_lock_released':True}
            assert row['originals_unchanged']
            if not fault:
                with Image.open(job['output']) as image:row['pixel_sha']=hashlib.sha256(np.asarray(image).tobytes()).hexdigest()
                with Image.open(Path(job['output']).with_name(jid+'.reference.png')) as image:row['reference_sha']=hashlib.sha256(np.asarray(image).tobytes()).hexdigest()
                recipe=json.loads(Path(job['output']).with_suffix('.json').read_text());row['recipe_dimensions']=[recipe['width'],recipe['height']]
            return row
        finally:lib.close()


def main():
    rows=[]
    for fmt in ['png','jpg']:
        for preview in [False,True]:
            for fault in [None,'result','reference','recipe']:
                old=run_case(export_baseline_v048,fault,fmt,preview);new=run_case(imaging,fault,fmt,preview)
                if fault:assert new['remaining_files']==0
                else:
                    for key in ['pixel_sha','reference_sha','recipe_dimensions']:assert old[key]==new[key]
                    assert old['remaining_files']==new['remaining_files']==3
                rows.append({'v048':old,'v049':new})
    result={'scope':'Generated software fault injection, not a physical disk-full/power-loss or NAS test. Caught image/reference/JSON write errors before directory publication. Normal decoded output/reference pixels compared, not profile byte timestamps. Failures after complete-directory publication retain the full bundle.', 'cases':rows}
    (ROOT/'qa/v049-export-benchmark.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'cases':len(rows),'previous_failed_leftover_files':sum(x['v048']['remaining_files'] for x in rows if x['v048']['fault']), 'new_failed_leftover_files':sum(x['v049']['remaining_files'] for x in rows if x['v049']['fault']), 'normal_pixel_pairs_equal':4},indent=2))
if __name__=='__main__':main()
