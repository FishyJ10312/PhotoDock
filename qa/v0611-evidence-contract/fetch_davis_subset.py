"""Small project-held-out evaluation subset from the official ranged archive.

No training, product redistribution, new dependencies, or user photographs.
Only the first-frame mask may be supplied to the tracker; later masks stay in
an evaluation-only directory. Official archive terms are preserved separately.
"""
from pathlib import Path
import json,hashlib,zipfile,time
from remote_zip_metadata import BoundedRemoteZip
Q=Path(__file__).resolve().parent;dest=Q/'external-evaluation';dest.mkdir(exist_ok=False)
url='https://data.vision.ee.ethz.ch/csergi/share/davis/DAVIS-2017-trainval-Full-Resolution.zip'
protocol={'dataset':'DAVIS2017 official full-resolution trainval subset','role':'project-held-out first evaluation, not necessarily unseen in pretrained-model training',
 'sequences':['stroller','bike-packing'],'frame_numbers':list(range(24)),
 'algorithm_changes_after_first_test_must_not_be_called_blind':True,
 'only_first_frame_annotation_allowed_as_selection_input':True,
 'later_ground_truth_is_evaluation_only':True,'no_shadow_ground_truth_claim':True,
 'no_training_or_product_distribution':True,'terms_snapshot':'../davis-metadata/0-README.md',
 'original_archive_notes_terms_CC_BY_NC_with_credits_wording_difference':True,
 'resolution_must_be_read_from_original_files_no_upscaling':True}
(dest/'protocol-frozen-before-images.json').write_text(json.dumps(protocol,indent=2)+'\n')
remote=BoundedRemoteZip(url,budget=100*1024*1024);records=[];start=time.monotonic()
with zipfile.ZipFile(remote) as z:
 for seq in protocol['sequences']:
  root=dest/seq;(root/'frames').mkdir(parents=True);(root/'evaluation-only-labels').mkdir();(root/'selection-input').mkdir()
  for index in protocol['frame_numbers']:
   for kind,ext,targetdir in [('JPEGImages','jpg','frames'),('Annotations','png','evaluation-only-labels')]:
    entry=f'DAVIS/{kind}/Full-Resolution/{seq}/{index:05d}.{ext}'
    data=z.read(entry);path=root/targetdir/f'{index:05d}.{ext}';path.write_bytes(data)
    if kind=='Annotations' and index==0:(root/'selection-input/00000.png').write_bytes(data)
    records.append({'entry':entry,'path':str(path.relative_to(Q)),'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
  print(seq,'24 frames and labels saved separately',flush=True)
result={'official_page':'https://davischallenge.org/davis2017/code.html','archive_url':url,'records':records,'transferred_bytes':remote.transferred,'full_archive_not_downloaded':True,'seconds':time.monotonic()-start,'training':False,'product_bundle_inclusion':False,'new_contract_or_account_acceptance_performed':False}
(dest/'download-manifest.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='records'},indent=2))
