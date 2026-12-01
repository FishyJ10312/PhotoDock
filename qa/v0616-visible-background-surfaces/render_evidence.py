"""Synthetic diagnostic vs actual unchanged photograph: visibly separate."""
from pathlib import Path
import json
import numpy as np
from PIL import Image, ImageDraw, ImageFont
Q=Path(__file__).resolve().parent;W=Q.parents[1];PARENT=Q.parent/'v0615-native-background-context'
dest=Q/'comparisons';dest.mkdir(exist_ok=False)
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',17)
large=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',23)
legacy={r['case']:r for r in json.loads((Q/'controls-legacy/result.json').read_text())['cases']}
candidate={r['case']:r for r in json.loads((Q/'controls-photometric-converged/result.json').read_text())['cases']}
selected=[('unchanged_static','真实不动'),('independent_affine_light','仅亮度/对比度变化'),('one_pixel_real_shift','真实移动1像素'),('light_plus_one_pixel_shift','光度变化＋移动1像素')]
canvas=Image.new('RGB',(1120,340),'#191919');d=ImageDraw.Draw(canvas)
d.text((16,12),'生成控制素材：区分光度变化和真实位移，不能代替实拍清除',font=large,fill='white')
for i,(key,title) in enumerate(selected):
    x=16+i*276
    d.text((x,66),title,font=font,fill='white')
    a,b=legacy[key],candidate[key]
    d.text((x,109),f"旧：{a['measured']} / 120 个查询",font=font,fill='#e7ac8a')
    d.text((x,148),f"新：{b['measured']} / 120 个查询",font=font,fill='#87c4aa')
    d.text((x,189),f"已知真实位移 {b['true_displacement'][0]:.0f}px",font=font,fill='#dddddd')
    d.text((x,226),f"新测量误差 ≤ {b['maximum_translation_error_px']:.4f}px",font=font,fill='#bbbbbb')
d.text((16,278),'全部正例查询保留；真实1px位移仍不能通过0.5px原位几何门。',font=font,fill='white')
d.text((16,308),'局部增益/偏置仅用于测量，成片RGB没有校色、模糊或生成补景。',font=font,fill='#cccccc')
canvas.save(dest/'generated-light-motion-controls.png')

gap=json.loads((Q/'gap-audit-converged/result.json').read_text())
source=Image.open(W/'qa/public-v0471/source-b/frames/23.png').convert('RGB').crop((150,330,1000,680))
missing=np.load(PARENT/'initial-context/missing-geometry.npy')
labels=np.load(Q/'roles/labels.npy')[330:680,150:1000]
image=np.array(source);painted=image.copy()
colors={0:(145,145,145),1:(110,165,220),2:(190,150,110),3:(194,150,207),4:(90,195,195),5:(205,180,110),6:(130,175,225)}
for role,color in colors.items():
    mask=missing&(labels==role)
    painted[mask]=np.rint(image[mask]*.50+np.asarray(color)*.50).astype(np.uint8)
canvas=Image.new('RGB',(1700,494),'#191919');d=ImageDraw.Draw(canvas)
canvas.paste(source,(0,37));canvas.paste(Image.fromarray(painted),(850,37))
d.text((8,8),'原帧23：已露出的背景；输出主图仍是0',font=font,fill='white')
d.text((858,8),'仍缺对应的原保留范围：人工内容角色叠加，非修复后照片',font=font,fill='white')
d.text((8,401),'100%原像素；33,136px缺对应中29,476px在树木/亮楼混合区，3,326px在亭子。',font=font,fill='white')
d.text((8,430),'已有三份候选背景建议，不等于已验证无人物、无阴影或可靠几何；不能把紫区当动态前景删掉。',font=font,fill='#dddddd')
d.text((8,459),'所有原输入/53范围保持，本轮最低验证失败，未产生新的RGB取样方案。',font=font,fill='#e2af8b')
canvas.save(dest/'b-required-background-gaps-100pct.png')

original=Image.open(PARENT/'complete-scene/b/after-whole-candidate-rejected.png').convert('RGB')
final=Image.open(Q/'gap-audit-converged/b-final-retains-prior.png').convert('RGB')
a,b=original.crop((150,330,1000,680)),final.crop((150,330,1000,680))
assert np.array_equal(np.array(a),np.array(b))
canvas=Image.new('RGB',(1700,462),'#191919');d=ImageDraw.Draw(canvas)
for i,(im,title) in enumerate([(a,'前：QA0615保留成片'),(b,'后：本轮无合格新取样，保持原成片')]):
    canvas.paste(im,(i*850,35));d.text((i*850+8,7),title,font=font,fill='white')
d.text((8,399),'同24原帧、主图0、笔画手修/矩阵；100%同位置，前后RGB相同。',font=font,fill='white')
d.text((8,428),'完整腿脚/轮架/整影/接缝仍未通过；四水窗和停车保持原研究参考，不宣称B7已更新。',font=font,fill='#e4b18c')
canvas.save(dest/'b-actual-final-before-after-100pct.png')
(dest/'manifest.json').write_text(json.dumps({'generated_controls_separate_from_real_removal':True,'real_final_changed_pixels':0,
    'real_role_figure_is_annotation_not_generated_background':True,'files':sorted(p.name for p in dest.glob('*.png'))},indent=2)+'\n')
print('three diagnostic figures, no new quality claim')
