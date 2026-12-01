"""Conservative parked-cycle guard; bounded temporary thumbnails, no training."""
import cv2
import numpy as np
from small_people import confirmed_rider_boxes


def rectangle_union_area(rectangles):
    """Exact union of <=16 axis-aligned rectangles, without a full-size mask."""
    xs=sorted({v for x0,y0,x1,y1 in rectangles for v in (x0,x1)})
    total=0.
    for left,right in zip(xs,xs[1:]):
        spans=sorted((y0,y1) for x0,y0,x1,y1 in rectangles if x0<right and x1>left)
        bottom=top=None;length=0.
        for y0,y1 in spans:
            if top is None:bottom,top=y0,y1
            elif y0<=top:top=max(top,y1)
            else:length+=top-bottom;bottom,top=y0,y1
        if top is not None:length+=top-bottom
        total+=(right-left)*length
    return total


class ParkedCycleGuard:
    def __init__(self):
        self.anchors=None;self.blocked=0
        self.reference=None;self.reference_excluded=None;self.original_shape=None
        self.appearance_checks=0;self.merged_blocked=0
        self.single_checks=0;self.single_geometry_releases=0;self.single_unknown=0

    def _remember(self,rgb,excluded):
        h,w=rgb.shape[:2];scale=min(1.,1280/max(h,w));size=(max(1,round(w*scale)),max(1,round(h*scale)))
        self.reference=cv2.resize(rgb,size,interpolation=cv2.INTER_AREA)
        self.reference_excluded=cv2.resize(excluded.astype(np.float32),size,interpolation=cv2.INTER_AREA)>0
        self.original_shape=(h,w)

    def _multiple_anchors(self,lo,hi):
        area=float(np.prod(hi-lo))
        if area<=0:return False
        pieces=[]
        for ax,ay,aw,ah in self.anchors:
            p=np.maximum(lo,[ax,ay]);q=np.minimum(hi,[ax+aw,ay+ah])
            if np.all(q>p):pieces.append((p[0],p[1],q[0],q[1]))
        total=rectangle_union_area(pieces)
        # Two distinct footprints must each contribute visible candidate area.
        # Nested/duplicate detections must not impersonate multiple parked bikes.
        distinct=sum(total-rectangle_union_area(pieces[:i]+pieces[i+1:])>=area*.08 for i in range(len(pieces)))
        return distinct>=2 and total>=area*.70

    def _aligned_appearance(self,rgb,excluded,mat):
        if self.reference is None or rgb is None or excluded is None:return None
        if rgb.shape[:2]!=self.original_shape:return None
        h,w=self.original_shape;sh,sw=self.reference.shape[:2]
        current=cv2.resize(rgb,(sw,sh),interpolation=cv2.INTER_AREA)
        masked=cv2.resize(excluded.astype(np.float32),(sw,sh),interpolation=cv2.INTER_AREA)>0
        if mat.shape==(2,3):
            # Preserve the existing affine appearance decision bit for bit.
            scale=np.diag([sw/w,sh/h,1.]);full=np.vstack([mat,[0.,0.,1.]])
            reduced=(scale@full@np.linalg.inv(scale))[:2]
            current=cv2.warpAffine(current,reduced,(sw,sh),flags=cv2.INTER_LINEAR)
            masked=cv2.warpAffine(masked.astype(np.uint8),reduced,(sw,sh),flags=cv2.INTER_NEAREST)>0
            valid=cv2.warpAffine(np.ones((sh,sw),np.uint8),reduced,(sw,sh),flags=cv2.INTER_NEAREST)>0
        else:
            from alignment_geometry import warp_frame
            sx,sy=sw/w,sh/h
            resize=np.array([[sx,0,(sx-1)/2],[0,sy,(sy-1)/2],[0,0,1]])
            reduced=resize@mat@np.linalg.inv(resize)
            current=warp_frame(current,reduced,(sw,sh),flags=cv2.INTER_LINEAR)
            masked=warp_frame(masked.astype(np.float32),reduced,(sw,sh),flags=cv2.INTER_LINEAR)>0
            valid=warp_frame(np.ones((sh,sw),np.float32),reduced,(sw,sh),flags=cv2.INTER_LINEAR)>.999
        common=valid&~masked&~self.reference_excluded
        common=cv2.erode(common.astype(np.uint8),np.ones((3,3),np.uint8)).astype(bool)
        return current,common

    def _appearance_matches(self,lo,hi,aligned):
        if aligned is None:return False
        self.appearance_checks+=1
        current,common=aligned;h,w=self.original_shape;sh,sw=common.shape
        x0,y0=np.maximum(0,np.floor(lo*[sw/w,sh/h]).astype(int));x1,y1=np.minimum([sw,sh],np.ceil(hi*[sw/w,sh/h]).astype(int))
        if x1<=x0 or y1<=y0:return False
        visible=common[y0:y1,x0:x1]
        if visible.sum()<256 or visible.mean()<.30:return False
        delta=current[y0:y1,x0:x1].astype(np.float32)-self.reference[y0:y1,x0:x1].astype(np.float32)
        offset=np.median(delta[visible],axis=0)
        # Small exposure drift is allowed. Large/structured colour changes are
        # evidence against a stationary footprint, so retain normal removal.
        if np.max(np.abs(offset))>12:return False
        error=np.max(np.abs(delta-offset),axis=2)[visible]
        return bool(np.quantile(error,.90)<=16 and np.mean(error>24)<=.01)

    def _single_appearance_state(self,lo,hi,aligned):
        """Positive structure evidence can revoke a geometric parking match.

        Unknown observations keep the previous conservative protection. In
        particular, False from the merged guard is NOT evidence of movement.
        """
        if aligned is None:return 'unknown'
        self.single_checks+=1
        current,common=aligned;h,w=self.original_shape;sh,sw=common.shape
        x0,y0=np.maximum(0,np.floor(lo*[sw/w,sh/h]).astype(int));x1,y1=np.minimum([sw,sh],np.ceil(hi*[sw/w,sh/h]).astype(int))
        if x1<=x0 or y1<=y0:return 'unknown'
        visible=common[y0:y1,x0:x1]
        if visible.sum()<256 or visible.mean()<.30:return 'unknown'
        before=self.reference[y0:y1,x0:x1].astype(np.float32)
        after=current[y0:y1,x0:x1].astype(np.float32)
        delta=after-before;offset=np.median(delta[visible],axis=0)
        if np.max(np.abs(offset))>12:return 'unknown'
        error=np.max(np.abs(delta-offset),axis=2)[visible]
        p90=float(np.quantile(error,.90));changed=float(np.mean(error>24))
        if p90<=16 and changed<=.01:return 'stationary'
        # Both RGB tests must carry positive evidence, not borderline noise.
        if p90<=16 or changed<=.01:return 'unknown'
        before=cv2.cvtColor(before,cv2.COLOR_RGB2GRAY);after=cv2.cvtColor(after,cv2.COLOR_RGB2GRAY)
        def gradients(image):
            gx=cv2.Sobel(image,cv2.CV_32F,1,0,ksize=3)
            gy=cv2.Sobel(image,cv2.CV_32F,0,1,ksize=3)
            energy=cv2.GaussianBlur(gx*gx+gy*gy,(19,19),3.)
            scale=np.maximum(np.sqrt(energy),8.)
            return gx,gy,scale
        bx,by,bs=gradients(before);ax,ay,as_=gradients(after)
        # Reference edges distinguish layout changes from smooth illumination.
        # Erode support again: masked people must not supply gradient evidence.
        safe=cv2.erode(visible.astype(np.uint8),np.ones((21,21),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0).astype(bool)
        edges=safe&(np.hypot(bx,by)>=24)
        if edges.sum()<64:return 'unknown'
        # Deep darkness/contrast collapse has insufficient observable layout.
        contrast=float(np.median(as_[edges]/bs[edges]))
        if not .25<=contrast<=4.:return 'unknown'
        layout=np.hypot(ax/as_-bx/bs,ay/as_-by/bs)
        return 'changed' if float(np.mean(layout[edges]>.65))>=.25 else 'unknown'

    def filter(self,person_core,boxes,transform,*,rgb=None,excluded=None):
        h,w=person_core.shape
        eligible=[b for b in boxes[:16] if b[4]>=.5 and b[2]>=16 and b[3]>=16 and b[2]*b[3]<=h*w*.35]
        confirmed=confirmed_rider_boxes(person_core,eligible)
        if self.anchors is None:
            occupied={tuple(b[:4]) for b in confirmed_rider_boxes(person_core,[list(b[:4])+[max(.6,b[4])] for b in eligible])}
            self.anchors=[list(b[:4]) for b in eligible if tuple(b[:4]) not in occupied]
            if self.anchors and rgb is not None and excluded is not None:self._remember(rgb,excluded)
            return confirmed
        mat=np.array([[1.,0,0],[0,1.,0]]) if transform is None else np.asarray(transform,dtype=float)
        from alignment_geometry import validated_transform,project_points
        try:mat=validated_transform(mat,person_core.shape)
        except ValueError as error:raise ValueError('invalid cycle reference transform') from error
        result=[];aligned=None;appearance_prepared=False;single_calls=0
        for box in confirmed:
            x,y,bw,bh,_=box
            corners=np.float32([[x,y],[x+bw,y],[x,y+bh],[x+bw,y+bh]])[None]
            mapped=cv2.transform(corners,mat)[0] if mat.shape==(2,3) else project_points(corners[0],mat,person_core.shape)
            lo=mapped.min(0);hi=mapped.max(0);size=hi-lo;centre=(hi+lo)*.5
            stationary=False
            for ax,ay,aw,ah in self.anchors:
                a=np.array([ax,ay]);s=np.array([aw,ah]);intersection=np.maximum(0,np.minimum(hi,a+s)-np.maximum(lo,a)).prod()
                union=size.prod()+s.prod()-intersection
                if union>0 and intersection/union>=.55 and np.max(np.abs(centre-(a+s*.5))/s)<=.12:
                    if not appearance_prepared:
                        aligned=self._aligned_appearance(rgb,excluded,mat);appearance_prepared=True
                    state='unknown'
                    if single_calls<16:
                        single_calls+=1
                        state=self._single_appearance_state(np.maximum(lo,a),np.minimum(hi,a+s),aligned)
                    if state=='changed':self.single_geometry_releases+=1
                    else:
                        if state=='unknown':self.single_unknown+=1
                        stationary=True;break
            if not stationary and self._multiple_anchors(lo,hi):
                if not appearance_prepared:
                    aligned=self._aligned_appearance(rgb,excluded,mat);appearance_prepared=True
                if self._appearance_matches(lo,hi,aligned):stationary=True;self.merged_blocked+=1
            if stationary:self.blocked+=1
            else:result.append(box)
        return result

    def recipe(self):
        return {'method':'unridden reference cycles matched after background alignment','reference_candidates':len(self.anchors or []),'blocked_vehicle_extensions':self.blocked,'reference_minimum_confidence':.5,'minimum_iou':.55,'maximum_centre_shift_fraction':.12,
                'single_anchor_appearance':{'method':'unmasked overlap RGB and locally contrast-normalized gradient layout','maximum_calls_per_frame':16,'minimum_visible_fraction':.30,'minimum_visible_pixels':256,'maximum_brightness_offset':12,'maximum_error_p90':16,'maximum_fraction_error_over_24':.01,'minimum_reference_edge_magnitude':24,'minimum_reference_edges':64,'minimum_contrast_ratio':.25,'maximum_contrast_ratio':4.,'layout_error_threshold':.65,'minimum_changed_edge_fraction':.25,'unknown_policy':'retain geometric parked-cycle protection','checks':self.single_checks,'geometric_blocks_released':self.single_geometry_releases,'unknown_kept':self.single_unknown,'counter_scope':'candidate geometric decisions before merged guard and final vehicle exclusion, not true riders'},
                'merged_footprint_guard':{'minimum_distinct_anchors':2,'minimum_unique_area_fraction':.08,'minimum_coverage':.70,'minimum_visible_fraction':.30,'minimum_visible_pixels':256,'maximum_brightness_offset':12,'maximum_error_p90':16,'maximum_fraction_error_over_24':.01,'checks':self.appearance_checks,'blocked':self.merged_blocked,'thumbnail_long_side_limit':1280,'reference_bytes':0 if self.reference is None else self.reference.nbytes+self.reference_excluded.nbytes},
                'limitation':'missed reference cycles, base person false positives and an already occupied first-frame cycle are not protected; an overlapping rider without visible changed layout remains protected; dynamic backgrounds within a parked footprint can still confuse appearance evidence; low-contrast or fully masked moving vehicles can evade appearance checks'}
