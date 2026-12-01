"""Evaluate untouched held-out labels after predictions are fully frozen."""
from pathlib import Path
import sys,json,hashlib
import numpy as np,cv2
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;seq=sys.argv[1];root=Q/'external-evaluation'/seq;dest=Q/'independent-first-predictions'/seq
record=json.loads((dest/'frozen-predictions.json').read_text());assert record['frozen_before_evaluation']
rows=[]
for rec in record['predictions']:
 i=rec['index'];path=dest/f'{i:05d}.png';assert hashlib.sha256(path.read_bytes()).hexdigest()==rec['prediction_sha256']
 truth=np.array(Image.open(root/'evaluation-only-labels'/f'{i:05d}.png'));valid=truth!=255;target=(truth>0)&valid;prediction=np.array(Image.open(path))>0
 assert prediction.shape==target.shape
 tp=int((prediction&target).sum());fn=int((~prediction&target).sum());fp=int((prediction&~target&valid).sum());union=tp+fn+fp
 thin=target&(cv2.distanceTransform(target.astype(np.uint8),cv2.DIST_L2,5)<=2.)
 ys,xs=np.nonzero(target);inside=np.zeros_like(target)
 if len(xs):inside[ys.min():ys.max()+1,xs.min():xs.max()+1]=True
 hole=inside&~target&valid
 per_object=[]
 for object_id in np.unique(truth):
  if object_id in (0,255):continue
  obj=truth==object_id
  per_object.append({'official_object_id':int(object_id),'pixels':int(obj.sum()),'missed_pixels':int((obj&~prediction).sum()),'foreground_recall':int((obj&prediction).sum())/max(int(obj.sum()),1)})
 rows.append({'index':i,'per_official_object':per_object,'region_IoU':tp/max(union,1),'foreground_pixel_recall':tp/max(tp+fn,1),
  'missed_foreground_pixels':fn,'wrong_background_exclusions':fp,
  'thin_boundary_pixel_recall':int((prediction&thin).sum())/max(int(thin.sum()),1),
  'bbox_background_holes_wrongly_excluded':int((prediction&hole).sum()),
  'whole_annotation_foreground_recalled':fn==0,
  'thin_definition_is_distance_to_any_boundary_not_a_wheel_part_label':True})
summary={'sequence':seq,'project_first_result_preserved':True,'frames':rows,
 'metrics_are_local_pixel_checks_not_official_DAVIS_competition_scores':True,
 'mean_IoU_excluding_perfect_input_frame':float(np.mean([r['region_IoU'] for r in rows[1:]])),
 'minimum_foreground_recall':min(r['foreground_pixel_recall'] for r in rows),
 'minimum_thin_boundary_recall':min(r['thin_boundary_pixel_recall'] for r in rows),
 'frames_with_any_foreground_missing':sum(r['missed_foreground_pixels']>0 for r in rows),
 'no_final_RGB_or_shadow_quality_claim':True,'labels_were_not_used_to_adjust_predictions':True}
(dest/'first-evaluation.json').write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps({k:v for k,v in summary.items() if k!='frames'},indent=2))
# Fixed frame indices chosen before scoring; include failures, not the best.
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',15)
for i in [0,8,16,23]:
 rgb=np.array(Image.open(root/'frames'/f'{i:05d}.jpg').convert('RGB'));truth=np.array(Image.open(root/'evaluation-only-labels'/f'{i:05d}.png'));target=(truth>0)&(truth<255);prediction=np.array(Image.open(dest/f'{i:05d}.png'))>0
 overlay=rgb.copy();overlay[target&~prediction]=[255,70,70];overlay[prediction&~target]=[70,170,255]
 parts=[Image.fromarray(rgb),Image.fromarray(overlay)];scale=min(1,640/rgb.shape[1]);parts=[p.resize((round(p.width*scale),round(p.height*scale))) for p in parts];w,h=parts[0].size
 page=Image.new('RGB',(w*2,h+80),'#191919');d=ImageDraw.Draw(page)
 for j,(p,label) in enumerate(zip(parts,['原图','红：漏掉的完整标注 / 蓝：误排背景'])):page.paste(p,(j*w,28));d.text((j*w+4,4),label,fill='white',font=font)
 d.text((4,h+39),f'{seq} / 帧{i} / 首次项目留出验证 / 无阴影真值',fill='white',font=font);page.save(dest/f'{i:05d}-review.png')
