"""Bounded official CDNet subset; independent reference files stay separate."""
from pathlib import Path
import json,hashlib,zipfile,time
from inspect_public_metadata import BlockRemoteZip
Q=Path(__file__).resolve().parent
protocol=json.loads((Q/'independent-protocol-final-before-images.json').read_text())
assert hashlib.sha256((Q/'overlap_surfaces.py').read_bytes()).hexdigest()==protocol['algorithm_source_sha256']
metadata=json.loads((Q/'public-metadata/metadata.json').read_text());start=int(next(iter(metadata['metadata'].values())).split()[0])
dest=Q/'public-independent';dest.mkdir(exist_ok=False);records=[];clock=time.monotonic()
remote=BlockRemoteZip(metadata['url'])
inputs=[start+20*i for i in range(24)];references=[start+10,start+210,start+410]
with zipfile.ZipFile(remote) as archive:
    for role,frames in [('inputs',inputs),('evaluation-only',references)]:
        for index,frame in enumerate(frames):
            for folder,prefix,suffix in [('input','in','.jpg'),('groundtruth','gt','.png')]:
                name=f'bungalows/{folder}/{prefix}{frame:06d}{suffix}';data=archive.read(name)
                path=dest/role/folder/f'{index:02d}{suffix}';path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
                records.append({'role':role,'source_frame':frame,'archive_entry':name,'path':str(path.relative_to(Q)),
                    'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)})
            print(role,frame,'retrieved',flush=True)
report={'official_page':metadata['official_page'],'official_archive':metadata['url'],
        'oracle_static_foreground_shadow_labels_supplied_not_detection':True,
        'whole_archive_not_downloaded':True,'archive_bytes':remote.size,'transferred_bytes':remote.transferred,
        'frames':inputs,'references_evaluation_only':references,'records':records,'seconds':time.monotonic()-clock,
        'no_training_or_distribution_or_private_inputs':True}
(dest/'manifest.json').write_text(json.dumps(report,indent=2)+'\n');print('complete',remote.transferred,flush=True)
