"""Source-bound brush propagation, not person recognition or generated repair.

Only two RGB frames, two low-resolution flow fields and one source mask are
needed at a time. The displacement field is estimated at <=1600 px; the user's
mask is transported on its original <=4000 px editing grid in 128-row tiles.
Unreliable candidates are shown separately and never silently used to exclude
source pixels from a composition.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import threading
import uuid
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from core import digest

FLOW_SIDE = 1600
MASK_SIDE = 4000
STATE_CACHE_LIMIT = 32
_ID = re.compile(r'^[0-9a-f]{32}$')


def _gray(rgb):
    h, w = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    scale = min(1., FLOW_SIDE / max(h, w))
    if scale < 1:
        gray = cv2.resize(gray, (max(1, round(w * scale)), max(1, round(h * scale))),
                          interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(gray)


def propagate_pair(previous_rgb, target_rgb, previous_mask, previous_uncertain=None):
    """Return (trusted_mask, uncertain_candidate, diagnostics), source coords.

    This transports only selected observations. It cannot invent a newly
    visible wheel, separately moving shadow or unseen body part. Both the
    backward/forward correspondence and local brightness must agree. A failed
    path remains uncertain in subsequent frames rather than regaining trust.
    """
    if (not isinstance(previous_rgb, np.ndarray) or previous_rgb.dtype != np.uint8
            or previous_rgb.ndim != 3 or previous_rgb.shape[2] != 3
            or target_rgb.dtype != np.uint8 or target_rgb.shape != previous_rgb.shape
            or max(previous_rgb.shape[:2]) > MASK_SIDE):
        raise ValueError('追踪需要同尺寸、最长边不超过 4000px 的 RGB 编辑图')
    h, w = previous_rgb.shape[:2]
    if previous_mask.shape != (h, w) or (previous_uncertain is not None and previous_uncertain.shape != (h, w)):
        raise ValueError('追踪选区与来源照片尺寸不一致')
    source = np.asarray(previous_mask, dtype=np.uint8)
    candidate_source = source if previous_uncertain is None else np.logical_or(source, previous_uncertain).astype(np.uint8)
    if not candidate_source.any():
        empty = np.zeros((h, w), bool)
        return empty, empty.copy(), {'method': 'bidirectional DIS flow; native mask tiles',
                                    'selected_pixels': 0, 'uncertain_pixels': 0,
                                    'review_required': True, 'empty_source': True}
    a, b = _gray(previous_rgb), _gray(target_rgb)
    lh, lw = a.shape
    engine = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    # Avoid temporal initialisation from an unrelated frame/previous task.
    forward = engine.calc(a, b, None)
    backward = engine.calc(b, a, None)
    yy, xx = np.mgrid[:lh, :lw].astype(np.float32)
    sx, sy = xx + backward[..., 0], yy + backward[..., 1]
    returned = cv2.remap(forward, sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    cycle = np.linalg.norm(backward + returned, axis=2)
    brightness = cv2.remap(a, sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    # Unknown correspondences are not converted into larger exclusion boxes.
    reliable = ((sx >= 0) & (sx <= lw - 1) & (sy >= 0) & (sy <= lh - 1)
                & np.isfinite(cycle) & (cycle <= 1.5)
                & (np.abs(brightness.astype(np.int16) - b.astype(np.int16)) <= 28))
    del forward, returned, brightness, cycle, yy, xx, sx, sy
    trusted = np.zeros((h, w), np.uint8)
    uncertain = np.zeros((h, w), np.uint8)
    x_native = np.arange(w, dtype=np.float32)[None, :]
    for y in range(0, h, 128):
        end = min(h, y + 128)
        gx = np.broadcast_to((x_native + .5) * (lw / w) - .5, (end - y, w)).copy()
        gy = np.broadcast_to((np.arange(y, end, dtype=np.float32)[:, None] + .5) * (lh / h) - .5, (end - y, w)).copy()
        local_flow = cv2.remap(backward, gx, gy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        valid = cv2.remap(reliable.astype(np.uint8), gx, gy, cv2.INTER_NEAREST,
                          borderMode=cv2.BORDER_CONSTANT).astype(bool)
        mx = x_native + local_flow[..., 0] * (w / lw)
        my = np.arange(y, end, dtype=np.float32)[:, None] + local_flow[..., 1] * (h / lh)
        candidate = cv2.remap(candidate_source, mx, my, cv2.INTER_NEAREST,
                              borderMode=cv2.BORDER_CONSTANT).astype(bool)
        known = cv2.remap(source, mx, my, cv2.INTER_NEAREST,
                          borderMode=cv2.BORDER_CONSTANT).astype(bool) & valid
        trusted[y:end] = known
        uncertain[y:end] = candidate & ~known
    return trusted.astype(bool), uncertain.astype(bool), {
        'method': 'bidirectional DIS flow; native mask tiles',
        'flow_width': lw, 'flow_height': lh, 'mask_width': w, 'mask_height': h,
        'selected_pixels': int(trusted.sum()), 'uncertain_pixels': int(uncertain.sum()),
        'review_required': True, 'newly_visible_parts_inferred': False,
        'uncertain_pixels_used_for_removal': False,
    }


def _json_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def _safe_id(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError('追踪记录编号无效')
    return value


class BrushTracker:
    """Immutable result files plus a single registered, cancellable worker."""
    def __init__(self, library, *, resource_lock=None):
        self.lib = library
        self.root = library.root / 'brush-tracks'
        self.lock = threading.RLock()
        # Composer passes its own lock. Admission is atomic across tracking and
        # compositing, so independent UI actions cannot add their peak memory.
        self.busy = resource_lock if resource_lock is not None else threading.Lock()
        self.states = {}
        self.cancel_flags = {}

    def _directory(self, tid):
        _safe_id(tid)
        if self.root.is_symlink() or (self.root.exists() and not self.root.is_dir()):
            raise ValueError('追踪缓存位置不再是独立普通目录')
        p = self.root / tid
        if p.is_symlink():
            raise ValueError('追踪缓存位置无效')
        return p

    def submit(self, request):
        from brush_mask import validate_brush, rasterize_frame
        with self.lib.operation('brush-track-submit'):
            if not isinstance(request, dict) or set(request) != {'ids', 'remove_brush'}:
                raise ValueError('追踪参数须包含本次选片和主图涂选')
            ids = request['ids']
            if (not isinstance(ids, list) or not 5 <= len(ids) <= 30
                    or not all(isinstance(a, str) and _ID.fullmatch(a) for a in ids)
                    or len(set(ids)) != len(ids)):
                raise ValueError('追踪请选择 5–30 张不重复的照片')
            brush = validate_brush(request['remove_brush'], ids)
            if brush is None or 'tracking' in brush or len(brush['frames']) != 1 or brush['frames'][0]['id'] != ids[0]:
                raise ValueError('请只在主图涂选，再开始自动追踪')
            inputs, dimensions = [], []
            for aid in ids:
                asset = self.lib.asset(aid)
                p = Path(asset['path'])
                if p.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.tif', '.tiff'):
                    raise ValueError('追踪支持 JPEG、PNG、TIFF')
                st = p.lstat()
                if not stat.S_ISREG(st.st_mode) or st.st_size != asset['bytes']:
                    raise ValueError('原片位置或大小已变化，请重新导入')
                with Image.open(p) as image:
                    size = image.size
                    if image.getexif().get(274, 1) in (5, 6, 7, 8): size = size[::-1]
                if size[0] * size[1] > 80_000_000:
                    raise ValueError('追踪暂支持不超过 8000 万像素的来源照片')
                dimensions.append(size)
                inputs.append({'id': aid, 'sha': asset['sha'], 'bytes': asset['bytes']})
            if len(set(dimensions)) != 1:
                raise ValueError('追踪需要同尺寸与方向的一组照片')
            w, h = dimensions[0]
            scale = min(1., MASK_SIDE / max(w, h))
            shape = (max(1, round(h * scale)), max(1, round(w * scale)))
            if not rasterize_frame(brush, ids[0], shape).any():
                raise ValueError('主图选区已全部擦除，请重新涂选')
            if not self.busy.acquire(blocking=False):
                raise ValueError('已有合成或画笔追踪正在运行，请等待完成后重试')
            tid = uuid.uuid4().hex
            try:
                self.root.mkdir(exist_ok=True)
                directory = self._directory(tid)
                directory.mkdir()
                cancel = threading.Event()
                record = {'id': tid, 'status': 'queued', 'progress': 0., 'error': '',
                          'reference_id': ids[0], 'selection_ids': list(ids),
                          'seed_sha256': hashlib.sha256(_json_bytes(brush)).hexdigest(),
                          'frames': [], 'created': datetime.now().isoformat(timespec='seconds'),
                          'inputs': inputs, 'seed_brush': brush,
                          'method': 'bidirectional DIS flow; native mask tiles',
                          'mask_side': MASK_SIDE, 'flow_side': FLOW_SIDE}
                with self.lock:
                    self.states[tid] = record
                    self.cancel_flags[tid] = cancel
                    self._trim_states()
                self.lib.start_task(self._run, (tid, brush, inputs, cancel), 'brush-track:' + tid)
            except Exception:
                self.busy.release()
                raise
            return self.state(tid)

    def _save_mask(self, tid, aid, name, mask):
        file = self._directory(tid) / (aid + '.' + name + '.png')
        with Image.fromarray(mask.astype(np.uint8) * 255) as image:
            image.save(file, format='PNG')
        return digest(file)

    def _run(self, tid, brush, inputs, cancel):
        from imaging import read_rgb
        from brush_mask import rasterize_frame
        try:
            with self.lock: self.states[tid]['status'] = 'running'
            def load(item):
                if cancel.is_set(): raise InterruptedError('追踪已取消，已提交的成片任务不受影响')
                asset = self.lib.asset(item['id'])
                p = Path(asset['path']); before = p.lstat()
                if (not stat.S_ISREG(before.st_mode) or before.st_size != item['bytes']
                        or asset['sha'] != item['sha'] or digest(p) != item['sha']):
                    raise ValueError('原片内容或位置已变化，追踪未确认')
                rgb = read_rgb(p, MASK_SIDE)
                after = p.lstat()
                if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns) or digest(p) != item['sha']:
                    raise ValueError('原片在读取期间已变化，追踪未确认')
                return rgb
            previous = load(inputs[0])
            mask = rasterize_frame(brush, inputs[0]['id'], previous.shape)
            uncertain = np.zeros(mask.shape, bool)
            for index, item in enumerate(inputs):
                if cancel.is_set(): raise InterruptedError('追踪已取消，已提交的成片任务不受影响')
                report = {'selected_pixels': int(mask.sum()), 'uncertain_pixels': 0,
                          'review_required': False, 'reference': True}
                if index:
                    current = load(item)
                    mask, uncertain, report = propagate_pair(previous, current, mask, uncertain)
                    previous = current
                frame = dict(report, id=item['id'], width=mask.shape[1], height=mask.shape[0],
                             mask_sha256=self._save_mask(tid, item['id'], 'mask', mask),
                             uncertain_sha256=self._save_mask(tid, item['id'], 'uncertain', uncertain),
                             mask_url=f'/brush-track-mask/{tid}/{item["id"]}/mask',
                             uncertain_url=f'/brush-track-mask/{tid}/{item["id"]}/uncertain')
                with self.lock:
                    self.states[tid]['frames'].append(frame)
                    self.states[tid]['progress'] = (index + 1) / len(inputs)
            if cancel.is_set(): raise InterruptedError('追踪已取消，已提交的成片任务不受影响')
            with self.lock:
                record = json.loads(json.dumps(self.states[tid]))
                record['status'] = 'done'
            directory = self._directory(tid)
            temp = directory / 'result.json.partial'
            temp.write_bytes(_json_bytes(record))
            temp.replace(directory / 'result.json')
            with self.lock: self.states[tid]['status'] = 'done'
        except Exception as error:
            with self.lock:
                self.states[tid].update(status='cancelled' if isinstance(error, InterruptedError) else 'error', error=str(error))
        finally:
            with self.lock:
                self.cancel_flags.pop(tid, None)
                self._trim_states()
            self.busy.release()

    def _trim_states(self):
        # Only the in-memory terminal summaries are bounded. Immutable done
        # masks remain on disk for existing job recipes; never delete those to
        # make room for another draft. Failed/cancelled runs do not block new
        # work after 32 attempts. Derived-cache cleanup is a separate feature.
        while len(self.states) > STATE_CACHE_LIMIT:
            expired = next((key for key, record in self.states.items()
                            if key not in self.cancel_flags and record['status'] in ('done', 'error', 'cancelled')), None)
            if expired is None: break
            self.states.pop(expired)

    def _saved(self, tid):
        p = self._directory(tid) / 'result.json'
        if not p.is_file() or p.is_symlink() or p.stat().st_size > 1024 * 1024:
            raise ValueError('未找到已完成的追踪记录，请重新追踪')
        record = json.loads(p.read_bytes())
        if record.get('id') != tid or record.get('status') != 'done':
            raise ValueError('追踪记录尚未完成')
        return record

    def state(self, tid):
        _safe_id(tid)
        with self.lock:
            record = self.states.get(tid)
            if record is not None:
                self.states.pop(tid)
                self.states[tid] = record
                record = json.loads(json.dumps(record))
        if record is None:
            record = self._saved(tid)
            with self.lock:
                self.states[tid] = json.loads(json.dumps(record))
                self._trim_states()
        # Paths, source hashes and full seed vectors remain server-owned.
        return {k: v for k, v in record.items() if k not in ('inputs', 'seed_brush')}

    def cancel(self, tid):
        _safe_id(tid)
        with self.lock:
            flag = self.cancel_flags.get(tid)
            if flag is not None: flag.set()
        return self.state(tid)

    def close(self):
        with self.lock:
            for flag in self.cancel_flags.values(): flag.set()

    def resolve(self, tracking, ids, *, verify_sources=True, expected_manifest_sha256=None):
        tid = _safe_id(tracking['id'])
        if expected_manifest_sha256 is not None and digest(self._directory(tid) / 'result.json') != expected_manifest_sha256:
            raise ValueError('已确认的追踪记录已变化，未继续成片')
        record = self._saved(tid)
        if (record['reference_id'] != ids[0] or record['selection_ids'] != ids
                or record['seed_sha256'] != tracking['seed_sha256']
                or hashlib.sha256(_json_bytes(record['seed_brush'])).hexdigest() != record['seed_sha256']):
            raise ValueError('追踪对应的主图、选片、顺序或种子已变化，请重新追踪')
        if [frame['id'] for frame in record['frames']] != ids:
            raise ValueError('追踪来源清单不完整')
        if verify_sources:
            for item in record['inputs']:
                asset = self.lib.asset(item['id'])
                if asset['sha'] != item['sha'] or digest(asset['path']) != item['sha']:
                    raise ValueError('追踪后的原片已变化，请重新导入并追踪')
        return record

    def manifest_sha256(self, tid):
        return digest(self._directory(tid) / 'result.json')

    def mask(self, record, aid, shape, *, kind='mask'):
        if kind not in ('mask', 'uncertain'): raise ValueError('未知追踪遮罩')
        entry = next((f for f in record['frames'] if f['id'] == aid), None)
        if entry is None: raise ValueError('追踪不包含这张来源照片')
        p = self._directory(record['id']) / (aid + '.' + kind + '.png')
        if p.is_symlink() or not p.is_file() or digest(p) != entry[kind + '_sha256']:
            raise ValueError('追踪遮罩已变化，请重新追踪')
        with Image.open(p) as image:
            if image.mode != 'L' or image.size != (entry['width'], entry['height']):
                raise ValueError('追踪遮罩尺寸或类型已变化')
            values = np.asarray(image).copy()
        h, w = shape[:2]
        if values.shape != (h, w):
            # A reduced RGB pixel integrates its source area: even a one-pixel
            # spoke contributes foreground. Preserve its exclusion coverage.
            interpolation = cv2.INTER_AREA if h < values.shape[0] or w < values.shape[1] else cv2.INTER_NEAREST
            values = cv2.resize(values, (w, h), interpolation=interpolation)
        return values > 0

    def preview(self, tid, aid, kind):
        _safe_id(aid)
        record = self._saved(tid)
        entry = next((f for f in record['frames'] if f['id'] == aid), None)
        if entry is None: raise ValueError('追踪不包含这张来源照片')
        mask = self.mask(record, aid, (entry['height'], entry['width']), kind=kind)
        rgba = np.zeros((*mask.shape, 4), np.uint8)
        rgba[mask] = (240, 78, 83, 255) if kind == 'mask' else (242, 182, 65, 255)
        with io.BytesIO() as buffer:
            with Image.fromarray(rgba) as image: image.save(buffer, format='PNG')
            return buffer.getvalue()
