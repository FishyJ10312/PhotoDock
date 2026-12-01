"""Ratings, durable drafts and original-size viewing use generated media only."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request
from urllib.error import HTTPError

from core import Library
from review_workspace import asset_info, set_rating, get_draft, save_draft, validate_draft, CHECKS
from review_image import render
from asset_catalog import asset_page
from tests.loopback_http import urlopen


def draft(ids):
    return dict(version=1,ids=ids,options=dict(mode='long',fusion='clean',format='png',feather=8,**{k:k=='align' for k in CHECKS}),roi=[.1,.2,.8,.9] if ids else None,
                brush=dict(enabled=True,frames=[dict(id=ids[0],strokes=[dict(mode='add',radius=.02,points=[[.25,.6]])])] if ids else [],tracking=None,reviewed=[]))


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.lib=Library(self.root/'library');self.ids=[format(i,'032x') for i in range(1,72)]
        self.path=self.root/'generated.JPG';Image.new('RGB',(5000,1200),(91,123,140)).save(self.path)
        self.sha=hashlib.sha256(self.path.read_bytes()).hexdigest()
        for i,aid in enumerate(self.ids):
            self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,preview,backup) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
             (aid,self.sha+str(i),f'QA-{i}.JPG',str(self.path),self.path.stat().st_size,'2026-11-03','2026-11-03','generated','image',1,'disabled'))
        self.lib.execute('UPDATE assets SET sha=? WHERE id=?',(self.sha,self.ids[0]))
        self.before=self.lib.rows('SELECT * FROM assets');self.settings=(self.lib.root/'settings.json').read_bytes()
    def tearDown(self):
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(),self.sha)
        self.assertEqual((self.lib.root/'settings.json').read_bytes(),self.settings)
        self.lib.close();self.tmp.cleanup()
    def test_rating_idempotence_conflict_and_no_original_metadata_change(self):
        aid=self.ids[0];a=set_rating(self.lib,dict(id=aid,rating=5,revision=0));self.assertEqual(a['rating_revision'],1)
        self.assertEqual(set_rating(self.lib,dict(id=aid,rating=5,revision=0)),a)
        with self.assertRaisesRegex(ValueError,'其他窗口'):set_rating(self.lib,dict(id=aid,rating=2,revision=0))
        self.assertEqual(set_rating(self.lib,dict(id=aid,rating=0,revision=1))['rating_revision'],2)
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),self.before)
    def test_ratings_reject_invalid_ids_types_and_client_paths(self):
        for data in [dict(id=self.ids[0],rating=True,revision=0),dict(id=self.ids[0],rating=6,revision=0),dict(id=self.ids[0],rating=2,revision=-1),dict(id='f'*32,rating=2,revision=0),dict(id='../x',rating=2,revision=0),dict(id=self.ids[0],rating=2,revision=0,path='x')]:
            with self.subTest(data=data),self.assertRaises(ValueError):set_rating(self.lib,data)
    def test_filters_and_pagination_reset_after_rating_edits(self):
        for aid in self.ids:set_rating(self.lib,dict(id=aid,rating=4,revision=0))
        first=asset_page(self.lib,dict(rating_filter='3'));self.assertEqual(first['total'],71)
        request=dict(rating_filter='3',upper=first['upper'],before=first['next_cursor'],notes_revision=first['notes_revision'])
        self.assertEqual(len(asset_page(self.lib,request)['assets']),11)
        set_rating(self.lib,dict(id=self.ids[0],rating=0,revision=1))
        reset=asset_page(self.lib,request);self.assertTrue(reset['reset']);self.assertEqual(reset['assets'][0]['id'],first['assets'][0]['id'])
        self.assertEqual(asset_page(self.lib,dict(rating_filter='unrated'))['total'],1)
        self.assertEqual(asset_page(self.lib,dict(rating_filter='5'))['total'],0)
    def test_draft_roundtrip_order_vectors_options_and_reopen(self):
        value=draft(self.ids[:3][::-1]);reply=save_draft(self.lib,dict(revision=0,draft=value));self.assertTrue(reply['saved'])
        set_rating(self.lib,dict(id=self.ids[0],rating=3,revision=0));self.lib.close();self.lib=Library(self.root/'library')
        result=get_draft(self.lib);self.assertEqual(result['draft'],value);self.assertEqual(result['issues'],[])
        self.assertEqual([a['id'] for a in result['assets']],value['ids']);self.assertEqual(asset_info(self.lib,dict(id=self.ids[0]))['rating'],3)
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),self.before)
    def test_draft_conflict_and_lost_response_idempotence(self):
        value=draft(self.ids[:2]);first=save_draft(self.lib,dict(revision=0,draft=value))
        self.assertEqual(save_draft(self.lib,dict(revision=0,draft=value)),first)
        changed=copy.deepcopy(value);changed['roi']=None
        self.assertTrue(save_draft(self.lib,dict(revision=0,draft=changed))['conflict']);self.assertEqual(get_draft(self.lib)['draft'],value)
        self.assertEqual(save_draft(self.lib,dict(revision=1,draft=changed))['revision'],2)
    def test_changed_or_missing_asset_cannot_be_silently_dropped_or_rebound(self):
        value=draft(self.ids[:3]);save_draft(self.lib,dict(revision=0,draft=value))
        self.lib.execute('DELETE FROM assets WHERE id=?',(self.ids[1],));self.lib.execute('UPDATE assets SET sha=? WHERE id=?',('changed',self.ids[2]))
        result=get_draft(self.lib);self.assertEqual(len(result['issues']),2);self.assertEqual(result['draft'],value);self.assertEqual(len(result['assets']),1)
    def test_invalid_drafts_do_not_replace_valid_saved_intent(self):
        value=draft(self.ids[:2]);save_draft(self.lib,dict(revision=0,draft=value))
        variants=[]
        for key,invalid in [('ids',self.ids[:31]),('ids',[self.ids[0]]*2),('roi',[float('nan'),0,1,1]),('brush',dict(enabled=True,frames=[dict(id=['bad'],strokes=[])],tracking=None,reviewed=[]))]:
            v=copy.deepcopy(value);v[key]=invalid;variants.append(v)
        v=copy.deepcopy(value);v['options']['align']=1;variants.append(v)
        v=copy.deepcopy(value);v['brush']['frames'][0]['strokes'][0]['radius']=0;variants.append(v)
        for v in variants:
            with self.subTest(v=v),self.assertRaises(ValueError):save_draft(self.lib,dict(revision=1,draft=v))
        self.assertEqual(get_draft(self.lib)['draft'],value)
    def test_full_size_16bit_tiff_choice_is_kept_in_drafts(self):
        value=draft(self.ids[:3]);value['options'].update(fusion='smooth',format='tiff16')
        self.assertTrue(save_draft(self.lib,dict(revision=0,draft=value))['saved'])
        self.assertEqual(get_draft(self.lib)['draft']['options']['format'],'tiff16')
        v=copy.deepcopy(value);v['options']['format']='tiff8'
        with self.assertRaises(ValueError):save_draft(self.lib,dict(revision=1,draft=v))
    def test_drafts_captured_by_the_studio_pass_server_validation(self):
        result=subprocess.run(['node',str(Path(__file__).with_name('studio_draft_options.cjs'))],capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        captured=json.loads(result.stdout)
        self.assertEqual([d['options']['match_exposure'] for d in captured],[True,False,True])
        self.assertEqual([d['rescue'] is None for d in captured],[True,True,False])
        for i,value in enumerate(captured):
            with self.subTest(i=i):self.assertEqual(validate_draft(value),value)
        value=dict(captured[1],ids=self.ids[:3]);self.assertTrue(save_draft(self.lib,dict(revision=0,draft=value))['saved']);self.assertEqual(get_draft(self.lib)['draft'],value)
        value=dict(captured[2],ids=self.ids[:3]);self.assertTrue(save_draft(self.lib,dict(revision=1,draft=value))['saved']);self.assertEqual(get_draft(self.lib)['draft']['rescue'],captured[2]['rescue'])
    def test_group_rescue_plan_in_drafts_is_optional_and_checked(self):
        value=draft(self.ids[:3]);self.assertEqual(validate_draft(value),value)
        good=dict(people=[dict(box=[.1,.2,.1,.1],frame=1),dict(box=[.5,.2,.1,.1],frame=None)],manual=[dict(roi=[.4,.6,.6,.9],source=2)])
        self.assertEqual(validate_draft(dict(value,rescue=good))['rescue'],good);self.assertIsNone(validate_draft(dict(value,rescue=None))['rescue'])
        for bad in (dict(people=[dict(box=[.1,.2,.1,.1],frame=0)],manual=[]),dict(people=[dict(box=[.1,.2,.1,.1],frame=True)],manual=[]),
                    dict(people=[],manual=[dict(roi=[.4,.6,.3,.9],source=1)]),dict(people=[],manual=[dict(roi=[.4,.6,.6,.9],source=3)]),
                    dict(people=[],manual=[dict(roi=[.1,.1,.2,.2],source=1)]*21),dict(people=[],manual=[],extra=[]),[]):
            with self.subTest(bad=bad),self.assertRaises(ValueError):validate_draft(dict(value,rescue=bad))
        with self.assertRaises(ValueError):validate_draft(dict(draft(self.ids[:11]),rescue=dict(people=[],manual=[])))
    def test_exposure_matching_is_optional_for_older_drafts_but_must_be_boolean(self):
        value=draft(self.ids[:2]);self.assertNotIn('match_exposure',value['options']);self.assertEqual(validate_draft(value),value)
        for bad in (1,None,'false'):
            v=copy.deepcopy(value);v['options']['match_exposure']=bad
            with self.subTest(bad=bad),self.assertRaises(ValueError):validate_draft(v)
        v=copy.deepcopy(value);v['options']['unknown_option']=True
        with self.assertRaises(ValueError):validate_draft(v)
    def test_unconfirmed_erase_only_and_empty_drafts_are_restorable(self):
        value=draft(self.ids[:1]);value['brush']['frames'][0]['strokes'][0]['mode']='erase'
        self.assertEqual(validate_draft(value),value);empty=draft([]);self.assertEqual(validate_draft(empty),empty)
    def test_tracking_restore_checks_identity_without_running_models(self):
        from unittest.mock import Mock
        value=draft(self.ids[:2]);value['brush']['tracking']=dict(id='a'*32,seed_sha256='b'*64)
        tracker=Mock();tracker.resolve.return_value=dict(id='a'*32,inputs=['private'],seed_brush={'frames':[]},status='done')
        save_draft(self.lib,dict(revision=0,draft=value),tracker);result=get_draft(self.lib,tracker)
        tracker.resolve.assert_called_with(value['brush']['tracking'],value['ids'],verify_sources=False)
        self.assertNotIn('inputs',result['tracking_record']);self.assertEqual(result['tracking_seed'],{'frames':[]})
        tracker.resolve.side_effect=ValueError('missing');self.assertTrue(get_draft(self.lib,tracker)['issues']);self.assertEqual(get_draft(self.lib,tracker)['draft'],value)
    def request_image(self,**updates):
        return dict(path=str(self.path),bytes=self.path.stat().st_size,sha=self.sha,kind='image',**updates)
    def test_original_size_and_jpeg_bytes_are_not_resized_or_reencoded(self):
        with tempfile.TemporaryDirectory() as out:
            result=render(self.request_image(),out);self.assertEqual((result['width'],result['height']),(5000,1200));self.assertEqual(result['kind'],'original')
            self.assertEqual((Path(out)/'display').read_bytes(),self.path.read_bytes())
    def test_png_and_raw_embedded_bytes_stay_at_native_preview_size(self):
        from PIL import Image
        from types import SimpleNamespace
        for ext in ['png','arw']:
            path=self.root/('qa.'+ext)
            if ext=='png':Image.new('RGB',(3000,500),(23,84,95)).save(path)
            else:path.write_bytes(b'generated raw placeholder')
            with tempfile.TemporaryDirectory() as out:
                request=dict(path=str(path),bytes=path.stat().st_size,sha=hashlib.sha256(path.read_bytes()).hexdigest(),kind='raw' if ext=='arw' else 'image')
                if ext=='arw':
                    raw=SimpleNamespace(extract_thumb=lambda:SimpleNamespace(format=1,data=self.path.read_bytes()))
                    from contextlib import nullcontext
                    mockraw=SimpleNamespace(imread=lambda _:nullcontext(raw),ThumbFormat=SimpleNamespace(JPEG=1))
                    with patch.dict('sys.modules',{'rawpy':mockraw}):result=render(request,out)
                    self.assertEqual(result['kind'],'embedded');self.assertEqual(result['width'],5000)
                else:
                    result=render(request,out);self.assertEqual(result['width'],3000)
                    self.assertEqual((Path(out)/'display').read_bytes(),path.read_bytes())
    def test_original_orientation_is_retained_in_bit_exact_jpeg(self):
        from PIL import Image
        image=self.root/'orientation.JPG';exif=Image.Exif();exif[274]=6;Image.new('RGB',(40,70)).save(image,exif=exif)
        with tempfile.TemporaryDirectory() as out:
            result=render(dict(path=str(image),bytes=image.stat().st_size,sha=hashlib.sha256(image.read_bytes()).hexdigest(),kind='image'),out)
            self.assertEqual((result['width'],result['height']),(70,40));self.assertEqual((Path(out)/'display').read_bytes(),image.read_bytes())
    def test_invalid_sources_and_overlarge_images_fail_without_writes(self):
        req=self.request_image();link=self.root/'link.JPG';link.symlink_to(self.path)
        for updates in [dict(sha='0'*64),dict(bytes=1),dict(path=str(link))]:
            with self.subTest(updates=updates),tempfile.TemporaryDirectory() as out,self.assertRaises((ValueError,OSError)):render(req|updates,out)
        with tempfile.TemporaryDirectory() as out,patch('review_image.MAX_PIXELS',10),self.assertRaisesRegex(ValueError,'像素'):render(req,out)
    def test_non_regular_and_unsupported_media_fail_without_waiting_or_reading(self):
        fifo=self.root/'pipe.JPG';os.mkfifo(fifo)
        with tempfile.TemporaryDirectory() as out,self.assertRaises(ValueError):render(self.request_image()|dict(path=str(fifo),bytes=0),out)
        with tempfile.TemporaryDirectory() as out,patch('review_image.os.open') as opened,self.assertRaisesRegex(ValueError,'此文件仍可标记星级'):
            render(self.request_image()|dict(path='/unavailable/movie.mp4',kind='video'),out)
        opened.assert_not_called()
    def test_tiff_is_full_resolution_conversion_not_thumbnail(self):
        from PIL import Image
        path=self.root/'qa.tif';Image.new('RGB',(2048,1024),(50,90,130)).save(path)
        with tempfile.TemporaryDirectory() as out:
            result=render(dict(path=str(path),bytes=path.stat().st_size,sha=hashlib.sha256(path.read_bytes()).hexdigest(),kind='image'),out)
            self.assertEqual(result['kind'],'converted')
            with Image.open(Path(out)/'display') as im:self.assertEqual(im.size,(2048,1024));self.assertEqual(im.getpixel((1,1)),(50,90,130))


class WorkspaceHTTPTests(WorkspaceTests):
    # Reuse setup helpers, but expose only endpoint checks to unittest.
    __unittest_skip__=False
    def setUp(self):
        super().setUp()
        from app import make_server
        from receiver import Receiver
        self.server=make_server(self.lib,Receiver(self.lib),0);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.url='http://127.0.0.1:'+str(self.server.server_port)
        with urlopen(self.url) as r:self.token=re.search(r'name="photodock-token" content="([^"]+)"',r.read().decode()).group(1)
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();super().tearDown()
    def post(self,path,data,**headers):
        return urlopen(Request(self.url+path,data=json.dumps(data).encode(),headers={'Content-Type':'application/json','X-PhotoDock-Token':self.token,**headers}))
    def test_http_image_binary_metadata_and_api_protections(self):
        with self.post('/api/review/image',dict(id=self.ids[0])) as r:
            self.assertEqual(json.loads(r.headers['X-PhotoDock-Image'])['width'],5000);self.assertEqual(r.read(),self.path.read_bytes())
        for path,data in [('/api/review/image',dict(id=self.ids[0])),('/api/review/rating',dict(id=self.ids[0],rating=3,revision=0)),('/api/studio-draft/get',{}),('/api/studio-draft/save',dict(revision=0,draft=draft(self.ids[:2])))]:
            for headers in [{'X-PhotoDock-Token':'wrong'},{'Host':'bad.example'},{'Origin':'https://bad.example'}]:
                with self.subTest(path=path,headers=headers),self.assertRaises(HTTPError) as e:self.post(path,data,**headers)
                self.assertEqual(e.exception.code,403)
    def test_http_draft_roundtrip_and_busy_image_slot(self):
        value=draft(self.ids[:2])
        with self.post('/api/studio-draft/save',dict(revision=0,draft=value)) as r:self.assertTrue(json.load(r)['saved'])
        with self.post('/api/studio-draft/get',{}) as r:self.assertEqual(json.load(r)['draft'],value)
        from app import REVIEW_IMAGE_LOCK
        with REVIEW_IMAGE_LOCK,self.assertRaises(HTTPError) as e:self.post('/api/review/image',dict(id=self.ids[0]))
        self.assertEqual(e.exception.code,429)

# Don't duplicate the thirteen pure tests in the HTTP subclass.
for name in list(WorkspaceTests.__dict__):
    if name.startswith('test_'):setattr(WorkspaceHTTPTests,name,None)


class WorkspaceJSTests(unittest.TestCase):
    def test_browser_state_contracts(self):
        result=subprocess.run(['node',str(Path(__file__).with_name('review_workspace.cjs'))],capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

if __name__=='__main__':unittest.main()
