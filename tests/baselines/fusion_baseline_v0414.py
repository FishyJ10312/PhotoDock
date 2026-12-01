"""Frozen v0.4.14 fusion baseline for exact-output performance comparisons."""
from pathlib import Path
from contextlib import ExitStack
import os, tempfile, shutil, warnings
import numpy as np

class TemporalStack:
    """Disk-backed float16 aligned frames; tile-wise float32 robust mean.

    Reject a frame's entire RGB pixel together, based on per-channel MAD. This
    mode is for a mostly static scene; smooth water/cloud trails use plain mean.
    """
    def __init__(self, parent, frame_count, shape, *, shadow_cleanup=False):
        required = frame_count * int(np.prod(shape)) * 2
        if shutil.disk_usage(parent).free < required + 256*1024**2:
            raise ValueError('临时空间不足，请释放空间、减少照片数量或先生成预览')
        self.temp = tempfile.TemporaryDirectory(prefix='.stack-',dir=parent)
        self.count, self.shape = frame_count, shape
        self.shadow_cleanup = shadow_cleanup
        self.frames = []

    def add(self, index, pixels, valid):
        if index != len(self.frames):
            raise ValueError('合成缓存顺序错误')
        cached = pixels.astype(np.float16)
        cached[~valid] = np.nan
        path = Path(self.temp.name)/f'{index}.npy'
        # Buffered file writes raise disk-full errors; writable mmap could SIGBUS
        # and terminate the receiving service when a sparse file runs out of space.
        with path.open('xb') as output:
            np.save(output,cached,allow_pickle=False)
        self.frames.append(path)

    def finish(self, progress=None):
        h, w, _ = self.shape
        result = np.empty(self.shape,np.float32)
        rejected = 0
        observations = 0
        fallback_pixels = 0
        if len(self.frames) != self.count:
            raise ValueError('合成缓存不完整')
        with ExitStack() as handles:
            readers = []
            for path in self.frames:
                reader = handles.enter_context(path.open('rb'))
                version = np.lib.format.read_magic(reader)
                if version == (1, 0):
                    shape, fortran, dtype = np.lib.format.read_array_header_1_0(reader)
                elif version == (2, 0):
                    shape, fortran, dtype = np.lib.format.read_array_header_2_0(reader)
                else:
                    raise ValueError('合成缓存格式错误，请重新生成')
                # Only our dense float16 RGB cache is supported. Validate before
                # any tile is fused; never reinterpret unexpected or short data.
                expected_bytes = int(np.prod(self.shape)) * np.dtype(np.float16).itemsize
                if (shape != self.shape or fortran or dtype != np.dtype(np.float16)
                        or os.fstat(reader.fileno()).st_size - reader.tell() != expected_bytes):
                    raise ValueError('合成缓存损坏或不完整，请重新生成')
                readers.append(reader)
            # Reuse one bounded tile rather than duplicate a list of frame tiles.
            # Sequential buffered reads avoid mapping full files into resident
            # memory and parsing/reopening N headers for every 16-row tile.
            buffer = np.empty((self.count, min(16, h), w, 3), np.float32)
            for y in range(0,h,16):
                rows = min(16, h-y)
                tile = buffer[:, :rows]
                for i, reader in enumerate(readers):
                    values = np.fromfile(reader, dtype=np.float16, count=rows*w*3)
                    if values.size != rows*w*3:
                        raise ValueError('合成缓存读取不完整，请重新生成')
                    tile[i] = values.reshape(rows,w,3)
                del values
                valid = np.isfinite(tile).all(axis=-1)
                if not valid.any(axis=0).all():
                    raise ValueError('合成缓存存在没有有效采样的位置，请重新选择照片后重试')
                # An incomplete RGB triplet is not evidence in any channel.
                tile[~valid] = np.nan
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore',RuntimeWarning)
                    median = np.nanmedian(tile,axis=0)
                    mad = np.nanmedian(np.abs(tile-median),axis=0)
                # Noise floor prevents turning minor quantization/noise into holes.
                floor = .015
                if self.shadow_cleanup:
                    # Four sRGB code values bound small shadow quantization/noise;
                    # the previous fixed linear floor masked visibly large dark ghosts.
                    # Retain the old upper bound for midtones/highlights. MAD still
                    # adapts to measured temporal noise, independently per channel.
                    luminance = np.clip(median, 0, 1)
                    code = np.where(luminance <= .0031308, 12.92*luminance,
                                    1.055*luminance**(1/2.4)-.055)
                    upper = np.minimum(code + 4/255, 1)
                    upper_linear = np.where(upper <= .04045, upper/12.92,
                                            ((upper+.055)/1.055)**2.4)
                    lower = np.maximum(code - 4/255, 0)
                    lower_linear = np.where(lower <= .04045, lower/12.92, ((lower+.055)/1.055)**2.4)
                    floor = np.minimum(.015, np.maximum(upper_linear-luminance, luminance-lower_linear))
                threshold = np.maximum(4.5*1.4826*mad, floor)
                keep = valid & (np.abs(tile-median) <= threshold).all(axis=-1)
                # At edges (< 5 measured samples), keep available measurements.
                keep = np.where((valid.sum(axis=0)<5)[None],valid,keep)
                empty = ~keep.any(axis=0)
                if empty.any():
                    # Per-channel medians can form a color absent from every frame.
                    # If no whole RGB sample survives, retain the reference (or first
                    # valid observation), never synthesize that unsupported median.
                    yy, xx = np.nonzero(empty)
                    first = valid[:, yy, xx].argmax(axis=0)
                    keep[first, yy, xx] = True
                    fallback_pixels += len(yy)
                n = keep.sum(axis=0)
                total = np.where(keep[...,None],tile,0).sum(axis=0)
                result[y:y+16] = total/n[...,None]
                rejected += int((valid & ~keep).sum()); observations += int(valid.sum())
                if progress: progress((y+min(16,h-y))/h)
        report = {'method':'temporal MAD clipped linear mean','rejected_fraction':round(rejected/max(1,observations),6),
                        'minimum_samples':5,'noise_floor_linear':.015,
                        'fallback_pixels':fallback_pixels,'fallback_fraction':round(fallback_pixels/(h*w),6),
                        'fallback_policy':'first valid RGB observation if all samples rejected'}
        if self.shadow_cleanup:
            report.update(noise_floor_policy='four_srgb_codes_capped_linear', noise_floor_srgb_codes=4,
                          noise_floor_linear_max=report.pop('noise_floor_linear'), shadow_cleanup=True)
        return result, report

    def close(self):
        self.frames = []
        self.temp.cleanup()
