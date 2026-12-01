"""Measured-background fusion after explicit foreground exclusion.

No inpainting: no clear observation means retaining one original observation.
Disk-backed tiles bound working memory independently of full image stack size.
"""
from contextlib import ExitStack
from pathlib import Path
import os,shutil
import numpy as np
from stacking import TemporalStack


def _readers(handles, paths, shape, dtype):
    result=[]
    for path in paths:
        f=handles.enter_context(path.open('rb'))
        version=np.lib.format.read_magic(f)
        if version==(1,0): actual,fortran,kind=np.lib.format.read_array_header_1_0(f)
        elif version==(2,0): actual,fortran,kind=np.lib.format.read_array_header_2_0(f)
        else: raise ValueError('清除缓存格式错误，请重新生成')
        size=int(np.prod(shape))*np.dtype(dtype).itemsize
        if actual!=shape or fortran or kind!=np.dtype(dtype) or os.fstat(f.fileno()).st_size-f.tell()!=size:
            raise ValueError('清除缓存损坏或不完整，请重新生成')
        result.append(f)
    return result


class BackgroundStack(TemporalStack):
    def __init__(self,parent,frame_count,shape,*,shadow_cleanup=False):
        if not 5<=frame_count<=30 or len(shape)!=3 or shape[2]!=3:
            raise ValueError('清除背景需要 5–30 张 RGB 图像')
        required=frame_count*int(np.prod(shape[:2]))*7
        if shutil.disk_usage(parent).free<required+256*1024**2:
            raise ValueError('临时空间不足，请释放空间或减少照片数量')
        super().__init__(parent,frame_count,shape,shadow_cleanup=shadow_cleanup)
        self.exclusions=[]

    def add(self,index,pixels,valid,exclude):
        if pixels.shape!=self.shape or valid.shape!=self.shape[:2] or exclude.shape!=valid.shape:
            raise ValueError('清除背景的像素或选区尺寸不一致')
        if valid.dtype!=bool or exclude.dtype!=bool:
            raise ValueError('清除背景选区须为布尔数组')
        super().add(index,pixels,valid)
        p=Path(self.temp.name)/f'{index}-exclude.npy'
        with p.open('xb') as f: np.save(f,exclude,allow_pickle=False)
        self.exclusions.append(p)

    def finish(self,progress=None):
        if len(self.frames)!=self.count or len(self.exclusions)!=self.count:
            raise ValueError('清除缓存不完整')
        # Keep established denoising exactly outside detected person footprints.
        # This prevents a person-specific feature from changing waves, shadows,
        # fine texture or noise elsewhere merely because their colors vary.
        result,legacy_report=super().finish((lambda f:progress(f*.35)) if progress else None)
        h,w,_=self.shape
        rejected=observations=unsupported=single=excluded=edited=0
        tolerance=6. if self.shadow_cleanup else 12.
        with ExitStack() as handles:
            images=_readers(handles,self.frames,self.shape,np.float16)
            masks=_readers(handles,self.exclusions,self.shape[:2],np.bool_)
            buffer=np.empty((self.count,min(16,h),w,3),np.float32)
            excluded_buffer=np.empty(buffer.shape[:-1],bool)
            for y in range(0,h,16):
                rows=min(16,h-y);tile=buffer[:,:rows];deny=excluded_buffer[:,:rows]
                for i,(f,m) in enumerate(zip(images,masks)):
                    values=np.fromfile(f,dtype=np.float16,count=rows*w*3)
                    mask=np.fromfile(m,dtype=np.bool_,count=rows*w)
                    if values.size!=rows*w*3 or mask.size!=rows*w:
                        raise ValueError('清除缓存读取不完整，请重新生成')
                    tile[i]=values.reshape(rows,w,3);deny[i]=mask.reshape(rows,w)
                valid=np.isfinite(tile).all(-1)
                if not valid.any(0).all():raise ValueError('清除缓存存在没有有效采样的位置')
                affected=(valid&deny).any(0)
                edited+=int(affected.sum())
                eligible=valid&~deny
                missing=~eligible.any(0)
                unsupported+=int(missing.sum());single+=int((eligible.sum(0)==1).sum())
                # Use real observed RGB anchors, not a synthetic per-channel median.
                safe=np.where(valid[...,None],tile,0)
                v=np.clip(safe,0,1)
                codes=np.where(v<=.0031308,12.92*v,1.055*v**(1/2.4)-.055)*255
                best=np.full((rows,w),-1.,np.float32);anchor=np.zeros((rows,w),np.intp)
                for i in range(self.count):
                    distance=np.max(np.abs(codes-codes[i]),axis=-1)
                    score=(np.exp(-.5*(distance/(tolerance*5/6))**2)*eligible).sum(0)
                    better=eligible[i]&(score>best)
                    best[better]=score[better];anchor[better]=i
                chosen=np.take_along_axis(codes,anchor[None,...,None],axis=0)[0]
                keep=(np.max(np.abs(codes-chosen),axis=-1)<=tolerance)&eligible
                if missing.any():
                    yy,xx=np.nonzero(missing);first=valid[:,yy,xx].argmax(0)
                    keep[first,yy,xx]=True
                fused=np.where(keep[...,None],safe,0).sum(0)/keep.sum(0)[...,None]
                result[y:y+rows][affected]=fused[affected]
                rejected+=int((valid&~keep).sum());observations+=int(valid.sum());excluded+=int((valid&deny).sum())
                if progress:progress(.35+.35*(y+rows)/h)
        report={'method':'person-excluded RGB consensus linear mean','minimum_samples':5,
                'edited_pixel_fraction':round(edited/(h*w),6),'outside_person_regions':'unchanged legacy temporal MAD mean',
                'person_excluded_fraction':round(excluded/max(1,observations),6),
                'consensus_radius_srgb_codes':tolerance,'shadow_cleanup':self.shadow_cleanup,
                'fallback_pixels':unsupported,'fallback_fraction':round(unsupported/(h*w),6),
                'fallback_policy':'first valid original RGB where all observations are person-masked',
                'single_clear_observation_pixels':single,'inpainting':False}
        from seam_repair import repair_seams
        if edited:
            report['seam_repair']=repair_seams(result,self.frames,self.exclusions,(lambda f:progress(.7+.3*f)) if progress else None)
        else:
            report['seam_repair']={'method':'not needed: no detected person footprint','candidate_edges':0,'pixels_adjusted_ge_half_code':0,'unobserved_pixels_changed':False,'outside_person_regions_changed':False}
            if progress:progress(1.)
        return result,report
