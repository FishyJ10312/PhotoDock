"""Package-level NAS-directory rehearsal; generated fixtures, no SMB or camera."""
from pathlib import Path
import argparse
import hashlib
import json
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'qa/release-build469/hardware-rehearsal'))
sys.path.insert(0,str(ROOT/'qa/release-build472'))
import rehearse_card as qa
import rehearse_pairs as pairs
from PIL import Image

N=8
SIZE=8*1024*1024


def detail(api,aid):
    return api('assets/details',{'id':aid})['xmp_backup']


def when(api,aid,status):
    row=detail(api,aid)
    return row if row['status']==status else None


def idle(api):
    qa.wait(lambda:not api('desktop/status')['status']['busy'],timeout=30)


def rate(api,aid,rating):
    row=api('review/info',{'id':aid})
    api('review/rating',{'id':aid,'rating':rating,'revision':row['rating_revision']})
    qa.wait(lambda:any(r['asset_id']==aid and r['status']=='saved' and r['rating']==rating
                       for r in api('xmp-auto/status',{'ids':[aid]})['assets']),timeout=30)


def run(api,scratch,data):
    nas=scratch/'nas-fixture';nas.mkdir()
    api('settings',{'nas':str(nas),'archive_layout':'date_media'})
    settings=qa.digest(data/'settings.json')
    source=scratch/'card-fixture';source.mkdir()
    exif=Image.Exif();exif[34665]={36867:qa.TODAY.replace('-',':')+' 12:13:14'}
    prefix=exif.tobytes()[6:]
    expected={}
    for i in range(N):
        raw=source/f'FRAME{i:02d}.ARW'
        block=random.Random(472+i).randbytes(1024*1024)
        with raw.open('wb') as out:
            out.write(prefix)
            for j in range(SIZE//len(block)):
                out.write(block[:min(len(block),SIZE-out.tell())])
        xmp=pairs.sidecar(i%5+1,i)
        raw.with_suffix('.xmp').write_bytes(xmp)
        expected[qa.digest(raw)]=xmp
    source_image=scratch/'card.dmg'
    qa.backup_image(source,'PhotoDock NAS QA '+uuid4().hex[:6],source_image)
    with qa.mounted(source_image) as card:
        source_before=qa.snapshot(card)
        start=time.monotonic()
        sid,entries,_=pairs.scan(api,card)
        assert len(entries)==N
        tid=pairs.start(api,sid,entries,lambda e:True)
        task=qa.wait(lambda:qa.state_when(api,tid,'done'),timeout=60)
        assert task['done']==N
        ready=qa.wait(lambda:(s if s['counts']['backed_up']==N and s['xmp_backups'].get('done')==N and s['pending_count']==0 else None)
                      if (s:=api('state')) else None,timeout=90)
        initial_seconds=round(time.monotonic()-start,3)
        assert qa.snapshot(card)==source_before
    records=sorted(ready['assets'],key=lambda a:a['name'])
    original_paths={r['id']:Path(r['path']) for r in records}
    remote_paths={r['id']:Path(r['backup_path']) for r in records}
    initial_versions={}
    for r in records:
        local=original_paths[r['id']];remote=remote_paths[r['id']]
        assert qa.digest(local)==qa.digest(remote)==r['sha']
        assert local.with_suffix('.xmp').read_bytes()==remote.with_suffix('.xmp').read_bytes()==expected[r['sha']]
        info=detail(api,r['id'])
        assert info['status']=='done'
        history=Path(info['snapshot_path'])
        assert history.read_bytes()==expected[r['sha']]
        initial_versions[r['id']]=history
    # A real PhotoDock rating save should wake the background backup and retain
    # the already-existing adjacent XMP on NAS.
    first,second,third=records[:3]
    rate(api,first['id'],5 if first['rating']!=5 else 4)
    latest=qa.wait(lambda:when(api,first['id'],'versioned'),timeout=40)
    assert Path(latest['snapshot_path']).read_bytes()==original_paths[first['id']].with_suffix('.xmp').read_bytes()
    assert remote_paths[first['id']].with_suffix('.xmp').read_bytes()==expected[first['sha']]
    assert initial_versions[first['id']].read_bytes()==expected[first['sha']]
    idle(api)
    # Simulated disconnect and replacement target, not a physical SMB mount.
    held=scratch/'held-nas';nas.rename(held)
    rate(api,second['id'],5 if second['rating']!=5 else 4)
    qa.wait(lambda:when(api,second['id'],'error'),timeout=40)
    idle(api)
    nas.mkdir()
    api('retry',{})
    wrong=qa.wait(lambda:when(api,second['id'],'error'),timeout=40)
    assert '身份变化' in wrong['message'],wrong
    idle(api)
    assert not list(nas.iterdir())
    nas.rmdir();held.rename(nas)
    api('retry',{})
    restored=qa.wait(lambda:when(api,second['id'],'versioned'),timeout=40)
    assert Path(restored['snapshot_path']).read_bytes()==original_paths[second['id']].with_suffix('.xmp').read_bytes()
    assert remote_paths[second['id']].with_suffix('.xmp').read_bytes()==expected[second['sha']]
    idle(api)
    # Corrupt one disposable NAS RAW without changing its length. A subsequent
    # audit must revoke successful RAW status instead of silently reporting it.
    remote_raw=remote_paths[third['id']]
    body=remote_raw.read_bytes()
    corrupt=bytes([body[0]^1])+body[1:]
    remote_raw.write_bytes(corrupt)
    api('retry',{})
    bad=qa.wait(lambda:when(api,third['id'],'error'),timeout=40)
    assert 'SHA-256' in bad['message'],bad
    state=api('state')
    assert next(r for r in state['assets'] if r['id']==third['id'])['backup']=='error'
    assert remote_raw.read_bytes()==corrupt
    idle(api)
    remote_raw.write_bytes(body)
    api('retry',{})
    qa.wait(lambda:(s if s['counts']['backed_up']==N and s['xmp_backups'].get('done')==N-2 and s['xmp_backups'].get('versioned')==2 and s['pending_count']==0 else None)
            if (s:=api('state')) else None,timeout=45)
    idle(api)
    assert qa.digest(data/'settings.json')==settings
    assert all(qa.digest(original_paths[r['id']])==qa.digest(remote_paths[r['id']])==r['sha'] for r in records)
    assert len(list(nas.rglob('*.ARW')))==N
    history=[p for p in nas.rglob('*.xmp') if p.parent.name=='.photodock-xmp-versions']
    assert len(history)==N+2
    assert len(list(nas.rglob('*.xmp')))==2*N+2
    assert not list(nas.rglob('*.part')) and not list((data/'backup-attempts').glob('*.json'))
    return dict(simulated_nas_directory=True,generated_opaque_raw=True,initial_verified_pairs=N,
                raw_bytes=N*SIZE,initial_seconds=initial_seconds,latest_versioned_edits=2,history_snapshots=len(history),
                adjacent_preserved=N,wrong_identity_rejected=True,offline_recovered=True,
                same_size_corruption_detected_and_raw_status_revoked=True,raw_backup_restored=True,
                final_raw_verified=N,extra_parts=0,settings_match=True,source_card_unchanged=True,
                whole_seconds=round(time.monotonic()-start,3))


def rehearsal(app,scratch,build,checksum):
    backend=app/'Contents/Resources/backend'
    runtime=app/'Contents/Resources/runtime/bin/python3'
    data=scratch/'library'
    proc=subprocess.Popen([str(runtime),'-B',str(backend/'app.py'),'--data',str(data),'--port','0','--desktop-control'],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    api=None
    stop=threading.Event();samples=[]
    sampler=threading.Thread(target=qa.measure_rss,args=(proc.pid,stop,samples),daemon=True)
    sampler.start()
    try:
        port=int(re.search(r'127\.0\.0\.1:(\d+)',proc.stdout.readline())[1])
        api=qa.Api(port)
        assert not api('desktop/status')['status']['receiver_running']
        result=run(api,scratch,data)
        return dict(result,build=build,dmghash=checksum,rss_samples=len(samples),sampled_tree_peak_mib=round(max(samples)/1024,2))
    finally:
        stop.set();sampler.join(3)
        if api is not None:
            for task in api('imports/state')['tasks']:
                if task['worker_active']:api('imports/control',{'id':task['id'],'action':'pause'})
            idle(api)
            api('desktop/stop',{'expected_instance_id':api('desktop/status')['instance_id']})
        elif proc.poll() is None:proc.terminate()
        assert proc.wait(timeout=30)==0


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('build',type=int);p.add_argument('sha256')
    args=p.parse_args()
    dmg=ROOT/'dist'/f'PhotoDock-0.4.62-build{args.build}-base-macOS-arm64.dmg'
    assert qa.digest(dmg)==args.sha256
    with tempfile.TemporaryDirectory(prefix='photodock-nas-xmp-qa-') as tmp,qa.mounted(dmg) as package:
        result=rehearsal(package/'PhotoDock.app',Path(tmp).resolve(),args.build,args.sha256)
    print(json.dumps(result,ensure_ascii=False,indent=2))
