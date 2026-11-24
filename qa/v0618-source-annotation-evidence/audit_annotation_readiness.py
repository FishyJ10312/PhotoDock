"""Source evidence audit only: no matching, model fitting, residuals or RGB replay."""
from pathlib import Path
import csv,json
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from verify_inputs import verify,sha
Q=Path(__file__).resolve().parent;W=Q.parents[1];PARENT=Q.parent/'v0617-finite-background-bridges';PRIOR=Q.parent/'v0614-stable-geometry'
before=verify();manifest=json.loads((Q/'dataset/frozen-annotation-manifest.json').read_text())
assert manifest['input_contract']==before
assert sha(Q/'annotations-source-only.json')==manifest['annotation_source_sha256']
assert sha(Q/'compile_annotations.py')==manifest['compiler_source_sha256']
ann=json.loads((Q/'annotations-source-only.json').read_text());sources=json.loads((Q/'source-review/frozen-source-review.json').read_text())
protocol=json.loads((Q/'protocol-before-source-review.json').read_text())
x,y,r,b=ann['ROI_xyxy'];dest=Q/'evidence-audit';dest.mkdir(exist_ok=False)
assert len(ann['anchors'])<=protocol['annotation_limits']['maximum_anchor_identities']
assert not ann['confirmed_cast_shadow_polygons'] and not ann['certified_shadow_free_background_polygons']
maps={};frame_rows=[]
for row in manifest['frames']:
    i=row['frame'];folder=Q/'dataset'/f'{i:02d}'
    for name,expected in row['files'].items():assert sha(folder/name)==expected
    source=next(s for s in sources['sources']if s['index']==i);assert sha(source['source_path'])==source['source_sha256']
    semantic=np.array(Image.open(folder/'semantic.png'));instances=np.array(Image.open(folder/'physical-instance-proposals.png'));shadow=np.array(Image.open(folder/'shadow-state.png'))
    assert semantic.shape==instances.shape==shadow.shape==(b-y,r-x)
    assert set(np.unique(semantic))<=set(range(8))
    assert not (semantic==3).any() and not (semantic==5).any() and not (shadow==1).any() and not (shadow==2).any()
    assert sum(row['semantic_counts'].values())==semantic.size
    maps[i]=(semantic,instances,shadow)
    frame_rows.append({'frame':i,'source_sha256':source['source_sha256'],
                       'visible_person_core_proposal_pixels':int((semantic==1).sum()),
                       'visible_stroller_core_proposal_pixels':int((semantic==2).sum()),
                       'exposed_background_shadow_unknown_proposal_pixels':int((semantic==4).sum()),
                       'unlabeled_or_contour_material_unknown_pixels':int(np.isin(semantic,[0,6,7]).sum()),
                       'confirmed_cast_shadow_pixels':0,'certified_shadow_free_pixels':0,
                       'zero_shadow_labels_not_absence_of_shadows':True})
source_by_index={row['index']:row for row in sources['sources']}
with (dest/'anchor-observations.csv').open('w',newline='',encoding='utf-8-sig') as f:
    writer=csv.writer(f);writer.writerow(['anchor_id','physical_instance','frame','native_x','native_y','visibility','identity_confidence','uncertainty_px','planar_handoff_eligible','source_sha256','feature','basis_or_limit'])
    for anchor in ann['anchors']:
        assert anchor['instance']in {p['id']for p in ann['physical_instances']}
        for i in ann['frame_indices']:
            coords=anchor['observations'][str(i)]
            if coords is not None:assert x<=coords[0]<r and y<=coords[1]<b
            visibility=anchor.get('visibility',{}).get(str(i),'visible_candidate'if coords is not None else'occluded_or_unknown')
            writer.writerow([anchor['id'],anchor['instance'],i,''if coords is None else coords[0],''if coords is None else coords[1],visibility,anchor['confidence'],anchor['native_uncertainty_px'],anchor['planar_handoff_eligible'],source_by_index[i]['source_sha256'],anchor['feature'],anchor['reason']])
instance_rows=[]
for instance in ann['physical_instances']:
    iid=instance['id'];anchors=[a for a in ann['anchors']if a['instance']==iid]
    exposed=[i for i,(s,ids,_)in maps.items()if ((s==4)&(ids==iid)).any()]
    unique=[a for a in anchors if a['confidence'].startswith('candidate_')]
    handoffs=[]
    for late in [8,16,23]:
        common=[a for a in unique if a['observations']['0']is not None and a['observations'][str(late)]is not None]
        p=np.array([a['observations']['0']for a in common],float).reshape(-1,2)
        rank=int(np.linalg.matrix_rank(p-p.mean(0)))if len(p)>1 else 0
        handoffs.append({'main':0,'other':late,'nonambiguous_candidate_ids':[a['id']for a in common],
                          'candidate_count':len(common),'native_layout_rank':rank,
                          'all_still_source_only_not_subpixel_truth':True})
    instance_rows.append({'instance':iid,'name':instance['name'],'geometry_basis':instance.get('geometry'),
                          'visibly_exposed_instance_core_proposal_frames':exposed,
                          'three_instance_views_proposed':len(exposed)>=3,
                          'same_physical_pixel_alignment_over_three_views_verified':False,
                          'certified_shadow_free_views':[],
                          'candidate_anchors':[a['id']for a in anchors],
                          'master_handoffs':handoffs,'independently_certified_planar_handoffs':0})
