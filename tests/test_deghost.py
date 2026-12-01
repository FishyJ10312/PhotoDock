"""Independent generated truth, robust merge invariants and Composer contracts."""
import hashlib,json,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parent/'baselines')]
import cv2,numpy as np
from PIL import Image
from deghost import ReferenceMerge
from imaging import Composer,linear,encode
from core import Library,digest
from stacking import TemporalStack


def scene(seed,noise=3,count=9):
    rng=np.random.default_rng(seed);h,w=128,192;y,x=np.indices((h,w))
    truth=np.stack([55+x*.3+12*np.sin(x/2),70+y*.2+10*np.sin(y/3),80+x*.1+8*np.cos(x/4)],-1)
    truth=np.clip(truth,0,255).astype(np.uint8);poses=[];noisy=[];motion=np.zeros((h,w),bool)
    for i in range(count):
        p=truth.copy();left=55+i*4
        p[30:97,left:left+24]=[25,30,35];p[97:112,left:left+6]=[25,30,35]
        p[97:112,left+18:left+24]=[25,30,35];motion[30:112,left:left+24]=True
        poses.append(p);noisy.append(np.clip(p.astype(float)+rng.normal(0,noise,p.shape),0,255).round().astype(np.uint8))
    return poses[0],noisy,motion


def merge(frames,masks=None):
    m=ReferenceMerge(frames[0],len(frames))
    for i,f in enumerate(frames[1:],1):m.add(i,f,np.ones(f.shape[:2],bool) if masks is None else masks[i])
    return m.finish()


def baseline(frames):
    with tempfile.TemporaryDirectory() as tmp:
        m=TemporalStack(tmp,len(frames),frames[0].shape)
        try:
            for i,f in enumerate(frames):m.add(i,f,np.ones(f.shape[:2],bool))
            return m.finish()[0]
        finally:m.close()


