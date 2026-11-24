"""Separate supplied motion/unknown from withheld hard-shadow labels."""
from pathlib import Path
import json,hashlib
import numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1]
for split in ['development','holdout']:
 out=Q/'shadow-inputs'/split;out.mkdir(parents=True,exist_ok=False);rows=[]
 for i in range(6):
  source=W/'qa/v0619-public-data-feasibility/sample/development' if split=='development' else Q/'holdout-sources/cdnet'
  p=source/'groundtruth'/f'{i:02d}.png' if split=='development' else source/'evaluation-only-labels'/f'{i:05d}.png'
  image=source/'input'/f'{i:02d}.jpg' if split=='development' else source/'frames'/f'{i:05d}.jpg'
  truth=np.asarray(Image.open(p).convert('L'));motion=(truth==255);unknown=(truth==170)|(truth==85)
  # Only these two booleans can be opened by the actual classifier process.
  mask=out/f'{i:02d}-motion.png';un=out/f'{i:02d}-unknown.png'
  Image.fromarray(motion.astype('uint8')*255).save(mask);Image.fromarray(unknown.astype('uint8')*255).save(un)
  rows.append({'index':i,'image':str(image),'image_SHA256':hashlib.sha256(image.read_bytes()).hexdigest(),'motion':str(mask),'unknown':str(un)})
 (out/'input-manifest.json').write_text(json.dumps({'rows':rows,'conditional_supplied_motion_and_unknown_only':True,'hard_shadow_labels_not_written_to_inputs':True},indent=2)+'\n')
print('Prepared conditional component inputs; not automatic person segmentation')
