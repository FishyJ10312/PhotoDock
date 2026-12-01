"""Freeze source-content labels and complete query cohorts before real errors."""
from pathlib import Path
import argparse, hashlib, json, sys
Q = Path(__file__).resolve().parent; W = Q.parents[1]; PARENT = Q.parent / 'v0615-native-background-context'
sys.path[:0] = [str(Q), str(Q.parent / 'v0614-stable-geometry'), str(Q.parent / 'v0613-shared-surfaces'), str(PARENT), str(W)]
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from verify_parent import verify
from role_surfaces import rasterize_roles, point_roles
from photometric_observations import _distance, _inside
cv2.setNumThreads(1)
parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path);args=parser.parse_args()
inputs = verify(); dest = args.output.resolve() if args.output else Q / 'roles'
assert dest.is_relative_to(Q);dest.mkdir(exist_ok=False)
definition = json.loads((Q / 'background-roles-before-real.json').read_text())
labels = rasterize_roles(definition, (1080, 1920)); np.save(dest / 'labels.npy', labels)
protocol = json.loads((Q / 'protocol-before-controls.json').read_text())
points = {}; observations = {}
for i in [0, 22, 23]:
    with np.load(PARENT / 'balanced-observations/full' / f'{i:02d}.npz') as a:
        observations[i] = {k: a[k] for k in a.files}
    points[i] = observations[i]['points']
rows = []
for reference in [0, 23]:
    roles = point_roles(labels, points[reference]); np.save(dest / f'ref-{reference:02d}-query-roles.npy', roles)
    for r, source in protocol['fixed_first_real_pairs']:
        if r != reference:
            continue
        visible = _inside(points[reference], _distance(observations[reference]['visible'])) & _inside(points[reference], _distance(observations[source]['visible']))
        cohort = {str(role['id']): np.flatnonzero((roles == role['id']) & visible).tolist() for role in definition['roles']}
        record = {'reference': reference, 'source': source, 'before_photometric_or_geometry_error_acceptance': True,
                  'independently_observable_query_ids_by_content_role': cohort,
                  'known_occluded_or_masked_queries': np.flatnonzero(~visible).tolist(),
                  'unlabeled_or_boundary_query_ids': np.flatnonzero(roles == 0).tolist()}
        (dest / f'ref-{reference:02d}-source-{source:02d}-cohort.json').write_text(json.dumps(record, indent=2) + '\n')
        rows.append({**{k:v for k,v in record.items() if k not in ['independently_observable_query_ids_by_content_role','known_occluded_or_masked_queries','unlabeled_or_boundary_query_ids']},
                     'cohort_sizes': {k:len(v) for k,v in cohort.items()}, 'known_occluded_or_masked_queries': int((~visible).sum())})
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
bindings = {'input_contract': inputs, 'method_sources_before_real_acceptance': {name:sha(Q/name) for name in ['photometric_observations.py','role_surfaces.py','background-roles-before-real.json','protocol-before-controls.json']},
            'prepared_arrays': {p.name:sha(p) for p in dest.glob('*.npy')},
            'all_prior_inputs_remain_known_development_not_blind': True,
            'role_polygons_manually_declared_from_source_content_not_error_labels_or_full_truth': True,
            'pairs': rows}
(dest / 'method-and-roles-before-real.json').write_text(json.dumps(bindings, indent=2) + '\n')
image = Image.open(W / 'qa/public-v0471/source-b/frames/23.png').convert('RGB')
colors = {1:(103,163,215), 2:(184,147,110), 3:(179,157,194), 4:(87,192,192), 5:(202,184,121), 6:(140,170,220)}
rgb = np.array(image); painted = rgb.copy()
for role, color in colors.items():
    mask = labels == role; painted[mask] = np.rint(rgb[mask] * .65 + np.array(color) * .35).astype(np.uint8)
top = Image.fromarray(painted).resize((960,540))
canvas = Image.new('RGB',(960,662),'#191919');canvas.paste(top,(0,0));d=ImageDraw.Draw(canvas)
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',16)
legend=['源图内容区划，先冻结再测误差；人工观察角色，不是清人/无影真值。',
        '蓝：亭子/建筑　褐：铺地　紫：树木亮楼（不预设静止）　黄：石池沿',
        '青：原背景流水，不参与刚性几何认证，绝不作为清除前景。',
        '原主图0/原画笔/原选片/原矩阵不变；此图仅50%展示内容区划。']
for j,t in enumerate(legend):d.text((8,548+j*27),t,font=font,fill='white')
canvas.save(dest/'source-content-roles.png')
assert inputs == verify()
print(json.dumps({'pairs':rows,'prior_input_identity_verified':True},indent=2))
