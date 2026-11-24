import unittest,tempfile,time,json
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
from people_motion import PersonExcludedMean
from clean_background import BackgroundStack
from imaging import Composer,linear,encode
from core import Library,digest

class PeopleMotionTests(unittest.TestCase):
    def test_water_keeps_measured_average_and_real_background_recovers(self):
        rng=np.random.default_rng(42601);truth=rng.uniform(.05,.7,(32,48,3)).astype(np.float32)
        frames=[];masks=[]
        for i in range(7):
            f=truth.copy();m=np.zeros((32,48),bool)
            f[20:]=.1 if i<5 else .9  # brief real splash: old median rejects it
            m[3:15,i*5:i*5+8]=True;f[m]=[.95,.01,.01]
            frames.append(f);masks.append(m)
        snapshots=[f.copy() for f in frames];new=PersonExcludedMean(7,truth.shape)
        with tempfile.TemporaryDirectory() as tmp:
            old=BackgroundStack(tmp,7,truth.shape)
            try:
                for i,(f,m) in enumerate(zip(frames,masks)):
                    valid=np.ones((32,48),bool);new.add(i,f,valid,m);old.add(i,f,valid,m)
                out,report=new.finish();before,_=old.finish()
                expected=sum(frames)/7
                np.testing.assert_array_equal(out[20:],expected[20:])
                self.assertGreater(float(np.abs(before[20:]-expected[20:]).mean()),.2)
                np.testing.assert_allclose(out[:20],truth[:20],atol=1e-7)
                self.assertEqual(report['fallback_pixels'],0)
            finally:old.close();new.close()
        for a,b in zip(frames,snapshots):np.testing.assert_array_equal(a,b)

    def test_unseen_regions_reference_and_invalid_samples_never_enter_average(self):
        s=PersonExcludedMean(5,(11,13,3));frames=[]
        try:
            for i in range(5):
                f=np.full(s.shape,.1+i*.1,np.float32);m=np.zeros((11,13),bool);m[2:5,3:7]=True
                v=np.ones(m.shape,bool)
                if i:v[:2]=False;f[:2]=np.nan
                frames.append(f.copy());s.add(i,f,v,m)
            out,report=s.finish();np.testing.assert_array_equal(out[:2],frames[0][:2]);np.testing.assert_array_equal(out[2:5,3:7],frames[0][2:5,3:7])
            np.testing.assert_allclose(out[6:],.3,atol=1e-7);self.assertEqual(report['fallback_pixels'],12)
        finally:s.close()

    def test_empty_masks_match_smooth_exactly_with_noninteger_samples_and_edges(self):
        rng=np.random.default_rng(42609);s=PersonExcludedMean(30,(37,41,3));acc=np.zeros(s.shape,np.float32);count=np.zeros(s.shape[:2],np.float32)
        try:
            for i in range(30):
                f=rng.uniform(0,1,s.shape).astype(np.float32);v=np.ones(s.shape[:2],bool);m=np.zeros(v.shape,bool)
                if i:v[:,0:i%6]=False
                s.add(i,f,v,m);acc+=np.where(v[...,None],f,0);count+=v
            out,report=s.finish();np.testing.assert_array_equal(out,acc/count[...,None]);self.assertEqual(report['edited_pixel_fraction'],0)
        finally:s.close()

    def test_bad_or_incomplete_input_and_cleanup(self):
        s=PersonExcludedMean(5,(5,7,3));f=np.ones(s.shape,np.float32);v=np.ones(s.shape[:2],bool);m=~v
        try:
            with self.assertRaises(ValueError):s.add(1,f,v,m)
            with self.assertRaises(ValueError):s.add(0,f,~v,m)
            with self.assertRaises(ValueError):s.add(0,f,v,m.astype(np.uint8))
            bad=f.copy();bad[0,0]=np.nan
            with self.assertRaises(ValueError):s.add(0,bad,v,m)
            with self.assertRaises(ValueError):s.finish()
            self.assertEqual(s.seen,0)
        finally:s.close()
        self.assertIsNone(s.acc);self.assertIsNone(s.reference)

    def test_composer_option_full_scene_water_and_roi_original_safety(self):
        rng=np.random.default_rng(42611);truth=rng.integers(25,180,(80,120,3),dtype=np.uint8)
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                for i in range(7):
                    im=truth.copy();im[55:]=30 if i<5 else 220;im[15:35,5+i*12:13+i*12]=[240,0,0]
                    p=lib.root/'inbox'/f'{i}.png';Image.fromarray(im).save(p);lib.enqueue(p,p.name,'generated motion control')
                lib.pending.join();assets=lib.rows('SELECT * FROM assets ORDER BY rowid');hashes=[digest(a['path']) for a in assets];c=Composer(lib)
                args=dict(ids=[a['id'] for a in assets],fusion='clean',remove_people=True,preserve_motion=True,align=False,format='png',feather=0)
                for bad in ({'preserve_motion':1},{'remove_people':False},{'fusion':'smooth'}):
                    with self.assertRaises(ValueError):c.submit(dict(args,**bad))
                def render(payload):
                    jid=c.submit(payload);deadline=time.monotonic()+15
                    while time.monotonic()<deadline:
                        row=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                        if row['status'] in ('done','error') and not c.busy.locked():break
                        time.sleep(.01)
                    self.assertEqual(row['status'],'done',row['error'])
                    return np.array(Image.open(row['output'])),json.loads(Path(row['output']).with_suffix('.json').read_text())
                mean,_=render(dict(args,fusion='smooth',remove_people=False,preserve_motion=False))
                with patch('people_mask.PersonMasker') as mock:
                    mock.return_value.predict.side_effect=lambda rgb:(rgb[:,:,0]>230)&(rgb[:,:,1]<5)
                    mock.return_value.recipe.return_value={'generated':'mask truth, not detector evaluation'}
                    for roi in (None,[0,.1,.9,.5]):
                        out,recipe=render(dict(args,clean_roi=roi));np.testing.assert_array_equal(out[55:],mean[55:]);np.testing.assert_array_equal(out[20:30,15:80],truth[20:30,15:80]);self.assertTrue(recipe['preserve_motion']);self.assertEqual(recipe['fusion_report']['fallback_pixels'],0)
                self.assertEqual(hashes,[digest(a['path']) for a in assets]);self.assertFalse(list((lib.root/'exports').glob('.stack-*')))
            finally:lib.close()

if __name__=='__main__':unittest.main()
