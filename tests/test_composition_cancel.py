"""Actual Composer cancellation, publication races and resource release."""
import hashlib,json,sqlite3,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
from core import Library,digest
from imaging import Composer,read_rgb

class CompositionCancelTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.lib=Library(Path(self.tmp.name)/'library');self.comp=Composer(self.lib);self.ids=[];self.hashes={}
  self.release=threading.Event()
  for i in range(7):
   p=Path(self.tmp.name)/('source-%d.png'%i);Image.new('RGB',(160,128),(20+i*30,50+i*7,90+i*3)).save(p)
   aid='generated-'+str(i);self.ids.append(aid);self.hashes[str(p)]=digest(p)
   self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',
    (aid,digest(p),p.name,str(p),p.stat().st_size,'','','generated cancellation control','photo','disabled'))
  self.settings_sha=digest(self.lib.config_path);self.non_job_state=self.state_hash()
 def state_hash(self):
  connection=sqlite3.connect((self.lib.root/'library.sqlite3').as_uri()+'?mode=ro',uri=True)
  try:
   names=[r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'") if r[0] not in ('jobs','events','sqlite_sequence')]
   rows={name:[list(r) for r in connection.execute('SELECT * FROM "'+name+'" ORDER BY rowid')] for name in sorted(names)}
   return hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()
  finally:connection.close()
 def tearDown(self):
  self.release.set();self.lib.close(timeout=8)
  try:
   self.assertEqual(digest(self.lib.config_path),self.settings_sha)
   self.assertEqual(self.state_hash(),self.non_job_state)
  finally:self.tmp.cleanup()
 def submit(self,**kwargs):
  return self.comp.submit(dict(ids=self.ids[:2],align=False,format='png',**kwargs))
 def terminal(self,jid):
  deadline=time.monotonic()+8
  while time.monotonic()<deadline:
   row=self.lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
   if row['status'] in ('cancelled','done','error','interrupted') and not self.comp.busy.locked():return row
   time.sleep(.01)
  self.fail('composition did not release its processing channel')
 def original_bytes_unchanged(self):
  self.assertEqual({p:digest(p) for p in self.hashes},self.hashes)
 def blocked_read(self,entered):
  def load(*args,**kwargs):
   entered.set();self.assertTrue(self.release.wait(6));return read_rgb(*args,**kwargs)
  return load
 def test_stop_waits_for_native_step_then_releases_and_next_composition_runs(self):
  entered=threading.Event()
  with patch('imaging.read_rgb',side_effect=self.blocked_read(entered)):
   jid=self.submit();self.assertTrue(entered.wait(3))
   answer=self.comp.cancel(jid);self.assertTrue(answer['accepted'])
   self.assertEqual(self.lib.rows('SELECT status FROM jobs WHERE id=?',(jid,))[0]['status'],'cancelling')
   self.assertTrue(self.comp.busy.locked())
   self.release.set();row=self.terminal(jid)
  self.assertEqual(row['status'],'cancelled');self.assertEqual(row['output'],'')
  self.assertEqual(list((self.lib.root/'exports').iterdir()),[])
  self.assertEqual(self.comp.job_controls(),{})
  self.assertEqual(self.terminal(self.submit())['status'],'done')
  self.original_bytes_unchanged()
 def test_repeated_stop_is_idempotent_before_and_after_completion(self):
  entered=threading.Event()
  with patch('imaging.read_rgb',side_effect=self.blocked_read(entered)):
   jid=self.submit();self.assertTrue(entered.wait(3))
   for _ in range(2):self.assertTrue(self.comp.cancel(jid)['accepted'])
   self.release.set();self.assertEqual(self.terminal(jid)['status'],'cancelled')
  self.assertEqual(self.comp.cancel(jid),{'id':jid,'accepted':True,'status':'cancelled'})
  self.original_bytes_unchanged()
 def test_wrong_or_invalid_id_does_not_stop_the_active_job(self):
  entered=threading.Event()
  with patch('imaging.read_rgb',side_effect=self.blocked_read(entered)):
   jid=self.submit();self.assertTrue(entered.wait(3))
   for other in ('../other','0'*32):
    with self.assertRaises(ValueError):self.comp.cancel(other)
   self.assertEqual(self.lib.rows('SELECT status FROM jobs WHERE id=?',(jid,))[0]['status'],'running')
   self.release.set();self.assertEqual(self.terminal(jid)['status'],'done')
 def test_stop_before_worker_starts_never_decodes_any_original(self):
  queued=[]
  with patch.object(self.lib,'start_task',side_effect=lambda target,args,name:queued.append((target,args))):
   jid=self.submit()
  self.assertTrue(self.comp.cancel(jid)['accepted'])
  with patch('imaging.read_rgb',side_effect=AssertionError('cancelled queue must not read an image')):
   target,args=queued[0];target(*args)
  self.assertEqual(self.terminal(jid)['status'],'cancelled')
  self.original_bytes_unchanged()
 def test_publication_boundary_declines_late_stop_and_retains_complete_bundle(self):
  import export_bundle
  original=export_bundle.save_export_bundle;entered=threading.Event()
  def save(*args,**kwargs):
   entered.set();self.assertTrue(self.release.wait(6));return original(*args,**kwargs)
  with patch('export_bundle.save_export_bundle',side_effect=save):
   jid=self.submit();self.assertTrue(entered.wait(3))
   self.assertEqual(self.comp.job_controls()[jid]['phase'],'saving')
   self.assertFalse(self.comp.job_controls()[jid]['can_cancel'])
   self.assertFalse(self.comp.cancel(jid)['accepted'])
   self.release.set();row=self.terminal(jid)
  self.assertEqual(row['status'],'done');output=Path(row['output']);before=digest(output)
  self.assertFalse(self.comp.cancel(jid)['accepted']);self.assertEqual(digest(output),before)
  self.assertEqual(len(list(output.parent.iterdir())),3)
  self.original_bytes_unchanged()
 def test_stop_during_tiled_fusion_cleans_temporary_stack(self):
  from stacking import TemporalStack
  finish=TemporalStack.finish;entered=threading.Event()
  def blocked(stack,progress=None):
   entered.set();self.assertTrue(self.release.wait(6));return finish(stack,progress)
  with patch.object(TemporalStack,'finish',blocked):
   jid=self.comp.submit({'ids':self.ids[:5],'align':False,'format':'png','fusion':'clean'})
   self.assertTrue(entered.wait(3));self.assertTrue(self.comp.cancel(jid)['accepted']);self.release.set();row=self.terminal(jid)
  self.assertEqual(row['status'],'cancelled');self.assertEqual(list((self.lib.root/'exports').iterdir()),[])
  self.original_bytes_unchanged()
 def test_relaunch_terminalizes_a_persisted_stop_without_restarting_the_job(self):
  jid='c'*32
  self.lib.execute('INSERT INTO jobs(id,mode,status,params,created) VALUES(?,?,?,?,?)',(jid,'long','cancelling','{}','2026-01-01'))
  self.lib.close();self.lib=Library(self.lib.root);self.comp=Composer(self.lib)
  self.assertEqual(self.lib.rows('SELECT status FROM jobs WHERE id=?',(jid,))[0]['status'],'cancelled')
  self.assertEqual(self.comp.job_controls(),{})
 def test_model_is_closed_before_stopped_status_is_published(self):
  entered=threading.Event();closed=threading.Event();release=self.release
  class SuppliedModel:
   def __init__(self,**kwargs):pass
   def predict(self,rgb):
    entered.set()
    if not release.wait(6):raise AssertionError('model step not released')
    return np.zeros(rgb.shape[:2],bool)
   def close(self):closed.set()
  with patch('people_mask.PersonMasker',SuppliedModel):
   jid=self.comp.submit({'ids':self.ids[:5],'align':False,'fusion':'clean','remove_people':True,'preserve_motion':True})
   self.assertTrue(entered.wait(3));self.comp.cancel(jid)
   self.assertFalse(closed.is_set());self.assertTrue(self.comp.busy.locked())
   release.set();row=self.terminal(jid)
  self.assertEqual(row['status'],'cancelled');self.assertTrue(closed.is_set())
  self.assertEqual(list((self.lib.root/'exports').iterdir()),[])
 def test_failed_worker_start_is_terminal_and_does_not_leave_a_queue_lock(self):
  with patch.object(self.lib,'start_task',side_effect=RuntimeError('generated start failure')):
   with self.assertRaises(RuntimeError):self.submit()
  rows=self.lib.rows('SELECT * FROM jobs')
  self.assertEqual(len(rows),1);self.assertEqual(rows[0]['status'],'error')
  self.assertIn('generated start failure',rows[0]['error']);self.assertFalse(self.comp.busy.locked())
  self.assertEqual(self.comp.job_controls(),{})
 def test_broken_model_input_pipe_does_not_skip_reaping_or_temp_cleanup(self):
  from people_mask import PersonMasker
  from unittest.mock import Mock
  model=PersonMasker.__new__(PersonMasker);proc=Mock();temporary=Mock()
  proc.stdin.close.side_effect=BrokenPipeError('generated pipe closure')
  model.process=proc;model.temp=temporary
  try:model.close()
  except OSError:pass
  proc.wait.assert_called();proc.stdout.close.assert_called_once();temporary.cleanup.assert_called_once()
  self.assertIsNone(model.process);self.assertIsNone(model.temp)
 def test_real_offline_model_worker_is_reaped_after_a_stop(self):
  from people_mask import PersonMasker
  predict=PersonMasker.predict;entered=threading.Event();processes=[];instances=[];release=self.release
  def gated(model,rgb):
   mask=predict(model,rgb)
   instances.append(model);processes.append(model.process);entered.set()
   if not release.wait(6):raise AssertionError('actual model result not released')
   return mask
  with patch.object(PersonMasker,'predict',gated):
   jid=self.comp.submit({'ids':self.ids[:5],'align':False,'fusion':'clean','remove_people':True,'preserve_motion':True})
   self.assertTrue(entered.wait(12));self.assertIsNone(processes[0].poll())
   self.assertTrue(self.comp.cancel(jid)['accepted']);release.set();row=self.terminal(jid)
  self.assertEqual(row['status'],'cancelled');self.assertIsNotNone(processes[0].poll())
  self.assertTrue(processes[0].stdin.closed);self.assertTrue(processes[0].stdout.closed)
  self.assertIsNone(instances[0].process);self.assertIsNone(instances[0].temp)
  self.original_bytes_unchanged()
 def test_cleanup_warning_does_not_leave_a_permanent_processing_lock(self):
  from stacking import TemporalStack
  finish=TemporalStack.finish;close=TemporalStack.close;entered=threading.Event();release=self.release
  def blocked(stack,progress=None):
   entered.set()
   if not release.wait(6):raise AssertionError('fusion fixture not released')
   return finish(stack,progress)
  def failed_after_close(stack):
   close(stack);raise OSError('generated post-cleanup warning')
  with patch.object(TemporalStack,'finish',blocked),patch.object(TemporalStack,'close',failed_after_close):
   jid=self.comp.submit({'ids':self.ids[:5],'align':False,'fusion':'clean'})
   self.assertTrue(entered.wait(3));self.comp.cancel(jid);release.set();row=self.terminal(jid)
  self.assertEqual(row['status'],'cancelled');self.assertIn('清理',row['error'])
  self.assertEqual(self.comp.job_controls(),{});self.assertFalse(self.comp.busy.locked())
  self.assertEqual(list((self.lib.root/'exports').iterdir()),[])

if __name__=='__main__':unittest.main()
