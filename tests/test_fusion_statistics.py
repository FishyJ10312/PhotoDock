"""Finite/missing-data reductions must preserve the v0.4.14 result exactly."""
import json,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'/'baselines'))
import numpy as np
from PIL import Image
from core import Library,digest
from imaging import Composer
from stacking import TemporalStack,temporal_statistics
from fusion_baseline_v0414 import TemporalStack as Previous


def fuse(cls,frames,masks,shadow):
    with tempfile.TemporaryDirectory() as tmp:
        stack=cls(tmp,len(frames),frames[0].shape,shadow_cleanup=shadow)
        try:
            for i,(frame,mask) in enumerate(zip(frames,masks)):stack.add(i,frame,mask)
            return stack.finish()
        finally:stack.close()


class FusionStatisticsTests(unittest.TestCase):
    def test_exact_statistics_odd_even_counts_and_all_validity_branches(self):
        rng=np.random.default_rng(41501)
        for n in (5,6,15,30):
            for width in (1,7,41):
                for kind in ('complete','border','sparse'):
                    with self.subTest(n=n,width=width,kind=kind):
                        tile=rng.uniform(0,1,(n,3,width,3)).astype(np.float16).astype(np.float32)
                        if kind=='border':tile[1:,:,:1]=np.nan
                        if kind=='sparse':tile[1:,:,:max(1,width*3//4)]=np.nan
                        before=tile.copy();valid=np.isfinite(tile).all(-1)
                        median=np.nanmedian(tile,axis=0);mad=np.nanmedian(np.abs(tile-median),axis=0)
                        actual,deviation=temporal_statistics(tile,valid)
                        np.testing.assert_array_equal(actual,median);np.testing.assert_array_equal(deviation,mad)
                        np.testing.assert_array_equal(tile,before)

    def test_full_fusion_keeps_noise_transients_edges_tail_tiles_and_reports(self):
        rng=np.random.default_rng(41503);shape=(35,61,3)
        for n in (5,8,30):
            frames=[rng.uniform(.09,.11,shape).astype(np.float32) for _ in range(n)]
            for i,frame in enumerate(frames):frame[8:18,(i*7)%45:(i*7)%45+12]=[.8,.02,.1]
            for kind in ('complete','edges','sparse'):
                masks=[np.ones(shape[:2],bool) for _ in frames]
                for mask in masks[1:]:
                    if kind=='edges':mask[:3]=False;mask[:,:2]=False
                    if kind=='sparse':mask[:,:45]=False
                for shadow in (False,True):
                    with self.subTest(n=n,kind=kind,shadow=shadow):
                        old,report=fuse(Previous,frames,masks,shadow);new,actual=fuse(TemporalStack,frames,masks,shadow)
                        np.testing.assert_array_equal(old,new);self.assertEqual(report,actual)

    def test_incomplete_rgb_and_impossible_channel_median_keep_fallback(self):
        colors=np.float32([[1,0,0],[1,0,0],[0,1,0],[0,1,0],[0,0,1]])
        frames=[np.broadcast_to(c,(17,9,3)).copy() for c in colors]
        frames[1][0,0,1]=np.inf;frames[2][0,1,2]=np.nan
        masks=[np.ones((17,9),bool) for _ in frames]
        for shadow in (False,True):
            old,report=fuse(Previous,frames,masks,shadow);new,actual=fuse(TemporalStack,frames,masks,shadow)
            np.testing.assert_array_equal(old,new);self.assertEqual(report,actual)
            self.assertGreater(actual['fallback_pixels'],0);self.assertTrue(np.isfinite(new).all())

    def test_no_valid_sample_still_fails_instead_of_filling_in(self):
        frames=[np.full((17,8,3),.2,np.float32) for _ in range(5)]
        masks=[np.ones((17,8),bool) for _ in frames]
        for mask in masks:mask[16,7]=False
        for cls in (Previous,TemporalStack):
            with self.assertRaisesRegex(ValueError,'有效采样'):fuse(cls,frames,masks,False)

    def test_composer_export_and_protected_details_match_baseline_without_touching_originals(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                rng=np.random.default_rng(41509)
                base=rng.integers(35,195,(96,128,3),dtype=np.uint8)
                for i in range(7):
                    frame=np.clip(base.astype(np.int16)+rng.integers(-2,3,base.shape),0,255).astype(np.uint8)
                    frame[30:45,5+i*14:17+i*14]=[240,15,25]
                    p=lib.root/'inbox'/f'generated-{i}.png';Image.fromarray(frame).save(p);lib.enqueue(p,p.name,'generated statistics fixture')
                lib.pending.join();assets=lib.rows('SELECT * FROM assets ORDER BY rowid');originals=[digest(a['path']) for a in assets]
                comp=Composer(lib)
                def render(cls,shadow):
                    with patch('stacking.TemporalStack',cls):
                        jid=comp.submit({'ids':[a['id'] for a in assets],'mode':'long','fusion':'clean','align':False,'format':'png','shadow_cleanup':shadow,'protect_roi':[.2,.2,.4,.4],'feather':0})
                        deadline=time.monotonic()+10
                        while time.monotonic()<deadline:
                            row=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                            if row['status'] in ('done','error') and not comp.busy.locked():break
                            time.sleep(.01)
                        self.assertEqual(row['status'],'done',row['error'])
                    with Image.open(row['output']) as image:pixels=np.array(image)
                    recipe=json.loads(Path(row['output']).with_suffix('.json').read_text())
                    return pixels,recipe
                for shadow in (False,True):
                    before,old=render(Previous,shadow);after,new=render(TemporalStack,shadow)
                    np.testing.assert_array_equal(after,before);self.assertEqual(new['fusion_report'],old['fusion_report'])
                    with Image.open(assets[0]['path']) as image:reference=np.array(image)
                    np.testing.assert_array_equal(after[19:38,25:51],reference[19:38,25:51])
                    self.assertEqual(new['protect_roi'],[.2,.2,.4,.4]);self.assertEqual(new['shadow_cleanup'],shadow)
                self.assertEqual(originals,[digest(a['path']) for a in assets]);self.assertEqual(list((lib.root/'exports').glob('.stack-*')),[])
            finally:lib.close()

if __name__=='__main__':unittest.main()
