"""Prepare seed partitions with the existing OpenCV runtime; no dependency edits."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
from PIL import Image
from seed_parts import split_selection
Q=Path(__file__).resolve().parent;W=Q.parents[1];seq=sys.argv[1]
if seq in ['stroller','bike-packing']:source=W/'qa/v0611-evidence-contract/memory-observation'/seq/'00000.png'
elif seq=='scooter-black':source=W/'qa/v0620-component-validation/holdout-forward/00000.png'
else:source=Q/'sources'/seq/'selection-input/00000.png'
raw=np.asarray(Image.open(source));seed=(raw>0)&(raw<255) if raw.max() not in (1,255) else raw>0
parts,report=split_selection(seed);out=Q/'seed-inputs'/seq;out.mkdir(parents=True,exist_ok=False);rows=[]
for i,part in enumerate(parts):
 p=out/f'{i:02d}.png';Image.fromarray(part.astype('uint8')*255).save(p);rows.append({'path':str(p),'SHA256':hashlib.sha256(p.read_bytes()).hexdigest()})
(out/'manifest.json').write_text(json.dumps({'seed_source':str(source),'seed_SHA256':hashlib.sha256(source.read_bytes()).hexdigest(),
 'partition_source_SHA256':hashlib.sha256((Q/'seed_parts.py').read_bytes()).hexdigest(),'rows':rows,'report':report},indent=2)+'\n')
print(seq,report,flush=True)
