import hashlib
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from core import Library
from asset_relink import RelinkService, Cancelled


class RelinkTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.base=Path(self.temp.name)
  self.lib=Library(self.base/'data');self.service=RelinkService(self.lib)
  self.folder=self.base/'moved';self.folder.mkdir();self.serial=0
 def tearDown(self):
  self.service.close();self.lib.close();self.temp.cleanup()
 def asset(self,content=b'original bytes',name='DSC00001.JPG',kind='image',present=False):
  self.serial+=1;aid=f'{self.serial:032x}';sha=hashlib.sha256(content).hexdigest();old=self.base/'previous'/name
  if present:old.parent.mkdir(exist_ok=True);old.write_bytes(content)
  self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,preview,backup,backup_path) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
   (aid,sha,name,str(old),len(content),'2026-11-01T12:00:00','2026-10-10T08:00:00','FTP',kind,0,'done','/unmounted/backup/'+name))
  return aid
 def wait(self,tid):
  deadline=time.monotonic()+12
  while time.monotonic()<deadline:
   result=self.service.status({'id':tid})
   if result['status'] not in ('scanning','applying','finishing','cancelling'):return result
   time.sleep(.01)
  self.fail('task did not complete')
 def scan(self,ids=None):
  return self.wait(self.service.scan({'path':str(self.folder),'scope':'selected' if ids is not None else 'missing','ids':ids})['id'])
 def apply(self,t,choices=None):
  if choices is None:choices={r['id']:r['candidates'][0]['id'] for r in t['results'] if r['status']=='unique'}
  self.service.apply({'id':t['id'],'choices':choices});return self.wait(t['id'])
 def test_renamed_full_hash_and_identity_preserved_with_missing_thumbnail(self):
  f=self.folder/'completely renamed.JPG';Image.new('RGB',(80,120),(15,40,90)).save(f)
  aid=self.asset(f.read_bytes());self.lib.execute('INSERT INTO asset_notes VALUES(?,?,?,?)',(aid,3,1,'2026-11-12'));before_notes=self.lib.rows('SELECT * FROM asset_notes');before=self.lib.asset(aid);t=self.scan();self.assertEqual(t['results'][0]['status'],'unique')
  saved=self.apply(t);self.assertEqual(saved['status'],'done',saved);after=self.lib.asset(aid)
  for key in before:
   if key not in ('path','preview'):self.assertEqual(after[key],before[key],key)
  self.assertEqual(self.lib.rows('SELECT * FROM asset_notes'),before_notes);self.assertEqual(after['path'],str(f));self.assertTrue((self.lib.root/'previews'/(aid+'.jpg')).is_file())
  self.assertEqual(hashlib.sha256(f.read_bytes()).hexdigest(),before['sha'])
  repeat=self.service.apply({'id':t['id'],'choices':{aid:t['results'][0]['candidates'][0]['id']}})
  self.assertEqual(repeat['updated'],1);self.assertEqual(repeat['status'],'done')
 def test_same_name_size_different_content_not_match(self):
  self.asset(b'abc');(self.folder/'DSC00001.JPG').write_bytes(b'xyz');t=self.scan();self.assertEqual(t['results'][0]['status'],'missing')
 def test_multiple_copies_require_explicit_choice(self):
  aid=self.asset();(self.folder/'one').write_bytes(b'original bytes');(self.folder/'two').write_bytes(b'original bytes')
  t=self.scan();r=t['results'][0];self.assertEqual(r['status'],'multiple');candidate=r['candidates'][1]
  saved=self.apply(t,{aid:candidate['id']});self.assertEqual(saved['status'],'done');self.assertEqual(self.lib.asset(aid)['path'],candidate['path'])
 def test_scope_is_frozen_even_if_another_asset_is_added(self):
  aid=self.asset();(self.folder/'one').write_bytes(b'original bytes');t=self.scan([aid]);self.asset(b'new photo',name='new.JPG')
  self.apply(t);self.assertEqual(len(self.lib.rows('SELECT * FROM assets')),2);self.assertEqual(t['scope'],'selected')
 def test_changed_file_prevents_whole_batch(self):
  aid=self.asset();other=self.asset(b'other bytes',name='other.JPG');f=self.folder/'one';f.write_bytes(b'original bytes');(self.folder/'two').write_bytes(b'other bytes')
  before=self.lib.rows('SELECT id,path FROM assets ORDER BY id');t=self.scan();f.write_bytes(b'changed bytes!')
  saved=self.apply(t);self.assertEqual(saved['status'],'error');self.assertEqual(saved['updated'],0);self.assertEqual(self.lib.rows('SELECT id,path FROM assets ORDER BY id'),before)
  self.assertEqual(len(saved['results']),2)
 def test_concurrent_record_change_prevents_whole_batch(self):
  aid=self.asset();(self.folder/'one').write_bytes(b'original bytes');t=self.scan()
  self.lib.execute("UPDATE assets SET backup_path='changed' WHERE id=?",(aid,));old=self.lib.asset(aid)['path']
  saved=self.apply(t);self.assertEqual(saved['status'],'error');self.assertEqual(self.lib.asset(aid)['path'],old)
 def test_present_original_not_relinked_and_restored_path_conflicts(self):
  aid=self.asset(present=True);(self.folder/'one').write_bytes(b'original bytes');self.assertEqual(self.scan([aid])['results'][0]['status'],'present');self.assertEqual(self.scan()['present_count'],1)
  original=Path(self.lib.asset(aid)['path']);original.unlink();t=self.scan();original.write_bytes(b'original bytes')
  self.assertEqual(self.apply(t)['status'],'error');self.assertEqual(self.lib.asset(aid)['path'],str(original))
 def test_offline_folder_errors_and_cancel_is_registered(self):
  self.asset();task=self.service.scan({'path':str(self.base/'offline')});self.assertEqual(self.wait(task['id'])['status'],'error')
  def wait_for_cancel(t,request,on_message):
   while not t['cancel'].wait(.005):pass
   raise Cancelled()
  with patch.object(self.service,'_run',wait_for_cancel):
   t=self.service.scan({'path':str(self.folder)});self.assertTrue(any(n.startswith('relink-scan:') for n in self.lib.task_threads))
   from desktop_runtime import DesktopRuntime
   from receiver import Receiver
   runtime=DesktopRuntime(self.lib,Receiver(self.lib),lambda:None,version='test',http_port=0)
   self.assertEqual(runtime.status()['active_scans'],1);self.assertTrue(runtime.status()['busy'])
   self.service.cancel({'id':t['id']});self.assertEqual(self.wait(t['id'])['status'],'cancelled')
 def test_symlink_and_special_file_never_match(self):
  import os
  self.asset();outside=self.base/'outside';outside.write_bytes(b'original bytes');(self.folder/'link').symlink_to(outside);os.mkfifo(self.folder/'pipe')
  self.assertEqual(self.scan()['results'][0]['status'],'missing')
 def test_invalid_candidate_and_restart_expiry(self):
  aid=self.asset();(self.folder/'one').write_bytes(b'original bytes');t=self.scan()
  with self.assertRaises(ValueError):self.service.apply({'id':t['id'],'choices':{aid:str(self.folder/'one')}})
  with self.assertRaises(ValueError):RelinkService(self.lib).status({'id':t['id']})
  with self.assertRaises(ValueError):self.service.status({'id':{}})
 def test_cancel_ready_prevents_apply(self):
  self.asset();(self.folder/'one').write_bytes(b'original bytes');t=self.scan();self.service.cancel({'id':t['id']})
  with self.assertRaises(ValueError):self.apply(t)
 def test_real_hash_worker_is_cancelled_without_changing_original_records(self):
  aid=self.asset(b'placeholder');file=self.folder/'large-generated.jpg'
  with file.open('wb') as f:f.truncate(256*1024*1024)
  with file.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
  self.lib.execute('UPDATE assets SET bytes=?,sha=? WHERE id=?',(file.stat().st_size,sha,aid));before=self.lib.asset(aid)
  t=self.service.scan({'path':str(self.folder)});deadline=time.monotonic()+5
  while time.monotonic()<deadline:
   state=self.service.status({'id':t['id']})
   if state['hashed_bytes']>0:break
   time.sleep(.001)
  self.assertEqual(state['status'],'scanning');self.assertGreater(state['hashed_bytes'],0)
  self.service.cancel({'id':t['id']});self.assertEqual(self.wait(t['id'])['status'],'cancelled')
  self.assertEqual(self.lib.asset(aid),before);self.assertEqual(file.stat().st_size,256*1024*1024)
 def test_archive_prefix_matches_and_nested_directory_scans(self):
  aid=self.asset();sub=self.folder/'2026'/'11';sub.mkdir(parents=True);(sub/'abcde1234567_DSC00001.JPG').write_bytes(b'original bytes')
  t=self.scan();self.assertEqual(t['results'][0]['status'],'unique');self.assertEqual(t['files'],1)

if __name__=='__main__':unittest.main()
