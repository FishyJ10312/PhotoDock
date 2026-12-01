import json,tempfile,threading,time,unittest,urllib.request,urllib.error
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from app import make_server
from core import Library,digest
from receiver import Receiver
from imaging import read_rgb

class CompositionCancelHTTPTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.lib=Library(Path(self.tmp.name)/'library');self.release=threading.Event();self.ids=[]
  for i,c in enumerate(('black','white')):
   p=Path(self.tmp.name)/('%d.png'%i);Image.new('RGB',(80,64),c).save(p);aid='generated-'+str(i);self.ids.append(aid)
   self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',
    (aid,digest(p),p.name,str(p),p.stat().st_size,'','','generated HTTP control','photo','disabled'))
  self.server=make_server(self.lib,Receiver(self.lib),0)
  self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.url='http://127.0.0.1:'+str(self.server.server_port)
  with urllib.request.urlopen(self.url) as r:self.token=r.read().decode().split('name="photodock-token" content="')[1].split('"')[0]
 def tearDown(self):
  self.release.set();self.server.shutdown();self.server.server_close();self.thread.join();self.lib.close(timeout=8);self.tmp.cleanup()
 def post(self,path,body=None,headers=None):
  request=urllib.request.Request(self.url+path,json.dumps(body or {}).encode(),headers=headers or {'X-PhotoDock-Token':self.token},method='POST')
  with urllib.request.urlopen(request,timeout=4) as r:return json.load(r)
 def get(self,path):
  with urllib.request.urlopen(self.url+path,timeout=4) as r:return json.load(r)
 def test_stop_has_same_host_token_controls_and_public_job_state(self):
  entered=threading.Event();release=self.release
  def load(*args,**kw):
   entered.set()
   if not release.wait(6):raise AssertionError('fixture not released')
   return read_rgb(*args,**kw)
  with patch('imaging.read_rgb',side_effect=load):
   jid=self.post('/api/compose',{'ids':self.ids,'align':False})['id'];self.assertTrue(entered.wait(3))
   state=self.get('/api/state');job=state['jobs'][0]
   self.assertTrue(job['can_cancel']);self.assertEqual(job['phase'],'preparing')
   self.assertEqual(state['composition_control_revision'],'cooperative-stop-v1')
   for headers in ({'X-PhotoDock-Token':'wrong'},{'X-PhotoDock-Token':self.token,'Host':'evil.invalid'},{'X-PhotoDock-Token':self.token,'Origin':'https://evil.invalid'}):
    with self.assertRaises(urllib.error.HTTPError) as error:self.post('/api/jobs/'+jid+'/cancel',headers=headers)
    self.assertEqual(error.exception.code,403)
   self.assertEqual(self.lib.rows('SELECT status FROM jobs WHERE id=?',(jid,))[0]['status'],'running')
   self.assertTrue(self.post('/api/jobs/'+jid+'/cancel')['accepted'])
   job=self.get('/api/jobs')['jobs'][0];self.assertEqual(job['status'],'cancelling');self.assertFalse(job['can_cancel'])
   self.assertNotIn('params',job);self.assertNotIn('output',job)
   release.set()
   deadline=time.monotonic()+5
   while time.monotonic()<deadline and self.server.composer.busy.locked():time.sleep(.01)
  job=self.get('/api/state')['jobs'][0];self.assertEqual(job['status'],'cancelled');self.assertFalse(job['can_cancel'])
  with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(self.url+'/export/'+jid)
  self.assertEqual(e.exception.code,404)
 def test_unknown_and_malformed_requests_do_not_create_or_mutate_jobs(self):
  for path,body in [('/api/jobs/'+'0'*32+'/cancel',{}),('/api/jobs/nope/cancel',{}),('/api/jobs/'+'a'*32+'/cancel',{'ids':self.ids})]:
   with self.assertRaises(urllib.error.HTTPError) as error:self.post(path,body)
   self.assertEqual(error.exception.code,400)
  self.assertEqual(self.lib.rows('SELECT * FROM jobs'),[])

if __name__=='__main__':unittest.main()
