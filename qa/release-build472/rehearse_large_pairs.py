"""Generated large-size containers, not real compressed RAW image data."""
from pathlib import Path
import argparse
import hashlib
import json
import random
import tempfile
import time
from uuid import uuid4
from PIL import Image
import rehearse_pairs as pairs

qa=pairs.qa
ROOT=pairs.ROOT
SIZE=32*1024*1024


def run_batch(api,scratch,data):
    source=scratch/'large-fixtures';source.mkdir()
    exif=Image.Exif()
    exif[34665]={36867:qa.TODAY.replace('-',':')+' 12:13:14'}
    header=exif.tobytes()[6:]
    expected={}
    for i in range(8):
        raw=source/f'LARGE{i:02d}.ARW'
        block=random.Random(i).randbytes(1024*1024)
        with raw.open('wb') as out:
            out.write(header)
            for j in range(32):
                out.write(block[:min(len(block), SIZE-out.tell())])
        assert raw.stat().st_size==SIZE
        xmp=pairs.sidecar(i%5+1,i)
        raw.with_suffix('.xmp').write_bytes(xmp)
        expected[qa.digest(raw)]=hashlib.sha256(xmp).hexdigest()
    image=scratch/'large.dmg'
    qa.backup_image(source,'PhotoDock large XMP '+uuid4().hex[:6],image)
    with qa.mounted(image) as card:
        before=qa.snapshot(card)
        start=time.monotonic()
        sid,entries,_=pairs.scan(api,card)
        assert len(entries)==8 and all(e['bytes']==SIZE and e['kind']=='raw' for e in entries)
        scan_seconds=time.monotonic()-start
        tid=pairs.start(api,sid,entries,lambda e:True)
        final=qa.wait(lambda:qa.state_when(api,tid,'done'),timeout=180)
        elapsed=time.monotonic()-start
        assert (final['done'],final['duplicates'],final['failed'])==(8,0,0)
        originals=data/'originals'
        raws=list(originals.rglob('*.ARW'))
        assert len(raws)==len(list(originals.rglob('*.xmp')))==8
        for raw in raws:
            assert raw.stat().st_size==SIZE
            assert qa.digest(raw.with_suffix('.xmp'))==expected[qa.digest(raw)]
        assert qa.snapshot(card)==before and len(qa.snapshot(originals))==16
        assert not list((data/'inbox').rglob('*.part')) and not list((data/'spool').iterdir())
    return dict(generated_not_decodable_raw=True,raw_count=8,raw_bytes=8*SIZE,
                verified_pairs=8,source_unchanged=True,extra_files=0,
                scan_seconds=round(scan_seconds,3),total_import_seconds=round(elapsed,3))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('build',type=int)
    p.add_argument('sha256')
    args=p.parse_args()
    dmg=ROOT/'dist'/f'PhotoDock-0.4.62-build{args.build}-base-macOS-arm64.dmg'
    assert qa.digest(dmg)==args.sha256
    qa.run_batch=run_batch
    with tempfile.TemporaryDirectory(prefix='photodock-large-xmp-qa-') as tmp,qa.mounted(dmg) as package:
        result=qa.rehearsal(package/'PhotoDock.app',Path(tmp).resolve(),args.build,args.sha256)
    print(json.dumps(result,indent=2,ensure_ascii=False))
