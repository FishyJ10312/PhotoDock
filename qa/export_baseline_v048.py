"""Frozen v0.4.8 imaging module for generated export failure comparisons."""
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
from core import digest, atomic_json, sync_directory


def read_rgb(path, max_side=4000):
    if type(max_side) is not int or max_side < 1:
        raise ValueError('图像最长边必须为正整数')
    with Image.open(path) as src:
        # Apply orientation and the embedded profile before any resampling.
        try:
            rgb = srgb_image(src, None)
        finally:
            # The context manager closes the file, but retains decoded pixels.
            # srgb_image returns an independent image; release the source core.
            src.close()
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


def align_to(ref, img, *, exclude_roi=None, linear_output=False, diagnostics=None):
    from stacking import estimate_alignment
    mat, report = estimate_alignment(ref, img, exclude_roi)
    h, w = ref.shape[:2]
    # Decode gamma before interpolation, and quantize only once at export.
    warped = cv2.warpAffine(linear(img), mat, (w, h), flags=cv2.INTER_LINEAR)
    coverage = cv2.warpAffine(np.ones((h, w), np.float32), mat, (w, h), flags=cv2.INTER_LINEAR)
    valid = coverage > .999
    report['coverage_fraction'] = round(float(valid.mean()), 6)
    if valid.mean() < .80:
        raise ValueError('对齐后重叠区域不足 80%，请选择更稳定的序列')
    if diagnostics is not None:
        diagnostics.update(report)
    return (warped if linear_output else encode(warped)), valid, mat.tolist()


