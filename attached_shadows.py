"""Bounded, observed-background checks for shadows attached to moving people.

This is an opt-in exclusion test, not relighting, training, or inpainting. Only
accepted source samples change the existing linear mean. Water without measured
static texture, unobserved ground, global dimming and detached dark objects fail
conservatively. All temporal RGB work is limited to one 256px tile at a time.
"""
from pathlib import Path
from numbers import Real, Integral
import math
import shutil
import tempfile
import cv2
import numpy as np

TILE_SIDE = 256
MAX_TILES = 32
MAX_AREA_FRACTION = .1
MAX_SUPPORTS_PER_FRAME = 16
MIN_CLEAR_SAMPLES = 3
CLEAR_CODES = 6.
MIN_DARK_CODES = 8.
MIN_GAIN, MAX_GAIN = .35, .9
CHROMA_ERROR = .05
GRADIENT_AGREEMENT = .92
MIN_TEXTURE = .003
TEXTURE_SIGMA = .8
TEXTURE_SIDE = 11
MIN_COMMON_GRADIENT_FRACTION = .65
MAX_TEXTURE_PAIRS_PER_TILE = 900


def _finite_values(values, length):
    if not isinstance(values, (tuple, list, np.ndarray)):
        return None
    if isinstance(values, np.ndarray) and values.ndim != 1:
        return None
    if len(values) != length or any(not isinstance(v, Real) or isinstance(v, (bool, np.bool_)) for v in values):
        return None
    try:
        clean = tuple(float(v) for v in values)
    except (TypeError, ValueError, OverflowError):
        return None
    return clean if all(math.isfinite(v) for v in clean) else None


def clean_supports(supports, shape):
    """Copy only numerical person support; never retain caller-owned objects."""
    h, w = shape[:2]
    result = []
    if not isinstance(supports, (list, tuple)):
        return result
    for item in supports[:MAX_SUPPORTS_PER_FRAME]:
        if not isinstance(item, dict):
            continue
        box, foot = _finite_values(item.get('box'), 4), _finite_values(item.get('foot'), 2)
        if box is None or foot is None:
            continue
        x, y, bw, bh = box
        fx, fy = foot
        if bw < 3 or bh < 8 or x < 0 or y < 0 or x+bw > w or y+bh > h:
            continue
        if not (x <= fx < x+bw and y+bh*.6 <= fy < y+bh):
            continue
        result.append({'box': box, 'foot': foot})
    return result


def person_foot_support(strong, excluded, boxes=()):
    """Read existing strong semantics; this function makes no model calls."""
    if (not isinstance(strong, np.ndarray) or strong.dtype != bool or strong.ndim != 2
            or not isinstance(excluded, np.ndarray) or excluded.dtype != bool or excluded.shape != strong.shape):
        return ()
    h, w = strong.shape
    supports = []
    from person_context import valid_box, box_iou
    if not isinstance(boxes, (list,tuple)):
        boxes=()
    known=[box for raw in boxes[:48] if (box:=valid_box(raw,h,w)) is not None]
    for box in known:
        if box is None or box[4] < .4:
            continue
        x, y, bw, bh, _ = box
        x0, y0 = int(x), int(y)
        x1, y1 = min(w, int(np.ceil(x+bw))), min(h, int(np.ceil(y+bh)))
        core = strong[y0:y1, x0:x1] & excluded[y0:y1, x0:x1]
        yy, xx = np.nonzero(core)
        if len(yy) < max(8, bw*bh*.03) or yy.max()+y0 < y+bh*.65:
            continue
        bottom = yy.max()
        feet = xx[yy >= bottom-2]
        supports.append({'box': (x, y, bw, bh), 'foot': (x0+float(np.median(feet)), y0+float(bottom))})
        if len(supports) >= MAX_SUPPORTS_PER_FRAME:
            return tuple(clean_supports(supports, strong.shape))
    # Large upright strong-semantic components provide a conservative fallback
    # when detail detection is off. Their motion still has to be demonstrated.
    _, _, stats, _ = cv2.connectedComponentsWithStats((strong & excluded).astype(np.uint8), 8)
    for x, y, bw, bh, area in sorted(stats[1:].tolist(), key=lambda s: s[4], reverse=True):
        if (area < 128 or bh < 24 or bh < bw*1.4 or bh > max(h,w)*.4
                or bw > max(h,w)*.25 or y+bh >= h):
            continue
        box = [float(x), float(y), float(bw), float(bh), 1.]
        # A rejected partial semantic body must not return as a new torso-only
        # component whose bottom is incorrectly labelled as a foot.
        def contains_component(parent):
            px,py,pw,ph,_=parent
            intersection=max(0.,min(x+bw,px+pw)-max(x,px))*max(0.,min(y+bh,py+ph)-max(y,py))
            return intersection >= bw*bh*.5
        if any(contains_component(parent) for parent in known):
            continue
        if any(box_iou(box, [*s['box'], 1.], h, w) > .25 for s in supports):
            continue
        local = strong[y:y+bh, x:x+bw] & excluded[y:y+bh, x:x+bw]
        yy, xx = np.nonzero(local)
        if len(yy) < bw*bh*.15 or not len(xx[yy >= bh-3]):
            continue
        supports.append({'box': tuple(box[:4]), 'foot': (x+float(np.median(xx[yy >= bh-3])), float(y+bh-1))})
        if len(supports) >= MAX_SUPPORTS_PER_FRAME:
            break
    return tuple(clean_supports(supports, strong.shape))