class DeghostTests(unittest.TestCase):
    def test_motion_pose_and_exposed_background_improve_on_independent_seeds(self):
        for seed in (42213,42221,42239):
            for noise in (1,5):
                with self.subTest(seed=seed,noise=noise):
                    truth,raw,motion=scene(seed,noise);frames=[linear(f) for f in raw]
                    old=encode(baseline(frames)).astype(float);new,report=merge(frames);new=encode(new).astype(float)
                    old_error=np.mean(np.abs(old-truth)[motion]);new_error=np.mean(np.abs(new-truth)[motion])
                    self.assertLess(new_error,old_error*.4)
                    # Exclude a small band around moving shapes from static-noise QA.
                    bg=~cv2.dilate(motion.astype(np.uint8),np.ones((9,9),np.uint8)).astype(bool)
                    error=np.mean((new-truth)[bg]**2);single=np.mean((raw[0].astype(float)-truth)[bg]**2)
                    self.assertLess(error,single*.4)
                    self.assertLessEqual(error,np.mean((old-truth)[bg]**2)*1.6+.2)
                    self.assertEqual(report['reference_frame'],0)

    def test_static_detail_color_and_identical_inputs_are_not_spatially_blurred(self):
        rng=np.random.default_rng(42251);ref=rng.uniform(.03,.9,(33,57,3)).astype(np.float32)
        frames=[ref.copy() for _ in range(5)];before=[f.copy() for f in frames]
        actual,report=merge(frames);np.testing.assert_allclose(actual,ref,atol=1e-7)
        for a,b in zip(frames,before):np.testing.assert_array_equal(a,b)
        self.assertEqual(report['effective_samples_min'],5)
        self.assertEqual(report['effective_samples_max'],5)

    def test_invalid_borders_nonfinite_values_and_global_changes_keep_real_reference(self):
        rng=np.random.default_rng(42259);ref=rng.uniform(.05,.1,(35,47,3)).astype(np.float32)
        invalid=np.full_like(ref,np.nan);mask=np.zeros(ref.shape[:2],bool)
        m=ReferenceMerge(ref,3);m.add(1,invalid,mask)
        bright=np.full_like(ref,.9);m.add(2,bright,np.ones(ref.shape[:2],bool))
        actual,report=m.finish();np.testing.assert_array_equal(actual,ref)
        self.assertTrue(np.isfinite(actual).all());self.assertEqual(report['effective_samples_min'],1)
        self.assertLessEqual(report['frames'][1]['similarity_scale_srgb_codes'],12)
        m=ReferenceMerge(ref,2);frame=ref.copy();frame[:,:5]=np.nan;mask[:]=True;mask[:,:5]=False
        m.add(1,frame,mask);actual,_=m.finish();np.testing.assert_allclose(actual,ref,atol=1e-7)

    def test_frame_order_shape_and_incomplete_run_fail_without_mutating_reference(self):
        ref=np.full((19,23,3),.2,np.float32);m=ReferenceMerge(ref,2)
        with self.assertRaises(ValueError):m.finish()
        with self.assertRaises(ValueError):m.add(2,ref,np.ones(ref.shape[:2],bool))
        with self.assertRaises(ValueError):m.add(1,ref[:-1],np.ones(ref.shape[:2],bool))
        m.add(1,ref,np.ones(ref.shape[:2],bool));m.finish()
        with self.assertRaises(ValueError):m.finish()
        with self.assertRaises(ValueError):m.add(1,ref,np.ones(ref.shape[:2],bool))
        np.testing.assert_array_equal(ref,np.full((19,23,3),.2,np.float32))

    def test_composer_mode_export_protection_and_original_integrity(self):
        truth,raw,_=scene(42263,count=5)
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                for i,f in enumerate(raw):
                    p=lib.root/'inbox'/f'generated-{i}.png';Image.fromarray(f).save(p);lib.enqueue(p,p.name,'generated deghost fixture')
                lib.pending.join();rows=lib.rows('SELECT * FROM assets ORDER BY rowid');ids=[r['id'] for r in rows];before=[digest(r['path']) for r in rows];comp=Composer(lib)
                for bad in ({'mode':'portrait','ids':ids[:2],'roi':[.1,.1,.5,.5]},{'shadow_cleanup':True}):
                    with self.assertRaises(ValueError):comp.submit(dict({'ids':ids,'fusion':'deghost'},**bad))
                params={'ids':ids,'fusion':'deghost','align':False,'format':'png','protect_roi':[.1,.1,.2,.2],'feather':0}
                def render():
                    jid=comp.submit(params);deadline=time.monotonic()+10
                    while time.monotonic()<deadline:
                        job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                        if job['status'] in ('done','error') and not comp.busy.locked():return job
                        time.sleep(.02)
                    self.fail('Composer did not finish')
                job=render();self.assertEqual(job['status'],'done',job['error']);recipe=json.loads(Path(job['output']).with_suffix('.json').read_text())
                self.assertEqual(recipe['fusion'],'deghost');self.assertEqual(recipe['fusion_report']['reference_frame'],0)
                with Image.open(job['output']) as im:actual=np.array(im)
                np.testing.assert_array_equal(actual[12:25,19:38],raw[0][12:25,19:38])
                with patch('deghost.ReferenceMerge.add',side_effect=ValueError('injected motion failure')):
                    failed=render();self.assertEqual(failed['status'],'error');self.assertIn('injected',failed['error'])
                self.assertFalse(comp.busy.locked());self.assertEqual(before,[digest(r['path']) for r in rows]);self.assertFalse(list((lib.root/'exports').glob('.stack-*')))
            finally:lib.close()

    def test_two_frames_and_thirty_frame_limit(self):
        ref=np.full((21,31,3),.2,np.float32)
        for n in (2,30):
            actual,report=merge([ref]*n);np.testing.assert_allclose(actual,ref,atol=1e-7);self.assertEqual(report['effective_samples_max'],n)
        for n in (1,31):
            with self.assertRaises(ValueError):ReferenceMerge(ref,n)
