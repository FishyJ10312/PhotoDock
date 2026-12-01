from __future__ import annotations

import json
import math
import threading
import uuid
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageCms, ImageOps
from pixels import srgb_image
from core import digest
from version import APP_VERSION
from composition_control import CompositionControl, CompositionCancelled


def warp_exclusion_mask(mask, matrix, shape):
    """Conservatively exclude every output sample touched by a binary source.

    OpenCV's linear interpolation can give a true 1/1024 corner contribution.
    A positive contribution must exclude that measured RGB sample, even when
    below .001. This transports a decision already made by a user or detector;
    it neither thresholds soft model probabilities nor changes RGB/validity
    interpolation, the affine matrix, output grid or source pixel values.
    """
    if not isinstance(mask,np.ndarray) or mask.dtype!=np.bool_ or mask.ndim!=2:
        raise ValueError('排除投影需要已确认的二值遮罩')
    h,w=shape[:2]
    if type(h) not in (int,np.int32,np.int64) or type(w) not in (int,np.int32,np.int64) or h<=0 or w<=0:
        raise ValueError('排除投影目标尺寸无效')
    if matrix is None:
        if mask.shape!=(h,w):raise ValueError('未对齐排除遮罩与目标尺寸不一致')
        return mask
    from alignment_geometry import warp_frame
    try:
        return warp_frame(mask.astype(np.float32),matrix,(w,h),flags=cv2.INTER_LINEAR)>0
    except ValueError as error:
        raise ValueError('排除投影矩阵无效') from error


def read_rgb(path, max_side=4000):
    if type(max_side) is not int or max_side < 1:
        raise ValueError('图像最长边必须为正整数')
    from compose_decode import open_srgb
    # Apply orientation and the embedded profile before any resampling.
    rgb = open_srgb(path, max_side)
    try:
        w, h = rgb.size
        if max(w, h) <= max_side:
            return np.array(rgb)
        scale = max_side / max(w, h)
        size = (max(1, round(w*scale)), max(1, round(h*scale)))
        result = np.empty((size[1], size[0], 3), np.uint8)
        # Preserve the same linear-light area integration and 8-bit output.
        # Release each channel's buffers before allocating the next one.
        for channel in range(3):
            with rgb.getchannel(channel) as channel_image:
                plane = np.asarray(channel_image)
            channel_image.close()
            reduced = cv2.resize(_LINEAR_LUT[plane], size, interpolation=cv2.INTER_AREA)
            del plane
            result[..., channel] = encode(reduced)
            del reduced
        return result
    finally:
        rgb.close()


def validate_roi(roi):
    if not isinstance(roi, list) or len(roi) != 4 or not all(type(n) in (int, float) and math.isfinite(n) and 0 <= n <= 1 for n in roi):
        raise ValueError('请在主图中选择有效区域')
    if roi[2] - roi[0] < .02 or roi[3] - roi[1] < .02:
        raise ValueError('框选区域太小')
    return list(roi)


def region_mask(height, width, roi, feather):
    x1, y1, x2, y2 = int(roi[0]*width), int(roi[1]*height), int(roi[2]*width), int(roi[3]*height)
    if x2 <= x1 or y2 <= y1:
        raise ValueError('选区在当前分辨率下太小')
    mask = np.zeros((height, width), np.float32)
    radius = min(x2-x1, y2-y1) * feather
    if radius <= 0:
        mask[y1:y2, x1:x2] = 1
    else:
        yy, xx = np.ogrid[:y2-y1, :x2-x1]
        distance = np.minimum(np.minimum(xx, x2-x1-1-xx), np.minimum(yy, y2-y1-1-yy))
        alpha = np.clip(distance / radius, 0, 1).astype(np.float32)
        mask[y1:y2, x1:x2] = alpha * alpha * (3 - 2 * alpha)
    return mask


_SRGB_VALUES = np.arange(256, dtype=np.float32) / 255
_LINEAR_LUT = np.where(_SRGB_VALUES <= .04045, _SRGB_VALUES / 12.92,
                       ((_SRGB_VALUES + .055) / 1.055) ** 2.4)


def linear(rgb):
    # Input decoding is explicitly 8-bit sRGB. A lookup avoids several full-frame
    # floating-point temporaries without changing the transfer function.
    return _LINEAR_LUT[rgb]


def encode(x):
    # Bound temporary memory even for the 4000 px export path.
    result = np.empty(x.shape, np.uint8)
    for y in range(0, x.shape[0], 128):
        tile = np.clip(x[y:y+128], 0, 1)
        result[y:y+128] = (255 * np.clip(np.where(tile <= .0031308,
            12.92 * tile, 1.055 * tile ** (1 / 2.4) - .055), 0, 1)).round().astype(np.uint8)
    return result



def protect_reference(blended, ref, roi, feather, ref_linear=None):
    """Blend the selected main-frame region in place with bounded temporaries.

    Composer owns this float32 output. The uint8 reference is read-only. Match
    region_mask's inward smoothstep and arithmetic exactly, but build only a
    128-row slice of the selected rectangle; exterior pixels are untouched.
    """
    h, w = ref.shape[:2]
    x1, y1, x2, y2 = int(roi[0]*w), int(roi[1]*h), int(roi[2]*w), int(roi[3]*h)
    if x2 <= x1 or y2 <= y1:
        raise ValueError('选区在当前分辨率下太小')
    radius = min(x2-x1, y2-y1) * feather
    xx = np.arange(x2-x1)[None, :]
    xdistance = np.minimum(xx, x2-x1-1-xx)
    for y in range(y1, y2, 128):
        end = min(y+128, y2)
        target = blended[y:end, x1:x2]
        source = linear(ref[y:end, x1:x2]) if ref_linear is None else ref_linear[y:end, x1:x2]
        if radius <= 0:
            target[:] = source
        else:
            yy = np.arange(y-y1, end-y1)[:, None]
            distance = np.minimum(xdistance, np.minimum(yy, y2-y1-1-yy))
            alpha = np.clip(distance / radius, 0, 1).astype(np.float32)
            alpha = (alpha * alpha * (3 - 2 * alpha))[..., None]
            target[:] = source*alpha + target*(1-alpha)
    return blended


