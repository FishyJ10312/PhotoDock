"""Generated sources and fake read-only camera; never accesses hardware."""
import io,json,sys,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PIL import Image
from core import Library,digest
from import_service import ImportService
from sony_sdk import SDKError


def wait_for(predicate,timeout=8):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if predicate():return
        time.sleep(.025)
    raise AssertionError('timed out waiting for generated task')


def image_bytes(color='red',day='2020:07:08 12:13:14'):
    exif=Image.Exif();exif[34665]={36867:day};out=io.BytesIO()
    Image.new('RGB',(80,60),color).save(out,'JPEG',exif=exif)
    return out.getvalue()


class FakeSony:
    def __init__(self):
        self.calls=0;self.downloads=0;self.fail_once=False;self.auth_error=False;self.keys=[]
        self.body=image_bytes();self.body2=image_bytes('green')
    def available(self):return {'available':True}
    def discover(self):return [{'id':'usb:fake','name':'generated A7M5','model':'ILCE-7M5'}]
    def scan(self,device,auth,cancel):
        self.calls+=1
        self.keys.append(dict(auth))
        return [dict(source_key='photo',name='TEST.JPG',bytes=len(self.body),captured='2020-07-08T12:13:14',date_source='Sony.local',kind='photo',rating=4,protected=True,slot=1,locator={'session':self.calls}),
                dict(source_key='unselected',name='OTHER.JPG',bytes=len(self.body2),captured='2020-07-08T12:13:14',date_source='Sony.local',kind='photo',rating=1,protected=False,slot=2,locator={'session':self.calls})]
    def download(self,entry,dest,auth,cancel):
        self.downloads+=1
        if self.auth_error:raise SDKError('bad auth','authentication_failed')
        if self.fail_once:
            self.fail_once=False;dest.write_bytes(b'partial');raise SDKError('generated disconnected camera','device_not_found')
        dest.write_bytes(self.body if entry['source_key']=='photo' else self.body2)
        return {'bytes':dest.stat().st_size}


class ImportServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve();self.lib=Library(self.root/'data')
        self.fake=FakeSony();self.service=ImportService(self.lib,self.fake)
    def tearDown(self):
        self.service.close();self.lib.close();self.tmp.cleanup()
    def scan(self,**kwargs):
        body={'backend':'sony','source':'usb:fake','scope':'all','auth':{'username':'test','password':'DO_NOT_PERSIST','fingerprint':'verified'}};body.update(kwargs)
        sid=self.service.scan(body)['scan_id'];wait_for(lambda:self.service.scans[sid]['status']!='scanning')
        self.assertEqual(self.service.scans[sid]['status'],'ready',self.service.scans[sid])
        return sid
    def task(self,tid):return self.lib.rows('SELECT * FROM import_tasks WHERE id=?',(tid,))[0]
    def test_protected_rating_and_capture_date_override_without_settings_change(self):
        cfg=digest(self.lib.config_path);sid=self.scan(protected_only=True,min_rating=3)
        self.assertEqual(self.service.scans[sid]['summary']['selected'],1)
        tid=self.service.start({'scan_id':sid})['id'];wait_for(lambda:self.task(tid)['status']=='done')
        assets=self.lib.rows('SELECT * FROM assets');self.assertEqual(len(assets),1)
        self.assertEqual(Path(assets[0]['path']).parent,Path(self.lib.config['library'])/'2020'/'2020-07-08'/'Photos')
        self.assertEqual(digest(self.lib.config_path),cfg)
        self.assertNotIn('DO_NOT_PERSIST',json.dumps(self.service.state()))
        self.assertNotIn('DO_NOT_PERSIST',''.join(r['filters']+r['manifest'] for r in self.lib.rows('SELECT * FROM import_tasks')))
    def test_repeat_import_is_content_deduplicated_and_completed_receipts_only(self):
        for turn in range(2):
            sid=self.scan(protected_only=True);tid=self.service.start({'scan_id':sid})['id'];wait_for(lambda:self.task(tid)['status']=='done')
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')),1)
        item=self.lib.rows('SELECT status FROM import_items WHERE task_id=?',(tid,))[0]
        self.assertEqual(item['status'],'duplicate')
        self.assertEqual(self.service.state()['tasks'][0]['duplicates'],1)
    def test_read_only_real_card_worker_copy_and_unknown_exclusion(self):
        source=self.root/'card';source.mkdir();(source/'TODAY.JPG').write_bytes(image_bytes())
        Image.new('RGB',(20,20),'blue').save(source/'UNKNOWN.JPG')
        before={p.name:digest(p) for p in source.iterdir()}
        cfg=digest(self.lib.config_path)
        sid=self.scan(backend='card',source=str(source),scope='date',day='2020-07-08',auth={})
        self.assertEqual(self.service.scans[sid]['summary']['unknown'],1)
        self.assertEqual(self.service.scans[sid]['summary']['selected'],1)
        tid=self.service.start({'scan_id':sid})['id'];wait_for(lambda:self.task(tid)['status']=='done')
        self.assertEqual(before,{p.name:digest(p) for p in source.iterdir()})
        self.assertEqual(digest(self.lib.config_path),cfg)
    def test_camera_reconnect_reenumerates_before_retry_and_cleans_owned_fragment(self):
        self.fake.fail_once=True;sid=self.scan(protected_only=True)
        tid=self.service.start({'scan_id':sid,'watch':True})['id']
        wait_for(lambda:len(self.lib.rows('SELECT * FROM assets'))==1,timeout=10)
        self.assertGreaterEqual(self.fake.calls,2)
        self.assertEqual(self.fake.downloads,2)
        self.assertEqual(list((self.lib.root/'inbox').glob('import-*.copy')),[])
        self.service.control({'id':tid,'action':'pause'})
        wait_for(lambda:not self.service.threads[tid].is_alive())
        self.assertEqual(self.task(tid)['status'],'paused')
    def test_wrong_auth_never_auto_retries(self):
        self.fake.auth_error=True;sid=self.scan(protected_only=True)
        tid=self.service.start({'scan_id':sid,'watch':True})['id'];wait_for(lambda:self.task(tid)['status']=='paused')
        self.assertEqual(self.fake.downloads,1)
        self.assertEqual(self.service.state()['tasks'][0]['failed'],1)
    def test_target_change_pauses_before_copy(self):
        sid=self.scan(protected_only=True);destination=self.root/'other';destination.mkdir()
        original=self.service._launch;self.service._launch=lambda tid:None
        tid=self.service.start({'scan_id':sid})['id'];self.service._launch=original
        self.lib.settings({'library':str(destination)})
        self.service._launch(tid);wait_for(lambda:self.task(tid)['status']=='paused')
        self.assertEqual(self.fake.downloads,0)
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')),0)
    def test_restart_keeps_host_ledger_and_requires_auth_reentry(self):
        sid=self.scan(protected_only=True);tid=self.service.start({'scan_id':sid})['id'];wait_for(lambda:self.task(tid)['status']=='done')
        self.service.close();wait_for(lambda:not self.service.threads[tid].is_alive())
        self.service=ImportService(self.lib,self.fake)
        self.assertEqual(self.task(tid)['status'],'done')
        with self.assertRaisesRegex(ValueError,'重新输入'):
            self.service.control({'id':tid,'action':'resume'})
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')),1)
    def test_duplicate_scan_start_and_invalid_filters_are_rejected(self):
        sid=self.scan(protected_only=True);tid=self.service.start({'scan_id':sid})['id']
        with self.assertRaises(ValueError):self.service.start({'scan_id':sid})
        wait_for(lambda:self.task(tid)['status']=='done')
        for change in [{'min_rating':True},{'min_rating':6},{'protected_only':'yes'},{'scope':'..'},{'backend':'card','source':'/tmp','protected_only':True}]:
            with self.subTest(change=change):
                with self.assertRaises(ValueError):self.scan(**change)


if __name__=='__main__':unittest.main()
