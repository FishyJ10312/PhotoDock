"""Controlled native images: two depth motions, no empty frame, flat target."""
import cv2,numpy as np
from shared_surfaces import observe,measurements,fit_fields,support_at,warp_source,colour_mean

def to_linear(rgb):
    v=np.asarray(rgb,np.float32)/255
    return np.where(v<=.04045,v/12.92,((v+.055)/1.055)**2.4)

def fixture(seed=613):
    rng=np.random.default_rng(seed);h,w=320,512
    bg=rng.integers(35,210,(h,w,3),dtype=np.uint8)
    # Add unique moderate-scale native landmarks to the same observed surface.
    for i in range(90):
        x,y=rng.integers(15,w-15),rng.integers(15,h-15)
        cv2.circle(bg,(int(x),int(y)),int(rng.integers(3,8)),tuple(int(v) for v in rng.integers(30,220,3)),-1)
    bg[90:205,80:190]=80
    positions=[(100,115,165,180),(330,45,385,105),(350,220,405,280),(25,245,75,290)]
    frames=[];masks=[];unknown=[]
    for i,(x,y,r,b) in enumerate(positions):
        left=cv2.warpAffine(bg,np.float32([[1,0,-i],[0,1,0]]),(w,h),flags=cv2.INTER_NEAREST)
        right=cv2.warpAffine(bg,np.float32([[1,0,i],[0,1,0]]),(w,h),flags=cv2.INTER_NEAREST)
        image=left;image[:,w//2:]=right[:,w//2:]
        fg=np.zeros((h,w),bool);fg[y:b,x:r]=True;image[fg]=[210,45,35]
        shadow=np.zeros((h,w),bool);shadow[260:300,110:150]=True;image[shadow]=(image[shadow].astype(float)*.6).astype(np.uint8)
        frames.append(image);masks.append(fg);unknown.append(shadow)
    return np.stack(frames),np.stack(masks),np.stack(unknown),masks[0],to_linear(bg)

def run(seed=613):
    rgb,fg,unknown,domain,truth=fixture(seed);visible=~fg&~unknown
    ref=observe(rgb[0],visible[0],unknown[0]);reports=[];raw=[to_linear(im) for im in rgb]
    sampled=np.zeros((4,*truth.shape),np.float32);allowed=np.zeros(fg.shape,bool);dy,dx=np.where(domain);points=np.column_stack((dx,dy)).astype(np.float32)
    for i in range(1,4):
        obs=observe(rgb[i],visible[i],unknown[i]);m,match=measurements(ref,obs);fields=fit_fields(m,domain.shape);labels=support_at(fields,points)
        for j,model in enumerate(fields.get('models',[])):
            use=labels==j
            if not model['accepted'] or not use.any():continue
            out,mask,keep,valid,matrix=warp_source(raw[i],fg[i]|unknown[i],np.zeros_like(domain),np.eye(3),np.asarray(model['matrix']),domain.shape)
            yy,xx=dy[use],dx[use];sampled[i,yy,xx]=out[yy,xx];allowed[i,yy,xx]=valid[yy,xx]&~mask[yy,xx]
        reports.append({'index':i,'anchors':obs['retained'],'match':match,'fields':fields,'supported_target':int((labels>=0).sum()),'target_pixels':int(domain.sum())})
    baseline=np.stack(raw).mean(0,dtype=np.float32);result=colour_mean(sampled,allowed,domain,baseline)
    return result,reports,domain,truth,baseline,allowed,rgb,fg
