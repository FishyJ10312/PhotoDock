"""Bounded local-context geometry; existing model thresholds preserved."""
import math
from numbers import Real, Integral
import numpy as np
from small_people import confirmed_rider_boxes

MAX_PERSON_CONTEXTS=8
MAX_CYCLE_RECHECKS=4
MAX_CYCLE_PROPOSALS=16
MAX_CYCLE_CENTRE_SHIFT=.12


def valid_box(value,height,width):
    if not isinstance(height,Integral) or isinstance(height,(bool,np.bool_)) or height<=0:return None
    if not isinstance(width,Integral) or isinstance(width,(bool,np.bool_)) or width<=0:return None
    if not isinstance(value,(list,tuple,np.ndarray)):return None
    if isinstance(value,np.ndarray) and value.ndim!=1:return None
    if len(value)!=5:return None
    if any(not isinstance(v,Real) or isinstance(v,(bool,np.bool_)) for v in value):return None
    try:clean=tuple(map(float,value))
    except (ValueError,OverflowError,TypeError):return None
    if not all(math.isfinite(v) for v in clean):return None
    x,y,bw,bh,score=clean
    if x<0 or y<0 or bw<=0 or bh<=0 or x+bw>width or y+bh>height or not 0<=score<=1:return None
    return x,y,bw,bh,score


def valid_crop(crop,height,width):
    if not isinstance(height,Integral) or isinstance(height,(bool,np.bool_)) or height<=0:return False
    if not isinstance(width,Integral) or isinstance(width,(bool,np.bool_)) or width<=0:return False
    if not isinstance(crop,(list,tuple)) or len(crop)!=4:return False
    if any(not isinstance(v,Integral) or isinstance(v,(bool,np.bool_)) for v in crop):return False
    x0,y0,x1,y1=crop
    return 0<=x0<x1<=width and 0<=y0<y1<=height


def body_coverage(refined,box,crop,height,width):
    clean=valid_box(box,height,width)
    if clean is None or not valid_crop(crop,height,width):return None
    x,y,bw,bh,_=clean;x0,y0,x1,y1=crop
    if not isinstance(refined,np.ndarray) or refined.dtype!=bool or refined.shape!=(y1-y0,x1-x0):return None
    # A clipped fragment cannot establish full detector-body coverage.
    if x<x0 or y<y0 or x+bw>x1 or y+bh>y1:return None
    a,b=max(0,int(x)-x0),max(0,int(y)-y0)
    c,d=min(x1-x0,int(x+bw+1)-x0),min(y1-y0,int(y+bh+1)-y0)
    if c<=a or d<=b:return None
    return float(refined[b:d,a:c].mean())


def person_context_crop(box,refined,crop,height,width):
    clean=valid_box(box,height,width)
    if clean is None:return None
    x,y,bw,bh,score=clean
    coverage=body_coverage(refined,clean,crop,height,width)
    if bh>100 or score<.3 or coverage is None or coverage>=.85:return None
    side=max(320.,bh*2.2,bw*2.2);cx,cy=x+bw/2,y+bh/2
    widened=(max(0,int(cx-side*.65)),max(0,int(cy-side/2)),min(width,int(cx+side*.65)),min(height,int(cy+side/2)))
    return widened if valid_crop(widened,height,width) and widened!=tuple(crop) else None


def has_rider_geometry(person_core,box,*,temporary_weak_score=False):
    if not isinstance(person_core,np.ndarray) or person_core.dtype!=bool or person_core.ndim!=2:return False
    clean=valid_box(box,*person_core.shape)
    if clean is None:return False
    x,y,bw,bh,score=clean
    if bw<16 or bh<16 or bw*bh>person_core.size*.35:return False
    # .6 here exercises only the existing human geometry on a temporary copy;
    # the original weak proposal keeps its actual score and cannot remove a car.
    return bool(confirmed_rider_boxes(person_core,[list(clean[:4])+[.6 if temporary_weak_score else score]]))


def weak_cycle_proposal(person_core,box):
    clean=valid_box(box,*person_core.shape) if isinstance(person_core,np.ndarray) and person_core.ndim==2 else None
    return bool(clean is not None and .5<=clean[4]<.6 and has_rider_geometry(person_core,clean,temporary_weak_score=True))


def box_iou(first,second,height,width):
    a,b=valid_box(first,height,width),valid_box(second,height,width)
    if a is None or b is None:return 0.
    ax,ay,aw,ah,_=a;bx,by,bw,bh,_=b
    intersection=max(0.,min(ax+aw,bx+bw)-max(ax,bx))*max(0.,min(ay+ah,by+bh)-max(ay,by))
    union=aw*ah+bw*bh-intersection
    return intersection/union if union>0 else 0.


def best_cycle_match(local_boxes,crop,proposal,person_core):
    if not isinstance(person_core,np.ndarray) or person_core.dtype!=bool or person_core.ndim!=2:return None
    height,width=person_core.shape
    original=valid_box(proposal,height,width)
    if not valid_crop(crop,height,width) or original is None:return None
    if not isinstance(local_boxes,(list,tuple,np.ndarray)):return None
    if isinstance(local_boxes,np.ndarray) and local_boxes.ndim!=2:return None
    x0,y0,x1,y1=crop;selected=None
    # Decoder results are confidence ordered; use the same candidate cap as
    # the existing rider confirmation, including rejected local proposals.
    for box in local_boxes[:MAX_CYCLE_PROPOSALS]:
        clean=valid_box(box,y1-y0,x1-x0)
        if clean is None or clean[4]<.6:continue
        x,y,bw,bh,score=clean
        if (x0>0 and x<1) or (y0>0 and y<1) or (x1<width and x+bw>x1-x0-1) or (y1<height and y+bh>y1-y0-1):continue
        mapped=[x+x0,y+y0,bw,bh,score]
        # High overlap alone can swap a rider proposal for an adjacent parked
        # vehicle. Retain the original parking guard's centre-distance scale.
        shift_x=abs(mapped[0]-original[0]+(bw-original[2])/2)
        shift_y=abs(mapped[1]-original[1]+(bh-original[3])/2)
        if shift_x>original[2]*MAX_CYCLE_CENTRE_SHIFT or shift_y>original[3]*MAX_CYCLE_CENTRE_SHIFT:continue
        if box_iou(mapped,proposal,height,width)<.5 or not has_rider_geometry(person_core,mapped):continue
        if selected is None or score>selected[4]:selected=mapped
    return selected
