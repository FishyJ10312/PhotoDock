import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'/'baselines'))
import numpy as np
from PIL import Image
from core import Library,digest
from imaging import Composer
from stacking import estimate_alignment
from check_motion_conflict_v044 import pair,controls
from alignment_baseline_v043 import estimate_alignment as previous
from reproduce_long_v04 import endpoint_error


class MotionConflictTests(unittest.TestCase):
    def test_two_broad_incompatible_motions_are_rejected(self):
        for seed in (4507,4513,4519):
            for axis in ('vertical','horizontal'):
                with self.subTest(seed=seed,axis=axis):
                    a,b,first,second,_=pair(seed,axis)
                    m,_=previous(a,b)
                    self.assertGreater(max(endpoint_error(m,t,a.shape) for t in (first,second)),7)
                    with self.assertRaisesRegex(ValueError,'冲突运动'):
                        estimate_alignment(a,b)

    def test_explicit_protection_leaves_one_background_motion(self):
        for axis in ('vertical','horizontal'):
            a,b,truth,_,roi=pair(4531,axis)
            m,report=estimate_alignment(a,b,roi)
            self.assertLess(endpoint_error(m,truth,a.shape),.5)
            self.assertTrue(report['excluded_subject'])

    def test_single_motion_and_small_transients_keep_existing_transform(self):
        for name,a,b,truth,roi in controls(4547):
            with self.subTest(name=name):
                old,_=previous(a,b,roi);m,_=estimate_alignment(a,b,roi)
                np.testing.assert_allclose(m,old,rtol=0,atol=1e-10)
                self.assertLess(endpoint_error(m,truth,a.shape),.5)

    def test_failed_job_has_no_export_and_manual_fixed_camera_mode_is_preserved(self):
        a,b,_,_,_=pair(4561)
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                for i,frame in enumerate((a,b)):
                    p=lib.root/'inbox'/f'planes-{i}.png';Image.fromarray(frame).save(p)
                    lib.enqueue(p,p.name,'generated motion conflict')
                lib.pending.join()
                assets=lib.rows('SELECT * FROM assets ORDER BY rowid')
                before=[digest(a['path']) for a in assets];comp=Composer(lib)
                def render(align):
                    jid=comp.submit({'ids':[a['id'] for a in assets],'mode':'long','align':align,'format':'png','fusion':'smooth'})
                    deadline=time.monotonic()+10
                    while time.monotonic()<deadline:
                        job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                        if job['status'] in ('done','error') and not comp.busy.locked():return job
                        time.sleep(.02)
                    self.fail('compose timeout')
                failed=render(True)
                self.assertEqual(failed['status'],'error');self.assertIn('冲突运动',failed['error'])
                self.assertEqual(list((lib.root/'exports').iterdir()),[])
                # Explicit alignment-off remains the photographer's choice; no auto fallback.
                chosen=render(False);self.assertEqual(chosen['status'],'done',chosen['error'])
                recipe=json.loads(Path(chosen['output']).with_suffix('.json').read_text())
                self.assertFalse(recipe['align']);self.assertEqual(recipe['fusion'],'smooth')
                self.assertEqual([digest(a['path']) for a in assets],before)
            finally:lib.close()
