import io
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PIL import Image
from core import Library
from receiver import Receiver
from app import make_server
from version import APP_VERSION


class ImagingHTTPV03Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.lib=Library(Path(self.tmp.name)/'data')
        self.ids=[]
        for i,color in enumerate(['black','white']):
            p=self.lib.root/'inbox'/f'{i}.png';Image.new('RGB',(120,80),color).save(p)
            self.lib.enqueue(p,p.name,'HTTP image fixture')
        self.lib.pending.join()
        self.ids=[a['id'] for a in self.lib.rows('SELECT * FROM assets ORDER BY rowid')]
        self.server=make_server(self.lib,Receiver(self.lib),0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.url='http://127.0.0.1:'+str(self.server.server_port)
        with urllib.request.urlopen(self.url) as response:
            self.token=response.read().decode().split('name="photodock-token" content="')[1].split('"')[0]

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join()
        self.lib.close();self.tmp.cleanup()

    def test_png_recipe_reference_and_job_metadata(self):
        request=urllib.request.Request(self.url+'/api/compose',json.dumps({'ids':self.ids,'mode':'long','align':False,'format':'png'}).encode(),headers={'X-PhotoDock-Token':self.token},method='POST')
        with urllib.request.urlopen(request) as response:
            jid=json.load(response)['id']
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            job=self.lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
            if job['status'] in ('done','error'):break
            time.sleep(.02)
        self.assertEqual(job['status'],'done',job['error'])
        with urllib.request.urlopen(self.url+'/api/state') as response:
            state=json.load(response)
        self.assertEqual(state['version'],APP_VERSION)
        self.assertEqual(state['jobs'][0]['format'],'png')
        self.assertTrue(state['jobs'][0]['can_compare'])
        with urllib.request.urlopen(self.url+'/export/'+jid) as response:
            self.assertEqual(response.headers.get_content_type(),'image/png')
            with Image.open(io.BytesIO(response.read())) as image:
                self.assertEqual(image.getpixel((60,40)),(188,188,188))
        with urllib.request.urlopen(self.url+'/export/'+jid+'?file=recipe') as response:
            self.assertEqual(response.headers.get_content_type(),'application/json')
            recipe=json.load(response)
            self.assertEqual(recipe['ids'],self.ids)
            self.assertEqual(recipe['version'],APP_VERSION)
        with urllib.request.urlopen(self.url+'/export/'+jid+'?file=reference') as response:
            self.assertEqual(response.headers.get_content_type(),'image/png')
            with Image.open(io.BytesIO(response.read())) as image:
                self.assertEqual(image.getpixel((60,40)),(0,0,0))

    def test_legacy_completed_jpeg_remains_viewable(self):
        jid='a'*32;out=self.lib.root/'exports'/f'{jid}.jpg'
        Image.new('RGB',(20,10),'red').save(out)
        self.lib.execute("INSERT INTO jobs(id,mode,status,params,output,created) VALUES(?,?,?,?,?,?)",(jid,'long','done',json.dumps({'ids':self.ids,'mode':'long'}),str(out),'2026-01-01T00:00:00'))
        with urllib.request.urlopen(self.url+'/api/state') as response:
            legacy=json.load(response)['jobs'][0]
        self.assertFalse(legacy['preview']);self.assertFalse(legacy['can_compare'])
        with urllib.request.urlopen(self.url+'/export/'+jid) as response:
            self.assertEqual(response.headers.get_content_type(),'image/jpeg')
            self.assertTrue(response.read().startswith(b'\xff\xd8'))

    def test_v031_reference_jpeg_remains_comparable_with_legacy_resolution_flag(self):
        jid='b'*32;out=self.lib.root/'exports'/f'{jid}.jpg'
        Image.new('RGB',(160,90),'red').save(out)
        Image.new('RGB',(80,45),'blue').save(out.with_name(jid+'.reference.jpg'))
        self.lib.execute("INSERT INTO jobs(id,mode,status,params,output,created) VALUES(?,?,?,?,?,?)",
                         (jid,'long','done',json.dumps({'version':'0.3.1'}),str(out),'2099-01-01'))
        with urllib.request.urlopen(self.url+'/api/state') as response:
            old=json.load(response)['jobs'][0]
        self.assertTrue(old['can_compare']);self.assertFalse(old['reference_fullres'])
        with urllib.request.urlopen(self.url+'/export/'+jid+'?file=reference') as response:
            self.assertEqual(response.headers.get_content_type(),'image/jpeg')
            payload=response.read()
            with Image.open(io.BytesIO(payload)) as image:self.assertEqual(image.size,(80,45))
            self.assertTrue(payload.startswith(b'\xff\xd8'))

    def test_comparison_bootstrap_uses_existing_static_route(self):
        with urllib.request.urlopen(self.url+'/') as response:
            html=response.read().decode()
        self.assertNotIn('/compare.js',html)
        with urllib.request.urlopen(self.url+'/app.js') as response:
            script=response.read().decode()
        self.assertIn('class ComparisonViewer',script)
        self.assertIn('new PhotoDockCompare.ComparisonViewer',script)
