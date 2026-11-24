"""Fixed windows, correct before state; colour markers are not cleaned RGB."""
from pathlib import Path
import json
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];old=W/'qa/v0621-thin-structures';font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',12)
reg=next(r for r in json.loads((old/'shadow-protection-before-inference.json').read_text())['rows'] if r['sequence']=='scooter-black' and r['frame']==12)
rgb=np.asarray(Image.open(reg['RGB']).convert('RGB'));before=np.asarray(Image.open(old/'predictions/shadow-fixed/protection/scooter-black-00012.png'))>0;after=np.asarray(Image.open(Q/'conflict-only-proposals/scooter-black-00012.png'))>0
t=np.asarray(Image.open(W/'qa/v0620-component-validation/holdout-sources/davis/evaluation-only-labels/00012.png'));bg=t==0;removed=before&~after&bg
first=rgb.copy();first[before&bg]=[235,65,60]
second=rgb.copy();second[after&bg]=[235,65,60];second[removed]=[60,205,125]
page=Image.new('RGB',(800,640),(25,27,30));d=ImageDraw.Draw(page)
for i,box in enumerate(reg['protected_boxes']):
    for j,(image,label) in enumerate([(first,'Before'),(second,'After / green:correctly vetoed')]):
        panel=Image.fromarray(image).crop(box);page.paste(panel,(j*400+15,i*160+45));d.text((j*400+5,i*160+5),label,font=font,fill='white');d.text((j*400+5,i*160+23),str(box)+' / native100%',font=font,fill='white')
p=Q/'all-fixed-parking-windows-corrected.png';assert not p.exists();page.save(p)
box=reg['protected_boxes'][3];page=Image.new('RGB',(640,365),(25,27,30));d=ImageDraw.Draw(page)
for j,(image,label) in enumerate([(first,'Before:798 protectedBG selected'),(second,'After:683;115 correctly vetoed')]):
    panel=Image.fromarray(image).crop(box);panel=panel.resize((panel.width*4,panel.height*4),Image.Resampling.NEAREST);page.paste(panel,(j*320+10,30));d.text((j*320+4,7),label,font=font,fill='white')
d.text((5,340),'Same fourth fixed window / 400% nearest-neighbour inspection.',font=font,fill='white');d.text((5,354),'Red:remaining misselection. Green:correct veto. NOT cleaned photograph.',font=font,fill='white')
p=Q/'fixed-fourth-window-400percent.png';assert not p.exists();page.save(p)
(Q/'visualization-correction.json').write_text(json.dumps({'first_two_figures_retained':True,'issue':'Original renderer painted green veto markers in both before and after panels. Data/masks and numerical results unchanged.','corrected_before_panel_shows_original_RF_mask':True,'all_four_original_windows_rendered_no_reselection':True,'secondary_zoom_fourth_window_explicit400percent_nearest_neighbor':True},indent=2)+'\n')