class Composer:
    def __init__(self, library):
        self.lib = library
        self.busy = threading.Lock()

    def submit(self, params):
        with self.lib.operation('compose-submit'):
            return self._submit(params)

    def _submit(self, params):
        if not isinstance(params, dict):
            raise ValueError('合成参数必须为对象')
        ids = params.get('ids', [])
        mode = params.get('mode', 'long')
        if mode not in ('long', 'portrait'):
            raise ValueError('此合成模式尚未开放')
        if not isinstance(ids, list) or not 2 <= len(ids) <= 30 or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
            raise ValueError('选择 2–30 张不重复的照片')
        if mode == 'portrait' and len(ids) != 2:
            raise ValueError('区域救片请选择两张照片：先选主图，再选来源图')
        align, preview = params.get('align', True), params.get('preview', False)
        if type(align) is not bool or type(preview) is not bool:
            raise ValueError('对齐和预览开关须为布尔值')
        output_format = params.get('format', 'jpg')
        if output_format not in ('jpg', 'jpeg', 'png'):
            raise ValueError('导出格式仅支持 JPEG 或 PNG')
        fusion = params.get('fusion', 'smooth')
        if fusion not in ('smooth', 'clean'):
            raise ValueError('请选择连续拖影或清除偶发物体')
        if mode == 'portrait' and fusion != 'smooth':
            raise ValueError('清除偶发物体仅用于长曝光')
        if fusion == 'clean' and len(ids) < 5:
            raise ValueError('清除偶发物体至少需要 5 张照片，建议 8–15 张')
        shadow_cleanup = params.get('shadow_cleanup', False)
        if type(shadow_cleanup) is not bool:
            raise ValueError('暗部残影选项须为布尔值')
        if shadow_cleanup and (mode != 'long' or fusion != 'clean'):
            raise ValueError('暗部残影优先仅用于清除偶发物体')
        feather = params.get('feather', 1/12)
        if type(feather) not in (int, float) or not math.isfinite(feather) or not 0 <= feather <= .25:
            raise ValueError('羽化比例须为 0–25%')
        assets = []
        dimensions = []
        for aid in ids:
            a = self.lib.asset(aid)
            if Path(a['path']).suffix.lower() not in ('.jpg', '.jpeg', '.png', '.tif', '.tiff'):
                raise ValueError('合成 v1 仅支持 JPEG、PNG、TIFF；RAW 可接收归档')
            with Image.open(a['path']) as source:
                size = source.size
                if source.getexif().get(274, 1) in (5,6,7,8):
                    size = (size[1],size[0])
                dimensions.append(size)
            assets.append({'id':aid,'name':a['name'],'sha':a['sha']})
        if len(set(dimensions)) != 1:
            raise ValueError('照片尺寸或 EXIF 方向不一致，请选择同一组照片')
        roi = None
        if mode == 'portrait':
            roi = validate_roi(params.get('roi'))
        protect_roi = validate_roi(params['protect_roi']) if mode == 'long' and params.get('protect_roi') is not None else None
        params = {'ids':list(ids),'mode':mode,'align':align,'preview':preview,
                  'format':'jpg' if preview or output_format == 'jpeg' else output_format,
                  'feather':feather,'roi':roi,'protect_roi':protect_roi,'inputs':assets,'fusion':fusion,'shadow_cleanup':shadow_cleanup,
                  'comparison_reference':'png_output','input_resampling':'linear_area_v1','version':'0.4.8'}
        if not self.busy.acquire(blocking=False):
            raise ValueError('已有合成任务正在运行，请等待完成')
        jid = uuid.uuid4().hex
        try:
            self.lib.execute('INSERT INTO jobs(id,mode,status,params,created) VALUES(?,?,?,?,?)',
                             (jid, mode, 'queued', json.dumps(params), datetime.now().isoformat(timespec='seconds')))
            self.lib.start_task(self._run, (jid, params), 'compose:' + jid)
        except Exception:
            self.busy.release()
            raise
        return jid

    def _run(self, jid, params):
        stack = None
        try:
            self.lib.execute("UPDATE jobs SET status='running' WHERE id=?", (jid,))
            ids = params['ids']
            max_side = 1400 if params['preview'] else 4000
            def load(index):
                asset = self.lib.asset(ids[index])
                if digest(asset['path']) != params['inputs'][index]['sha']:
                    raise ValueError('原片内容已变化，请恢复原片或重新导入后合成')
                return read_rgb(asset['path'], max_side)
            ref = load(0)
            h, w = ref.shape[:2]
            acc = linear(ref)
            count = np.ones((h, w), np.float32)
            matrices = [None]
            reports = [{'reference':True}]
            fusion_report = {'method':'linear mean'}
            if params['fusion'] == 'clean':
                from stacking import TemporalStack
                stack = TemporalStack(self.lib.root / 'exports',len(ids),ref.shape,shadow_cleanup=params['shadow_cleanup'])
                stack.add(0,acc,np.ones((h,w),bool))
                del acc
            candidate = None
            for index, aid in enumerate(ids[1:], 1):
                im = load(index)
                if im.shape != ref.shape:
                    raise ValueError('照片尺寸或方向不一致')
                report = {'method':'fixed camera; alignment disabled'}
                if params.get('align', True):
                    report = {}
                    im, valid, mat = align_to(ref, im,
                        exclude_roi=params['protect_roi'] or params['roi'],
                        linear_output=params['mode']=='long',diagnostics=report)
                else:
                    valid, mat = np.ones((h, w), bool), None
                    if params['mode'] == 'long':
                        im = linear(im)
                reports.append(report)
                matrices.append(mat)
                if params['mode'] == 'portrait':
                    candidate = im
                    candidate_valid = valid
                else:
                    if stack:
                        stack.add(index,im,valid)
                    else:
                        im *= valid[..., None]
                        acc += im
                    count += valid
                if params['mode'] == 'long':
                    del im
                self.lib.execute('UPDATE jobs SET progress=? WHERE id=?', (.65 * index / len(ids), jid))
            if params['mode'] == 'long':
                if stack:
                    last_progress = [-1]
                    def progress(fraction):
                        step = int(fraction*20)
                        if step != last_progress[0]:
                            self.lib.execute('UPDATE jobs SET progress=? WHERE id=?',(.65+.3*fraction,jid))
                            last_progress[0] = step
                    blended, fusion_report = stack.finish(progress)
                else:
                    blended = acc / count[..., None]
                    del acc
                if params['protect_roi']:
                    mask = region_mask(h, w, params['protect_roi'], params['feather'])[..., None]
                    blended = linear(ref)*mask + blended*(1-mask)
                # Average only measured pixels. A reference-only border stays reference.
                result = encode(blended)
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
            if 'acc' in locals():
                del acc
            del count
            if 'blended' in locals():
                del blended
            if candidate is not None:
                del candidate
            out = self.lib.root / 'exports' / (jid + '.' + params['format'])
            tmp = out.with_name('.' + jid + '.part')
            profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
            options = {'format':'PNG'} if params['format']=='png' else {'format':'JPEG','quality':88 if params['preview'] else 97,'subsampling':0}
            with tmp.open('xb') as output:
                Image.fromarray(result).save(output, icc_profile=profile, **options)
                output.flush()
                import os
                os.fsync(output.fileno())
            os.replace(tmp, out)
            sync_directory(out.parent)
            reference_path = out.with_name(jid + '.reference.png')
            reference_tmp = out.with_name('.' + jid + '.reference.part')
            with reference_tmp.open('xb') as output:
                Image.fromarray(ref).save(output,format='PNG',icc_profile=profile)
                output.flush()
                os.fsync(output.fileno())
            os.replace(reference_tmp,reference_path)
            sync_directory(reference_path.parent)
            recipe = dict(params, transforms=matrices, width=w, height=h,
                          version='0.4.8', color_space='sRGB',working_bits=32, input_bits=8, output_bits=8,
                          alignment=reports, fusion_report=fusion_report,
                          reference={'format':'png','width':w,'height':h,'resolution':'output'},
                          coverage_min=coverage_min,coverage_max=coverage_max,
                          note='对齐避开选区；保护区域取主图。线性光 32 位浮点融合，清除模式临时缓存为 16 位浮点；输入与输出 8 位。预览 1400px，成片最长边 4000px。清除模式仅适合背景在多数帧可见的静态场景，不适合连续水流拖影。')
            atomic_json(out.with_suffix('.json'), recipe)
            self.lib.execute("UPDATE jobs SET status='done',progress=1,output=? WHERE id=?", (str(out), jid))
            if fusion_report.get('fallback_pixels', 0):
                self.lib.event(f"清除模式有 {fusion_report['fallback_pixels']} 个像素缺少一致采样，已保留主图，请检查残影", 'warning')
            self.lib.event(('预览完成：' if params['preview'] else '合成完成：') + ('计算长曝光' if params['mode'] == 'long' else '合照区域救片'))
        except Exception as e:
            self.lib.execute("UPDATE jobs SET status='error',error=? WHERE id=?", (str(e), jid))
            self.lib.event('合成未完成：' + str(e), 'warning')
        finally:
            try:
                if stack is not None:
                    stack.close()
                for key in ('tmp','reference_tmp'):
                    if key in locals():
                        try:
                            locals()[key].unlink(missing_ok=True)
                        except OSError as cleanup_error:
                            self.lib.event('导出临时文件待检查：' + str(cleanup_error),'warning')
            except OSError as cleanup_error:
                self.lib.event('导出临时文件待检查：' + str(cleanup_error), 'warning')
            finally:
                self.busy.release()
