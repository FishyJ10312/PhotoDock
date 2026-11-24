"""A new dense-feature correspondence candidate; native resolution, no RGB edit."""
from pathlib import Path
import sys,json,hashlib,time,resource
Q=Path(__file__).resolve().parent
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Offline fixed-checkpoint inference')
    if event=='open' and isinstance(args[0],(str,bytes)):
        p=str(args[0])
        if 'evaluation-only' in p or p.endswith('.flo5') or p.startswith(str(Path.home()/'Pictures')+'/') or p.startswith('/Volumes/'):
            raise RuntimeError('GT and private original media are forbidden inference inputs')
sys.addaudithook(guard)
import numpy as np,torch,torchvision
from PIL import Image
from torchvision.models.optical_flow import raft_large,Raft_Large_Weights
torch.set_num_threads(1);torch.manual_seed(62401)
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
out=Q/'dense-flow-first';out.mkdir(exist_ok=False)
header=json.loads((Q/'sample-header-before-predictions.json').read_text());frames=[]
for row in header['images']:
    p=Q/row['path'];assert sha(p)==row['SHA256'];a=np.array(Image.open(p).convert('RGB'));assert a.shape[:2]==tuple(row['size'][::-1]);frames.append(torch.from_numpy(a).permute(2,0,1))
h,w=frames[0].shape[1:];assert frames[1].shape==frames[0].shape and min(h,w)>=512
weights=Q/'weights/raft_large_C_T_V2-1bb1363a.pth';download=json.loads((Q/'weight-download.json').read_text());assert sha(weights)==download['SHA256']
device=torch.device('mps' if torch.backends.mps.is_available() else 'cpu')
model=raft_large(weights=None,progress=False);model.load_state_dict(torch.load(weights,map_location='cpu',weights_only=True),strict=True);model.eval().to(device)
transform=Raft_Large_Weights.C_T_V2.transforms();side,core,updates=512,256,12
tiles=[]
for y0 in range(0,h,core):
    for x0 in range(0,w,core):
        y1=min(h,y0+core);x1=min(w,x0+core);py=min(max(y0-128,0),h-side);px=min(max(x0-128,0),w-side)
        assert px<=x0<x1<=px+side and py<=y0<y1<=py+side
        tiles.append({'core':[x0,y0,x1,y1],'input':[px,py,px+side,py+side]})
protocol={'checkpoint':'Raft_Large_Weights.C_T_V2','checkpoint_SHA256':download['SHA256'],'torch':torch.__version__,'torchvision':torchvision.__version__,
    'training_source':'official Chairs+Things only metadata','device':str(device),'input_shape':[h,w],'native_no_resize':True,'rgb_channels':'PIL RGB','preprocessing':'official C_T_V2 transform only',
    'tile_side':side,'core_side':core,'updates':updates,'tiles':tiles,'no_flow_blending_or_RGB_warp_export':True,'max_driver_or_RSS_MiB':3072,
    'no_GT_values_or_private_input_or_training':True,'comparison_crop':[w//2-256,h//2-160,w//2+256,h//2+160]}
(out/'protocol-before-predictions.json').write_text(json.dumps(protocol,indent=2)+'\n')
start=time.monotonic();records=[];peak_allocated=0;peak_driver=0
for direction,aidx,bidx in [('forward',0,1),('backward',1,0)]:
    flow=np.zeros((h,w,2),np.float32);support=np.zeros((h,w),bool);owner=np.full((h,w),65535,np.uint16);coverage=np.zeros((h,w),np.uint8)
    begun=time.monotonic();tile_times=[]
    with torch.inference_mode():
        for index,tile in enumerate(tiles):
            t0=time.monotonic();x0,y0,x1,y1=tile['core'];px,py,p1x,p1y=tile['input']
            a,b=transform(frames[aidx][:,py:p1y,px:p1x],frames[bidx][:,py:p1y,px:p1x]);a=a.unsqueeze(0).to(device);b=b.unsqueeze(0).to(device)
            predictions=model(a,b,num_flow_updates=updates);patch=predictions[-1][0].detach().cpu().numpy().transpose(1,2,0)
            if device.type=='mps':
                torch.mps.synchronize();peak_allocated=max(peak_allocated,torch.mps.current_allocated_memory());peak_driver=max(peak_driver,torch.mps.driver_allocated_memory())
                if torch.mps.driver_allocated_memory()>3072*1024**2:raise RuntimeError('MPS driver exceeded fixed3GiB budget; partial result not a completed prediction')
            if resource.getrusage(resource.RUSAGE_SELF).ru_maxrss>3072*1024**2:raise RuntimeError('CPU RSS exceeded fixed3GiB budget')
            value=patch[y0-py:y1-py,x0-px:x1-px];assert np.isfinite(value).all();flow[y0:y1,x0:x1]=value
            yy,xx=np.mgrid[y0:y1,x0:x1];ex=xx+value[...,0];ey=yy+value[...,1]
            support[y0:y1,x0:x1]=(ex>=px+(16 if px else 0))&(ex<=p1x-1-(16 if p1x<w else 0))&(ey>=py+(16 if py else 0))&(ey<=p1y-1-(16 if p1y<h else 0))
            owner[y0:y1,x0:x1]=index;coverage[y0:y1,x0:x1]+=1
            tile_times.append(time.monotonic()-t0);print(direction,index+1,'/',len(tiles),'seconds',round(tile_times[-1],3),flush=True)
            del predictions,a,b,patch
    assert np.all(coverage==1) and np.isfinite(flow).all();p=out/(direction+'.npz');np.savez_compressed(p,flow=flow,tile_support=support,owner=owner)
    records.append({'direction':direction,'path':p.name,'SHA256':sha(p),'seconds':time.monotonic()-begun,'tile_seconds':tile_times,'all_native_pixels_written_once':True,'no_interpolation_of_motion_boundaries':True})
(out/'frozen-predictions-before-GT.json').write_text(json.dumps({'records':records,'seconds':time.monotonic()-start,'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,
    'peak_MPS_allocated_MiB':peak_allocated/1048576,'peak_MPS_driver_MiB':peak_driver/1048576,'source_SHA256':sha(Path(__file__)),
    'all_two_directions_frozen_before_flow_values_decoded':True,'pretrained_inference_not_model_training':True,'no_product_update':True},indent=2)+'\n')
