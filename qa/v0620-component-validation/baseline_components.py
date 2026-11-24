"""Freeze actual component baselines; failed quality is a nonzero exit."""
from pathlib import Path
import hashlib, importlib.util, json, sys, time
import cv2
import numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent; W=Q.parents[1];sys.path.insert(0,str(W));cv2.setNumThreads(1)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def put(p,d):
 assert not p.exists();p.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
def metrics(mask,truth):
 valid=truth!=255;fg=(truth>0)&valid
 tp=int((mask&fg).sum());fn=int((~mask&fg).sum());fp=int((mask&~fg&valid).sum())
 thin=fg&(cv2.distanceTransform(fg.astype('uint8'),cv2.DIST_L2,5)<=2)
 return {'FN':fn,'FP':fp,'IoU':tp/max(tp+fn+fp,1),'recall':tp/max(tp+fn,1),
  'thin_recall':int((mask&thin).sum())/max(int(thin.sum()),1),
  'per_instance_recall':{str(v):float(mask[truth==v].mean()) for v in np.unique(truth) if v not in (0,255)},
  'whole_visible_foreground_retained':fn==0}
def davis():
 records={}
 for seq in ['stroller','bike-packing']:
  old=W/'qa/v0611-evidence-contract';root=old/'external-evaluation'/seq;pred=old/'memory-observation'/seq
  frozen=json.loads((pred/'frozen-predictions.json').read_text());rows=[]
  for rec in frozen['predictions']:
   i=rec['index'];p=pred/f'{i:05d}.png';assert sha(p)==rec['prediction_sha256']
   mask=np.asarray(Image.open(p))>0;truth=np.asarray(Image.open(root/'evaluation-only-labels'/f'{i:05d}.png'))
   rows.append({'frame':i,**metrics(mask,truth)})
  records[seq]={'rows':rows,'FN':sum(r['FN'] for r in rows[1:]),'FP':sum(r['FP'] for r in rows[1:]),
    'mean_IoU':float(np.mean([r['IoU'] for r in rows[1:]])),
    'mean_thin_recall':float(np.mean([r['thin_recall'] for r in rows[1:]])),
    'frames_missing_foreground':sum(r['FN']>0 for r in rows[1:]),'perfect_initial_union_given':True}
 return records
def cdnet():
 spec=importlib.util.spec_from_file_location('frozen_shadow',Q/'baseline-source/attached_shadows.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
 root=W/'qa/v0619-public-data-feasibility';manifest=json.loads((root/'sample/download-manifest.json').read_text())
 rgb=[];motion=[];truth=[]
 for i in range(6):
  ip=root/'sample/development/input'/f'{i:02d}.jpg';gp=root/'sample/development/groundtruth'/f'{i:02d}.png'
  rgb.append(np.asarray(Image.open(ip).convert('RGB')));label=np.asarray(Image.open(gp).convert('L'));truth.append(label)
  motion.append((label==255)|(label==170))
 rgb=np.stack(rgb).astype('float32')/255;pixels=np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)
 excluded=np.stack(motion);valid=np.ones_like(excluded);supports=[]
 for label,exc in zip(truth,excluded):
  strong=label==255;_,_,stats,_=cv2.connectedComponentsWithStats(strong.astype('uint8'),8)
  boxes=[[*map(float,s[:4]),1.] for s in stats[1:] if s[4]>=32 and s[2]>=3 and s[3]>=8]
  supports.append(m.person_foot_support(strong,exc,boxes))
 tiles,links,tile_report=m.choose_tiles(supports,pixels.shape[1:]);pred=np.zeros_like(excluded);reports=[]
 for tile in tiles:
  x0,y0,x1,y1=tile
  extra,report=m.tile_exclusions(pixels[:,y0:y1,x0:x1],valid[:,y0:y1,x0:x1],excluded[:,y0:y1,x0:x1],supports,links,tile)
  pred[:,y0:y1,x0:x1]|=extra;reports.append(report)
 dest=Q/'baseline/cdnet-busStation';dest.mkdir(parents=True,exist_ok=False)
 predrows=[]
 for i,p in enumerate(pred):
  path=dest/f'{i:02d}.png';Image.fromarray(p.astype('uint8')*255).save(path);predrows.append({'index':i,'SHA256':sha(path)})
 put(dest/'predictions-before-shadow-evaluation.json',{'rows':predrows,'oracle_motion_and_unknown_given':True,'shadow50_and_static0_not_supplied_to_classifier':True,'production_source_SHA256':sha(Q/'baseline-source/attached_shadows.py')})
 rows=[]
 for i,(p,t) in enumerate(zip(pred,truth)):
  sh=t==50;st=t==0
  rows.append({'index':i,'shadow_pixels':int(sh.sum()),'shadow_FN':int((sh&~p).sum()),'shadow_TP':int((sh&p).sum()),
    'static_FP':int((st&p).sum()),'foreground_or_unknown_extra_exclusions':int((p&excluded[i]).sum())})
 return {'rows':rows,'shadow_FN':sum(r['shadow_FN'] for r in rows),'shadow_TP':sum(r['shadow_TP'] for r in rows),'static_FP':sum(r['static_FP'] for r in rows),
  'supports':supports,'links':[[*k,*v] for k,v in links.items()],'tiles':tiles,'tile_report':tile_report,'reports':reports,
  'conditional_shadow_component_not_end_to_end_detection':True}
def main():
 (Q/'baseline').mkdir(exist_ok=False);started=time.monotonic()
 d=davis();c=cdnet();passed=all(r['frames_missing_foreground']==0 for r in d.values()) and c['shadow_FN']==0 and c['static_FP']==0
 result={'DAVIS':d,'CDNet':c,'elapsed_seconds':time.monotonic()-started,
 'baseline_complete':True,'full_subject_and_hard_shadow_quality_passed':passed,
 'no_A_B_or_originals_or_runtime_changes':True}
 put(Q/'baseline/first-result.json',result)
 for seq,r in d.items():print('DAVIS',seq,'FN',r['FN'],'FP',r['FP'],'IoU',r['mean_IoU'],'thin',r['mean_thin_recall'],flush=True)
 print('CDNet hard shadow FN/TP/staticFP',c['shadow_FN'],c['shadow_TP'],c['static_FP'],flush=True)
 print('GREEN' if passed else 'RED: complete visible subjects and hard-shadow exclusion remain incomplete',flush=True)
 raise SystemExit(0 if passed else 2)
if __name__=='__main__':main()