necessary_handoff=any(h['candidate_count']>=6 and h['native_layout_rank']==2 for row in instance_rows for h in row['master_handoffs'])
certified_handoff=any(a['planar_handoff_eligible']for a in ann['anchors'])
three_clean=False
assert not necessary_handoff and not certified_handoff and not three_clean
previous=json.loads((PARENT/'final-audit/result.json').read_text())
for row in previous['all_original_53_scopes']:
    path=PRIOR/'exact-selection'/row['scene']/f"scope-{row['index']:02d}.npy"
    assert sha(path)==row['frozen_scope_SHA256']
assert before==verify()
report={'input_contract_before_after_equal':True,'input_contract':before,
        'frozen_annotation_source_SHA256':manifest['annotation_source_sha256'],
        'frames':frame_rows,'physical_instances':instance_rows,'anchor_identities':len(ann['anchors']),
        'anchors_missing_master0_coordinates':[a['id']for a in ann['anchors']if a['observations']['0']is None],
        'ambiguous_identities_retained':[a['id']for a in ann['anchors']if a['confidence']=='ambiguous'],
        'candidate_coordinate_uncertainty_px':[min(a['native_uncertainty_px']for a in ann['anchors']),max(a['native_uncertainty_px']for a in ann['anchors'])],
        'independent_reviewer_used':False,'single_annotator_proposals_not_independent_ground_truth':True,
        'gate':{'necessary_same_instance_six_candidate_anchors_with_2D_layout':necessary_handoff,
                'reliable_same_surface_handoff_certified':certified_handoff,'three_clearly_exposed_shadow_free_views_certified':three_clean,
                'original_full_discovery_holdout_0_5px_and_cycle_0_3px_gates_not_relaxed':True,
                'joint_solver_allowed':False,'joint_solver_experiments_started':0},
        'no_matching_model_fit_RGB_mask_replay_training_or_original_edits':True,
        'all_53_old_scopes_and_26_protection_windows_retained':True,
        'full_scene_complete_body_or_shadow_quality_not_established':True,
        'basic_beta_not_published_and_complete_removal_goal_not_reduced':True}
(dest/'result.json').write_text(json.dumps(report,indent=2)+'\n')

font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',14)
contact=Image.new('RGB',((r-x)*2,(b-y+36)*2+105),'#191919');d=ImageDraw.Draw(contact)
for j,i in enumerate(ann['frame_indices']):
    source=source_by_index[i];image=Image.open(source['source_path']).convert('RGB').crop((x,y,r,b))
    ox,oy=(j%2)*(r-x),(j//2)*(b-y+36);contact.paste(image,(ox,oy+30));d.text((ox+5,oy+5),f'原帧{i} · 候选锚点，非亚像素真值',font=font,fill='white')
    for anchor in ann['anchors']:
        coords=anchor['observations'][str(i)]
        if coords is None:continue
        px,py=coords[0]-x+ox,coords[1]-y+oy+30;color='#efbd76'if anchor['confidence']=='ambiguous'else'#91c4e0'
        radius=max(2,anchor['native_uncertainty_px']);d.ellipse((px-radius,py-radius,px+radius,py+radius),outline=color,width=1)
        d.text((px+3,py-12),anchor['id'],font=font,fill=color)
foot=(b-y+36)*2
for j,t in enumerate(['12候选身份，4处主图坐标保持空缺；未猜测遮挡后的坐标。',
                      '池壁、亭子壁条、浮雕和远楼分组，不能混用为同一平面。',
                      '坐标视觉不确定度1.5–4px；不代表通过原0.5px几何门。']):
    d.text((6,foot+j*29),t,font=font,fill='white')
contact.save(dest/'anchor-candidates-source-contact.png')
print(json.dumps({'frames':frame_rows,'wall_strip_exposed_frames':next(row['visibly_exposed_instance_core_proposal_frames']for row in instance_rows if row['instance']==3),
                  'anchors':len(ann['anchors']),'gate':report['gate'],'no_new_solver_or_RGB':True},indent=2))
