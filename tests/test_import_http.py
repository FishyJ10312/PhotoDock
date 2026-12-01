import io,json,sys,tempfile,threading,time,unittest,urllib.request
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PIL import Image
from core import Library,digest
from receiver import Receiver
from app import make_server

class ImportHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve();self.lib=Library(self.root/'data')
        self.receiver=Receiver(self.lib);self.server=make_server(self.lib,self.receiver,0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.url='http://127.0.0.1:'+str(self.server.server_port)
        with urllib.request.urlopen(self.url) as r:self.token=r.read().decode().split('name="photodock-token" content="')[1].split('"')[0]
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.lib.close();self.temp.cleanup()
    def post(self,path,body,token=True):
        headers={'Content-Type':'application/json'}
        if token:headers['X-PhotoDock-Token']=self.token
        req=urllib.request.Request(self.url+path,json.dumps(body).encode(),headers=headers,method='POST')
        with urllib.request.urlopen(req) as r:return json.load(r)
    def state(self):
        with urllib.request.urlopen(self.url+'/api/imports/state') as r:return json.load(r)
    def test_authenticated_scan_start_photos_video_destination_and_no_source_changes(self):
        source=self.root/'card';source.mkdir()
        exif=Image.Exif();exif[34665]={36867:'2020:07:08 12:13:14'}
        Image.new('RGB',(40,30),'green').save(source/'ONE.JPG',exif=exif)
        # Transport fixture + exact matching Sony XML capture time, not decoded video.
        (source/'ONE.MP4').write_bytes(b'opaque generated video fixture')
        (source/'ONEM01.XML').write_text('<NonRealTimeMeta xmlns="urn:schemas-professionalDisc:nonRealTimeMeta:ver.2.20"><CreationDate value="2020-07-08T12:13:14+11:00"/></NonRealTimeMeta>')
        before={p.name:digest(p) for p in source.iterdir()};settings=digest(self.lib.config_path)
        sid=self.post('/api/imports/scan',{'backend':'card','source':str(source),'scope':'date','day':'2020-07-08'})['scan_id']
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            scanned=next(s for s in self.state()['scans'] if s['scan_id']==sid)
            if scanned['status']!='scanning':break
            time.sleep(.05)
        self.assertEqual(scanned['status'],'ready',scanned)
        self.assertEqual(scanned['summary']['selected'],2)
        tid=self.post('/api/imports/start',{'scan_id':sid})['id']
        while time.monotonic()<deadline:
            task=next(t for t in self.state()['tasks'] if t['id']==tid)
            if task['status'] in ('done','paused'):break
            time.sleep(.05)
        self.assertEqual(task['status'],'done',task)
        assets=self.lib.rows('SELECT * FROM assets')
        self.assertEqual({Path(a['path']).parent.name for a in assets},{'Photos','Videos'})
        self.assertEqual({a['captured'][:10] for a in assets},{'2020-07-08'})
        self.assertEqual(before,{p.name:digest(p) for p in source.iterdir()})
        self.assertEqual(digest(self.lib.config_path),settings)
    def test_readonly_source_browse_and_invalid_mutations(self):
        before={p.name for p in self.root.iterdir()}
        listing=self.post('/api/imports/browse',{'path':str(self.root)})
        self.assertFalse(listing['can_create']);self.assertEqual(before,{p.name for p in self.root.iterdir()})
        with self.assertRaises(urllib.error.HTTPError) as e:self.post('/api/imports/scan',{'backend':'card','source':'/tmp'},token=False)
        self.assertEqual(e.exception.code,403)
        with self.assertRaises(urllib.error.HTTPError) as e:self.post('/api/imports/control',{'id':'../x','action':'cancel'})
        self.assertEqual(e.exception.code,400)
    def test_page_and_script_available_without_starting_device_access(self):
        with urllib.request.urlopen(self.url+'/imports.js') as r:self.assertIn('PhotoDockImports',r.read().decode())
        state=self.state();self.assertEqual(state['tasks'],[]);self.assertEqual(state['scans'],[])
        self.assertEqual(state['layout'],'date_media')

if __name__=='__main__':unittest.main()