class AlignmentFramesFailed(ValueError):
    """One or more sources could not be aligned; lists every failed frame."""

    def __init__(self, failures, total, params):
        self.failures = failures
        remaining = total - len(failures)
        minimum = 5 if params.get('fusion') == 'clean' else 2
        self.can_exclude = params.get('mode') == 'long' and remaining >= minimum
        names = '、'.join('第 %d 张（%s）' % (f['index'] + 1, f['name'] or f['id']) for f in failures[:5])
        more = ' 等 %d 张' % len(failures) if len(failures) > 5 else ''
        if self.can_exclude:
            tail = '可在处理记录中逐张 100% 查看，确认后从选片中排除再重新计算；草稿和其他设置保留。'
        elif params.get('mode') == 'portrait':
            tail = '背景是纯色或纹理很少时，可关闭“对齐轻微相机抖动”后重试；也可以先检测闭眼，用多张替换（会逐张脸单独对齐）。'
        else:
            tail = '排除后剩余照片不足 %d 张，请补拍或更换来源后重试。' % minimum
        # Most sources failing usually means a fixed camera whose matches land on
        # moving content (stars, water), not shaken frames worth excluding.
        if params.get('mode') == 'long' and len(failures) * 2 >= total - 1:
            tail += '如果是三脚架固定机位（如星空、流水占满画面），可关闭“对齐轻微相机抖动”后重试。'
        super().__init__('%s%s无法与主图对齐：%s。%s' % (names, more, failures[0]['reason'].rstrip('。'), tail))


def align_to(ref, img, *, exclude_roi=None, linear_output=False, diagnostics=None,
             reference_cache=None, perspective=None, camera_perspective=None, linear_source=None):
    from stacking import AlignmentUncertain, estimate_alignment
    h, w = ref.shape[:2]
    ones = np.ones((h, w), np.float32)
    try:
        mat, report = estimate_alignment(ref, img, exclude_roi, **({'reference_cache':reference_cache} if reference_cache is not None else {}))
        warp = cv2.warpAffine
        if camera_perspective is not None and (report.get('feature_residual_px',0)>1.
                or camera_perspective.verify_every_frame):
            try:
                refined, checked = camera_perspective.estimate(img,baseline=mat)
            except ValueError:
                pass  # Keep the independently accepted affine when no stronger model is proven.
            else:
                mat, report, warp = refined, checked, cv2.warpPerspective
        valid = warp(ones, mat, (w, h), flags=cv2.INTER_LINEAR) > .999
        if valid.mean() < .80:
            raise AlignmentUncertain('对齐后重叠区域不足 80%，请选择更稳定的序列')
    except AlignmentUncertain:
        if perspective is None and camera_perspective is None:
            raise
        mat, report = (perspective if perspective is not None else camera_perspective).estimate(img)
        warp = cv2.warpPerspective
        valid = warp(ones, mat, (w, h), flags=cv2.INTER_LINEAR) > .999
        if valid.mean() < (.60 if perspective is not None else .80):
            raise ValueError('透视对齐后重叠区域不足 60%')
    # Decode gamma before interpolation, and quantize only once at export.
    del ones
    warped = warp(linear(img) if linear_source is None else linear_source, mat, (w, h), flags=cv2.INTER_LINEAR)
    report['coverage_fraction'] = round(float(valid.mean()), 6)
    if diagnostics is not None:
        diagnostics.update(report)
    return (warped if linear_output else encode(warped)), valid, mat.tolist()


def coverage_transition(valid, width, roi_slice):
    """Taper sampling inward and fade the robust correction across both sides."""
    mask = valid.astype(np.uint8)
    inside = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    outside = cv2.distanceTransform(1-mask, cv2.DIST_L2, 5)
    distance_from_seam = np.maximum(inside[roi_slice], outside[roi_slice])
    del mask, outside

    def ease(distance):
        # First valid and first invalid pixels both sit at the seam.
        distance -= 1
        distance /= width
        np.clip(distance, 0, 1, out=distance)
        return distance*distance*(3-2*distance)

    return ease(inside), ease(distance_from_seam)


