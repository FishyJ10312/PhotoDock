"""The same complete real scenes and every fixed window, using real exports."""
from pathlib import Path
import json,sys
Q=Path(__file__).resolve().parent;W=Q.parents[1];O=W/'qa/v0608-region-cohorts';sys.path.insert(0,str(W))
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from imaging import encode
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',16);out=Q/'comparisons';out.mkdir(exist_ok=False);windows=json.loads((W/'qa/v0604-temporal-completion/final-fixed-windows.json').read_text());audits=[];metrics=[]
def sheet(parts,path,label,scale=1.):
    if scale!=1:parts=[v.resize((round(v.width*scale),round(v.height*scale)),Image.Resampling.LANCZOS) for v in parts]
    width=max(parts[0].width,310);height=parts[0].height;image=Image.new('RGB',(width*2,height+90),'#191919');d=ImageDraw.Draw(image)
    for i,(p,title) in enumerate(zip(parts,['上一轮 · QA0609','本轮 · QA0610 候选导出'])):
        image.paste(p,(i*width+(width-p.width)//2,28));d.text((i*width+6,4),title,fill='white',font=font)
    d.text((6,height+36),f'{round(scale*100)}% · {label}',fill='#eeeeee',font=font);d.text((6,height+61),'主图0 / 原24帧 / 同矩阵；完整清除与阴影尚未通过',fill='#aaaaaa',font=font);image.save(path)
for key in ('a','b'):
    before=np.array(Image.open(W/'qa/v0609-surface-consensus/composed-visibility'/key/'output.png').convert('RGB'));after=np.array(Image.open(Q/'composed-whole'/key/'output.png').convert('RGB'));preview=np.array(Image.open(Q/'whole-instance-candidate'/key/'replay-only-preview.png').convert('RGB'));assert np.array_equal(after,preview)
    cache=W/'qa/v0607-cohort-continuity/cache'/key;meta=json.loads((cache/'meta.json').read_text());x,y,r,b=meta['box'];p=np.load(cache/'pixels.npy',mmap_mode='r');e=np.load(Q/'whole-instance-candidate'/key/'eligible.npy',mmap_mode='r');acc=np.zeros(p.shape[1:],np.float32);count=e.sum(0,dtype=np.int16)
    for i in range(24):acc+=np.where(e[i,...,None],p[i],0)
    assert np.array_equal(encode(acc/np.maximum(count,1)[...,None]),after[y:b,x:r]);outside=before!=after;outside[y:b,x:r]=False;assert not outside.any();audits.append({'scene':key,'source_ROI_pixels':int(count.size),'actual_Composer_equals_original_photon_reconstruction':True,'outside_original_ROI_unchanged':True,'minimum_sources':int(count.min())})
    for row in [v for v in windows if v['scene']==key]:
        a,c,d,f=row['box'];parts=[Image.fromarray(v[c:f,a:d]) for v in (before,after)];delta=np.abs(np.asarray(parts[0]).astype(int)-np.asarray(parts[1]));metrics.append({'scene':key,'window':row['window'],'box':row['box'],'changed_pixels':int((delta.max(-1)>0).sum()),'maximum_RGB8_change':int(delta.max()),'mean_RGB8_change':float(delta.mean()),'changes_are_not_removal_accuracy':True});scale=.25 if row['window']=='whole' and key=='a' else .5 if row['window']=='whole' else 1.;sheet(parts,out/(key+'-'+row['window']+'.png'),row['window'],scale)
    boxes=[('complete-rider-trajectory',[1930,470,2970,1900]),('complete-rear-wheel',[2110,1240,2325,1890]),('complete-later-wheel-frame',[2420,1190,2525,1685])] if key=='a' else [('complete-stroller-trajectory',[150,330,1000,680]),('complete-late-wheels-feet',[180,590,440,665]),('complete-main-frame',[555,485,715,580])]
    for label,box in boxes:
        a,c,d,f=box;sheet([Image.fromarray(v[c:f,a:d]) for v in (before,after)],out/(key+'-'+label+'.png'),label)
    p._mmap.close();e._mmap.close()
(Q/'actual-export-audit.json').write_text(json.dumps(audits,indent=2)+'\n');(Q/'actual-fixed-windows.json').write_text(json.dumps(metrics,indent=2)+'\n');print(json.dumps({'actual_exports':audits,'fixed_windows':len(metrics)},indent=2))
