"""Bounded multi-scale person boxes and local refinement helpers.

YOLOX decoding follows OpenCV Zoo (Apache-2.0); person and rider-cycle classes are used.
Network execution lives in person_worker, never in the FTP process.
"""
import cv2
import numpy as np

DETECTOR_SHA256='c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063'

def detector_tensor(rgb):
    h,w=rgb.shape[:2];scale=min(640/w,640/h)
    sw,sh=max(1,int(w*scale)),max(1,int(h*scale))
    padded=np.full((640,640,3),114,np.float32)
    padded[:sh,:sw]=cv2.resize(rgb,(sw,sh),interpolation=cv2.INTER_LINEAR)
    return padded.transpose(2,0,1)[None].copy(),scale

def decode_boxes(raw,scale,classes=(0,)):
    if raw.shape!=(1,8400,85) or not np.isfinite(raw).all():
        raise ValueError('小人物检测输出无效，本次未生成成片')
    a=raw[0];labels=a[:,5:].argmax(1)
    score=a[:,4]*a[np.arange(len(a)),5+labels];keep=(score>=.3)&np.isin(labels,classes)
    grids=[];strides=[]
    for stride in (8,16,32):
        yy,xx=np.mgrid[:640//stride,:640//stride]
        grids.append(np.stack((xx,yy),-1).reshape(-1,2));strides.extend([stride]*xx.size)
    g=np.concatenate(grids)[keep];s=np.asarray(strides,np.float32)[keep,None];a=a[keep];score=score[keep]
    if not len(a):return []
    center=(a[:,:2]+g)*s;size=np.exp(np.clip(a[:,2:4],-20,20))*s
    boxes=np.column_stack((center-size/2,size))/scale
    indices=cv2.dnn.NMSBoxes(boxes.tolist(),score.tolist(),.3,.45)
    return [boxes[int(i)].tolist()+[float(score[int(i)])] for i in indices]

def detail_windows(h,w):
    th,tw=round(h*.42),round(w*.42)
    for y in np.linspace(0,h-th,3).round().astype(int):
        for x in np.linspace(0,w-tw,3).round().astype(int):
            yield int(x),int(y),int(x+tw),int(y+th)

def merge_small_boxes(boxes,h,w):
    eligible=[]
    for x,y,bw,bh,score in boxes:
        if not (8<=bh<=max(h,w)*.12 and 3<=bw<=max(h,w)*.12):continue
        if x+bw<=0 or y+bh<=0 or x>=w or y>=h:continue
        eligible.append([x,y,bw,bh,score])
    if not eligible:return [],0
    indices=cv2.dnn.NMSBoxes([b[:4] for b in eligible],[b[4] for b in eligible],.3,.45)
    selected=[eligible[int(i)] for i in indices]
    # Explicit bound on CPU time in very dense crowds; reported in recipe.
    return selected[:48],max(0,len(selected)-48)

def refinement_crop(box,h,w):
    x,y,bw,bh,_=box;side=max(160.,bh*2.2,bw*2.2);cx,cy=x+bw/2,y+bh/2
    return max(0,int(cx-side*.65)),max(0,int(cy-side/2)),min(w,int(cx+side*.65)),min(h,int(cy+side/2))

def refinement_mask(prob,box,crop):
    x,y,bw,bh,_=box;x0,y0,x1,y1=crop;gate=np.zeros(prob.shape,np.uint8)
    a,b=max(0,int(x-bw*.12)-x0),max(0,int(y-bh*.08)-y0)
    c,d=min(x1-x0,int(x+bw*1.12)-x0),min(y1-y0,int(y+bh*1.08)-y0)
    gate[b:d,a:c]=1
    candidate=(prob>.2).astype(np.uint8)*gate
    # At tiny scales segmentation often drops legs/coat hems. When the detector
    # and local semantic mask agree, exclude the compact body box as a whole.
    # This selects other REAL samples; it never fills or generates background.
    bx0,by0=max(0,int(x)-x0),max(0,int(y)-y0)
    bx1,by1=min(x1-x0,int(x+bw+1)-x0),min(y1-y0,int(y+bh+1)-y0)
    core=candidate[by0:by1,bx0:bx1]
    confirmed = (bh<=160 and box[4]>=.4 and core.size and core.mean()>=.15)
    # Medium distant bodies need stronger two-model agreement. Whole-image
    # segmentation can miss shoes even when a confident detector sees the body.
    confirmed |= bool(160<bh<=240 and box[4]>=.6 and core.size and core.mean()>=.25)
    if confirmed:
        candidate[by0:by1,bx0:bx1]=1
    radius=max(2,min(12,round(bh*.03)))
    return cv2.dilate(candidate,np.ones((2*radius+1,2*radius+1),np.uint8)).astype(bool)

def scale_aware_base_mask(prob,boxes):
    """Shrink only margins of detector-confirmed small semantic components.

A 32px whole-image margin can cover a small person's vacated background in
EVERY frame. Keep the old margin for unconfirmed/large/merged components.
    """
    h,w=prob.shape;global_radius=max(2,round(max(h,w)*.008));binary=(prob>.2).astype(np.uint8)
    if not boxes:return cv2.dilate(binary,np.ones((2*global_radius+1,2*global_radius+1),np.uint8)).astype(bool)
    _,labels,stats,_=cv2.connectedComponentsWithStats(binary,8)
    selected={}
    for x,y,bw,bh,score in boxes:
        x0,y0=max(0,int(x)),max(0,int(y));x1,y1=min(w,int(x+bw+1)),min(h,int(y+bh+1))
        for label in np.unique(labels[y0:y1,x0:x1]):
            if label==0:continue
            sx,sy,sw,sh,area=stats[label]
            if sw<=bw*2.5 and sh<=bh*2.5 and max(sw,sh)<=max(h,w)*.12:
                selected[int(label)]=max(selected.get(int(label),2),max(2,min(12,round(max(sh,bh)*.03))))
    if not selected:return cv2.dilate(binary,np.ones((2*global_radius+1,2*global_radius+1),np.uint8)).astype(bool)
    small=np.isin(labels,list(selected));regular=(binary.astype(bool)&~small).astype(np.uint8)
    mask=cv2.dilate(regular,np.ones((2*global_radius+1,2*global_radius+1),np.uint8)).astype(bool)
    for label,radius in selected.items():
        x,y,sw,sh,_=stats[label];x0,y0=max(0,x-radius),max(0,y-radius);x1,y1=min(w,x+sw+radius),min(h,y+sh+radius)
        local=(labels[y0:y1,x0:x1]==label).astype(np.uint8)
        mask[y0:y1,x0:x1]|=cv2.dilate(local,np.ones((2*radius+1,2*radius+1),np.uint8)).astype(bool)
    return mask


def confirmed_rider_boxes(person_core,boxes):
    """Exclude a detected cycle only with strong human evidence above its centre.

    This is bounded semantic/geometry agreement, not a rider relationship model.
    Cars, vehicles without a person, weak/huge boxes are not eligible. The compact
    cycle rectangle also excludes wheel holes; other frames supply real pixels.
    """
    if person_core.ndim!=2 or person_core.dtype!=bool:raise ValueError("rider confirmation needs a strong person mask")
    h,w=person_core.shape;accepted=[]
    for x,y,bw,bh,score in boxes[:16]:
        if score<.6 or bw<16 or bh<16 or bw*bh>h*w*.35:continue
        x0,y0=max(0,int(x)),max(0,int(y));x1,y1=min(w,int(np.ceil(x+bw))),min(h,int(np.ceil(y+bh)))
        if x1<=x0 or y1<=y0:continue
        # A cyclist's torso can extend above a bicycle-only detection. Search
        # narrowly above the box, but do not accept a bystander beside it.
        sx0,sx1=max(0,int(x+bw*.15)),min(w,int(x+bw*.85))
        sy0,sy1=max(0,int(y-bh*.5)),min(h,int(y+bh*.5))
        strong=person_core[sy0:sy1,sx0:sx1].astype(np.uint8)
        if not strong.size:continue
        count,_,stats,_=cv2.connectedComponentsWithStats(strong,8)
        confirmed=False
        for cx,cy,cw,ch,area in stats[1:]:
            if area>=max(16,bw*bh*.025) and cw>=bw*.08 and ch>=bh*.15:
                confirmed=True;break
        if not confirmed:continue
        accepted.append([x,y,bw,bh,score])
    return accepted


def rider_vehicle_mask(person_core,boxes):
    h,w=person_core.shape;mask=np.zeros((h,w),bool)
    accepted=confirmed_rider_boxes(person_core,boxes)
    for x,y,bw,bh,score in accepted:
        x0,y0=max(0,int(x)),max(0,int(y));x1,y1=min(w,int(np.ceil(x+bw))),min(h,int(np.ceil(y+bh)))
        radius=max(2,min(12,round(bh*.02)))
        mask[max(0,y0-radius):min(h,y1+radius),max(0,x0-radius):min(w,x1+radius)]=True
    return mask,len(accepted)


def rider_refinement_crop(box,h,w):
    x,y,bw,bh,_=box
    return max(0,int(x-bw*.2)),max(0,int(y-bh)),min(w,int(np.ceil(x+bw*1.2))),min(h,int(np.ceil(y+bh*1.05)))
