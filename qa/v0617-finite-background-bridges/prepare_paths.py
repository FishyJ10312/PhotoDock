"""Freeze finite edges, actual visibility cohorts and unchanged material roles."""
from pathlib import Path
import json,sys
Q=Path(__file__).resolve().parent;W=Q.parents[1];PARENT=Q.parent/'v0616-visible-background-surfaces';OBS=Q.parent/'v0615-native-background-context'
sys.path[:0]=[str(Q),str(PARENT),str(Q.parent/'v0614-stable-geometry'),str(Q.parent/'v0613-shared-surfaces'),str(OBS),str(W)]
import cv2
import numpy as np
from verify_inputs import verify,sha
from role_surfaces import point_roles
from photometric_observations import _distance,_inside
cv2.setNumThreads(1);before=verify();dest=Q/'prepared';dest.mkdir(exist_ok=False)
protocol=json.loads((Q/'protocol-before-real.json').read_text())
labels=np.load(PARENT/'roles-converged/labels.npy');components=np.zeros_like(labels)
for role in protocol['target_original_role_ids']:
    count,connected=cv2.connectedComponents((labels==role).astype(np.uint8),8)
    for j in range(1,count):components[connected==j]=role*100+j
np.save(dest/'components.npy',components)
nodes={};node_records=[]
indices=sorted({i for p in protocol['paths'] for i in p})
for i in indices:
    path=OBS/'balanced-observations/full'/f'{i:02d}.npz'
    with np.load(path) as a:nodes[i]={k:a[k] for k in a.files}
    roles=point_roles(labels,nodes[i]['points']);np.save(dest/f'node-{i:02d}-query-roles.npy',roles)
    node_records.append({'source':i,'frozen_native_observation_sha256':sha(path),'reference_features':len(roles),
                         'query_roles_sha256':sha(dest/f'node-{i:02d}-query-roles.npy')})
edge_rows=[]
for reference,source in protocol['unique_directed_edges']:
    p=nodes[reference]['points'];roles=np.load(dest/f'node-{reference:02d}-query-roles.npy')
    visible=_inside(p,_distance(nodes[reference]['visible']))&_inside(p,_distance(nodes[source]['visible']))
    row={'reference':reference,'source':source,
         'known_occluded_or_masked_queries':np.flatnonzero(~visible).tolist(),
         'visible_query_ids_by_original_role':{str(role):np.flatnonzero(visible&(roles==role)).tolist() for role in range(7)}}
    (dest/f'edge-{reference:02d}-{source:02d}-cohort.json').write_text(json.dumps(row,indent=2)+'\n')
    edge_rows.append({'reference':reference,'source':source,'target_cohort_sizes':{str(role):len(row['visible_query_ids_by_original_role'][str(role)]) for role in [1,3]}})
path_rows=[]
p=nodes[23]['points'];roles=np.load(dest/'node-23-query-roles.npy');xy=np.rint(p).astype(int)
point_components=components[xy[:,1],xy[:,0]]
for j,path in enumerate(protocol['paths']):
    all_visible=np.ones(len(p),bool)
    for i in path:all_visible&=_inside(p,_distance(nodes[i]['visible']))
    chosen=np.flatnonzero(all_visible&np.isin(roles,[1,3])&(point_components>0))
    row={'index':j,'path':path,'fixed_reference_query_ids':chosen.tolist(),
         'all_nodes_native_visible_before_any_tracking_error':True,
         'known_visibility_excluded_query_ids':np.flatnonzero(~all_visible&np.isin(roles,[1,3])).tolist(),
         'role_component_counts':{str(c):int((point_components[chosen]==c).sum()) for c in np.unique(point_components[chosen])}}
    (dest/f'path-{j:02d}-cohort.json').write_text(json.dumps(row,indent=2)+'\n');path_rows.append(row)
bindings={'input_contract':before,'protocol_sha256':sha(Q/'protocol-before-real.json'),
          'current_method_sha256':{name:sha(Q/name) for name in ['path_certificate.py','native_path_trace.py']},
          'frozen_parent_method_sha256':{name:sha(PARENT/name) for name in ['photometric_observations.py','role_surfaces.py','background-roles-before-real.json']},
          'unchanged_original_role_labels_sha256':sha(PARENT/'roles-converged/labels.npy'),
          'prepared_arrays':{p.name:sha(p) for p in dest.glob('*.npy')},'nodes':node_records,'edges':edge_rows,'paths':path_rows}
assert before==verify()
(dest/'bindings-before-real.json').write_text(json.dumps(bindings,indent=2)+'\n')
print(json.dumps({'edges':edge_rows,'paths':[{k:v for k,v in r.items() if not k.endswith('_query_ids')} for r in path_rows],'before_real_errors':True},indent=2))
