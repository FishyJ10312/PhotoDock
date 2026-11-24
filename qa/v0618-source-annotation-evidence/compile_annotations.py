"""Rasterize source-only proposals and freeze them before any geometry audit."""
from pathlib import Path
import json
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from verify_inputs import verify,sha
Q=Path(__file__).resolve().parent;W=Q.parents[1]
before=verify();source_manifest=json.loads((Q/'source-review/frozen-source-review.json').read_text())
assert source_manifest['input_contract']==before
assert source_manifest['protocol_sha256']==sha(Q/'protocol-before-source-review.json')
protocol=json.loads((Q/'protocol-before-source-review.json').read_text())
annotations=json.loads((Q/'annotations-source-only.json').read_text())
assert annotations['ROI_xyxy']==protocol['native_ROI_xyxy'] and annotations['frame_indices']==protocol['fixed_frame_indices']
assert len(annotations['anchors'])<=protocol['annotation_limits']['maximum_anchor_identities']
assert len({a['id']for a in annotations['anchors']})==len(annotations['anchors'])
assert annotations['provenance']['independent_reviewer'] is None
x,y,r,b=annotations['ROI_xyxy'];size=(r-x,b-y)
dest=Q/'dataset';dest.mkdir(exist_ok=False)
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',15)
contact=Image.new('RGB',(size[0]*2,(size[1]+49)*4+98),'#191919');draw=ImageDraw.Draw(contact)
instance_contact=Image.new('RGB',(size[0]*2,(size[1]+35)*2+100),'#191919');dinst=ImageDraw.Draw(instance_contact)
palette={1:(224,114,109),2:(245,174,91),3:(231,102,198),4:(102,167,214),5:(109,202,154),6:(213,187,103),7:(158,134,190)}
records=[]
for row,frame in enumerate(annotations['frames']):
    index=frame['index'];source=next(s for s in source_manifest['sources']if s['index']==index)
    assert sha(source['source_path'])==source['source_sha256']
    native=Image.open(source['source_path']).convert('RGB').crop((x,y,r,b));rgb=np.array(native)
    semantic=np.zeros((size[1],size[0]),np.uint8);instances=np.zeros(semantic.shape,np.uint16)
    def polygon(points,code,instance=0):
        assert all(x<=p[0]<=r and y<=p[1]<=b for p in points)
        image=Image.new('1',size);d=ImageDraw.Draw(image)
        d.polygon([(px-x,py-y)for px,py in points],fill=1)
        mask=np.array(image,bool);semantic[mask]=code;instances[mask]=instance
    for item in annotations['common_exposed_background_polygons']+frame['exposed_background_polygons']:
        polygon(item['polygon'],item['semantic'],item['instance'])
    for item in annotations['common_unknown_polygons']:
        polygon(item['polygon'],item['semantic'],item.get('candidate_instance',0))
    for poly in frame['uncertain_foreground_envelopes']:polygon(poly,6)
    for item in frame['person_core_polygons']:polygon(item['polygon'],1,item['instance'])
    for item in frame['stroller_core_polylines']:
        image=Image.new('1',size);d=ImageDraw.Draw(image)
        d.line([(px-x,py-y)for px,py in item['points']],fill=1,width=item['width'])
        mask=np.array(image,bool);semantic[mask]=2;instances[mask]=item['instance']
    shadow=np.zeros_like(semantic);shadow[np.isin(semantic,[1,2])]=3
    shadow[semantic==3]=1;shadow[semantic==5]=2
    assert not (semantic==3).any() and not (semantic==5).any(), 'Unknown must not become a positive/negative shadow label'
    folder=dest/f'{index:02d}';folder.mkdir()
    Image.fromarray(semantic).save(folder/'semantic.png')
    Image.fromarray(instances).save(folder/'physical-instance-proposals.png')
    Image.fromarray(shadow).save(folder/'shadow-state.png')
    painted=rgb.copy()
    for code,color in palette.items():
        mask=semantic==code;painted[mask]=np.rint(rgb[mask]*.6+np.array(color)*.4).astype(np.uint8)
    top=row*(size[1]+49)
    contact.paste(native,(0,top+29));contact.paste(Image.fromarray(painted),(size[0],top+29))
    draw.text((6,top+5),f'原帧{index} · 原生100%来源',font=font,fill='white')
    draw.text((size[0]+6,top+5),'源图人工核心提案 · 非精确真值',font=font,fill='white')
    physical=rgb.copy()
    for instance in np.unique(instances):
        if instance==0:continue
        color=np.array([(int(instance)*53+31)%180+55,(int(instance)*97+17)%180+55,(int(instance)*139+7)%180+55])
        mask=instances==instance;physical[mask]=np.rint(rgb[mask]*.6+color*.4).astype(np.uint8)
    ox,oy=(row%2)*size[0],(row//2)*(size[1]+35)
    instance_contact.paste(Image.fromarray(physical),(ox,oy+28));dinst.text((ox+6,oy+4),f'原帧{index} · 实例提案不等于同一平面',font=font,fill='white')
    counts={annotations['semantic_codes'][str(code)]:int((semantic==code).sum())for code in range(8)}
    records.append({'frame':index,'source_sha256':source['source_sha256'],'native_ROI_xyxy':[x,y,r,b],
                    'pixels_total':semantic.size,'semantic_counts':counts,'complete_contour_ground_truth':False,
                    'independently_reviewed':False,'shadow_free_certified':False,
                    'files':{name:sha(folder/name)for name in ['semantic.png','physical-instance-proposals.png','shadow-state.png']}})
    assert sha(source['source_path'])==source['source_sha256']
bottom=(size[1]+49)*4
for j,t in enumerate(['红：可见人物核心；橙：可见车架细部；非完整轮廓。',
                       '蓝：露出背景但影状态未知；黄/紫：遮挡、材料或小物体未知。',
                       '未标出确定投影或无影真值；零确认投影不等于没有阴影。']):
    draw.text((6,bottom+j*29),t,font=font,fill='white')
contact.save(dest/'source-and-semantic-proposals-100pct.png')
dinst.text((6,(size[1]+35)*2+6),'池壁、上沿、亭子壁条、浮雕、凹部、植被、远楼分开。',font=font,fill='white')
dinst.text((6,(size[1]+35)*2+35),'实例颜色仅供复核；物理深度/平面/阴影尚未认证。',font=font,fill='white')
instance_contact.save(dest/'physical-instance-proposals-contact.png')
manifest={'input_contract':before,'annotation_source_sha256':sha(Q/'annotations-source-only.json'),
          'source_review_manifest_sha256':sha(Q/'source-review/frozen-source-review.json'),
          'compiler_source_sha256':sha(Q/'compile_annotations.py'),'frames':records,
          'frozen_before_solver_or_model_comparison':True,'no_new_solver_model_fit_or_predicted_masks_used':True,
          'single_source_review_proposals_not_independent_ground_truth':True,
          'all_annotations_native_ROI_not_full_scene_success':True}
assert before==verify()
(dest/'frozen-annotation-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(json.dumps({'frames':len(records),'anchors':len(annotations['anchors']),'confirmed_cast_shadow_pixels':0,
                  'certified_shadow_free_pixels':0,'annotation_frozen_before_validation':True},indent=2))
