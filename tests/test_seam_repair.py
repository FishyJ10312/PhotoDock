import sys,tempfile,unittest
from pathlib import Path
import numpy as np,cv2
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from imaging import linear,encode
from clean_background import BackgroundStack
from seam_repair import repair_seams,_solve,CORE,HALO


def fixture(h=128,w=384):
    y,x=np.mgrid[:h,:w];rng=np.random.default_rng(42419)
    detail=5*np.sin(x*.83)+3*np.sin(y*1.12)+rng.normal(0,.6,(h,w))
    truth=np.stack([95+detail+8*np.sin(x*.05),108+detail,118+detail+8*np.cos(y*.09)],-1)
    # Genuine, persistent architectural edges survive in all observations.
    truth[20:100,35:39]+=45;truth[42:46,30:130]+=35
    truth=np.rint(truth).astype(np.uint8)
    seam=w//2;masks=[np.zeros((h,w),bool) for _ in range(6)]
    for i in [0,1]:masks[i][:,seam:]=True
    for i in [3,4]:masks[i][:,:seam-12]=True
    for i in [2,5]:masks[i][8:15,10:18]=True
    frames=[np.clip(truth.astype(np.int16)+(-12 if i<3 else 12),0,255).astype(np.uint8) for i in range(6)]
    for i in range(6):frames[i][masks[i]]=[20,20,20]
    return truth,frames,masks,seam


class SeamRepairTests(unittest.TestCase):
    def test_no_person_stack_skips_gradient_solver_entirely(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            stack=BackgroundStack(tmp,5,(33,41,3))
            try:
                for i in range(5):stack.add(i,np.full((33,41,3),.2,np.float32),np.ones((33,41),bool),np.zeros((33,41),bool))
                progress=[]
                with patch('seam_repair.repair_seams',side_effect=AssertionError('unnecessary gradient work')):result,report=stack.finish(progress.append)
                self.assertEqual(report['seam_repair']['candidate_edges'],0);self.assertEqual(progress[-1],1.)
            finally:stack.close()

    def test_reduces_false_seam_gradient_while_retaining_observed_texture(self):
        truth,frames,masks,seam=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            s=BackgroundStack(tmp,6,truth.shape)
            try:
                for i,f in enumerate(frames):s.add(i,linear(f),np.ones(truth.shape[:2],bool),masks[i])
                # Freeze the actual deployed v23 fusion while isolating this change.
                from unittest.mock import patch
                with patch('seam_repair.repair_seams',return_value={}):old,_=s.finish()
                old_rgb=encode(old);new=old.copy();report=repair_seams(new,s.frames,s.exclusions);new_rgb=encode(new)
                target=np.diff(truth.astype(float),axis=1);before=np.abs(np.diff(old_rgb.astype(float),axis=1)-target);after=np.abs(np.diff(new_rgb.astype(float),axis=1)-target)
                area=(slice(24,110),slice(seam-5,seam+5))
                # 8-bit rounding leaves a finite gradient-error floor after correction.
                self.assertLess(after[area].mean(),before[area].mean()*.5)
                # Texture away from the seam and genuine contrast edge are preserved.
                np.testing.assert_array_equal(new_rgb[25:95,32:45],old_rgb[25:95,32:45])
                self.assertLessEqual(np.abs(new_rgb.astype(float)-old_rgb).max(),17)
                self.assertGreater(report['candidate_edges'],0)
                unseen=np.all(masks,axis=0);np.testing.assert_array_equal(new_rgb[unseen],old_rgb[unseen])
            finally:s.close()

    def test_true_background_edges_are_not_smoothed_and_progress_is_monotonic(self):
        truth,_,masks,_=fixture(128,256);progress=[]
        with tempfile.TemporaryDirectory() as tmp:
            s=BackgroundStack(tmp,6,truth.shape)
            try:
                for i,m in enumerate(masks):
                    f=truth.copy();f[m]=[15,30,60];s.add(i,linear(f),np.ones(truth.shape[:2],bool),m)
                out,report=s.finish(progress.append);good=~np.all(masks,axis=0)
                np.testing.assert_array_equal(encode(out)[good],truth[good]);self.assertEqual(report['seam_repair']['candidate_edges'],0)
                self.assertTrue(all(a<=b for a,b in zip(progress,progress[1:])));self.assertEqual(progress[-1],1.)
            finally:s.close()

    def test_tile_halo_agrees_with_whole_domain_solution_near_boundaries(self):
        h,w=96,CORE*3;rhs=np.zeros((h,w,3),np.float32);domain=np.ones((h,w),bool)
        # A seam crossing both sides of a tile boundary; endpoint and no-data hole.
        rhs[8:88,CORE-1]=[22,18,12];rhs[8:88,CORE]=[-22,-18,-12];domain[30:48,CORE+18:CORE+31]=False
        whole,_=_solve(rhs,domain);tiled=np.zeros_like(rhs)
        for x in range(0,w,CORE):
            sx,ex=max(0,x-HALO),min(w,x+CORE+HALO);piece,_=_solve(rhs[:,sx:ex],domain[:,sx:ex]);tiled[:,x:x+CORE]=piece[:,x-sx:x+CORE-sx]
        self.assertLess(float(np.abs(whole-tiled).max()),.1)
        np.testing.assert_array_equal(whole[~domain],0)

    def test_no_visible_background_or_person_region_means_no_edit(self):
        rng=np.random.default_rng(42433);shape=(33,43,3)
        for no_background in [False,True]:
            with tempfile.TemporaryDirectory() as tmp:
                s=BackgroundStack(tmp,5,shape)
                try:
                    for i in range(5):s.add(i,rng.uniform(.02,.7,shape).astype(np.float32),np.ones(shape[:2],bool),np.full(shape[:2],no_background))
                    value=rng.uniform(.1,.5,shape).astype(np.float32);before=value.copy();report=repair_seams(value,s.frames,s.exclusions)
                    np.testing.assert_array_equal(value,before);self.assertEqual(report['candidate_edges'],0)
                finally:s.close()

if __name__=='__main__':unittest.main()
