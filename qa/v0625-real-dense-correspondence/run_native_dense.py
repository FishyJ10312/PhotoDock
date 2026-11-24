"""The QA0624 fixed pretrained model, now on six frozen real public pairs."""
from pathlib import Path
import hashlib,json,resource,sys,time
Q=Path(__file__).resolve().parent
def guard(event,args):
 if event.startswith('socket.'):raise RuntimeError('Offline public RGB inference only')
 if event=='open' and isinstance(args[0],(str,bytes)):
  p=str(args[0])
  if p.startswith((str(Path.home()/'Pictures')+'/','/Volumes/')) or any(s in p for s in ['evaluation-only','.flo5','-independent-observations.npz','-exclusion.npz','measurements.npz']):
   raise RuntimeError('Labels, independent observations, exclusions and private media are not inference inputs')
sys.addaudithook(guard)
import numpy as np,torch,torchvision
from PIL import Image
from torchvision.models.optical_flow import raft_large,Raft_Large_Weights
torch.set_num_threads(1);torch.manual_seed(62401)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
plan_path=Q/'fixed-plan-before-inference.json';plan=json.loads(plan_path.read_text());m=plan['method']
assert sha(m['checkpoint'])==m['checkpoint_SHA256']
assert torchvision.__version__.split('+')[0]=='0.20.1'
device=torch.device('mps' if torch.backends.mps.is_available() else 'cpu')
model=raft_large(weights=None,progress=False);model.load_state_dict(torch.load(m['checkpoint'],map_location='cpu',weights_only=True),strict=True);model.eval().to(device)
transform=Raft_Large_Weights.C_T_V2.transforms();side,core,updates=m['tile_side'],m['core_side'],m['updates']
out=Q/'dense-first';out.mkdir(exist_ok=False);begun=time.monotonic();summary=[];peak_driver=peak_allocated=0
(out/'protocol-before-predictions.json').write_text(json.dumps({'plan_SHA256':sha(plan_path),'method_SHA256':sha(__file__),
 'torch':torch.__version__,'torchvision':torchvision.__version__,'device':str(device),
 'same_QA0624_model_tile_updates_and_preprocessing':True,'no_resizing_masks_or_classical_observations_in_inference':True,
 'no_true_background_or_visibility_certificate_from_flow':True},indent=2)+'\n')
for pair in plan['pairs']:
 dest=out/pair['id'];dest.mkdir();rows=plan['scenes'][pair['scene']]['frames'];images=[]
 for i in [pair['reference'],pair['source']]:
  row=rows[str(i)];assert sha(row['path'])==row['SHA256']
  a=np.array(Image.open(row['path']).convert('RGB'));assert a.shape[:2]==tuple(row['size'][::-1]);images.append(torch.from_numpy(a).permute(2,0,1))
 h,w=images[0].shape[1:];assert images[1].shape==images[0].shape and min(h,w)>=side
 tiles=[]
 for y0 in range(0,h,core):
  for x0 in range(0,w,core):
   y1=min(y0+core,h);x1=min(x0+core,w);py=min(max(y0-128,0),h-side);px=min(max(x0-128,0),w-side)
   assert px<=x0<x1<=px+side and py<=y0<y1<=py+side
   tiles.append((x0,y0,x1,y1,px,py))
 records=[];pairbegun=time.monotonic()
 for direction,ai,bi in [('forward',0,1),('backward',1,0)]:
  flow=np.empty((h,w,2),np.float32);support=np.zeros((h,w),bool);owner=np.full((h,w),65535,np.uint16);coverage=np.zeros((h,w),np.uint8)
  with torch.inference_mode():
   for index,(x0,y0,x1,y1,px,py) in enumerate(tiles):
    a,b=transform(images[ai][:,py:py+side,px:px+side],images[bi][:,py:py+side,px:px+side]);a=a.unsqueeze(0).to(device);b=b.unsqueeze(0).to(device)
    predictions=model(a,b,num_flow_updates=updates);patch=predictions[-1][0].detach().cpu().numpy().transpose(1,2,0)
    if device.type=='mps':
     torch.mps.synchronize();peak_allocated=max(peak_allocated,torch.mps.current_allocated_memory());peak_driver=max(peak_driver,torch.mps.driver_allocated_memory())
     if torch.mps.driver_allocated_memory()>3072*1024**2:raise RuntimeError('Fixed observed driver budget exceeded; retain partial failure')
    if resource.getrusage(resource.RUSAGE_SELF).ru_maxrss>3072*1024**2:raise RuntimeError('Fixed3GiB RSS budget exceeded')
    if time.monotonic()-begun>600:raise RuntimeError('Fixed10minute experiment budget exceeded')
    value=patch[y0-py:y1-py,x0-px:x1-px];assert np.isfinite(value).all();flow[y0:y1,x0:x1]=value
    yy,xx=np.mgrid[y0:y1,x0:x1];ex=xx+value[...,0];ey=yy+value[...,1]
    support[y0:y1,x0:x1]=(ex>=px+(16 if px else 0))&(ex<=px+side-1-(16 if px+side<w else 0))&(ey>=py+(16 if py else 0))&(ey<=py+side-1-(16 if py+side<h else 0))
    owner[y0:y1,x0:x1]=index;coverage[y0:y1,x0:x1]+=1
    del predictions,a,b,patch
    if (index+1)%30==0 or index+1==len(tiles):print(pair['id'],direction,index+1,'/',len(tiles),flush=True)
  assert np.all(coverage==1) and np.isfinite(flow).all()
  p=dest/(direction+'.npz');np.savez_compressed(p,flow=flow,tile_support=support,owner=owner)
  records.append({'direction':direction,'path':str(p.relative_to(Q)),'SHA256':sha(p),'every_native_pixel_once':True})
  del flow,support,owner,coverage
 result={'id':pair['id'],'native_shape':[h,w],'records':records,'seconds':time.monotonic()-pairbegun,
  'both_directions_frozen_before_independent_observation_evaluation':True,'no_final_RGB_or_source_admission':True}
 (dest/'frozen-before-evaluation.json').write_text(json.dumps(result,indent=2)+'\n');summary.append(result)
 print(pair['id'],'DONE',round(result['seconds'],3),flush=True);del images
(out/'all-predictions-frozen-before-evaluation.json').write_text(json.dumps({'pairs':summary,'seconds':time.monotonic()-begun,
 'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,'sampled_peak_MPS_driver_MiB':peak_driver/1048576,
 'sampled_peak_MPS_allocated_MiB':peak_allocated/1048576,'no_model_training_or_runtime_change':True,
 'plan_SHA256':sha(plan_path),'method_SHA256':sha(__file__)},indent=2)+'\n')
print('COMPLETE',len(summary),'fixed real pairs',round(time.monotonic()-begun,3),flush=True)
