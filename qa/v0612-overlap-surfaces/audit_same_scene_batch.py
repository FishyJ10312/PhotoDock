from pathlib import Path
import json,collections
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];T=W/'qa/v0610-instance-ownership';out=Q/'comparisons-batch';out.mkdir(exist_ok=False)
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',15);reports=[]
for key in 'ab':
    final=Q/'same-scene-batch'/key;record=json.loads((final/'result.json').read_text());sampling=np.load(final/'sampling.npy',mmap_mode='r');old=np.load(T/'whole-instance-candidate'/key/'eligible.npy',mmap_mode='r')
    assert np.array_equal(sampling,old)
    before=np.array(Image.open(T/'composed-whole'/key/'output.png'));after=np.array(Image.open(final/'replay-only-preview.png'));assert np.array_equal(before,after)
    metrics=next(r for r in json.loads((T/'whole-instance-full-trajectory.json').read_text()) if r['scene']==key)['results'][-1]
    reason=collections.Counter();patch=collections.Counter();geometric=collections.Counter()
    for row in record['reports']:
        reason[row['reason']]+=1
        for failure in row.get('records',[]):
            patch[failure['reason']]+=1;geometric.update(failure.get('geometry_failures',{}))
    reports.append({'scene':key,'whole_components':len(record['reports']),'decisions':dict(reason),
        'leaf_failures_not_subject_accuracy':dict(patch),'geometry_failures_not_independent_examples':dict(geometric),
        'sampling_and_full_export_RGB_equal_QA0610':True,'original_whole_ROI_join_codes':metrics['maximum_common_source_step_codes'],
        'original_two_code_gate_pass':metrics['original_gate_pass'],'formal_quality_not_improved':True})
    original_windows=json.loads((W/'qa/v0604-temporal-completion/final-fixed-windows.json').read_text())
    fixed_box=lambda name:next(v['box'] for v in original_windows if v['scene']==key and v['window']==name)
    boxes=[('complete-rider-trajectory',[1930,470,2970,1900],.5),('whole-parked-car',fixed_box('whole_parked_white_SUV'),1.)] if key=='a' else [('complete-stroller-trajectory',[150,330,1000,680],.75),('complete-legs-wheels',[180,590,440,665],1.),('left-water',fixed_box('left_water_existing_expanded'),1.)]
    for name,box,scale in boxes:
        a,b=[Image.fromarray(im).crop(tuple(box)) for im in (before,after)]
        if scale!=1:a=a.resize((round(a.width*scale),round(a.height*scale)));b=b.resize(a.size)
        ww=max(a.width,330);hh=a.height;canvas=Image.new('RGB',(ww*2,hh+82),'#191919');d=ImageDraw.Draw(canvas)
        for j,(im,title) in enumerate([(a,'原QA0610'),(b,'分区候选拒绝 · 保持原结果')]):canvas.paste(im,(j*ww+(ww-im.width)//2,27));d.text((j*ww+4,4),title,font=font,fill='white')
        d.text((4,hh+35),f'{round(scale*100)}% 原像素 / 同24帧 / 主图0 / 同原笔画和对齐',font=font,fill='white')
        d.text((4,hh+58),'接缝、完整腿脚轮架与阴影仍未通过。',font=font,fill='#bbbbbb');canvas.save(out/(key+'-'+name+'.png'))
    if key=='b':
        original=json.loads((W/'qa/v0607-cohort-continuity/cache/b/meta.json').read_text());ox,oy,_,_=original['box']
        for row in record['reports']:
            if row['source_index']!=5:continue
            source=np.array(Image.open(original['sources'][5]['path']).convert('RGB'));image=Image.fromarray(source);d=ImageDraw.Draw(image)
            sx,sy,_,_=row['frozen_processing_box']
            for r in row.get('records',[]):
                x,y,rr,bb=r['box'];colour='#ffb34a' if len(r.get('available_whole_patch_views',[]))<3 else '#ff526c'
                d.rectangle((sx+x,sy+y,sx+rr,sy+bb),outline=colour,width=1)
            image.crop(tuple(row['world_box'])).save(out/'b05-full-rejection-evidence.png')
(Q/'same-scene-failure-audit-batch.json').write_text(json.dumps(reports,indent=2)+'\n');print(json.dumps(reports,indent=2))
