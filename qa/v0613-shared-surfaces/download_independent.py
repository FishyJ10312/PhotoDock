"""First unused public case after method freeze; range reads, no full archive."""
from pathlib import Path
import sys,json,hashlib,zipfile,time
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(Q.parent/'v0612-overlap-surfaces')]
from inspect_public_metadata import BlockRemoteZip
protocol=json.loads((Q/'independent-protocol-before-images.json').read_text());assert hashlib.sha256((Q/'shared_surfaces.py').read_bytes()).hexdigest()==protocol['method_source_sha256']
dest=Q/'public-independent';dest.mkdir(exist_ok=False);clock=time.monotonic()
url='https://changedetection.net/static/dataset/shadow/peopleInShade.zip';remote=BlockRemoteZip(url)
records=[]
with zipfile.ZipFile(remote) as archive:
    name=next(n for n in archive.namelist() if n.endswith('/temporalROI.txt'));text=archive.read(name).decode();(dest/'temporalROI.txt').write_text(text);start,stop=map(int,text.split())
    assert start+460<=stop,'registered temporal span unavailable; do not choose an easier interval'
    prefix=name.rsplit('/',1)[0];inputs=[start+20*i for i in range(24)];refs=[start+10,start+210,start+410]
    for role,frames in [('inputs',inputs),('evaluation-only',refs)]:
        for i,number in enumerate(frames):
            for folder,head,suffix in [('input','in','.jpg'),('groundtruth','gt','.png')]:
                entry=f'{prefix}/{folder}/{head}{number:06d}{suffix}';data=archive.read(entry)
                p=dest/role/folder/f'{i:02d}{suffix}';p.parent.mkdir(exist_ok=True,parents=True);p.write_bytes(data)
                records.append({'role':role,'frame':number,'path':str(p.relative_to(Q)),'archive_entry':entry,'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)})
            print(role,number,'retrieved',flush=True)
result={'official_page':'https://changedetection.net/dataset2014/','url':url,'archive_bytes':remote.size,'transferred_bytes':remote.transferred,
        'inputs':inputs,'references':refs,'records':records,'seconds':time.monotonic()-clock,'no_private_or_training_or_distribution':True,
        'conditional_geometry_and_colour_test_given_official_visibility_not_a_detector_test':True}
(dest/'manifest.json').write_text(json.dumps(result,indent=2)+'\n');print('complete',remote.transferred,flush=True)
