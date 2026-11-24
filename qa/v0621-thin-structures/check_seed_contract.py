"""The initial thin structure/hole contract, on real seeds and a generated bridge."""
from pathlib import Path
import json,hashlib
import cv2,numpy as np
from PIL import Image
from seed_parts import split_selection
Q=Path(__file__).resolve().parent;W=Q.parents[1]
rows=[]
for seq in ['stroller','bike-packing']:
 p=W/'qa/v0611-evidence-contract/external-evaluation'/seq/'selection-input/00000.png'
 a=np.asarray(Image.open(p));seed=(a>0)&(a<255);parts,report=split_selection(seed)
 assert np.array_equal(np.stack(parts).sum(0),seed)
 rows.append({'sequence':seq,'initial_union_SHA256':hashlib.sha256(seed.tobytes()).hexdigest(),**report})
 # Geometric proposals only; no new annotation or model prediction.
 colour=np.zeros((*seed.shape,3),np.uint8)
 for i,part in enumerate(parts):colour[part]=[(i+1)*45,170-i*25,70+i*40]
 Image.fromarray(colour).save(Q/f'{seq}-first-seed-parts.png')
seed=np.zeros((128,192),bool);seed[10:90,10:60]=True;seed[30:90,95:155]=True;seed[50,60:95]=True
cv2.circle(seed.view(np.uint8),(35,50),10,0,-1);seed[91:110,125]=True
parts,report=split_selection(seed);assert np.array_equal(np.stack(parts).sum(0),seed)
assert not np.logical_or.reduce(parts)[50,35];assert np.logical_or.reduce(parts)[100,125]
rows.append({'case':'generated thin bridge, hole and one-pixel rod preserved',**report})
out=Q/'seed-contract-first.json';assert not out.exists();out.write_text(json.dumps({'rows':rows,'only_first_seed_used':True,'not_algorithm_quality_or_part_accuracy':True},indent=2)+'\n')
print(json.dumps(rows),flush=True)
