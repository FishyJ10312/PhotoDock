"""Only the frozen new source sequences, exact byte ranges, labels kept separate."""
from pathlib import Path
import json,hashlib,sys,time,zipfile
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path.insert(0,str(W/'qa/v0612-overlap-surfaces'))
from inspect_public_metadata import BlockRemoteZip
def sha(data):return hashlib.sha256(data).hexdigest()
def put(path,d):
 assert not path.exists();path.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
family=sys.argv[1];assert family in ('davis','cdnet','cdnet-supplement')
dest=Q/'holdout-sources'/family;dest.mkdir(parents=True,exist_ok=False);start=time.monotonic()
protocol=json.loads((Q/'protocol-before-baseline.json').read_text())
if family=='davis':
 url='https://data.vision.ee.ethz.ch/csergi/share/davis/DAVIS-2017-trainval-Full-Resolution.zip';seq='scooter-black';budget=64*1024**2
else:
 seq='copyMachine' if family=='cdnet-supplement' else 'backdoor'
 url=f'https://changedetection.net/static/dataset/shadow/{seq}.zip';budget=16*1024**2
remote=BlockRemoteZip(url,budget=budget);records=[]
with zipfile.ZipFile(remote) as archive:
 if family=='davis':
  assert '* scooter-black' not in (W/'qa/v0611-evidence-contract/davis-metadata/1-SOURCES.md').read_text()
  frames=protocol['holdout']['DAVIS_frames'];entries=[(i,'image',f'DAVIS/JPEGImages/Full-Resolution/{seq}/{i:05d}.jpg') for i in frames]+[(i,'label',f'DAVIS/Annotations/Full-Resolution/{seq}/{i:05d}.png') for i in frames]
 else:
  raw=archive.read(f'{seq}/temporalROI.txt');(dest/'temporalROI.txt').write_bytes(raw);first,last=map(int,raw.split())
  offsets=[10*i for i in range(24)] if family=='cdnet-supplement' else [0,60,120,180,240,300]
  frames=[first+i for i in offsets];assert max(frames)<=last
  entries=[(i,'image',f'{seq}/input/in{f:06d}.jpg') for i,f in enumerate(frames)]+[(i,'label',f'{seq}/groundtruth/gt{f:06d}.png') for i,f in enumerate(frames)]
 selected=[{'index':i,'kind':kind,'entry':name,'bytes':archive.getinfo(name).file_size} for i,kind,name in entries]
 put(dest/'members-before-media.json',{'source':seq,'url':url,'archive_bytes':remote.size,'frames':frames,'members':selected,
  'protocol_SHA256':sha((Q/'protocol-before-baseline.json').read_bytes()),'no_pixels_or_labels_opened':True})
 for i,kind,name in entries:
  assert time.monotonic()-start<300,'Bounded download expired; no replacement sequence'
  data=archive.read(name);assert len(data)<=3*1024**2
  folder='frames' if kind=='image' else 'evaluation-only-labels';ext='.jpg' if kind=='image' else '.png'
  p=dest/folder/f'{i:05d}{ext}';p.parent.mkdir(exist_ok=True);p.write_bytes(data)
  if family=='davis' and kind=='label' and i==0:
   seed=dest/'selection-input/00000.png';seed.parent.mkdir();seed.write_bytes(data)
  records.append({'index':i,'kind':kind,'entry':name,'path':str(p.relative_to(Q)),'bytes':len(data),'SHA256':sha(data)})
  print(family,kind,i,len(data),flush=True)
put(dest/'download-manifest.json',{'source':seq,'official_archive':url,'archive_bytes':remote.size,'network_bytes':remote.transferred,
 'records':records,'seconds':time.monotonic()-start,'full_archive_downloaded':False,'pixel_decoding_performed':False,
 'noncommercial_local_component_evaluation_only_not_training_or_distribution':True,'new_terms_or_payment':False})
print('COMPLETE',family,remote.transferred,flush=True)
