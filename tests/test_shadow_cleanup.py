import json,sys,tempfile,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'/'baselines'))
import numpy as np
from PIL import Image
from core import Library,digest
from imaging import Composer,encode,linear
from stacking import TemporalStack
from fusion_baseline_v047 import TemporalStack as Previous
from check_fusion_fallback_v046 import fuse
from check_shadows_v048 import ShadowStack,scene


class ShadowCleanupTests(unittest.TestCase):
    def test_opt_in_reduces_low_noise_dark_ghosts_default_is_exactly_unchanged(self):
        for seed in [8303,8311]:
            for noise in [0,1,6]:
                truth,frames,affected=scene(seed,noise=noise)
                old,r0=fuse(Previous,frames);default,r1=fuse(TemporalStack,frames)
                np.testing.assert_array_equal(old,default);self.assertEqual(r0,r1)
                result,report=fuse(ShadowStack,frames)
                self.assertTrue(report['shadow_cleanup']);self.assertEqual(report['noise_floor_srgb_codes'],4)
                if noise<=1:
                    before=np.abs(encode(old).astype(float)-truth)[affected].mean()
                    after=np.abs(encode(result).astype(float)-truth)[affected].mean()
                    self.assertLess(after,before*.3)
                    if noise==0:np.testing.assert_array_equal(encode(result),truth)

    def test_bright_texture_saturated_highlights_and_missing_samples_keep_old_behavior(self):
        rng=np.random.default_rng(8329)
        frames=[rng.uniform(.3,1,(35,37,3)).astype(np.float32) for _ in range(9)]
        for frame in frames:frame[:2]=1
        masks=[np.ones((35,37),bool) for _ in frames]
        for m in masks[1:]:m[:,:3]=False
        old,_=fuse(Previous,frames,masks);new,_=fuse(ShadowStack,frames,masks)
        np.testing.assert_array_equal(old,new)

    def test_composer_choice_recipe_protection_and_originals(self):
        truth,frames,affected=scene(8353,noise=1)
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                for i,frame in enumerate(frames):
                    p=lib.root/'inbox'/f'generated-{i}.png';Image.fromarray(encode(frame)).save(p);lib.enqueue(p,p.name,'generated shadows')
                lib.pending.join();assets=lib.rows('SELECT * FROM assets ORDER BY rowid');comp=Composer(lib)
                ids=[a['id'] for a in assets];before=[digest(a['path']) for a in assets]
                for extra in [{'shadow_cleanup':1},{'shadow_cleanup':True,'fusion':'smooth'},{'shadow_cleanup':True,'mode':'portrait','ids':ids[:2]}]:
                    with self.assertRaises(ValueError):comp.submit(dict({'ids':ids,'fusion':'clean'},**extra))
                for enabled in [False,True]:
                    payload={'ids':ids,'fusion':'clean','align':False,'format':'png','protect_roi':[.05,.05,.25,.2],'feather':0}
                    if enabled:payload['shadow_cleanup']=True
                    jid=comp.submit(payload);deadline=time.monotonic()+8
                    while time.monotonic()<deadline:
                        job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                        if job['status'] in ('done','error') and not comp.busy.locked():break
                        time.sleep(.02)
                    self.assertEqual(job['status'],'done',job['error'])
                    recipe=json.loads(Path(job['output']).with_suffix('.json').read_text());self.assertEqual(recipe['shadow_cleanup'],enabled)
                    with Image.open(job['output']) as im:result=np.array(im)
                    with Image.open(assets[0]['path']) as im:reference=np.array(im)
                    np.testing.assert_array_equal(result[4:19,9:48],reference[4:19,9:48])
                    if enabled:self.assertTrue(recipe['fusion_report']['shadow_cleanup'])
                self.assertEqual([digest(a['path']) for a in assets],before)
                self.assertFalse(list((lib.root/'exports').glob('.stack-*')))
            finally:lib.close()
