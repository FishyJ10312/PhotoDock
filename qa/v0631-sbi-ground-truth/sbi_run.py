"""SBI ground-truth method check: real Composer long-exposure clean (align off), with/without person model.

usage: python sbi_run.py <worktree> <sbi_dir> <model_dir> <out_dir>
Originals are read in place; the person model is loaded from <model_dir> by patching people_mask.MODEL_PATH
in this process only (no weights are copied anywhere).
"""
import json, sys, time, resource
from pathlib import Path
import numpy as np
sys.path.insert(0, sys.argv[1])
import people_mask
people_mask.MODEL_PATH = Path(sys.argv[3]) / 'person-deeplabv3-mobilenet-v3.onnx'
from core import Library, digest
from imaging import Composer

SBI, OUT = Path(sys.argv[2]), Path(sys.argv[4]); OUT.mkdir(parents=True, exist_ok=True)
SEQS = ['Toscana', 'HallAndMonitor', 'CAVIAR1', 'CAVIAR2', 'PeopleAndFoliage', 'HumanBody2', 'IBMtest2', 'Candela_m1.10', 'Board', 'CaVignal']
lib = Library(OUT / 'library'); comp = Composer(lib)
print('person model available:', comp.people_model, people_mask.MODEL_PATH)
runs = []
for seq in SEQS:
    files = sorted((SBI / 'seq' / seq).glob('*.png'))
    n = 15 if len(files) > 15 else len(files)
    pick = [files[round(i * (len(files) - 1) / (n - 1))] for i in range(n)]
    ids = []
    for f in pick:
        aid = 'sbi-' + f.stem
        lib.execute('INSERT OR IGNORE INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (aid, digest(f), f.name, str(f), f.stat().st_size, '', '', 'SBI dataset (research use, cite)', 'photo', 'disabled'))
        ids.append(aid)
    for variant, extra in (('clean', {}), ('clean_people', {'remove_people': True})):
        rec = {'seq': seq, 'variant': variant, 'frames': [f.name for f in pick]}
        t = time.time()
        try:
            jid = comp.submit(dict(ids=ids, mode='long', fusion='clean', align=False, format='png', preview=False, **extra))
        except Exception as e:
            rec['rejected'] = '%s: %s' % (type(e).__name__, e); runs.append(rec); print(json.dumps(rec, ensure_ascii=False)[:400], flush=True); continue
        while True:
            row = lib.rows('SELECT * FROM jobs WHERE id=?', (jid,))[0]
            if row['status'] in ('done', 'error', 'cancelled') and not comp.busy.locked(): break
            time.sleep(.2)
        rec.update(status=row['status'], error=row['error'], output=row['output'], seconds=round(time.time() - t, 1),
                   rss_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20, 1))
        if row['status'] == 'done':
            recipe = json.load(open(Path(row['output']).with_suffix('.json')))
            fr = recipe.get('fusion_report', {})
            rec['fusion'] = {k: fr.get(k) for k in ('method', 'fallback_pixels', 'person_model') if k in fr}
        runs.append(rec); print(json.dumps({k: v for k, v in rec.items() if k != 'frames'}, ensure_ascii=False)[:500], flush=True)
json.dump(runs, open(OUT / 'runs.json', 'w'), ensure_ascii=False, indent=1)
lib.close(timeout=8)
