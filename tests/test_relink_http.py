import json,re,tempfile,threading,time,unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request
from tests.loopback_http import urlopen
from core import Library
from receiver import Receiver
from app import make_server

class RelinkHTTPTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.lib=Library(Path(self.temp.name)/'data');self.server=make_server(self.lib,Receiver(self.lib),0,desktop_control=True)
  self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.base='http://127.0.0.1:'+str(self.server.server_port)
  self.token=re.search(r'name="photodock-token" content="([^"]+)"',urlopen(self.base).read().decode())[1]
 def tearDown(self):
  self.server.shutdown();self.server.server_close();self.lib.close();self.temp.cleanup()
 def post(self,route,body,token=None):
  request=Request(self.base+route,data=json.dumps(body).encode(),headers={'Content-Type':'application/json','X-PhotoDock-Token':token if token is not None else self.token})
  with urlopen(request) as r:return json.load(r)
 def test_routes_and_read_only_picker_no_settings_changes(self):
  before=self.lib.config_path.read_bytes();folder=Path(self.temp.name)/'moved';folder.mkdir()
  result=self.post('/api/folders',dict(target='relink',path=str(folder)));self.assertFalse(result['can_create']);self.assertTrue(result['selectable'])
  task=self.post('/api/assets/relink/scan',dict(scope='missing',path=str(folder)));tid=task['id'];deadline=time.monotonic()+5
  while time.monotonic()<deadline:
   state=self.post('/api/assets/relink/status',{'id':tid})
   if state['status']!='scanning':break
   time.sleep(.01)
  self.assertEqual(state['status'],'ready');self.assertEqual(json.load(urlopen(self.base+'/api/assets/relink/status?id='+tid))['id'],tid)
  self.assertEqual(self.post('/api/assets/relink/cancel',{'id':tid})['status'],'cancelled');self.assertEqual(before,self.lib.config_path.read_bytes())
 def test_invalid_session_path_task_and_candidate_are_rejected(self):
  for route,body,token,code in [('/api/assets/relink/scan',{'path':'/tmp'},'wrong',403),('/api/assets/relink/scan',{'path':'relative'},None,400),('/api/assets/relink/status',{'id':{}},None,400),('/api/folders/create',{'target':'relink','path':'/tmp','name':'not-created'},None,400)]:
   with self.subTest(route=route,body=body),self.assertRaises(HTTPError) as error:self.post(route,body,token)
   self.assertEqual(error.exception.code,code)
