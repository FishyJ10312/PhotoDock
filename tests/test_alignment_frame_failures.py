"""Unalignable sources are named individually and the job can be retried without them."""
import json,tempfile,time,unittest
from pathlib import Path
import numpy as np
from PIL import Image
from core import Library,digest
from imaging import Composer
from job_history import public_jobs

def scene(seed,shift=0):
 rng=np.random.default_rng(seed);base=(rng.random((60,80))*255).astype(np.uint8)
 big=np.kron(base,np.ones((4,4),np.uint8));big=np.roll(big,shift,axis=1)
 return np.stack([big,np.roll(big,7,axis=0),255-big],-1)

class AlignmentFrameFailureTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.lib=Library(Path(self.tmp.name)/'library');self.comp=Composer(self.lib);self.ids=[]
 def tearDown(self):
  self.lib.close(timeout=8);self.tmp.cleanup()
 def add(self,name,rgb):
  p=Path(self.tmp.name)/name;Image.fromarray(rgb).save(p);aid='a-'+name
  self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',
   (aid,digest(p),p.name,str(p),p.stat().st_size,'','','generated alignment control','photo','disabled'))
  return aid
 def run_job(self,ids,**kw):
  jid=self.comp.submit(dict(ids=ids,align=True,format='png',preview=True,**kw));deadline=time.monotonic()+60
  while time.monotonic()<deadline:
   row=self.lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
   if row['status'] in ('done','error','cancelled','interrupted') and not self.comp.busy.locked():return row
   time.sleep(.02)
  self.fail('job did not finish')
 def test_every_unalignable_frame_is_listed_and_exclusion_recomputes(self):
  ids=[self.add('f0.png',scene(1)),self.add('f1.png',scene(1,2)),self.add('bad2.png',scene(99)),
       self.add('f3.png',scene(1,3)),self.add('bad4.png',scene(77))]
  row=self.run_job(ids)
  self.assertEqual(row['status'],'error')
  self.assertIn('第 3 张（bad2.png）',row['error']);self.assertIn('第 5 张（bad4.png）',row['error'])
  self.assertNotIn('f1.png',row['error'])
  job=public_jobs([{k:row[k] for k in ('id','mode','status','progress','error','created','params','output')}])[0]
  self.assertEqual([f['id'] for f in job['alignment_failures']],[ids[2],ids[4]])
  self.assertEqual([f['index'] for f in job['alignment_failures']],[2,4])
  self.assertTrue(job['alignment_can_exclude']);self.assertEqual(job['ids'],ids)
  self.assertFalse(list((self.lib.root/'exports').glob('*'+row['id']+'*')))
  kept=[i for i in ids if i not in (ids[2],ids[4])]
  self.assertEqual(self.run_job(kept)['status'],'done')
 def test_too_few_remaining_frames_are_not_offered_for_exclusion(self):
  ids=[self.add('f0.png',scene(1)),self.add('bad1.png',scene(99))]
  row=self.run_job(ids)
  self.assertEqual(row['status'],'error');self.assertIn('不足 2 张',row['error'])
  self.assertFalse(json.loads(row['params'])['alignment_can_exclude'])
 def test_most_frames_failing_suggests_turning_alignment_off_for_a_tripod(self):
  # Public Fujifilm X-T2 nightscape on a fixed camera: matches land on the rotating stars,
  # 8 of 9 sources fail, and excluding them is the wrong advice.
  ids=[self.add('f0.png',scene(1)),self.add('f1.png',scene(1,2)),self.add('bad2.png',scene(99)),self.add('bad3.png',scene(77)),self.add('bad4.png',scene(55))]
  row=self.run_job(ids);self.assertEqual(row['status'],'error')
  self.assertIn('三脚架',row['error']);self.assertIn('关闭“对齐轻微相机抖动”',row['error'])
  self.assertTrue(json.loads(row['params'])['alignment_can_exclude'])
  one=self.run_job([self.add('g0.png',scene(3)),self.add('gbad.png',scene(98))]);self.assertIn('关闭“对齐轻微相机抖动”',one['error'])
 def test_a_few_failing_frames_do_not_get_the_tripod_hint(self):
  ids=[self.add('h0.png',scene(1)),self.add('h1.png',scene(1,2)),self.add('h2.png',scene(1,1)),self.add('h3.png',scene(1,3)),self.add('hbad.png',scene(99))]
  row=self.run_job(ids);self.assertEqual(row['status'],'error');self.assertNotIn('三脚架',row['error'])
 def test_successful_and_unrelated_errors_do_not_expose_failure_fields(self):
  ids=[self.add('f0.png',scene(1)),self.add('f1.png',scene(1,2))]
  row=self.run_job(ids);self.assertEqual(row['status'],'done')
  job=public_jobs([{k:row[k] for k in ('id','mode','status','progress','error','created','params','output')}])[0]
  self.assertNotIn('alignment_failures',job)

if __name__=='__main__':unittest.main()
