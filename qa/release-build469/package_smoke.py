"""Use the selected app's Python and modules, generated media, loopback only."""
from pathlib import Path
import argparse,datetime,ftplib,json,sys,tempfile,time,shutil,hashlib

p=argparse.ArgumentParser();p.add_argument('--app',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
app=a.app.resolve();backend=app/'Contents/Resources/backend'
assert Path(sys.executable).resolve().is_relative_to(app)
sys.path.insert(0,str(backend))
import cv2,numpy as np
from PIL import Image
import core,imaging,import_service,receiver,sony_sdk
from core import Library,digest
from imaging import Composer
from import_service import ImportService
from receiver import Receiver
from sony_sdk import SonyBackend
for m in [core,imaging,import_service,receiver,sony_sdk]:assert Path(m.__file__).resolve().is_relative_to(backend)
cv2.setNumThreads(1)
def wait(predicate,seconds=30):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if predicate():return
        time.sleep(.02)
    raise AssertionError('Generated packaged task timed out')
def jpeg(path,day,color):
    exif=Image.Exif();exif[34665]={36867:day.replace('-',':')+' 12:13:14'}
    Image.new('RGB',(96,64),color).save(path,'JPEG',exif=exif)
def tree(path):return {str(p.relative_to(path)):digest(p) for p in path.rglob('*') if p.is_file()}

with tempfile.TemporaryDirectory(prefix='photodock-base-package-') as tmp:
    root=Path(tmp);card=root/'generated-card';card.mkdir()
    day=datetime.date.today().isoformat();old=(datetime.date.today()-datetime.timedelta(days=1)).isoformat()
    jpeg(card/'TODAY.JPG',day,'red');jpeg(card/'OLD.JPG',old,'blue')
    Image.new('RGB',(96,64),'green').save(card/'UNKNOWN.JPG')
    fixture=Path(__file__).parents[1]/'v0563-release-opencv/generated-four-frames.mp4'
    assert hashlib.sha256(fixture.read_bytes()).hexdigest()=='e7658786c8f9e78f86929a36fb987f85a339a90d9e0341fdcc9f3b6019d53979'
    shutil.copyfile(fixture,card/'C0001.MP4')
    capture=cv2.VideoCapture(str(card/'C0001.MP4'));decoded=0
    while capture.read()[0]:decoded+=1
    capture.release();assert decoded==4
    assert not cv2.videoio_registry.hasBackend(cv2.CAP_FFMPEG)
    (card/'C0001M01.XML').write_text('<NonRealTimeMeta xmlns="urn:schemas-professionalDisc:nonRealTimeMeta:ver.2.00"><CreationDate value="'+day+'T12:13:14+08:00"/></NonRealTimeMeta>')
    before=tree(card);lib=Library(root/'data');service=ImportService(lib);recv=Receiver(lib);composer=Composer(lib)
    result={'passed':False,'app':str(app),'interpreter':str(Path(sys.executable).resolve()),'version':'0.4.62','generated_media_only':True,'real_camera_or_nas_calls':0,'login_setting_changes':0,'source_module_paths_verified_in_bundle':True}
    try:
        lib.settings({'archive_layout':'date_media'});settings=digest(lib.config_path)
        health=SonyBackend().available();assert health['status']=='not_installed' and not health['available']
        result['sony_sdk_omitted_and_reported_unavailable']=True
        for turn in range(2):
            sid=service.scan({'backend':'card','source':str(card),'scope':'today'})['scan_id']
            wait(lambda:service.scans[sid]['status']!='scanning')
            scan=service.scans[sid];assert scan['status']=='ready',scan
            assert scan['summary']['selected']==2 and scan['summary']['unknown']==1,scan['summary']
            tid=service.start({'scan_id':sid})['id']
            wait(lambda:lib.rows('SELECT status FROM import_tasks WHERE id=?',(tid,))[0]['status']=='done' and not service.threads[tid].is_alive())
            assets=lib.rows('SELECT * FROM assets');assert len(assets)==2
            for item in assets:
                assert digest(item['path'])==digest(card/item['name'])==item['sha']
                group='Videos' if item['kind']=='video' else 'Photos'
                assert Path(item['path']).parent==Path(lib.config['library'])/day[:4]/day/group
            if turn:
                states=lib.rows('SELECT status FROM import_items WHERE task_id=?',(tid,))
                assert len(states)==2 and all(x['status']=='duplicate' for x in states)
        result.update(ffmpeg_backend_absent=True,generated_video_decoded_frames=decoded,today_photo_and_video_imported=True,old_and_unknown_excluded=True,date_type_directories_correct=True,repeat_import_duplicates=2,source_tree_sha_unchanged=tree(card)==before)
        assert tree(card)==before and digest(lib.config_path)==settings
        ftp_image=root/'FTP.JPG';jpeg(ftp_image,day,'yellow')
        recv.start('127.0.0.1',0)
        with ftplib.FTP() as ftp:
            ftp.connect('127.0.0.1',recv.server.socket.getsockname()[1],timeout=5)
            ftp.login(lib.config['username'],lib.config['password'])
            for _ in range(2):
                with ftp_image.open('rb') as data:ftp.storbinary('STOR FTP.JPG',data)
                lib.pending.join()
        wait(lambda:len(lib.rows('SELECT * FROM assets'))==3)
        asset=lib.rows("SELECT * FROM assets WHERE name='FTP.JPG'")[0]
        assert digest(asset['path'])==digest(ftp_image)
        result.update(loopback_ftp_upload=True,loopback_ftp_repeat_deduplicated=True)
        recv.stop()
        for i in range(5):
            path=lib.root/'inbox'/f'GENERATED-{i}.png'
            Image.fromarray(np.full((64,96,3),40+20*i,np.uint8)).save(path)
            lib.enqueue(path,path.name,'generated bundled composition')
        lib.pending.join();images=lib.rows("SELECT * FROM assets WHERE name LIKE 'GENERATED-%' ORDER BY name")
        assert len(images)==5
        hashes={x['path']:digest(x['path']) for x in lib.rows('SELECT * FROM assets')}
        jid=composer.submit({'ids':[x['id'] for x in images],'mode':'long','align':False,'fusion':'smooth','format':'png','feather':0})
        wait(lambda:lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]['status'] in ('done','error') and not composer.busy.locked())
        job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0];assert job['status']=='done',job['error']
        with Image.open(job['output']) as im:im.load();assert im.size==(96,64)
        recipe=json.loads(Path(job['output']).with_suffix('.json').read_text());assert recipe['version']=='0.4.62'
        assert {x:digest(x) for x in hashes}==hashes and digest(lib.config_path)==settings
        result.update(basic_long_exposure_generated_export=True,recipe_version_correct=True,imported_originals_sha_unchanged=True,settings_unchanged=True)
    finally:
        recv.stop();service.close();composer.tracker.close();assert lib.close()['closed']
    result['passed']=True
with a.out.open('x') as f:json.dump(result,f,indent=2)
print(json.dumps(result,indent=2))
