"""Frozen path contacts, measured displacement envelopes and unchanged export."""
from pathlib import Path
import json
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];PARENT=Q.parent/'v0616-visible-background-surfaces'
dest=Q/'comparisons';dest.mkdir(exist_ok=False)
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',17)
large=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',23)
result=json.loads((Q/'final-audit/result.json').read_text())
paths=result['finite_paths'];role23=np.load(Q/'prepared/node-23-query-roles.npy')
direct=json.loads((PARENT/'roles-converged/ref-23-source-00-cohort.json').read_text())
direct3=set(direct['independently_observable_query_ids_by_content_role']['3'])
visibility=[]
for j,path in enumerate(paths):
    cohort=json.loads((Q/'prepared'/f'path-{j:02d}-cohort.json').read_text())
    chosen=np.array(cohort['fixed_reference_query_ids'],int);shared=set(chosen[role23[chosen]==3].tolist())
    assert shared<=direct3
    visibility.append({'path':path['path'],'reference23_to_main0_visible_mixed_role_queries':len(direct3),
                       'visible_on_every_path_node_before_tracking':len(shared),
                       'additional_known_middle_occlusion_queries':len(direct3-shared),
                       'count_is_anchor_queries_not_background_pixels':True})

canvas=Image.new('RGB',(1700,590),'#191919');d=ImageDraw.Draw(canvas)
for row,path in enumerate(paths):
    top=row*245
    d.text((8,top+5),'固定路径：'+' → '.join(map(str,path['path'])),font=large,fill='white')
    for col,index in enumerate(path['path']):
        image=Image.open(W/'qa/public-v0471/source-b/frames'/f'{index:02d}.png').convert('RGB').crop((150,330,1000,680)).resize((425,175))
        canvas.paste(image,(col*425,top+38));d.text((col*425+8,top+219),f'原帧{index} · 同一区域50%显示',font=font,fill='#dddddd')
d.text((8,505),'仅原始来源接触图，不是合成结果。固定6新帧对/2路径，主图0和全部选区保持。',font=font,fill='white')
d.text((8,535),'混合背景首尾共同可见218个查询；经过中间帧后分别只剩50/90个持续可见。',font=font,fill='#e5bb8a')
d.text((8,563),'这是本有限路径的遮挡证据，不能据此声称整组没有可用背景。',font=font,fill='#cccccc')
canvas.save(dest/'fixed-source-paths.png')

with np.load(Q/'real/path-00/native-traces.npz') as source:a={k:source[k] for k in source.files}
trace=next(c['trace'] for c in paths[0]['components'] if c['trace']['component_id']==301)
ids=np.flatnonzero(np.isin(a['fixed_query_ids'],trace['fixed_query_ids']))
assert a['all_observed_flags'][ids].all() and len(ids)==50
p=a['forward_positions'][:,ids]
endpoint=np.linalg.norm(p-p[:1],axis=-1).max(axis=1)
step=np.linalg.norm(np.diff(p,axis=0),axis=-1)
walk=np.concatenate((np.zeros((1,len(ids))),np.cumsum(step,axis=0)),axis=0).max(axis=1)
canvas=Image.new('RGB',(1500,590),'#191919');d=ImageDraw.Draw(canvas)
d.text((12,10),'真实固定50查询：首尾接近，并不保证逐跳路径可靠',font=large,fill='white')
left,right,top,bottom=75,800,75,435;limit=1.1
for value in [0,.2,.4,.5,.6,.8,1.0]:
    y=bottom-value/limit*(bottom-top);d.line((left,y,right,y),fill='#cf7369' if value==.5 else '#3b3b3b',width=1)
    d.text((15,y-10),f'{value:.1f}px',font=font,fill='#cccccc')
for values,color in [(walk,'#e5ae74'),(endpoint,'#81bce2')]:
    xy=[(left+j/3*(right-left),bottom-float(v)/limit*(bottom-top)) for j,v in enumerate(values)]
    d.line(xy,fill=color,width=3)
    for x,y in xy:d.ellipse((x-4,y-4,x+4,y+4),fill=color)
for j,node in enumerate(paths[0]['path']):
    d.text((left+j/3*(right-left)-12,bottom+10),str(node),font=font,fill='white')
text=[('50 / 50 查询均有原生观测','white'),
      (f"首尾位移最大 {trace['maximum_terminal_displacement_px']:.3f}px",'#81bce2'),
      (f"逐跳位移总长最大 {trace['maximum_walk_length_bound_px']:.3f}px",'#e5ae74'),
      (f"独立逆向闭环 {trace['maximum_reverse_closure_px']:.3f}px > 0.3",'#e5ae74'),
      (f"原生逐跳闭环之和 {trace['sum_measured_hop_cycle_maxima_px']:.3f}px > 0.3",'#e5ae74'),
      ('二维完整发现/留出仍不足','#dddddd'),
      ('混合材质身份仍未独立认证','#dddddd'),
      ('结果：拒绝整条路径，不做RGB重放','#ed9789')]
for j,(value,color) in enumerate(text):d.text((850,87+j*44),value,font=font,fill=color)
d.text((12,500),'曲线为同一固定50查询的各步最大值；逐跳位移长度是保守几何界，不是误差真值或置信区间。',font=font,fill='white')
d.text((12,532),'所有未知/失败查询保留；闭环来自真实图像的独立追踪，不是把拟合矩阵求逆。',font=font,fill='#cccccc')
d.text((12,562),'这是几何证伪图，不是完整清人、清影或保留细节的成功证明。',font=font,fill='#cccccc')
canvas.save(dest/'native-multihop-drift-and-closure.png')

image=Image.open(PARENT/'gap-audit-converged/b-final-retains-prior.png').convert('RGB').crop((150,330,1000,680))
final=Image.open(Q/'final-audit/b-final-retains-prior.png').convert('RGB').crop((150,330,1000,680))
assert np.array_equal(np.array(image),np.array(final))
canvas=Image.new('RGB',(1700,463),'#191919');d=ImageDraw.Draw(canvas)
for i,(p,title) in enumerate([(image,'前：既有研究成片'),(final,'后：两条有限路径拒绝，保持原成片')]):
    canvas.paste(p,(i*850,36));d.text((i*850+8,8),title,font=font,fill='white')
d.text((8,401),'100%同位置；原24帧/主图0/笔画手修/原矩阵保持，前后RGB相同。',font=font,fill='white')
d.text((8,431),'完整腿脚、轮架、阴影和接缝仍未通过；没有靠模糊、生成或删难点换取通过。',font=font,fill='#e5bb8a')
canvas.save(dest/'b-actual-unchanged-100pct.png')
(dest/'evidence-summary.json').write_text(json.dumps({'visibility':visibility,
    'first_path_fixed_50_query_diagnostics':trace,'source_contacts_not_output_effect':True,
    'actual_final_RGB_changed_pixels':0,'no_new_measurements_or_paths':True},indent=2)+'\n')
print(json.dumps({'visibility':visibility,'figures':sorted(p.name for p in dest.glob('*.png'))},indent=2))