def map_supports(supports, matrix, shape):
    result = []
    h, w = shape[:2]
    if not isinstance(supports, (list, tuple)):
        return result
    if matrix is None:
        return clean_supports(supports, shape)
    transform = np.asarray(matrix, dtype=np.float64)
    from alignment_geometry import validated_transform,project_points
    try:transform=validated_transform(transform,shape)
    except ValueError as error:raise ValueError('阴影检查的背景对齐记录无效') from error
    for item in supports[:MAX_SUPPORTS_PER_FRAME]:
        if not isinstance(item, dict):
            continue
        box, foot = _finite_values(item.get('box'), 4), _finite_values(item.get('foot'), 2)
        if box is None or foot is None:
            continue
        x, y, bw, bh = box
        mapped=project_points([[x,y],[x+bw,y],[x,y+bh],[x+bw,y+bh],foot],transform,shape)
        corners,point=mapped[:4],mapped[4]
        left, top = corners.min(0); right, bottom = corners.max(0)
        # Do not clip away an unobserved foot or invent an edge support.
        if left < 0 or top < 0 or right > w or bottom > h:
            continue
        result.append({'box': (left, top, right-left, bottom-top), 'foot': tuple(point)})
    return clean_supports(result, shape)


def _motion_links(supports):
    links = {}
    for i, frame in enumerate(supports):
        for a, seed in enumerate(frame):
            fy = seed['foot']; bh = seed['box'][3]
            choices = []
            for j in (i-1, i+1):
                if not 0 <= j < len(supports):
                    continue
                neighbours = []
                for b, other in enumerate(supports[j]):
                    other_h = other['box'][3]
                    distance = float(np.linalg.norm(np.array(fy)-other['foot']))
                    if .65 <= other_h/bh <= 1.5 and distance <= max(16., bh*1.2):
                        neighbours.append((distance, j, b))
                neighbours.sort()
                if neighbours and (len(neighbours)==1 or neighbours[1][0]>neighbours[0][0]*1.35):
                    nearest=neighbours[0];distance,_,b=nearest
                    # Never skip the correct stationary correspondence and
                    # reinterpret its neighbour as the moving person.
                    if distance < max(2.,bh*.04):
                        continue
                    other=supports[j][b];back=[]
                    for c,original in enumerate(frame):
                        if .65 <= original['box'][3]/other['box'][3] <= 1.5:
                            back.append((float(np.linalg.norm(np.array(other['foot'])-original['foot'])),c))
                    back.sort()
                    if back and back[0][1]==a and (len(back)==1 or back[1][0]>back[0][0]*1.35):
                        choices.append(nearest)
            choices.sort()
            # Ambiguous crowd correspondences must not become shadow evidence.
            if choices:
                links[i,a] = choices[0][1:]
    return links


