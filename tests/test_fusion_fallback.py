import json,sys,tempfile,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'/'baselines'))
import numpy as np
from PIL import Image
from stacking import TemporalStack
from core import Library,digest
from imaging import Composer
from check_fusion_fallback_v046 import fuse,fixture


class FusionFallbackTests(unittest.TestCase):
    def test_all_rgb_samples_rejected_preserves_one_real_observation(self):
        frames=fixture(6301)
        pixels,report=fuse(TemporalStack,frames)
        np.testing.assert_array_equal(pixels[24:56,40:80],frames[0][24:56,40:80].astype(np.float16).astype(np.float32))
        self.assertEqual(report['fallback_pixels'],1280)
        self.assertAlmostEqual(report['fallback_fraction'],1280/(96*128),places=6)

    def test_invalid_first_sample_uses_first_complete_valid_rgb(self):
        colors=[[float('nan'),1,1],[1,0,0],[1,0,0],[0,1,0],[0,1,0],[0,0,1]]
        frames=[np.full((3,4,3),c,np.float32) for c in colors]
        pixels,report=fuse(TemporalStack,frames)
        np.testing.assert_array_equal(pixels,np.broadcast_to([1,0,0],pixels.shape))
        self.assertEqual(report['fallback_pixels'],12)
        self.assertAlmostEqual(report['rejected_fraction'],.8)

    def test_no_observations_raises_and_sparse_border_keeps_available_mean(self):
        frames=[np.full((3,4,3),i/10,np.float32) for i in range(5)]
        masks=[np.ones((3,4),bool) for _ in frames]
        for m in masks:m[0,0]=False
        with self.assertRaisesRegex(ValueError,'没有有效采样'):fuse(TemporalStack,frames,masks)
        masks[0][0,0]=True;masks[1][0,0]=True
        result,report=fuse(TemporalStack,frames,masks)
        expected=np.float16(.1).astype(np.float32)/2
        np.testing.assert_allclose(result[0,0],expected,rtol=0,atol=1e-8)
        self.assertEqual(report['fallback_pixels'],0)

    def test_composer_reports_ambiguity_and_preserves_input_files(self):
        frames=fixture(6323)
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                from imaging import encode
                for i,frame in enumerate(frames):
                    p=lib.root/'inbox'/f'ambiguous-{i}.png';Image.fromarray(encode(frame)).save(p)
                    lib.enqueue(p,p.name,'generated ambiguous colors')
                lib.pending.join();assets=lib.rows('SELECT * FROM assets ORDER BY rowid')
                before=[digest(a['path']) for a in assets];comp=Composer(lib)
                jid=comp.submit({'ids':[a['id'] for a in assets],'mode':'long','align':False,'fusion':'clean','format':'png'})
                deadline=time.monotonic()+10
                while time.monotonic()<deadline:
                    job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                    if job['status'] in ('done','error') and not comp.busy.locked():break
                    time.sleep(.02)
                self.assertEqual(job['status'],'done',job['error'])
                recipe=json.loads(Path(job['output']).with_suffix('.json').read_text())
                self.assertEqual(recipe['fusion_report']['fallback_pixels'],1280)
                with Image.open(job['output']) as image,Image.open(assets[0]['path']) as reference:
                    np.testing.assert_array_equal(np.array(image)[24:56,40:80],np.array(reference)[24:56,40:80])
                self.assertTrue(any('缺少一致采样' in e['message'] for e in lib.rows("SELECT * FROM events WHERE level='warning'")))
                self.assertEqual([digest(a['path']) for a in assets],before)
                self.assertEqual(list((lib.root/'exports').glob('.stack-*')),[])
            finally:lib.close()
