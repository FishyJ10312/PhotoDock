import json,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'/'baselines'))
import cv2
import numpy as np
from PIL import Image
from core import Library,digest
from imaging import Composer,align_to
from stacking import AlignmentReference,estimate_alignment
from alignment_baseline_v049 import estimate_alignment as previous
from check_alignment_cache_v0410 import sequence


class AlignmentCacheTests(unittest.TestCase):
    def test_cached_alignment_linear_pixels_validity_and_reports_match_frozen_baseline(self):
        for kind in ['normal','faint','roi']:
            ref,roi,pairs=sequence(10007,kind,count=4);cache=AlignmentReference(ref,roi)
            for im,_ in pairs:
                before={};after={}
                with patch('stacking.estimate_alignment',previous):old,old_valid,old_mat=align_to(ref,im,exclude_roi=roi,linear_output=True,diagnostics=before)
                new,valid,mat=align_to(ref,im,exclude_roi=roi,linear_output=True,diagnostics=after,reference_cache=cache)
                np.testing.assert_array_equal(old,new);np.testing.assert_array_equal(old_valid,valid)
                np.testing.assert_array_equal(old_mat,mat);self.assertEqual(before,after)

    def test_reference_detection_is_once_per_threshold_including_failed_low_contrast_attempt(self):
        ref,roi,pairs=sequence(10009,'faint',count=4);cache=AlignmentReference(ref,roi);calls=[];factory=cv2.SIFT_create
        def create(*args,**kwargs):
            real=factory(*args,**kwargs)
            class Detector:
                def detectAndCompute(self,image,mask):
                    if image is cache.gray:calls.append(kwargs['contrastThreshold'])
                    return real.detectAndCompute(image,mask)
            return Detector()
        with patch('stacking.cv2.SIFT_create',create):
            reports=[estimate_alignment(ref,im,roi,reference_cache=cache)[1] for im,_ in pairs]
        self.assertTrue(all(r['low_contrast_retry'] for r in reports));self.assertEqual(calls,[.025,.008])

    def test_cache_rejects_changed_identity_or_roi_and_unrelated_images_still_fail(self):
        ref,roi,pairs=sequence(10037,'normal',count=2);cache=AlignmentReference(ref,roi)
        for other,other_roi in [(ref.copy(),None),(ref,[.2,.2,.5,.5])]:
            with self.assertRaisesRegex(ValueError,'主图或选区'):estimate_alignment(other,pairs[0][0],other_roi,reference_cache=cache)
        flat=np.full_like(ref,127)
        for fn in [lambda:previous(ref,flat),lambda:estimate_alignment(ref,flat,reference_cache=cache)]:
            with self.assertRaises(ValueError):fn()
        second=AlignmentReference(ref,[.2,.2,.5,.5]);self.assertIsNot(cache.features,second.features);self.assertFalse(second.features)

    def test_composer_uses_one_cache_per_job_and_preserves_originals_and_roi(self):
        ref,_,pairs=sequence(10039,'normal',count=4)
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                for i,im in enumerate([ref]+[p[0] for p in pairs]):
                    path=lib.root/'inbox'/f'generated-{i}.png';Image.fromarray(im).save(path);lib.enqueue(path,path.name,'generated alignment cache')
                lib.pending.join();assets=lib.rows('SELECT * FROM assets ORDER BY rowid');before=[digest(a['path']) for a in assets];comp=Composer(lib);seen=[];real=align_to
                def capture(*args,**kwargs):seen.append(kwargs['reference_cache']);return real(*args,**kwargs)
                for roi in [None,[.3,.25,.65,.65]]:
                    with patch('imaging.align_to',capture):
                        jid=comp.submit({'ids':[a['id'] for a in assets],'align':True,'format':'png','protect_roi':roi})
                        deadline=time.monotonic()+15
                        while time.monotonic()<deadline:
                            job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                            if job['status'] in ('done','error') and not comp.busy.locked():break
                            time.sleep(.02)
                        self.assertEqual(job['status'],'done',job['error'])
                    recipe=json.loads(Path(job['output']).with_suffix('.json').read_text());self.assertEqual(recipe['protect_roi'],roi)
                self.assertEqual(len(seen),6);self.assertTrue(all(x is seen[0] for x in seen[:3]));self.assertTrue(all(x is seen[3] for x in seen[3:]));self.assertIsNot(seen[0],seen[3]);self.assertIsNotNone(seen[0])
                self.assertEqual([digest(a['path']) for a in assets],before)
            finally:lib.close()