class Composer:
    alignment_revision = 'masked-camera-perspective-v2'
    control_revision = 'cooperative-stop-v1'

    def __init__(self, library):
        self.lib = library
        self.busy = threading.Lock()
        self.control = CompositionControl()
        from brush_tracking import BrushTracker
        self.tracker = BrushTracker(library, resource_lock=self.busy)

    def job_controls(self):
        return self.control.snapshot()

    @property
    def people_model(self):
        from people_mask import MODEL_PATH
        return MODEL_PATH.is_file()

    def cancel(self, jid):
        with self.lib.operation('compose-cancel'):
            def status():
                rows=self.lib.rows('SELECT status FROM jobs WHERE id=?',(jid,))
                return rows[0]['status'] if rows else None
            def persist():
                self.lib.execute("UPDATE jobs SET status='cancelling' WHERE id=? AND status IN ('queued','running','cancelling')",(jid,))
            return self.control.request_stop(jid,status,persist)

    def submit(self, params):
        with self.lib.operation('compose-submit'):
            return self._submit(params)

    def _submit(self, params):
        if not isinstance(params, dict):
            raise ValueError('合成参数必须为对象')
        ids = params.get('ids', [])
        mode = params.get('mode', 'long')
        if mode == 'sequence':
            # Time composite has its own options and checks; the job bookkeeping is shared.
            import sequence_job
            return self._start(mode, sequence_job.validate(self.lib, params, APP_VERSION))
        if mode not in ('long', 'portrait'):
            raise ValueError('此合成模式尚未开放')
        if not isinstance(ids, list) or not 2 <= len(ids) <= 30 or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
            raise ValueError('选择 2–30 张不重复的照片')
        multi = mode == 'portrait' and params.get('replacements') is not None
        if mode == 'portrait' and not multi and len(ids) != 2:
            raise ValueError('区域救片请选择两张照片：先选主图，再选来源图')
        if multi and len(ids) > 10:
            raise ValueError('合照救片一次最多使用 10 张连拍')
        align, preview = params.get('align', True), params.get('preview', False)
        if type(align) is not bool or type(preview) is not bool:
            raise ValueError('对齐和预览开关须为布尔值')
        output_format = params.get('format', 'jpg')
        if output_format not in ('jpg', 'jpeg', 'png', 'tiff16'):
            raise ValueError('导出格式仅支持 JPEG、PNG 或原尺寸 16 位 TIFF')
        fusion = params.get('fusion', 'smooth')
        if fusion not in ('smooth', 'clean', 'deghost'):
            raise ValueError('请选择连续拖影、清除偶发物体或人物去重影')
        if mode == 'portrait' and fusion != 'smooth':
            raise ValueError('运动处理仅用于长曝光')
        match_exposure = params.get('match_exposure', False)
        if type(match_exposure) is not bool:
            raise ValueError('曝光匹配选项须为布尔值')
        if match_exposure and (mode != 'long' or fusion != 'smooth'):
            raise ValueError('帧间曝光和白平衡匹配目前只用于计算长曝光的连续拖影')
        if output_format == 'tiff16' and (mode != 'long' or fusion != 'smooth'):
            raise ValueError('原尺寸 16 位 TIFF 目前只用于计算长曝光的连续拖影')
        if fusion == 'clean' and len(ids) < 5:
            raise ValueError('清除偶发物体至少需要 5 张照片，建议 8–15 张')
        shadow_cleanup = params.get('shadow_cleanup', False)
        if type(shadow_cleanup) is not bool:
            raise ValueError('暗部残影选项须为布尔值')
        if shadow_cleanup and (mode != 'long' or fusion != 'clean'):
            raise ValueError('暗部残影优先仅用于清除偶发物体')
        remove_people = params.get('remove_people', False)
        if type(remove_people) is not bool:
            raise ValueError('识别人像选项须为布尔值')
        if remove_people and (mode != 'long' or fusion != 'clean'):
            raise ValueError('识别人像并清除仅用于清除偶发物体')
        if remove_people and not self.people_model:
            raise ValueError('当前版本未提供自动人像识别。请关闭该选项，使用框选或画笔继续。')
        from brush_mask import validate_brush
        brush = validate_brush(params.get('remove_brush'), ids)
        tracking_record = self.tracker.resolve(brush['tracking'], ids) if brush and brush.get('tracking') else None
        if brush and (mode != 'long' or fusion != 'clean'):
            raise ValueError('画笔移除仅用于长曝光的清除偶发物体')
        if brush and any(params.get(k) is not None for k in ('clean_roi', 'detail_roi', 'protect_roi')):
            raise ValueError('画笔移除与框选清除、静态细节区、主图保护请选择一种用途')
        if brush and shadow_cleanup and not remove_people:
            raise ValueError('画笔独立移除暂不支持自动暗部残影，请手动涂选阴影或开启识别人像')
        preserve_motion = params.get('preserve_motion', False)
        if type(preserve_motion) is not bool:
            raise ValueError('保留流水选项须为布尔值')
        if preserve_motion and not (remove_people or brush):
            raise ValueError('保留流水需要人像清除或已确认的画笔选区')
        small_people = params.get('small_people', False)
        if type(small_people) is not bool:
            raise ValueError('小人物增强选项须为布尔值')
        if small_people and not remove_people:
            raise ValueError('小人物增强需要先开启识别人像并清除')
        if params.get('clean_roi') is not None and (mode != 'long' or fusion != 'clean'):
            raise ValueError('局部清除仅用于清除偶发物体')
        clean_roi = validate_roi(params['clean_roi']) if params.get('clean_roi') is not None else None
        if clean_roi and params.get('protect_roi') is not None:
            raise ValueError('局部清除与主图保护请选择一种选区用途')
        feather = params.get('feather', 1/12)
        if type(feather) not in (int, float) or not math.isfinite(feather) or not 0 <= feather <= .25:
            raise ValueError('羽化比例须为 0–25%')
        from compose_decode import format_family, supported
        if not all(supported(self.lib.asset(aid)['path']) for aid in ids):
            from compose_decode import UNSUPPORTED_MESSAGE
            raise ValueError(UNSUPPORTED_MESSAGE)
        if len({format_family(self.lib.asset(aid)['path']) for aid in ids}) != 1:
            raise ValueError('ARW 请单独成组合成，不要和 JPEG、PNG、TIFF、HEIF 混选，否则色调不一致')
        assets = []
        dimensions = []
        for aid in ids:
            a = self.lib.asset(aid)
            from compose_decode import UNSUPPORTED_MESSAGE, oriented_size, supported
            if not supported(a['path']):
                raise ValueError(UNSUPPORTED_MESSAGE)
            dimensions.append(oriented_size(a['path']))
            assets.append({'id':aid,'name':a['name'],'sha':a['sha']})
        if len(set(dimensions)) != 1:
            raise ValueError('照片尺寸或 EXIF 方向不一致，请选择同一组照片')
        # Fail in seconds, before decoding anything, if the result cannot be
        # written or the full-size working set would not fit this computer.
        from job_resources import check_disk, check_memory, output_size
        saved_format = 'jpg' if preview or output_format == 'jpeg' else output_format
        out_w, out_h = output_size(*dimensions[0], saved_format, preview)
        check_disk(self.lib.root / 'exports', out_w, out_h, saved_format)
        if saved_format == 'tiff16':
            check_memory(out_w, out_h)
        if brush:
            # Check the exact processing grid, not a thumbnail approximation:
            # subpixel erasing may otherwise hide the last selected fine line.
            from brush_mask import rasterize_frame
            source_w, source_h = dimensions[0]
            scale = min(1., (1400 if preview else 4000 if output_format != 'tiff16' else max(source_w, source_h)) / max(source_w, source_h))
            brush_shape = (max(1, round(source_h*scale)), max(1, round(source_w*scale)))
            if not any(rasterize_frame(brush, aid, brush_shape,
                    base=self.tracker.mask(tracking_record, aid, brush_shape) if tracking_record else None).any()
                    for aid in (ids if tracking_record else [frame['id'] for frame in brush['frames']])):
                raise ValueError('画笔选区已全部擦除，请重新涂选并确认')
        roi = None
        replacements = None
        if multi:
            from group_rescue import validate as validate_replacements
            replacements = validate_replacements(params['replacements'], len(ids), validate_roi)
        elif mode == 'portrait':
            roi = validate_roi(params.get('roi'))
        protect_roi = validate_roi(params['protect_roi']) if mode == 'long' and params.get('protect_roi') is not None else None
        detail_roi = validate_roi(params['detail_roi']) if params.get('detail_roi') is not None else None
        if detail_roi:
            if mode != 'long' or fusion != 'clean' or not remove_people or not preserve_motion or not align:
                raise ValueError('静态细节区需要开启对齐、识别人像并清除和保留流水')
            if protect_roi or clean_roi or shadow_cleanup:
                raise ValueError('静态细节区与主图保护、局部清除、暗部残影请选择一种用途')
            if (detail_roi[2]-detail_roi[0])*(detail_roi[3]-detail_roi[1]) > .25:
                raise ValueError('静态细节区过大，请只框选一处车架、墙面或建筑（不超过画面四分之一）')
        params = {'ids':list(ids),'mode':mode,'align':align,'preview':preview,
                  'format':'jpg' if preview or output_format == 'jpeg' else output_format,
                  'feather':feather,'roi':roi,'replacements':replacements,'protect_roi':protect_roi,'match_exposure':match_exposure,'inputs':assets,'fusion':fusion,'shadow_cleanup':shadow_cleanup,'remove_people':remove_people,'small_people':small_people,'preserve_motion':preserve_motion,'clean_roi':clean_roi,'detail_roi':detail_roi,
                  'comparison_reference':'png_output','input_resampling':'linear_area_v1','version':APP_VERSION}
        if brush is not None:
            params['remove_brush'] = brush
            if tracking_record:
                params['brush_tracking_manifest_sha256'] = self.tracker.manifest_sha256(tracking_record['id'])
        return self._start(mode, params)

    def _start(self, mode, params):
        if not self.busy.acquire(blocking=False):
            raise ValueError('已有合成或画笔追踪任务正在运行，请等待完成')
        jid = uuid.uuid4().hex
        self.control.admit(jid)
        inserted=False
        try:
            self.lib.execute('INSERT INTO jobs(id,mode,status,params,created) VALUES(?,?,?,?,?)',
                             (jid, mode, 'queued', json.dumps(params), datetime.now().isoformat(timespec='seconds')))
            inserted=True
            self.lib.start_task(self._run, (jid, params), 'compose:' + jid)
        except Exception as error:
            try:
                if inserted:self.lib.execute("UPDATE jobs SET status='error',error=? WHERE id=?",('合成未能启动：'+str(error),jid))
            finally:
                self.control.retire(jid)
                self.busy.release()
            raise
        return jid

    def _run_sequence(self, jid, params):
        import sequence_job
        from sequence_composite import SequenceRefused
        cancelled = False
        try:
            self.control.started(jid, lambda: self.lib.execute("UPDATE jobs SET status='running' WHERE id=?", (jid,)))
            out, warnings = sequence_job.run(self, jid, params)
            self.lib.execute("UPDATE jobs SET status='done',progress=1,output=? WHERE id=?", (str(out), jid))
            for code in warnings:
                self.lib.event('时间合成：' + sequence_job.WARNINGS.get(code, code), 'warning')
            self.lib.event(('预览完成：' if params['preview'] else '合成完成：') + '时间合成')
        except CompositionCancelled:
            cancelled = True
        except SequenceRefused as refusal:
            # The code lets the interface offer what helps: an empty shot, a smear, fewer moments.
            self.lib.execute("UPDATE jobs SET status='error',error=?,params=? WHERE id=?",
                             (str(refusal), json.dumps(dict(params, refusal=refusal.code)), jid))
            self.lib.event('时间合成未完成：' + str(refusal), 'warning')
        except Exception as e:
            self.lib.execute("UPDATE jobs SET status='error',error=? WHERE id=?", (str(e), jid))
            self.lib.event('时间合成未完成：' + str(e), 'warning')
        finally:
            try:
                if cancelled:
                    self.lib.execute("UPDATE jobs SET status='cancelled',output='',error='' WHERE id=?", (jid,))
                    self.lib.event('已停止合成，原片、草稿与已完成成片保留', 'info')
            finally:
                self.control.retire(jid)
                self.busy.release()

    def _run(self, jid, params):
        if params.get('mode') == 'sequence':
            return self._run_sequence(jid, params)
        stack = None
        motion_merge = None
        masker = None
        detail = None
        brush = params.get('remove_brush')
        tracking_record = None
        manual_frames = []
        cancelled = False
        try:
            self.control.started(jid,lambda:self.lib.execute("UPDATE jobs SET status='running' WHERE id=?", (jid,)))
            if brush and brush.get('tracking'):
                tracking_record = self.tracker.resolve(brush['tracking'], params['ids'],
                    expected_manifest_sha256=params['brush_tracking_manifest_sha256'])
            ids = params['ids']
            high_depth = params['format'] == 'tiff16' and not params['preview']
            max_side = 1400 if params['preview'] else None if high_depth else 4000
            def load(index):
                self.control.checkpoint(jid,'preparing')
                asset = self.lib.asset(ids[index])
                if digest(asset['path']) != params['inputs'][index]['sha']:
                    raise ValueError('原片内容已变化，请恢复原片或重新导入后合成')
                if high_depth:
                    from compose_decode import open_linear
                    pixels = open_linear(asset['path'], max_side)
                    self.control.checkpoint(jid)
                    # Alignment estimates on an 8-bit rendition; fusion uses full precision.
                    return encode(pixels), pixels
                rgb=read_rgb(asset['path'], max_side)
                self.control.checkpoint(jid)
                return rgb
            ref_linear = None
            if high_depth:
                ref, ref_linear = load(0)
                acc = ref_linear.copy() if params['protect_roi'] else ref_linear
                if not params['protect_roi']:
                    ref_linear = None
            else:
                ref = load(0)
                acc = linear(ref)
            h, w = ref.shape[:2]
            count = np.ones((h, w), np.float32)
            coverage_weight = seam_confidence = None
            clean_roi = params['clean_roi']
            if clean_roi:
                x0,y0,x1,y1 = (int(p*s) for p,s in zip(clean_roi, (w,h,w,h)))
                roi_slice = np.s_[y0:y1,x0:x1]
                transition_width = max(1, round(.012*max(h,w)))
            matrices = [None]
            reports = [{'reference':True}]
            fusion_report = {'method':'linear mean'}
            if params.get('detail_roi'):
                from detail_fusion import DetailRegion
                from native_alignment import detail_bounds
                detail = DetailRegion(ref.shape,detail_bounds(ref.shape,params['detail_roi']),params['feather'],len(ids))
            if params.get('remove_people'):
                self.control.checkpoint(jid,'detecting')
                from people_mask import PersonMasker
                mask_options={'small_people':params.get('small_people',False)}
                if params.get('preserve_motion') and params.get('shadow_cleanup'):
                    mask_options['shadow_support']=True
                masker = PersonMasker(**mask_options)
            if params['fusion'] == 'clean':
                from stacking import TemporalStack
                if masker or brush:
                    from clean_background import BackgroundStack
                    if params.get('preserve_motion'):
                        from people_motion import PersonExcludedMean
                        stack = PersonExcludedMean(len(ids), ref.shape,
                            shadow_cleanup=params['shadow_cleanup'],parent=self.lib.root/'exports')
                    else:
                        stack = BackgroundStack(self.lib.root / 'exports',len(ids),ref.shape,shadow_cleanup=params['shadow_cleanup'])
                    self.control.checkpoint(jid,'detecting' if masker else 'preparing')
                    first_mask=masker.predict(ref) if masker else np.zeros((h,w),bool)
                    self.control.checkpoint(jid)
                    if brush:
                        from brush_mask import rasterize_frame
                        manual = rasterize_frame(brush, ids[0], ref.shape,
                            base=self.tracker.mask(tracking_record, ids[0], ref.shape) if tracking_record else None)
                        manual_frames.append({'id':ids[0], 'source_selected_pixels':int(manual.sum()),
                                              'aligned_selected_pixels':int(manual.sum())})
                        first_mask |= manual
                        del manual
                    shadow_args={}
                    if params.get('preserve_motion') and params.get('shadow_cleanup'):
                        from attached_shadows import map_supports
                        shadow_args['support']=map_supports(getattr(masker,'last_shadow_support',()),None,ref.shape)
                    stack.add(0,acc,np.ones((h,w),bool),first_mask,**shadow_args)
                    if detail is not None:
                        x0,y0,x1,y1=detail.bounds
                        detail.add(0,acc[y0:y1,x0:x1],np.ones(detail.shape[:2],bool),first_mask[y0:y1,x0:x1],
                            diagnostic={'reference':True})
                    del first_mask
                else:
                    stack = TemporalStack(self.lib.root / 'exports',len(ids),ref.shape,shadow_cleanup=params['shadow_cleanup'])
                    stack.add(0,acc,np.ones((h,w),bool))
                if not params.get('clean_roi'):del acc
            if params['fusion'] == 'deghost':
                from deghost import ReferenceMerge
                motion_merge = ReferenceMerge(acc, len(ids))
                del acc
            reference_cache = None
            perspective_options = {}
            if params.get('align', True) and len(ids) > 2:
                from stacking import AlignmentReference
                reference_cache = AlignmentReference(ref, params['protect_roi'] or params['roi'])
                # Local cleanup retains its partial-overlap contract. Masked
                # jobs require the stricter >=80% global perspective contract.
                if params['clean_roi'] and not (masker or brush or detail or params['protect_roi'] or params['shadow_cleanup']):
                    from perspective_alignment import PerspectiveAlignment
                    perspective_options['perspective'] = PerspectiveAlignment(reference_cache.gray, params['clean_roi'])
                elif params['mode']=='long' and not (detail or params['protect_roi']):
                    from camera_perspective import CameraPerspective
                    perspective_options['camera_perspective'] = CameraPerspective(reference_cache,
                        verify_every_frame=bool(masker or brush))
            candidate = None
            rescue_sources = {}
            alignment_failures = []
            exposure_reference = None
            exposure_excluded = []
            if params.get('match_exposure'):
                from exposure_match import sample as exposure_sample
                exposure_reference = exposure_sample(acc)
            rescue_unaligned = set()
            for index, aid in enumerate(ids[1:], 1):
                if params.get('replacements') and not any(r['source'] == index for r in params['replacements']):
                    # Group rescue reads only the frames it takes faces from.
                    reports.append({'method': 'not used as a replacement source'})
                    matrices.append(None)
                    continue
                im = load(index)
                im_linear = None
                if high_depth:
                    im, im_linear = im
                if im.shape != ref.shape:
                    raise ValueError('照片尺寸或方向不一致')
                source_rgb = im if masker else None
                person_mask = None
                report = {'method':'fixed camera; alignment disabled'}
                if params.get('align', True):
                    report = {}
                    self.control.checkpoint(jid,'aligning')
                    try:
                        im, valid, mat = align_to(ref, im,
                            exclude_roi=params['protect_roi'] or params['roi'],
                            linear_output=params['mode']=='long',diagnostics=report,reference_cache=reference_cache,
                            linear_source=im_linear,**perspective_options)
                        im_linear = None
                    except ValueError as error:
                        if params.get('replacements'):
                            # Plain backdrops give whole-frame alignment nothing
                            # to hold on to; each face is still placed by its own
                            # local shift and the result is marked for review.
                            report = {'method': 'whole-frame alignment failed; local face alignment only',
                                      'reason': str(error)}
                            valid, mat = np.ones((h, w), bool), None
                            rescue_unaligned.add(index)
                            reports.append(report)
                            matrices.append(mat)
                            rescue_sources[index] = (linear(im), valid)
                            del source_rgb, im_linear
                            self.control.checkpoint(jid)
                            continue
                        # Keep checking the remaining frames so the user sees
                        # every unalignable source at once; nothing is fused.
                        alignment_failures.append({'index':index,'id':aid,
                            'name':params['inputs'][index].get('name',''),'reason':str(error)})
                        del im, source_rgb, im_linear
                        self.control.checkpoint(jid)
                        self.lib.execute('UPDATE jobs SET progress=? WHERE id=?', (.65 * index / len(ids), jid))
                        continue
                    self.control.checkpoint(jid)
                    if alignment_failures:
                        # A result is no longer possible; only diagnose the rest.
                        del im, valid, source_rgb
                        reports.append(report)
                        self.lib.execute('UPDATE jobs SET progress=? WHERE id=?', (.65 * index / len(ids), jid))
                        continue
                else:
                    valid, mat = np.ones((h, w), bool), None
                    if params['mode'] == 'long':
                        im = linear(im) if im_linear is None else im_linear
                        im_linear = None
                if masker:
                    self.control.checkpoint(jid,'detecting')
                    masker.set_reference_transform(mat)
                    person_mask = masker.predict(source_rgb)
                    self.control.checkpoint(jid)
                    if detail is not None:
                        from native_alignment import estimate_detail_alignment
                        from detail_fusion import sample_region
                        local_mat,local_report=estimate_detail_alignment(ref,source_rgb,mat,params['detail_roi'])
                        if local_report.get('accepted'):
                            local_pixels,local_valid,local_mask=sample_region(source_rgb,person_mask,local_mat,detail.bounds)
                            detail.add(index,local_pixels,local_valid,local_mask,local_mat,local_report)
                            del local_pixels,local_valid,local_mask
                        else:
                            detail.add(index,None,None,None,diagnostic=local_report)
                    del source_rgb
                if brush:
                    from brush_mask import rasterize_frame
                    manual = rasterize_frame(brush, aid, ref.shape,
                        base=self.tracker.mask(tracking_record, aid, ref.shape) if tracking_record else None)
                    source_count = int(manual.sum())
                    # Both masks are in this source's EXIF-oriented coordinates;
                    # combine before applying exactly the image's alignment.
                    if person_mask is None:
                        person_mask = manual
                    else:
                        person_mask |= manual
                    manual_aligned = warp_exclusion_mask(manual, mat, ref.shape)
                    manual_frames.append({'id':aid, 'source_selected_pixels':source_count,
                                          'aligned_selected_pixels':int((manual_aligned & valid).sum())})
                    del manual, manual_aligned
                reports.append(report)
                matrices.append(mat)
                if params['mode'] == 'portrait':
                    if params.get('replacements'):
                        if any(r['source'] == index for r in params['replacements']):
                            rescue_sources[index] = (linear(im), valid)
                    else:
                        candidate = im
                        candidate_valid = valid
                else:
                    if motion_merge:
                        motion_merge.add(index, im, valid)
                    elif stack:
                        if masker or brush:
                            if mat is not None:
                                person_mask = warp_exclusion_mask(person_mask, mat, ref.shape)
                            shadow_args={}
                            if params.get('preserve_motion') and params.get('shadow_cleanup'):
                                from attached_shadows import map_supports
                                shadow_args['support']=map_supports(getattr(masker,'last_shadow_support',()),mat,ref.shape)
                            stack.add(index,im,valid,person_mask,**shadow_args)
                        else:
                            stack.add(index,im,valid)
                        if clean_roi:
                            if report.get('perspective_fallback'):
                                weights, confidence = coverage_transition(valid, transition_width, roi_slice)
                                if coverage_weight is None:
                                    coverage_weight = count.copy()
                                    seam_confidence = confidence
                                else:
                                    np.minimum(seam_confidence, confidence, out=seam_confidence)
                                coverage_weight += weights
                                im *= weights[...,None]
                                acc += im
                                del weights, confidence
                            else:
                                acc += np.where(valid[...,None],im,0)
                                if coverage_weight is not None:
                                    coverage_weight += valid
                    else:
                        if exposure_reference is not None:
                            from exposure_match import apply as apply_gains, channel_gains, sample as exposure_sample
                            gains, match_report = channel_gains(exposure_reference, exposure_sample(im), valid[::4, ::4])
                            if gains is not None:
                                if np.any(gains > 1):
                                    from exposure_match import unclipped
                                    keep = unclipped(im)
                                    match_report['clipped_pixels_excluded'] = int(np.count_nonzero(valid & ~keep))
                                    valid = valid & keep
                                    del keep
                                apply_gains(im, gains)
                            elif match_report.get('out_of_range'):
                                # Averaging an unmatched bracket or flash frame shifts the whole result.
                                match_report['excluded'] = True
                                exposure_excluded.append(index)
                                valid = np.zeros_like(valid)
                            report['exposure_match'] = match_report
                        im *= valid[..., None]
                        acc += im
                    count += valid
                if params['mode'] == 'long':
                    del im
                self.control.checkpoint(jid)
                self.lib.execute('UPDATE jobs SET progress=? WHERE id=?', (.65 * index / len(ids), jid))
            if alignment_failures:
                raise AlignmentFramesFailed(alignment_failures, len(ids), params)
            if exposure_excluded and len(exposure_excluded) == len(ids) - 1:
                from exposure_match import RANGE_TEXT
                raise ValueError('第 ' + '、'.join(str(i + 1) for i in exposure_excluded) +
                                 ' 张与主图曝光差超出自动匹配范围（' + RANGE_TEXT + '），没有可与主图合成的照片。'
                                 '请检查是否开启了包围曝光，或换一张亮度居中的主图，也可以关闭曝光匹配按原样平均。')
            if brush and not any(frame['source_selected_pixels'] for frame in manual_frames):
                raise ValueError('画笔选区已全部擦除，请重新涂选并确认')
            if params['mode'] == 'long':
                self.control.checkpoint(jid,'merging')
                if motion_merge:
                    blended, fusion_report = motion_merge.finish()
                    motion_merge = None
                elif stack:
                    last_progress = [-1]
                    def progress(fraction):
                        self.control.checkpoint(jid,'merging')
                        step = int(fraction*20)
                        if step != last_progress[0]:
                            self.lib.execute('UPDATE jobs SET progress=? WHERE id=?',(.65+.3*fraction,jid))
                            last_progress[0] = step
                    if params.get('preserve_motion') and params.get('shadow_cleanup'):
                        def shadow_reload(index):
                            # load() verifies the full archived-source SHA again.
                            rgb=load(index)
                            if rgb.shape!=ref.shape:
                                raise ValueError('重读原片尺寸已变化')
                            pixels=linear(rgb);mat=matrices[index]
                            if mat is None:
                                return pixels,np.ones((h,w),bool)
                            from alignment_geometry import warp_frame
                            warped=warp_frame(pixels,mat,(w,h),flags=cv2.INTER_LINEAR)
                            coverage=warp_frame(np.ones((h,w),np.float32),mat,(w,h),flags=cv2.INTER_LINEAR)
                            return warped,coverage>.999
                        # No model work is needed while rereading the same pixels.
                        masker.close()
                        blended, fusion_report = stack.finish(progress,shadow_loader=shadow_reload)
                    else:
                        blended, fusion_report = stack.finish(progress)
                else:
                    blended = acc / count[..., None]
                    del acc
                if exposure_reference is not None:
                    fusion_report['exposure_match'] = {
                        'method': 'per-channel median gain on static background; -2 EV to +1 EV, clipped highlights of brighter frames left out',
                        'frames_adjusted': sum(1 for r in reports if r.get('exposure_match', {}).get('applied')),
                        'frames_excluded': list(exposure_excluded),
                        'frames_left_unchanged': [i for i, r in enumerate(reports) if r.get('exposure_match') and not r['exposure_match'].get('applied') and not r['exposure_match'].get('excluded')]}
                    exposure_reference = None
                if masker or brush:
                    fusion_report['exclusion_sampling'] = 'linear_positive_coverage_v1'
                if masker:
                    fusion_report['person_model'] = masker.recipe()
                if brush:
                    from brush_mask import brush_summary
                    fusion_report['manual_brush'] = brush_summary(brush, manual_frames)
                    if tracking_record:
                        fusion_report['manual_brush']['tracking_review'] = {
                            'method': tracking_record['method'], 'flow_side': tracking_record['flow_side'],
                            'mask_side': tracking_record['mask_side'], 'uncertain_used_for_removal': False,
                            'frames': [{k: f[k] for k in ('id', 'selected_pixels', 'uncertain_pixels', 'review_required')}
                                       for f in tracking_record['frames']]}
                    if not masker:
                        fusion_report['method'] = ('manual-source-excluded continuous linear mean'
                                                  if params.get('preserve_motion')
                                                  else 'manual-source-excluded RGB consensus linear mean')
                if clean_roi:
                    mean = acc / (count if coverage_weight is None else coverage_weight)[...,None]
                    mask = region_mask(h, w, clean_roi, params['feather'])[roi_slice][...,None]
                    if seam_confidence is not None:
                        # MAD can change abruptly as a source enters coverage.
                        # Return to the continuous mean at the seam before applying ROI feather.
                        mask *= seam_confidence[...,None]
                        fusion_report['coverage_transition'] = {
                            'method':'linear-light coverage ramp and seam-local robust blend',
                            'width_pixels':transition_width, 'independent_of_roi_feather':True}
                        del coverage_weight, seam_confidence
                    mean[roi_slice] += (blended[roi_slice]-mean[roi_slice])*mask
                    blended=mean
                    del mean,acc,mask
                if params['protect_roi']:
                    protect_reference(blended, ref, params['protect_roi'], params['feather'],
                                      **({'ref_linear': ref_linear} if ref_linear is not None else {}))
                    ref_linear = None
                if detail is not None:
                    fusion_report['static_detail_region']=detail.finish(blended)
                # Average only measured pixels. A reference-only border stays reference.
                result = encode(blended)
                if high_depth:
                    from hidepth import encode16
                    result_high = encode16(blended)
            elif params.get('replacements'):
                from group_rescue import replace_regions
                rescued, replacement_reports = replace_regions(linear(ref), rescue_sources, params['replacements'],
                                                               params['feather'], region_mask, encode,
                                                               unaligned=rescue_unaligned)
                rescue_sources.clear()
                fusion_report = {'method': 'per-region real-pixel replacement with local alignment and ring colour match',
                                 'replacements': replacement_reports,
                                 # Every region to look at in 100% and why (seam,
                                 # low local-shift confidence, alignment fallback).
                                 'needs_review': [{'region': i, **({'person': r['person']} if 'person' in r else {}),
                                                   'reasons': r['review']}
                                                  for i, r in enumerate(replacement_reports) if r['review']],
                                 'global_alignment_failed_sources': sorted(rescue_unaligned)}
                result = encode(rescued)
                del rescued
            else:
                x1, y1, x2, y2 = params['roi']
                x1, x2 = int(x1 * w), int(x2 * w)
                y1, y2 = int(y1 * h), int(y2 * h)
                if not candidate_valid[y1:y2, x1:x2].all():
                    raise ValueError('来源图未覆盖整个选区，请调整选区或关闭对齐')
                # Feather inward; selected-region pixels never leak into invalid
                # warped borders or change pixels outside the user's rectangle.
                mask = region_mask(h, w, params['roi'], params['feather'])[..., None]
                # Deliberately conservative: real pixels, no synthetic faces or identity inference.
                result = encode(linear(candidate) * mask + linear(ref) * (1 - mask))
            coverage_min,coverage_max = int(count.min()),int(count.max())
            self.control.checkpoint(jid,'merging')
            if 'acc' in locals():
                del acc
            del count
            if 'blended' in locals():
                del blended
            if candidate is not None:
                del candidate
            profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
            options = {'format':'PNG'} if params['format']=='png' else {'format':'TIFF16'} if high_depth else {'format':'JPEG','quality':88 if params['preview'] else 97,'subsampling':0}
            recipe = dict(params, transforms=matrices, width=w, height=h,
                          version=APP_VERSION, alignment_revision=self.alignment_revision,
                          color_space='sRGB',working_bits=32, input_bits=16 if high_depth else 8, output_bits=16 if high_depth else 8,
                          full_size=high_depth,
                          alignment=reports, fusion_report=fusion_report,
                          reference={'format':'png','width':w,'height':h,'resolution':'output'},
                          coverage_min=coverage_min,coverage_max=coverage_max,
                          note=(('主图选区已按双向运动传播，逐来源使用确认后的红色遮罩与手工修正；琥珀候选未用于清除，新露出的腿脚、轮架及独立阴影仍须检查。' if tracking_record else '画笔只排除对应来源中确认涂选的像素，不自动跟踪到其他帧。')+'全部来源均被遮住时保留原采样，请检查残留。' if brush else '')+('已启用保留流水：排除人像后平均所有可见背景，不剔除水花变化；漏识别人像及阴影仍可能残留，遮挡处的有效曝光时间较短。' if params.get('preserve_motion') else '')+('人像排除后从其他帧的真实背景融合；所有帧均被遮挡时保留原采样，不进行补画。' if params.get('remove_people') else '')+('仅在清除选区内去人，选区外保留连续拖影。' if params.get('clean_roi') else '')+('静态细节区单独对齐和平均通过本区校验的真实来源；每像素至少三份有效未被模型排除的采样，支持不足保留原融合；框外保持原连续融合，不补画或锐化。' if params.get('detail_roi') else '')+('人物去重影以选片第 1 张的姿态为准，在背景一致处累积降噪；不移除主图人物，不重建未露出的背景，运动处可能保留主图噪点或模糊。' if params['fusion']=='deghost' else '')+'对齐避开保护／合照替换选区；保护区域取主图。'+('线性光 32 位浮点融合，按来源原有精度读取（16 位 TIFF/PNG、HEIF、RAW），原尺寸输出 16 位 TIFF（sRGB，内嵌配置）。' if high_depth else '线性光 32 位浮点融合，输入与输出 8 位。')+(('保留流水逐帧累积；已启用附着阴影检查，只对有限脚部区域重读已核验原片并使用临时局部缓存。' if params.get('shadow_cleanup') else '保留流水使用内存逐帧累积，无整组图像磁盘缓存。') if params.get('preserve_motion') else '普通清除临时缓存为 16 位浮点。')+('预览 1400px，成片为原尺寸。' if high_depth else '预览 1400px，成片最长边 4000px。')+('人像清除需要至少一帧露出真实背景，更多清晰采样更可靠。' if params.get('remove_people') else '普通清除适合背景在多数帧可见的静态场景。')+('需要水流拖影时使用连续拖影、保留流水选项，或将水面留在局部清除选区之外。' if not params.get('preserve_motion') else ''))
            from export_bundle import save_export_bundle
            self.control.begin_save(jid)
            out = save_export_bundle(self.lib.root / 'exports', jid, result_high if high_depth else result, ref, recipe, options, profile,
                                     display=result if high_depth else None)
            self.lib.execute("UPDATE jobs SET status='done',progress=1,output=? WHERE id=?", (str(out), jid))
            if fusion_report.get('exposure_match', {}).get('frames_excluded'):
                self.lib.event('曝光匹配：第 ' + '、'.join(str(i + 1) for i in fusion_report['exposure_match']['frames_excluded']) +
                               ' 张与主图曝光差超出自动匹配范围，未参与合成', 'warning')
            if fusion_report.get('fallback_pixels', 0):
                self.lib.event(f"清除模式有 {fusion_report['fallback_pixels']} 个像素缺少一致采样，已保留主图，请检查残影", 'warning')
            self.lib.event(('预览完成：' if params['preview'] else '合成完成：') + ('计算长曝光' if params['mode'] == 'long' else '合照区域救片'))
        except CompositionCancelled:
            cancelled = True
        except AlignmentFramesFailed as e:
            recorded = dict(params, alignment_failures=e.failures, alignment_can_exclude=e.can_exclude)
            self.lib.execute("UPDATE jobs SET status='error',error=?,params=? WHERE id=?",
                             (str(e), json.dumps(recorded), jid))
            self.lib.event('合成未完成：' + str(e), 'warning')
        except Exception as e:
            self.lib.execute("UPDATE jobs SET status='error',error=? WHERE id=?", (str(e), jid))
            self.lib.event('合成未完成：' + str(e), 'warning')
        finally:
            cleanup_errors=[]
            for resource in (masker,stack,detail):
                if resource is not None:
                    try:resource.close()
                    except Exception as cleanup_error:cleanup_errors.append(str(cleanup_error))
            try:
                if cancelled:
                    warning=('已停止计算，部分临时资源未能清理：'+'；'.join(cleanup_errors)) if cleanup_errors else ''
                    self.lib.execute("UPDATE jobs SET status='cancelled',output='',error=? WHERE id=?",(warning,jid))
                    self.lib.event('已停止合成，原片、草稿与已完成成片保留', 'info')
                if cleanup_errors:
                    self.lib.event('导出临时资源待检查：'+'；'.join(cleanup_errors), 'warning')
            finally:
                self.control.retire(jid)
                self.busy.release()
