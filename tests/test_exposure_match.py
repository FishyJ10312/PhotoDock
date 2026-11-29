"""Frame-to-frame exposure and white-balance matching for continuous long exposure."""
import json,tempfile,time,unittest
from pathlib import Path
import numpy as np
from PIL import Image
import exposure_match as em
from core import Library,digest
from imaging import Composer, linear

def scene(seed=4,h=200,w=260):
 rng=np.random.default_rng(seed);base=rng.random((h//10,w//10,3))*.6+.15
 return np.kron(base,np.ones((10,10,1))).astype(np.float32)

class GainTests(unittest.TestCase):
 def test_recovers_exposure_and_white_balance_despite_moving_region(self):
  ref=scene();frame=ref*np.array([1.4,1.25,1.1],np.float32)
  frame[40:120,60:160]=np.random.default_rng(9).random((80,100,3))*.8+.05  # "water"
  gains,report=em.channel_gains(em.sample(ref),em.sample(frame),np.ones(ref.shape[:2],bool)[::4,::4])
  self.assertTrue(report['applied']);np.testing.assert_allclose(gains,[1.4,1.25,1.1],rtol=.01)
  em.apply(frame,gains);np.testing.assert_allclose(frame[:40],ref[:40],atol=1e-4)
 def test_large_difference_is_reported_not_applied(self):
  ref=scene();frame=np.clip(ref*.3,0,1)
  gains,report=em.channel_gains(em.sample(ref),em.sample(frame),np.ones(ref.shape[:2],bool)[::4,::4])
  self.assertIsNone(gains);self.assertFalse(report['applied']);self.assertIn('1 EV',report['reason'])
 def test_too_few_samples(self):
  ref=np.zeros((80,80,3),np.float32)
  gains,report=em.channel_gains(em.sample(ref),em.sample(ref),np.ones((80,80),bool)[::4,::4])
  self.assertIsNone(gains);self.assertFalse(report['applied'])

class ComposerExposureTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.lib=Library(Path(self.tmp.name)/'library');self.comp=Composer(self.lib)
 def tearDown(self):self.lib.close(timeout=8);self.tmp.cleanup()
 def add(self,name,lin):
  enc=np.where(lin<=.0031308,12.92*lin,1.055*np.power(lin,1/2.4)-.055)
  p=Path(self.tmp.name)/name;Image.fromarray(np.round(np.clip(enc,0,1)*255).astype(np.uint8)).save(p);aid='a-'+name
  self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',
   (aid,digest(p),p.name,str(p),p.stat().st_size,'','','generated exposure control','photo','disabled'));return aid
 def run_job(self,ids,**kw):
  jid=self.comp.submit(dict(ids=ids,format='png',align=False,**kw));deadline=time.monotonic()+60
  while time.monotonic()<deadline:
   row=self.lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
   if row['status'] in ('done','error') and not self.comp.busy.locked():return row
   time.sleep(.02)
  self.fail('job did not finish')
 def test_drifting_frames_match_main_frame_and_recipe_records_gains(self):
  ref=scene();factors=[[1,1,1],[1.3,1.2,1.05],[.8,.85,1.15],[1.2,1.0,.9]]
  ids=[self.add('d%d.png'%i,np.clip(ref*np.array(f,np.float32),0,1)) for i,f in enumerate(factors)]
  matched=self.run_job(ids,match_exposure=True);plain=self.run_job(ids)
  self.assertEqual(matched['status'],'done',matched['error'])
  out=linear(np.array(Image.open(matched['output'])));base=linear(np.array(Image.open(plain['output'])))
  target=linear(np.array(Image.open(Path(self.tmp.name)/'d0.png')))
  self.assertLess(np.abs(out-target).mean(),np.abs(base-target).mean()/5)
  recipe=json.loads(Path(matched['output']).with_suffix('.json').read_text())
  self.assertEqual(recipe['fusion_report']['exposure_match']['frames_adjusted'],3)
  np.testing.assert_allclose(recipe['alignment'][1]['exposure_match']['gains'],factors[1],rtol=.02)
 def test_frame_beyond_match_range_is_left_out_and_reported(self):
  # Public HDR+ bursts: the last frame is ~+2 EV. It must not be averaged in unmatched.
  ref=scene();factors=[1,1.1,.95,.3]
  ids=[self.add('o%d.png'%i,np.clip(ref*f,0,1)) for i,f in enumerate(factors)]
  row=self.run_job(ids,match_exposure=True);self.assertEqual(row['status'],'done',row['error'])
  out=linear(np.array(Image.open(row['output'])));target=linear(np.array(Image.open(Path(self.tmp.name)/'o0.png')))
  self.assertLess(np.abs(out-target).mean(),.004)
  recipe=json.loads(Path(row['output']).with_suffix('.json').read_text());report=recipe['fusion_report']['exposure_match']
  self.assertEqual(report['frames_adjusted'],2);self.assertEqual(report['frames_excluded'],[3]);self.assertEqual(report['frames_left_unchanged'],[])
  frame=recipe['alignment'][3]['exposure_match'];self.assertTrue(frame['excluded']);self.assertLess(frame['ev'],-1.5)
 def test_every_other_frame_beyond_range_fails_clearly(self):
  ref=scene();ids=[self.add('x%d.png'%i,np.clip(ref*f,0,1)) for i,f in enumerate([1,.3])]
  row=self.run_job(ids,match_exposure=True);self.assertEqual(row['status'],'error');self.assertIn('第 2 张',row['error']);self.assertIn('1 EV',row['error'])
 def test_option_scope(self):
  ids=[self.add('s%d.png'%i,scene(i)) for i in range(5)]
  with self.assertRaisesRegex(ValueError,'连续拖影'):self.comp.submit(dict(ids=ids,fusion='clean',match_exposure=True))
  with self.assertRaisesRegex(ValueError,'布尔'):self.comp.submit(dict(ids=ids[:2],match_exposure='yes'))

if __name__=='__main__':unittest.main()
