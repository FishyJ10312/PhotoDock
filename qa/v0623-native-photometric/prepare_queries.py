"""Freeze complete body/protection queries and bounded shadow sample before GT."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1];q621=W/'qa/v0621-thin-structures';q622=W/'qa/v0622-multiframe-background'
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Offline preparation')
    if event=='open' and isinstance(args[0],(str,bytes)) and any(x in str(args[0]) for x in ['evaluation-only','training-inputs','soba-annotation-metadata/test.json']):raise RuntimeError('GT cannot select query points')
sys.addaudithook(guard);sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
out=Q/'queries';out.mkdir(exist_ok=False);rows=[]
cases=[('bike-packing',i,'body') for i in [8,9,21,22]]+[('soba-7722331',i,'shadow') for i in [0,10,20]]+[(s,i,'protection') for s,ii in [('scooter-black',[0,12,23]),('blackswan',[0,6,11])] for i in ii]
protection=json.loads((q621/'shadow-protection-before-inference.json').read_text())['rows']
for seq,i,role in cases:
    planroot=q622/'predictions-mixed-cohort'/('structure' if role=='body' else 'shadow')/seq
    inputs=json.loads((planroot/'before-predictions.json').read_text())['inputs'];row=inputs[i];objpath=Path(row['object'])
    obj=np.load(objpath)['masks'].any(0) if objpath.suffix=='.npz' else np.asarray(Image.open(objpath))>0
    if role=='body':p=q622/'predictions-conflict/structure/bike-packing'/f'{i:05d}.png';candidate=np.asarray(Image.open(p))>0;selected=candidate&~obj
    elif role=='shadow':p=q621/'predictions/shadow-fixed/soba-7722331'/f'{i:05d}.png';candidate=np.asarray(Image.open(p))>0;selected=candidate.copy()
    else:
        p=q621/'predictions/shadow-fixed/protection'/f'{seq}-{i:05d}.png';candidate=np.asarray(Image.open(p))>0;reg=next(x for x in protection if x['sequence']==seq and x['frame']==i);region=np.zeros_like(candidate)
        for x0,y0,x1,y1 in reg['protected_boxes']:region[y0:y1,x0:x1]=True
        selected=candidate&region
    flat=np.flatnonzero(selected)
    if role=='shadow' and len(flat)>1024:flat=flat[np.rint(np.linspace(0,len(flat)-1,1024)).astype(int)]
    yy,xx=np.unravel_index(flat,obj.shape);points=np.column_stack([xx,yy]).astype(np.float32);name=f'{seq}-{i:05d}';dest=out/(name+'.npz');np.savez_compressed(dest,points=points,flat_indices=flat,shape=np.array(obj.shape),candidate_full=candidate)
    n=len(inputs);rows.append({'name':name,'sequence':seq,'frame':i,'role':role,'query_count':len(points),'query_path':str(dest),'query_SHA256':sha(dest),'candidate_path':str(p),'candidate_SHA256':sha(p),'target_inputs':row,'all_inputs':inputs,'neighbours':sorted([j for j in range(n) if j!=i],key=lambda j:(abs(i-j),j))[:6],
        'all_body_or_protection_candidates_retained':role!='shadow','positive_shadow_sampling_not_whole_mask':role=='shadow'})
p=Q/'query-plan-frozen.json';assert not p.exists();p.write_text(json.dumps({'rows':rows,'no_GT_queries_or_score_based_reselection':True,'known_regressions_not_blind':True,'all_original_frames_and_complete_scope_preserved':True},indent=2)+'\n');print([(r['name'],r['role'],r['query_count']) for r in rows])
