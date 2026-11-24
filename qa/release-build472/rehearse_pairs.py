"""Exercise packaged card/XMP import with generated, read-only APFS media."""
from pathlib import Path
import argparse
import base64
import hashlib
import json
import sqlite3
import sys
import tempfile
import time
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'qa/release-build469/hardware-rehearsal'))
import rehearse_card as qa
from PIL import Image


def sidecar(rating, n):
    return (f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
            f'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            f'<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
            f'xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" '
            f'xmp:Rating="{rating}" crs:Exposure2012="{n/100:+.2f}"/>'
            '</rdf:RDF></x:xmpmeta>\n').encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def scan(api, card):
    sid=api('imports/scan',{'backend':'card','source':str(card)})['scan_id']
    result=qa.wait(lambda: (r if not r['worker_active'] and r['status']!='scanning' else None)
                   if (r:=api.find('scans','scan_id',sid)) else None,timeout=60)
    assert result['status']=='ready', result
    first=api('imports/entries',{'scan_id':sid})
    entries=first['entries'][:]
    for page in range(1,first['total_pages']):
        entries.extend(api('imports/entries',{'scan_id':sid,'page':page})['entries'])
    return sid,entries,result


def start(api,sid,entries,choose):
    bits=bytearray((len(entries)+7)//8)
    for i,e in enumerate(entries):
        if choose(e): bits[i//8] |= 1<<(i%8)
    return api('imports/start',{'scan_id':sid,'selection':{'mode':'fixed','total':len(entries),
               'bits':base64.b64encode(bits).decode()}})['id']


def run_batch(api,scratch,data):
    sources=scratch/'card-fixtures'
    sources.mkdir()
    old=scratch/'different';old.mkdir()
    holder=scratch/'holder';holder.mkdir()
    (old/'different.txt').write_text('generated different volume')
    (holder/'holder.txt').write_text('generated holder volume')
    exif=Image.Exif()
    exif[34665]={36867:qa.TODAY.replace('-',':')+' 12:13:14'}
    prefix=exif.tobytes()[6:]
    expected={}
    for group in range(2):
        folder=sources/f'CARD{group}';folder.mkdir()
        for i in range(60):
            n=group*60+i
            raw=prefix+f'generated raw {n:03d}'.encode()
            xmp=sidecar(n%5+1,n)
            stem=f'FRAME{i:03d}'
            (folder/f'{stem}.ARW').write_bytes(raw)
            (folder/f'{stem.lower()}.XMP').write_bytes(xmp)
            if i%3!=0:
                expected[sha(raw)]={'raw':raw,'xmp':xmp,'rating':n%5+1,'name':stem+'.ARW'}
        # A JPEG sharing a RAW stem is deliberate, but not selected.
        qa.jpeg(folder/'FRAME001.JPG',group,qa.TODAY)
    (sources/'orphan.XMP').write_bytes(sidecar(1,999))
    volume='PhotoDock XMP QA '+uuid4().hex[:6]
    image,wrong,held=(scratch/name for name in ('card.dmg','wrong.dmg','holder.dmg'))
    qa.backup_image(sources,volume,image)
    qa.backup_image(old,volume,wrong)
    qa.backup_image(holder,'PhotoDock holder '+uuid4().hex[:6],held)
    started=time.monotonic()
    with qa.mounted(image) as card:
        mounted_at=card
        identity=qa.disk_uuid(card)
        initial_dev=card.stat().st_dev
        origin=qa.snapshot(card)
        sid,entries,preview=scan(api,card)
        assert len(entries)==122 and len(expected)==80
        assert any('120' in line and 'XMP' in line for line in preview['warnings'])
        assert any('未找到唯一' in line for line in preview['warnings'])
        tid=start(api,sid,entries,lambda e:e['kind']=='raw' and int(Path(e['name']).stem[-3:])%3!=0)
        qa.wait(lambda: (r if 10<=r['done']<80 and r['status']=='running' else None)
                if (r:=api.find('tasks','id',tid)) else None,timeout=90)
        api('imports/control',{'id':tid,'action':'pause'})
        paused=qa.wait(lambda:qa.state_when(api,tid,'paused'))['done']
        qa.wait(lambda:not api('desktop/status')['status']['busy'],timeout=30)
        assert 0<paused<80
        archive_before=qa.snapshot(data/'originals')
        print(f'120 pairs + 2 JPEG, selected 80 pairs; paused after {paused}',flush=True)
    api('imports/control',{'id':tid,'action':'resume'})
    offline=qa.wait(lambda:qa.state_when(api,tid,'paused'),timeout=20)
    assert '离线' in offline['error']
    assert qa.snapshot(data/'originals')==archive_before
    with qa.mounted(wrong) as other:
        assert other==mounted_at and qa.disk_uuid(other)!=identity
        api('imports/control',{'id':tid,'action':'resume'})
        mismatch=qa.wait(lambda:qa.state_when(api,tid,'paused'),timeout=20)
        assert '身份变化' in mismatch['error']
        assert qa.snapshot(data/'originals')==archive_before
    with qa.mounted(held),qa.mounted(image) as card:
        assert card==mounted_at and qa.disk_uuid(card)==identity
        current_dev=card.stat().st_dev
        api('imports/control',{'id':tid,'action':'resume'})
        final=qa.wait(lambda:qa.state_when(api,tid,'done'),timeout=180)
        assert (final['done'],final['duplicates'],final['failed'],final['total'])==(80,0,0,80),final
        assert qa.snapshot(card)==origin
        original_root=data/'originals'
        raws=list(original_root.rglob('*.ARW'))
        assert len(raws)==80 and len(list(original_root.rglob('*.xmp')))==80
        with sqlite3.connect(f'{(data/"library.sqlite3").resolve().as_uri()}?mode=ro',uri=True) as db:
            ratings=dict(db.execute('SELECT a.sha,n.rating FROM assets AS a JOIN asset_notes AS n ON a.id=n.asset_id'))
            assert len(ratings)==80
        for raw in raws:
            key=qa.digest(raw)
            item=expected[key]
            assert raw.read_bytes()==item['raw']
            assert raw.with_suffix('.xmp').read_bytes()==item['xmp']
            assert ratings[key]==item['rating']
            assert raw.name.endswith('_'+item['name'])
            assert raw.parent.name=='Photos'
        saved=qa.snapshot(original_root)
        assert len(saved)==160
        # Re-import identical pairs; no additional originals or XMPs.
        sid,entries,_=scan(api,card)
        duplicate=start(api,sid,entries,lambda e:e['kind']=='raw' and int(Path(e['name']).stem[-3:])%3!=0)
        dup=qa.wait(lambda:qa.state_when(api,duplicate,'done'),timeout=180)
        assert (dup['done'],dup['duplicates'],dup['total'])==(0,80,80)
        assert qa.snapshot(original_root)==saved
        assert not list((data/'inbox').rglob('*.part')) and not list((data/'spool').iterdir())
        assert qa.snapshot(card)==origin
    return dict(simulated_card=True,source_media_count=122,source_sidecars=121,
                selected_pairs=80,excluded_raw=40,excluded_jpeg=2,paused_count=paused,
                offline_paused=True,wrong_volume_rejected=True,remount_device_changed=initial_dev!=current_dev,
                raw_size_sha_match=80,xmp_size_sha_match=80,imported_rating_match=80,
                archive_files=160,duplicate_pairs=80,additional_archive_files=0,
                source_sha_unchanged=True,no_spool_or_parts=True,seconds=round(time.monotonic()-started,3))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('build',type=int)
    p.add_argument('sha256')
    args=p.parse_args()
    dmg=ROOT/'dist'/f'PhotoDock-0.4.62-build{args.build}-base-macOS-arm64.dmg'
    assert qa.digest(dmg)==args.sha256
    qa.run_batch=run_batch
    with tempfile.TemporaryDirectory(prefix='photodock-xmp-qa-') as tmp,qa.mounted(dmg) as package:
        result=qa.rehearsal(package/'PhotoDock.app',Path(tmp).resolve(),args.build,args.sha256)
    print(json.dumps(result,ensure_ascii=False,indent=2))