def choose_tiles(supports, shape):
    h, w = shape[:2]
    side=min(TILE_SIDE,max(1,int(math.sqrt(h*w*MAX_AREA_FRACTION))))
    links = _motion_links(supports)
    cells = {}
    for i, a in links:
        x, y = supports[i][a]['foot']
        cell = (int(y)//side, int(x)//side)
        cells[cell] = cells.get(cell, 0)+1
    tiles, area, omitted = [], 0, 0
    for (row,col), weight in sorted(cells.items(), key=lambda v:(-v[1],v[0])):
        x0,y0 = col*side,row*side
        tile = (x0,y0,min(w,x0+side),min(h,y0+side))
        size = (tile[2]-tile[0])*(tile[3]-tile[1])
        if len(tiles) >= MAX_TILES or area+size > h*w*MAX_AREA_FRACTION:
            omitted += weight
            continue
        tiles.append(tile);area += size
    return tiles, links, {'tile_count':len(tiles), 'candidate_pixels':area,
                          'candidate_fraction':area/(h*w), 'supports_omitted_by_budget':omitted,
                          'moving_supports':len(links)}


def _codes(values):
    v = np.clip(values,0,1)
    return np.where(v <= .0031308,12.92*v,1.055*v**(1/2.4)-.055)*255


def _unpack_plane(packed, height, width):
    count=height*width
    if packed.dtype!=np.uint8 or packed.shape!=((count+7)//8,):
        raise ValueError('阴影检查选区缓存损坏或不完整')
    if count%8 and int(packed[-1]) & ~((1<<(count%8))-1):
        raise ValueError('阴影检查选区缓存尾部无效')
    return np.unpackbits(packed,bitorder='little',count=count).reshape(height,width).astype(bool)


def _texture_details(image, anchor):
    ax=cv2.Sobel(anchor,cv2.CV_32F,1,0,ksize=3,scale=1/8)
    ay=cv2.Sobel(anchor,cv2.CV_32F,0,1,ksize=3,scale=1/8)
    ix=cv2.Sobel(image,cv2.CV_32F,1,0,ksize=3,scale=1/8)
    iy=cv2.Sobel(image,cv2.CV_32F,0,1,ksize=3,scale=1/8)
    blur=lambda a:cv2.boxFilter(a,-1,(7,7),normalize=True)
    aa,ii = blur(ax*ax+ay*ay),blur(ix*ix+iy*iy)
    # Box-filter accumulation can round a squared-energy sum just below zero.
    # The physical energy is nonnegative; unsupported texture still fails the
    # separate magnitude/energy gates, instead of emitting an invalid sqrt.
    correlation=blur(ax*ix+ay*iy)/np.maximum(np.sqrt(np.maximum(aa,0)*np.maximum(ii,0)),1e-12)
    gain=blur(image)/np.maximum(blur(anchor),1e-6)
    ratio=ii/np.maximum(aa*gain*gain,1e-12)
    magnitude=aa>=MIN_TEXTURE**2
    correlated=correlation>=GRADIENT_AGREEMENT
    energy=(ratio>=.5)&(ratio<=1.5)
    return {'magnitude':magnitude,'correlation':correlated,'energy':energy,
            'matched':magnitude & correlated & energy}


def _texture_agreement(image,anchor):
    return _texture_details(image,anchor)['matched']


def _gradient_fields(image,eligible):
    weight=cv2.GaussianBlur(eligible.astype(np.float32),(5,5),TEXTURE_SIGMA,
                            borderType=cv2.BORDER_CONSTANT)
    smoothed=cv2.GaussianBlur(np.where(eligible,image,0),(5,5),TEXTURE_SIGMA,
                              borderType=cv2.BORDER_CONSTANT)/np.maximum(weight,1e-6)
    # Normalisation is only for classification. A gradient is eligible only
    # where all Gaussian and Sobel inputs are actual unobscured source pixels.
    observed=cv2.erode((weight>.999).astype(np.uint8),np.ones((3,3),np.uint8),
                      borderType=cv2.BORDER_CONSTANT,borderValue=0).astype(bool)
    return (smoothed,cv2.Sobel(smoothed,cv2.CV_32F,1,0,ksize=3,scale=1/8),
            cv2.Sobel(smoothed,cv2.CV_32F,0,1,ksize=3,scale=1/8),observed)


def _pair_texture_details(current,reference):
    image,ix,iy,ivalid=current;anchor,ax,ay,avalid=reference
    common=(ivalid & avalid).astype(np.float32)
    window=lambda value:cv2.boxFilter(value,-1,(TEXTURE_SIDE,TEXTURE_SIDE),normalize=False,
                                    borderType=cv2.BORDER_CONSTANT)
    samples=window(common);denominator=np.maximum(samples,1)
    aa=window(common*(ax*ax+ay*ay))/denominator
    ii=window(common*(ix*ix+iy*iy))/denominator
    covariance=window(common*(ax*ix+ay*iy))/denominator
    correlation=covariance/np.maximum(np.sqrt(np.maximum(aa,0)*np.maximum(ii,0)),1e-12)
    gain=window(common*image)/np.maximum(window(common*anchor),1e-6)
    ratio=ii/np.maximum(aa*gain*gain,1e-12)
    magnitude=aa>=MIN_TEXTURE**2;correlated=correlation>=GRADIENT_AGREEMENT
    energy=(ratio>=.5)&(ratio<=1.5)
    observed=samples>=TEXTURE_SIDE**2*MIN_COMMON_GRADIENT_FRACTION
    return {'magnitude':magnitude,'correlation':correlated,'energy':energy,'observed':observed,
            'matched':magnitude & correlated & energy & observed}


def tile_exclusions(pixels, valid, excluded, supports, links, tile):
    """Return extra sample exclusions; pixels outside accepted masks are inert."""
    n,h,w,_=pixels.shape;x0,y0,x1,y1=tile
    eligible=valid & ~excluded
    safe=np.where(valid[...,None],pixels,0)
    codes=_codes(safe)
    luminance=safe @ np.array([.2126,.7152,.0722],np.float32)
    anchor_index=np.where(eligible,luminance,-1).argmax(0)
    anchor=np.take_along_axis(safe,anchor_index[None,...,None],axis=0)[0]
    anchor_codes=_codes(anchor);anchor_y=anchor @ np.array([.2126,.7152,.0722],np.float32)
    clear=(np.max(np.abs(codes-anchor_codes),-1) <= CLEAR_CODES) & eligible
    supported=(clear.sum(0) >= MIN_CLEAR_SAMPLES) & (anchor_y >= .02)
    gain=luminance/np.maximum(anchor_y,1e-6)
    # RGB chromaticity must survive a single scalar luminance attenuation.
    chroma=np.max(np.abs(safe-gain[...,None]*anchor),-1)/np.maximum(anchor_y,.02) <= CHROMA_ERROR
    dark=(anchor_codes.mean(-1)[None]-codes.mean(-1) >= MIN_DARK_CODES)
    dark_supported=eligible & supported[None] & dark & (gain>=MIN_GAIN) & (gain<=MAX_GAIN)
    fields=[_gradient_fields(luminance[i],eligible[i]) for i in range(n)]
    details=[{key:np.zeros((h,w),bool) for key in ('magnitude','correlation','energy','observed','matched')}
             for _ in range(n)]
    pair_checks=0;reference_frames=set()
    for i in range(n):
        for j in np.unique(anchor_index[dark_supported[i]]):
            if pair_checks>=MAX_TEXTURE_PAIRS_PER_TILE:
                break
            j=int(j);pair_checks+=1;reference_frames.add(j)
            pair=_pair_texture_details(fields[i],fields[j])
            owner=anchor_index==j
            for key in details[i]:details[i][key] |= owner & pair[key]
    paired_texture=np.stack([d['matched'] for d in details])
    # Keep already-proven sharp-texture cases: this fallback is stricter than
    # the real-pair path because every original 9x9 neighbour must itself have
    # at least three clear observations, and the current stencil must be clear.
    neighbour_kernel=np.ones((9,9),np.uint8)
    strict_anchor=cv2.erode(supported.astype(np.uint8),neighbour_kernel,
                           borderType=cv2.BORDER_CONSTANT,borderValue=0).astype(bool)
    strict_texture=np.stack([_texture_agreement(luminance[i],anchor_y) & strict_anchor
                            & cv2.erode(eligible[i].astype(np.uint8),neighbour_kernel,
                                        borderType=cv2.BORDER_CONSTANT,borderValue=0).astype(bool)
                            for i in range(n)])
    texture=paired_texture | strict_texture
    # The outer four pixels cannot provide a complete observed local stencil.
    texture[:,:4]=False;texture[:,-4:]=False;texture[:,:,:4]=False;texture[:,:,-4:]=False
    explained=(clear | (chroma & texture & (gain>=MIN_GAIN) & (gain<=1.05))) & eligible
    static=(explained.sum(0) >= np.maximum(MIN_CLEAR_SAMPLES,np.ceil(eligible.sum(0)*.7))) & supported
    candidate=eligible & static[None] & chroma & texture & dark & (gain>=MIN_GAIN) & (gain<=MAX_GAIN)
    components={};rejected_exposure=0;foot_diagnostics=[]
    yy,xx=np.mgrid[:h,:w]
    for (i,a), paired in links.items():
        seed=supports[i][a];fx,fy=seed['foot'];fx-=x0;fy-=y0
        if not (0 <= fx < w and 0 <= fy < h):
            continue
        bh=seed['box'][3];radius=max(16.,min(128.,bh*.75))
        distance=(xx-fx)**2+(yy-fy)**2
        foot_x,foot_y=int(round(fx)),int(round(fy))
        attachment_radius=max(8.,min(40.,bh*.2))
        if 0<=foot_x<w and 0<=foot_y<h:
            boundary_distance=cv2.distanceTransform(excluded[i].astype(np.uint8),cv2.DIST_L2,5)[foot_y,foot_x]
            # A semantic foot can sit inside the already-expanded person mask.
            # Reach its measured local edge plus five pixels for a real stencil,
            # capped at 40px; this never dilates or fills an exclusion region.
            attachment_radius=max(attachment_radius,min(40.,float(boundary_distance)+5.))
            near_dark=eligible[i] & supported & dark[i] & (gain[i]>=MIN_GAIN) & (gain[i]<=MAX_GAIN)
            closest_dark=float(np.sqrt(distance[near_dark].min())) if near_dark.any() else None
            foot_diagnostics.append({'frame':i,'support':a,'semantic_foot_to_mask_edge_px':float(boundary_distance),
                                     'attachment_radius_px':attachment_radius,
                                     'nearest_supported_dark_sample_px':closest_dark})
        annulus=(distance>=radius**2) & (distance <= (radius*1.6)**2) & supported & eligible[i]
        if annulus.sum() < 24 or clear[i][annulus].mean() < .4:
            rejected_exposure += 1
            continue
        local=candidate[i] & (distance <= radius**2)
        _,labels,stats,centres=cv2.connectedComponentsWithStats(local.astype(np.uint8),8)
        # The existing person mask has a body-relative dilation. Connect through
        # a bounded foot neighbourhood, never by filling the whole body box.
        touching=np.unique(labels[distance <= attachment_radius**2])
        kept=[]
        for label in touching:
            if label == 0 or stats[label,cv2.CC_STAT_AREA] < 4:
                continue
            mask=labels==label
            offset=centres[label]-np.array([fx,fy])
            kept.append((mask,offset,float(stats[label,cv2.CC_STAT_AREA])))
        components[i,a]=kept
    result=np.zeros((n,h,w),bool)
    for key,pair in links.items():
        for mask,offset,area in components.get(key,[]):
            for other,other_offset,other_area in components.get(tuple(pair),[]):
                bh=supports[key[0]][key[1]]['box'][3]
                if .2 <= other_area/area <= 5 and np.linalg.norm(offset-other_offset) <= max(5.,bh*.3):
                    result[key[0]] |= mask
                    break
    report={'raw_dark_samples':int(candidate.sum()), 'accepted_shadow_samples':int(result.sum()),
            'static_background_pixels':int(static.sum()), 'exposure_support_rejections':rejected_exposure,
            'attached_components':sum(len(v) for v in components.values()),
            'clear_supported_pixels':int(supported.sum()),'dark_supported_samples':int(dark_supported.sum()),
            'chroma_supported_dark_samples':int((dark_supported & chroma).sum()),
            'texture_supported_dark_samples':int((dark_supported & texture).sum()),
            'static_supported_dark_samples':int((dark_supported & static[None]).sum()),
            'gradient_magnitude_dark_samples':int((dark_supported & np.stack([d['magnitude'] for d in details])).sum()),
            'gradient_correlation_dark_samples':int((dark_supported & np.stack([d['correlation'] for d in details])).sum()),
            'gradient_energy_dark_samples':int((dark_supported & np.stack([d['energy'] for d in details])).sum()),
            'gradient_before_neighbour_checks_dark_samples':int((dark_supported & np.stack([d['magnitude'] & d['correlation'] & d['energy'] for d in details])).sum()),
            'common_observed_neighbour_dark_samples':int((dark_supported & np.stack([d['observed'] for d in details])).sum()),
            'texture_pair_checks':pair_checks,'texture_reference_frames':len(reference_frames),
            'paired_texture_dark_samples':int((dark_supported & paired_texture).sum()),
            'strict_fallback_texture_dark_samples':int((dark_supported & strict_texture).sum()),
            'strict_reference_texture_checks':n,
            'accepted_via_paired_texture_samples':int((result & paired_texture).sum()),
            'accepted_via_strict_texture_samples':int((result & strict_texture).sum()),
            'pair_only_accepted_shadow_samples':int((result & paired_texture & ~strict_texture).sum()),
            'maximum_texture_pairs_per_tile':MAX_TEXTURE_PAIRS_PER_TILE,
            'foot_diagnostics':foot_diagnostics,
            'diagnostic_scope':'overlapping predicate counts on observed samples; not accuracy or disjoint rejection counts'}
    return result,report


class AttachedShadowCleanup:
    def __init__(self, parent, frame_count, shape):
        if (not isinstance(frame_count,Integral) or isinstance(frame_count,(bool,np.bool_))
                or not 5 <= frame_count <= 30 or len(shape)!=3 or shape[2]!=3
                or any(not isinstance(v,Integral) or isinstance(v,(bool,np.bool_)) or v<=0 for v in shape)):
            raise ValueError('附着阴影清理需要 5–30 张 RGB 图像')
        self.shape,self.expected=tuple(shape),frame_count
        self.temp=tempfile.TemporaryDirectory(prefix='.shadow-',dir=parent)
        self.folder=Path(self.temp.name);self.supports=[];self.records=[]

    def record(self,index,valid,excluded,supports):
        if index!=len(self.records) or index>=self.expected:
            raise ValueError('附着阴影采样顺序错误')
        path=self.folder/f'mask-{index}.npy'
        packed=np.stack([np.packbits(valid,bitorder='little'),np.packbits(excluded,bitorder='little')])
        with path.open('xb') as stream:np.save(stream,packed,allow_pickle=False)
        self.records.append(path);self.supports.append(clean_supports(supports,self.shape))

    def finish(self,result,loader,counts,affected_footprints,progress=None):
        if len(self.records)!=self.expected:
            raise ValueError('附着阴影采样不完整')
        tiles,links,budget=choose_tiles(self.supports,self.shape)
        report={'method':'local moving-person attached-shadow sample exclusion',
                'model_training':False,'inpainting':False,'tiles':[],
                'minimum_clear_samples':MIN_CLEAR_SAMPLES,'clear_radius_srgb_codes':CLEAR_CODES,
                'minimum_darkening_srgb_codes':MIN_DARK_CODES,'luminance_gain_range':[MIN_GAIN,MAX_GAIN],
                'maximum_chroma_error':CHROMA_ERROR,'minimum_gradient_agreement':GRADIENT_AGREEMENT,
                'texture_reference':'actual clear source-frame pair, plus stricter 9x9 all-neighbours/three-clear high-frequency fallback',
                'texture_gaussian_sigma':TEXTURE_SIGMA,'texture_window_side':TEXTURE_SIDE,
                'minimum_common_observed_gradient_fraction':MIN_COMMON_GRADIENT_FRACTION,
                'maximum_texture_pairs_per_tile':MAX_TEXTURE_PAIRS_PER_TILE,
                'maximum_total_gradient_checks_per_tile':MAX_TEXTURE_PAIRS_PER_TILE+30,
                'foot_attachment':'body-relative 8–40px, or measured original foot-to-mask-edge plus five pixels; always capped at 40px, no mask dilation',
                'maximum_tiles':MAX_TILES,'tile_side':TILE_SIDE,'maximum_area_fraction':MAX_AREA_FRACTION,
                'maximum_supports_per_frame':MAX_SUPPORTS_PER_FRAME,'maximum_frames':30,
                'budget':budget,'accepted_shadow_samples':0,'changed_pixels':0,
                'source_person_supports':sum(len(s) for s in self.supports),
                'maximum_tile_rgb_working_bytes':self.expected*TILE_SIDE*TILE_SIDE*3*4,
                'selected_rgb_cache_bytes':budget['candidate_pixels']*self.expected*3*4,
                'outside_confirmed_shadow':'bit-identical to original person-excluded linear mean',
                'limitations':'needs moving, strongly supported feet, exposed static texture and local exposure agreement; detached or textureless shadows, unresolved crowds and water-like photometry may remain'}
        report['tile_boundary_policy']='no halo; outer four pixels excluded; Gaussian/Sobel samples require actual unmasked inputs and pair covariance has a measured common stencil; cross-cell attached shadows may remain'
        if not tiles:
            report['skipped']='no moving support within candidate budget'
            if progress:progress(1.)
            return report
        if loader is None:
            raise ValueError('缺少只读原片重读入口，无法验证附着阴影')
        required=budget['candidate_pixels']*self.expected*12.25
        if shutil.disk_usage(self.folder).free < required+256*1024**2:
            raise ValueError('阴影检查临时空间不足，请释放空间或关闭暗部残影优先')
        h,w,_=self.shape
        for i,path in enumerate(self.records):
            pixels,current_valid=loader(i)
            if pixels.shape!=self.shape or current_valid.shape!=self.shape[:2] or current_valid.dtype!=bool:
                raise ValueError('重读原片与首次背景对齐尺寸不一致')
            packed=np.load(path,allow_pickle=False)
            if packed.dtype!=np.uint8 or packed.shape!=(2,(h*w+7)//8):
                raise ValueError('阴影检查缓存格式错误')
            valid,excluded=[_unpack_plane(p,h,w) for p in packed]
            if not np.array_equal(current_valid,valid) or not np.isfinite(pixels[valid]).all():
                raise ValueError('重读原片的有效背景采样已变化')
            for k,(x0,y0,x1,y1) in enumerate(tiles):
                with (self.folder/f'{k}-{i}.npz').open('xb') as stream:
                    np.savez(stream,pixels=np.asarray(pixels[y0:y1,x0:x1],np.float32),
                             valid=np.packbits(valid[y0:y1,x0:x1],bitorder='little'),
                             excluded=np.packbits(excluded[y0:y1,x0:x1],bitorder='little'))
            del pixels,current_valid,valid,excluded,packed
            path.unlink()
            if progress:progress(.55*(i+1)/self.expected)
        for k,tile in enumerate(tiles):
            x0,y0,x1,y1=tile;tile_h,tile_w=y1-y0,x1-x0
            pixels=np.empty((self.expected,tile_h,tile_w,3),np.float32)
            valid=np.empty(pixels.shape[:-1],bool);excluded=np.empty_like(valid)
            for i in range(self.expected):
                with np.load(self.folder/f'{k}-{i}.npz',allow_pickle=False) as record:
                    if record['pixels'].shape!=pixels.shape[1:] or record['pixels'].dtype!=np.float32:
                        raise ValueError('阴影检查缓存损坏')
                    pixels[i]=record['pixels']
                    valid[i]=_unpack_plane(record['valid'],tile_h,tile_w)
                    excluded[i]=_unpack_plane(record['excluded'],tile_h,tile_w)
                    if not np.isfinite(pixels[i][valid[i]]).all():
                        raise ValueError('阴影检查RGB缓存含无效采样')
            shadow,detail=tile_exclusions(pixels,valid,excluded,self.supports,links,tile)
            affected=shadow.any(0)
            if affected.any():
                eligible=valid & ~excluded & ~shadow
                clear_count=eligible.sum(0)
                if (clear_count[affected] < MIN_CLEAR_SAMPLES).any():
                    raise ValueError('阴影清理缺少已确认的真实背景采样')
                acc=np.zeros(pixels.shape[1:],np.float32)
                for i in range(self.expected):acc+=np.where(eligible[i,...,None],pixels[i],0)
                result[y0:y1,x0:x1][affected]=(acc/np.maximum(clear_count,1)[...,None])[affected]
                counts[y0:y1,x0:x1][affected]=clear_count[affected]
                affected_footprints[y0:y1,x0:x1][affected]=True
                report['changed_pixels']+=int(affected.sum())
            report['accepted_shadow_samples']+=detail['accepted_shadow_samples']
            report['tiles'].append({'box':list(tile),**detail})
            del pixels,valid,excluded,shadow
            for i in range(self.expected):(self.folder/f'{k}-{i}.npz').unlink()
            if progress:progress(.55+.45*(k+1)/len(tiles))
        return report

    def close(self):
        if self.temp is not None:
            self.temp.cleanup();self.temp=None
        self.records=[];self.supports=[]
