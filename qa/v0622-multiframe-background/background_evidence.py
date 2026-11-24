"""Multi-frame measured proposals; never clean-RGB or visibility certification."""
import cv2
import numpy as np

MIN_VIEWS=3
CLEAR_CODES=6.
GEOMETRY_PX=.5
CYCLE_PX=.3
GRADIENT_COSINE=.92

def linear(rgb):
    a=np.asarray(rgb,np.float32)/255.
    return np.where(a<=.04045,a/12.92,((a+.055)/1.055)**2.4)

def luma(rgb):return rgb @ np.array([.2126,.7152,.0722],np.float32)

def gradient_agreement(current,reference,valid):
    """Features only; no output blur. Reject water without static texture."""
    def fields(im):
        return cv2.Sobel(im,cv2.CV_32F,1,0,ksize=3,scale=1/8),cv2.Sobel(im,cv2.CV_32F,0,1,ksize=3,scale=1/8)
    ax,ay=fields(current);bx,by=fields(reference);ok=valid.astype(np.float32)
    box=lambda x:cv2.boxFilter(x,-1,(11,11),normalize=True,borderType=cv2.BORDER_CONSTANT)
    aa=box((ax*ax+ay*ay)*ok);bb=box((bx*bx+by*by)*ok);ab=box((ax*bx+ay*by)*ok)
    return (box(ok)>=.65)&(aa>=.003**2)&(bb>=.003**2)&(ab/np.maximum(np.sqrt(aa*bb),1e-12)>=GRADIENT_COSINE)

def exposure_stable(current,reference,eligible):
    """Whole-pair veto, not local relighting of evidence or output pixels."""
    if eligible.dtype!=bool or eligible.shape!=current.shape[:2] or current.shape!=reference.shape:raise ValueError('Matching native exposure evidence required')
    values=np.max(np.abs(current.astype(np.int16)-reference.astype(np.int16)),axis=-1)[eligible]
    return bool(len(values)>=1024 and np.median(values)<=CLEAR_CODES)

def classify_stack(current,reference_rgb,valid,foreground,flow_foreground=None,*,exposure_ok):
    """Return static dark, dynamic/unknown and supported attached-shadow proposals.

    Each reference is one different original frame. A low classifier score is
    never treated as clean background. Brightness, chroma and texture evidence
    refer to the actual RGB observations; same-frame duplicates are forbidden by
    the runner. The masks remain review proposals, not sample admission proof.
    """
    if current.dtype!=np.uint8 or reference_rgb.dtype!=np.uint8 or reference_rgb.ndim!=4 or reference_rgb.shape[1:]!=current.shape:
        raise ValueError('Native current and distinct-frame RGB observations required')
    n,h,w,_=reference_rgb.shape
    if n>6 or valid.shape!=(n,h,w) or foreground.shape!=valid.shape or valid.dtype!=bool or foreground.dtype!=bool:
        raise ValueError('Bounded matching observation masks required')
    lin=linear(current);refs=linear(reference_rgb);cy=luma(lin);ry=luma(refs)
    if np.asarray(exposure_ok).shape!=(n,):raise ValueError('Whole-pair measured exposure status required')
    eligible=valid&~foreground&np.asarray(exposure_ok,bool)[:,None,None];texture=np.stack([gradient_agreement(cy,ry[i],eligible[i]) for i in range(n)]) if n else np.empty((0,h,w),bool)
    observed=eligible&texture
    same=np.max(np.abs(reference_rgb.astype(np.int16)-current.astype(np.int16)),axis=-1)<=CLEAR_CODES
    dark_observed=(observed&same).sum(0)>=MIN_VIEWS
    shadow=np.zeros((h,w),bool);clear_count=np.zeros((h,w),np.uint8)
    now_chroma=lin/np.maximum(lin.sum(-1,keepdims=True),1e-6)
    for i in range(n):
        group=(np.max(np.abs(reference_rgb.astype(np.int16)-reference_rgb[i].astype(np.int16)),axis=-1)<=CLEAR_CODES)&observed
        count=group.sum(0);clear_count=np.maximum(clear_count,count.astype(np.uint8))
        gain=cy/np.maximum(ry[i],1e-6)
        chroma=refs[i]/np.maximum(refs[i].sum(-1,keepdims=True),1e-6)
        dark=luma(reference_rgb[i].astype(np.float32))-luma(current.astype(np.float32))>=8.
        chroma_ok=np.max(np.abs(now_chroma-chroma),axis=-1)<=.05
        shadow |= (count>=MIN_VIEWS)&observed[i]&dark&chroma_ok&(gain>=.35)&(gain<=.9)
    moving_count=np.zeros((h,w),np.uint8) if flow_foreground is None else flow_foreground.sum(0).astype(np.uint8)
    # A real moving shadow can recur in three views while three other views
    # expose the ground. Repeated darkness is not proof of static dark material.
    static_dark=dark_observed&~shadow
    return {'shadow':shadow,'static_dark':static_dark,'static_texture_views':observed.sum(0).astype(np.uint8),
            'clear_views':clear_count,'foreground_motion_views':moving_count,'dynamic_or_unknown':observed.sum(0)<MIN_VIEWS}

def completion_only(semantic,old_proposal,evidence,keep=None):
    if semantic.dtype!=bool or semantic.shape!=old_proposal.shape:raise ValueError('Matching subject masks required')
    additions=old_proposal&~semantic
    accepted=additions&(evidence['foreground_motion_views']>=MIN_VIEWS)&~evidence['static_dark']
    result=semantic|accepted
    if keep is not None:result &= ~keep
    return result,{'existing_subject_pixels_subtracted':int((semantic&~result).sum()),
                   'proposed_additions':int(additions.sum()),'accepted_additions':int(accepted.sum()),
                   'requires_review_not_clean_source_proof':True}
