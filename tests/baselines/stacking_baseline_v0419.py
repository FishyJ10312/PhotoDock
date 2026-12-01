"""Deterministic alignment and temporal fusion. No trained model or invented pixels."""
from pathlib import Path
from contextlib import ExitStack
import os
import tempfile
import shutil
import warnings

import cv2
import numpy as np


class AlignmentReference:
    """One job's immutable reference and ROI; never shared across jobs.

    Composer owns the decoded reference and never edits it during a job. Identity
    and ROI checks reject accidentally passing another main frame/selection.
    Only reference descriptors are retained, at most two contrast thresholds.
    """
    def __init__(self, ref, exclude_roi=None):
        self.source = ref
        self.roi = tuple(exclude_roi) if exclude_roi else None
        h, w = ref.shape[:2]
        scale = min(1., 1400 / max(h, w))
        self.size = size = (round(w * scale), round(h * scale))
        self.gray = cv2.cvtColor(cv2.resize(ref, size, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
        self.mask = np.full(self.gray.shape, 255, np.uint8)
        if exclude_roi:
            x1, y1, x2, y2 = exclude_roi
            x1, x2 = max(0, int((x1-.03)*size[0])), min(size[0], int((x2+.03)*size[0]))
            y1, y2 = max(0, int((y1-.03)*size[1])), min(size[1], int((y2+.03)*size[1]))
            self.mask[y1:y2, x1:x2] = 0
        self.features = {}

    def detect(self, contrast, detector):
        if contrast not in self.features:
            self.features[contrast] = detector.detectAndCompute(self.gray, self.mask)
        return self.features[contrast]

    def validate(self, ref, exclude_roi):
        if ref is not self.source or (tuple(exclude_roi) if exclude_roi else None) != self.roi:
            raise ValueError('主图或选区已改变，请重新创建对齐任务')


def estimate_alignment(ref, image, exclude_roi=None, *, reference_cache=None):
    if image.shape != ref.shape:
        raise ValueError('请选择相同尺寸、相同方向的一组照片')
    cache = reference_cache if reference_cache is not None else AlignmentReference(ref, exclude_roi)
    cache.validate(ref, exclude_roi)
    h, w = ref.shape[:2]
    size, a, mask = cache.size, cache.gray, cache.mask
    b = cv2.cvtColor(cv2.resize(image, size, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    def matches_at(contrast):
        detector = cv2.SIFT_create(nfeatures=5000, contrastThreshold=contrast)
        ka, da = cache.detect(contrast, detector)
        kb, db = detector.detectAndCompute(b, mask)
        if da is None or db is None:
            return ka, kb, []
        matcher = cv2.BFMatcher(cv2.NORM_L2)
        forward = matcher.knnMatch(db, da, k=2)
        reverse = matcher.knnMatch(da, db, k=2)
        back = {m.queryIdx:m.trainIdx for pair in reverse if len(pair)==2 for m,n in [pair] if m.distance < .75*n.distance}
        good = [m for pair in forward if len(pair)==2 for m,n in [pair] if m.distance < .75*n.distance and back.get(m.trainIdx)==m.queryIdx]
        return ka, kb, good

    contrast = .025
    ka, kb, good = matches_at(contrast)
    if len(good) < 15:
        # One bounded retry for faint but repeatable background features.
        # Geometry/coverage gates below remain unchanged; never retry a bad fit.
        contrast = .008
        ka, kb, good = matches_at(contrast)
    if not ka or not kb:
        raise ValueError('背景纹理不足，无法可靠对齐；固定机位素材可关闭对齐')
    if len(good) < 15:
        raise ValueError('可靠背景匹配不足，请缩小选区、缩短拍摄间隔或使用固定机位')
    p = np.float32([kb[m.queryIdx].pt for m in good])
    q = np.float32([ka[m.trainIdx].pt for m in good])
    mat, inliers = cv2.estimateAffinePartial2D(p, q, method=cv2.RANSAC, ransacReprojThreshold=1.5, maxIters=3000, confidence=.995)
    if mat is None or inliers.sum() < 12 or inliers.mean() < .40:
        raise ValueError('对齐置信度不足，本次没有生成结果')
    support = q[inliers.ravel().astype(bool)]
    cells = set(map(tuple, np.minimum((support/size*4).astype(int), 3)))
    span = np.ptp(support, axis=0)/size
    if len(cells) < 4 or min(span) < .35:
        raise ValueError('匹配集中在局部主体，无法确认背景对齐；请框选保护主体或改用固定机位')
    # A strong second, spatially broad motion is not random matching noise.
    # One global transform cannot align both planes/objects. Do not silently
    # choose a plane on the photographer's behalf or try local warping.
    primary = inliers.ravel().astype(bool)
    remainder = ~primary
    rival_count = 0
    rival_tested = False
    required = max(24, int(np.ceil(.30*len(good))), int(np.ceil(.65*primary.sum())))
    if remainder.sum() >= required:
        rival_tested = True
        second, second_inliers = cv2.estimateAffinePartial2D(p[remainder], q[remainder],
            method=cv2.RANSAC, ransacReprojThreshold=1.5, maxIters=3000, confidence=.995)
        if second is not None and second_inliers is not None:
            selected = second_inliers.ravel().astype(bool)
            rival_count = int(selected.sum())
            rival_q = q[remainder][selected]
            rival_p = p[remainder][selected]
            rival_cells = set(map(tuple, np.minimum((rival_q/size*4).astype(int), 3)))
            rival_span = np.ptp(rival_q, axis=0)/size
            # Avoid a few multiply oriented SIFT points masquerading as evidence.
            unique = len(np.unique(np.rint(rival_q/2).astype(int), axis=0))
            mismatch = np.linalg.norm(cv2.transform(rival_p[None],mat)[0]-rival_q,axis=1)
            if (rival_count >= required and selected.mean() >= .60 and unique >= 24
                    and len(rival_cells) >= 6 and min(rival_span) >= .35
                    and float(np.median(mismatch)) > 3):
                raise ValueError('检测到两组大范围冲突运动，单一对齐可能产生重影；请框选保护区域，或对固定机位素材关闭对齐')
    zoom = float(np.hypot(mat[0, 0], mat[0, 1]))
    if not .92 < zoom < 1.08:
        raise ValueError('检测到明显变焦或视角变化，暂不支持')
    corners = np.float32([[0,0],[size[0]-1,0],[0,size[1]-1],[size[0]-1,size[1]-1]])
    displacement = np.linalg.norm(cv2.transform(corners[None],mat)[0]-corners,axis=1).max()
    if displacement > .15*max(size):
        raise ValueError('相机移动过大，请使用视角更接近的一组照片')
    residual = np.linalg.norm(cv2.transform(p[None],mat)[0]-q,axis=1)[inliers.ravel().astype(bool)]
    # Refine small subpixel errors only on photometrically consistent background.
    warped = cv2.warpAffine(b, mat, size)
    valid = cv2.warpAffine(np.ones(a.shape,np.float32),mat,size) > .999
    stable = valid & (mask > 0)
    af, bf = a.astype(np.float32)/255, warped.astype(np.float32)/255
    diff = np.abs(af-bf)
    if stable.any():
        stable &= diff <= min(.12, max(.025,float(np.quantile(diff[stable],.8))))
    stable = cv2.erode(stable.astype(np.uint8), np.ones((7,7),np.uint8))
    refined = False
    if stable.sum() > .1*a.size:
        try:
            _, correction = cv2.findTransformECC(af,bf,np.eye(2,3,dtype=np.float32),cv2.MOTION_AFFINE,
                (cv2.TERM_CRITERIA_COUNT|cv2.TERM_CRITERIA_EPS,40,1e-5),stable*255,5)
            delta = cv2.invertAffineTransform(correction)
            shifts = np.linalg.norm(cv2.transform(corners[None],delta)[0]-corners,axis=1)
            candidate = (np.vstack([delta,[0,0,1]]) @ np.vstack([mat,[0,0,1]]))[:2]
            updated = cv2.warpAffine(b,candidate,size).astype(np.float32)/255
            updated_valid = cv2.warpAffine(np.ones(a.shape,np.float32),candidate,size) > .999
            check = (stable > 0) & updated_valid
            if np.isfinite(candidate).all() and shifts.max() < 2 and check.sum() > .1*a.size:
                before = np.mean((af[check]-bf[check])**2)
                after = np.mean((af[check]-updated[check])**2)
                if after < before * .995:
                    mat, refined = candidate, True
        except cv2.error:
            pass  # A failed refinement retains the already validated feature fit.
    # Pixel-center-aware conjugation also handles rounded resize dimensions.
    sx, sy = size[0]/w, size[1]/h
    resize = np.array([[sx,0,(sx-1)/2],[0,sy,(sy-1)/2],[0,0,1]])
    mat = (np.linalg.inv(resize) @ np.vstack([mat,[0,0,1]]) @ resize)[:2]
    return mat, {'method':'SIFT mutual + RANSAC + guarded ECC', 'matches':len(good),
        'inliers':int(inliers.sum()),'support_cells':len(cells),'inlier_ratio':round(float(inliers.mean()),4),
        'feature_residual_px':round(float(np.median(residual))/min(sx,sy),4),
        'subpixel_refined':refined,'excluded_subject':bool(exclude_roi),
        'feature_contrast_threshold':contrast,'low_contrast_retry':contrast < .025,
        'secondary_motion_tested':rival_tested,'secondary_motion_inliers':rival_count}


def temporal_statistics(tile, valid):
    """Exact medians/MAD; avoid masked sorting where every frame is measured.

    The caller has already replaced incomplete RGB observations with NaN.
    A complete pixel has only finite samples, so ordinary median is equivalent
    to nanmedian. Sparse regions keep the previous missing-data reduction.
    """
    complete = valid.all(axis=0)

    def reduce(values, finite):
        median_fn = np.median if finite else np.nanmedian
        median = median_fn(values, axis=0)
        mad = median_fn(np.abs(values - median), axis=0)
        return median, mad

    if complete.all():
        return reduce(tile, True)
    # Splitting a mostly sparse tile would add copying without enough benefit.
    if np.count_nonzero(complete) * 2 < complete.size:
        return reduce(tile, False)
    median = np.empty(tile.shape[1:], dtype=tile.dtype)
    mad = np.empty_like(median)
    median[complete], mad[complete] = reduce(tile[:, complete], True)
    median[~complete], mad[~complete] = reduce(tile[:, ~complete], False)
    return median, mad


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
                    median, mad = temporal_statistics(tile, valid)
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
