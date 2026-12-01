"""Experimental, source-bound removal suggestions. Never edits images or drafts.

Interface: ``run_review(manifest, workspace, cancel=None, progress=None)``.
The manifest binds ordered source identities, reference geometry and immutable
aligned observations. Results require explicit review; they are not approved
for automatic composition. This module is not activated by the running app.
"""
from __future__ import annotations

import hashlib
import fcntl
import json
import os
import re
import shutil
import stat
import threading
import uuid
import zipfile
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

REVISION = 'selected-instance-review-v1'
MAX_PIXELS = 64_000_000
MAX_FRAMES = 64
_SHA = re.compile(r'^[0-9a-f]{64}$')
_ID = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_ACTIVE = set()
_ACTIVE_LOCK = threading.Lock()


class ReviewError(ValueError):
    pass


class ReviewCancelled(Exception):
    pass


def _digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _write_json(path, value):
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    with tmp.open('xb') as stream:
        stream.write(_canonical(value)); stream.flush(); os.fsync(stream.fileno())
    os.replace(tmp, path)


def _cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise ReviewCancelled()


def _manifest(value):
    request = json.loads(_canonical(value))
    allowed = {'version', 'selection', 'sources', 'geometry', 'selection_state',
               'arrays', 'flow_pairs', 'limits'}
    if set(request) - allowed or request.get('version') != 1:
        raise ReviewError('复核任务格式不支持')
    selection = request.get('selection', {})
    ids = selection.get('ids', [])
    if (set(selection) != {'ids', 'reference_id'} or not isinstance(ids, list)
            or not 4 <= len(ids) <= MAX_FRAMES
            or any(not isinstance(v, str) or not _ID.fullmatch(v) for v in ids)
            or len(set(ids)) != len(ids)
            or selection['reference_id'] not in ids):
        raise ReviewError('复核需要冻结的唯一选片编号和主图，至少4帧')
    sources = request.get('sources', [])
    if (len(sources) != len(ids) or any(set(v) != {'id', 'sha256'} for v in sources)
            or [v['id'] for v in sources] != ids
            or any(not _SHA.fullmatch(v.get('sha256', '')) for v in sources)):
        raise ReviewError('来源编号或内容校验与冻结选片不一致')
    if request.get('selection_state') not in ('confirmed', 'research-unconfirmed'):
        raise ReviewError('必须标明原选区是否已确认')
    geometry = request.get('geometry', {})
    if set(geometry) != {'canvas_shape', 'roi', 'binding_sha256'}:
        raise ReviewError('缺少冻结的参考坐标记录')
    canvas, roi = geometry['canvas_shape'], geometry['roi']
    if (len(canvas) != 2 or len(roi) != 4
            or any(type(v) is not int for v in canvas + roi)
            or min(canvas) <= 0 or not _SHA.fullmatch(geometry['binding_sha256'])
            or not (0 <= roi[0] < roi[2] <= canvas[1]
                    and 0 <= roi[1] < roi[3] <= canvas[0])):
        raise ReviewError('参考坐标或处理范围不合法')
    n, h, w = len(ids), roi[3] - roi[1], roi[2] - roi[0]
    if n * h * w > MAX_PIXELS:
        raise ReviewError('复核范围超过当前资源上限，不能自动减少选片')
    arrays = request.get('arrays', {})
    required = {'rgb', 'selected'}
    optional = {'valid', 'protected', 'semantic', 'proposals', 'initial_eligible',
                'background_visible', 'novelty'}
    if not required <= arrays.keys() or set(arrays) - required - optional:
        raise ReviewError('缺少参考帧或目标范围，或包含未知输入')
    pairs = request.get('flow_pairs', [])
    if pairs and len(pairs) != n - 1:
        raise ReviewError('运动记录必须完整对应相邻冻结帧')
    limits = request.setdefault('limits', {})
    if set(limits) - {'workspace_bytes', 'scratch_bytes'}:
        raise ReviewError('未知资源设置')
    for key, default in [('workspace_bytes', 1024**3), ('scratch_bytes', 512*1024**2)]:
        v = limits.setdefault(key, default)
        if type(v) is not int or not 1024 <= v <= 8*1024**3:
            raise ReviewError('复核磁盘额度不合法')
    for descriptor in list(arrays.values()) + pairs:
        if (not isinstance(descriptor, dict) or set(descriptor) != {'path', 'sha256'}
                or not isinstance(descriptor['path'], str)
                or not _SHA.fullmatch(descriptor['sha256'])):
            raise ReviewError('输入必须绑定文件和完整内容校验')
        descriptor['path'] = str(Path(descriptor['path']).resolve(strict=True))
    return request, (n, h, w)


def _owned_cleanup(stage, created):
    """Only unlink inodes created by this attempt; leave unknown files intact."""
    for path, identity in reversed(created):
        try:
            info = path.lstat()
            if (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                    and (info.st_dev, info.st_ino) == identity):
                path.unlink()
        except FileNotFoundError:
            pass
    try:
        stage.rmdir()
        return []
    except OSError:
        return [p.name for p in stage.iterdir()] if stage.exists() else []


def _size(root):
    total = 0
    for p in root.rglob('*'):
        if p.is_symlink():
            raise ReviewError('专用任务目录包含符号链接，已停止写入')
        if p.is_file():
            total += p.stat().st_size
    return total


def _instance_votes(rgb, cores, index, pair, checkpoint):
    n, h, w = cores.shape
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    total = np.zeros((h, w), np.uint8)
    source = np.asarray(rgb[index], np.float32)
    for direction in (-1, 1):
        sx, sy = xx.copy(), yy.copy()
        valid = np.ones((h, w), bool); informative = np.zeros((h, w), bool)
        for step in range(1, 4):
            checkpoint()
            previous, following = index + direction*(step-1), index + direction*step
            if not 0 <= following < n:
                break
            f, back = pair(previous, following)
            def sample(values, x, y):
                return cv2.remap(values, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
            fx, fy = sample(f[..., 0], sx, sy), sample(f[..., 1], sx, sy)
            tx, ty = sx + fx, sy + fy
            bx, by = sample(back[..., 0], tx, ty), sample(back[..., 1], tx, ty)
            current = sample(np.asarray(rgb[previous], np.float32), sx, sy)
            moved = sample(np.asarray(rgb[following], np.float32), tx, ty)
            stationary = sample(np.asarray(rgb[following], np.float32), sx, sy)
            error = np.max(np.abs(moved-current), -1)
            fixed = np.max(np.abs(stationary-current), -1)
            valid &= (tx >= 0) & (ty >= 0) & (tx <= w-1) & (ty <= h-1)
            valid &= np.hypot(fx+bx, fy+by) <= 1.5
            valid &= (error <= 28) & (np.hypot(fx, fy) >= .75)
            informative |= error + 3 < fixed
            endpoint = sample(np.asarray(cores[following], np.float32), tx, ty) > .999
            total += valid & informative & (np.max(np.abs(moved-source), -1) <= 28) & endpoint
            sx, sy = tx, ty
    return total


def run_review(manifest, workspace, *, cancel=None, progress=None):
    """Return a review-only result or safe terminal state, without app mutation.

    Input files stay read-only. Repeats verify source/result hashes before reuse.
    Workspace must be empty or already owned by this module. Cancellation never
    removes unknown files. Resource limits govern derived disk allocations, not
    a promise of an operating-system RSS limit. Existing source geometry is not
    independently revalidated here and no suggestion is automatically applied.
    """
    request, shape = _manifest(manifest)
    n, h, w = shape; workspace = Path(workspace).resolve()
    descriptors = list(request['arrays'].values()) + request.get('flow_pairs', [])
    for desc in descriptors:
        path = Path(desc['path'])
        if path.is_relative_to(workspace) or not path.is_file():
            raise ReviewError('输入必须位于独立任务目录之外')
        if _digest(path) != desc['sha256']:
            raise ReviewError('输入内容已变化，未创建复核结果')
    _cancel(cancel)
    marker = workspace / '.photodock-evidence.json'
    if workspace.exists():
        if not marker.is_file() and any(workspace.iterdir()):
            raise ReviewError('请选择空的专用复核目录')
        if marker.is_symlink() or (marker.exists() and json.loads(marker.read_text()).get('owner') != REVISION):
            raise ReviewError('专用复核目录标记不匹配')
    workspace.mkdir(parents=True, exist_ok=True)
    if not marker.exists():
        _write_json(marker, {'owner': REVISION})
    key = hashlib.sha256(_canonical({'algorithm': REVISION, 'request': request})).hexdigest()
    job = workspace / key
    if job.is_symlink():
        raise ReviewError('任务路径被替换为链接，未开始写入')
    job.mkdir(exist_ok=True)
    lock = job / 'running.lock'; token = uuid.uuid4().hex
    if lock.is_symlink():
        raise ReviewError('任务锁路径不合法')
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | getattr(os,'O_NOFOLLOW',0), 0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise ReviewError('相同复核任务仍在运行') from None
    info=os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:
        os.close(fd);raise ReviewError('任务锁文件不合法')
    # Kernel ownership survives neither process death nor descriptor close.
    # Keep this inode in place: unlinking a held lock could allow a second lock.
    # Completed repeats do not rewrite it, keeping cache hits storage-stable.
    active_key = str(lock)
    with _ACTIVE_LOCK:
        _ACTIVE.add(active_key)
    stage = job / ('.stage-' + token); created = []; mapped = []
    result = job / 'result'; committed = False; allocated_bytes=0; flow_clear=None
    def checkpoint(phase=None, index=None):
        if phase is not None and progress:
            progress(phase, index)
        _cancel(cancel)
    def allocate(name, dtype, dimensions):
        nonlocal allocated_bytes
        p = stage / name
        required_bytes=int(np.prod(dimensions))*np.dtype(dtype).itemsize+65536
        if allocated_bytes+required_bytes > request['limits']['scratch_bytes']:
            raise ReviewError('临时复核数据达到允许额度')
        budget_path=workspace/'budget.lock'
        if budget_path.is_symlink():raise ReviewError('复核目录额度锁不合法')
        budget_fd=os.open(budget_path,os.O_RDWR|os.O_CREAT|getattr(os,'O_NOFOLLOW',0),0o600)
        try:
            fcntl.flock(budget_fd,fcntl.LOCK_EX)
            if _size(workspace)+required_bytes > request['limits']['workspace_bytes']:
                raise ReviewError('复核目录达到允许额度，未清理旧结果')
            if shutil.disk_usage(workspace).free < required_bytes+16*1024**2:
                raise ReviewError('磁盘剩余空间不足')
            arr = np.lib.format.open_memmap(p, mode='w+', dtype=dtype, shape=dimensions)
        finally:
            os.close(budget_fd)
        allocated_bytes+=required_bytes
        info = p.stat(); created.append((p, (info.st_dev, info.st_ino))); mapped.append(arr)
        return arr
    def close_maps():
        for arr in reversed(mapped):
            if getattr(arr, '_mmap', None) is not None and not arr._mmap.closed:
                if arr.flags.writeable:
                    arr.flush()
                arr._mmap.close()
        mapped.clear()
    try:
        frozen = job / 'request.json'
        if frozen.exists() and frozen.read_bytes() != _canonical(request):
            raise ReviewError('冻结任务记录已变化')
        if not frozen.exists():
            _write_json(frozen, request)
        if result.is_symlink():raise ReviewError('旧结果路径被替换为链接')
        if result.exists():
            report = json.loads((result/'report.json').read_text())
            commit=json.loads((result/'commit.json').read_text())
            if (set(report.get('output_sha256',{}))!={'eligible.npy','extra.npy'}
                    or report.get('request_sha256')!=key or commit.get('request_sha256')!=key
                    or commit.get('report_sha256')!=_digest(result/'report.json')
                    or report.get('quality_accepted') is not False
                    or report.get('automatic_application_permitted') is not False
                    or report.get('review_required') is not True
                    or any((result/name).is_symlink() or _digest(result/name)!=sha for name,sha in report['output_sha256'].items())):
                raise ReviewError('旧复核结果校验失败，不会覆盖')
            terminal = {'status':'completed','request_sha256':key}
            state = job/'state.json'
            if state.is_symlink():
                raise ReviewError('复核状态路径被替换为链接')
            try:
                recorded_state = json.loads(state.read_text())
            except (FileNotFoundError, json.JSONDecodeError):
                recorded_state = None
            # A crash after the atomic result rename must not leave a valid
            # completed result permanently displayed as running or failed.
            if recorded_state != terminal:
                _write_json(state, terminal)
            return {'status': 'completed', 'job_id': key, 'cached': True,
                    'report_path': str(result/'report.json'), 'review_required': True}
        required = n*h*w*8 + 16*1024**2
        if required > request['limits']['scratch_bytes']:
            raise ReviewError('临时复核数据超过允许额度')
        if _size(workspace) + required > request['limits']['workspace_bytes']:
            raise ReviewError('复核目录额度不足，未自动删除旧结果')
        if shutil.disk_usage(workspace).free < required + 16*1024**2:
            raise ReviewError('可用磁盘不足，未开始计算')
        os.lseek(fd,0,os.SEEK_SET);os.ftruncate(fd,0)
        os.write(fd,_canonical({'pid':os.getpid(),'token':token}));os.fsync(fd)
        _write_json(job/'state.json',{'status':'running','request_sha256':key})
        stage.mkdir()
        arrays = {}
        types = {'rgb': np.dtype('uint8'), 'novelty': np.dtype('uint16')}
        for name, desc in request['arrays'].items():
            expected_shape = shape + (3,) if name == 'rgb' else shape
            expected_type = types.get(name, np.dtype('bool'))
            path = Path(desc['path'])
            if path.stat().st_size > int(np.prod(expected_shape))*expected_type.itemsize + 65536:
                raise ReviewError('输入数组大小与冻结尺寸不符')
            arr = np.load(path, mmap_mode='r', allow_pickle=False, max_header_size=10000)
            if arr.shape != expected_shape or arr.dtype != expected_type:
                raise ReviewError('输入数组尺寸或类型不一致')
            arrays[name] = arr; mapped.append(arr)
        rgb, selected = arrays['rgb'], arrays['selected']
        valid = arrays.get('valid')
        if valid is None:
            valid = allocate('valid.npy', bool, shape); valid[:] = True
        protected = arrays.get('protected')
        if protected is None:
            protected = allocate('protected.npy', bool, shape); protected[:] = False
        semantic = arrays.get('semantic', selected)
        proposals = arrays.get('proposals')
        initial = arrays.get('initial_eligible')
        if initial is None:
            initial = allocate('initial.npy', bool, shape); initial[:] = valid & ~selected
        if (initial & (~valid | selected)).any():
            raise ReviewError('初始来源范围与原选区或有效像素矛盾')
        witness = arrays.get('background_visible')
        if witness is None:
            witness = allocate('background-visible.npy', bool, shape)
            for i in range(n):
                checkpoint('visibility', i)
                owner = np.zeros((h, w), np.uint8)
                for y in np.flatnonzero(selected[i].any(1)):
                    x = np.flatnonzero(selected[i,y]); owner[y,x[0]:x[-1]+1] = 1
                owner = cv2.dilate(owner, np.ones((3,3), np.uint8)) > 0
                witness[i] = cv2.erode((valid[i] & ~owner & ~selected[i]).astype(np.uint8),
                    np.ones((3,3),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0) > 0
        novelty = arrays.get('novelty')
        if novelty is None:
            novelty = allocate('novelty.npy', np.uint16, shape)
            for y in range(0,h,32):
                checkpoint('background', y)
                end = min(h,y+32); values = rgb[:,y:end].astype(np.int16)
                for i in range(n):
                    checkpoint()
                    distance = np.max(np.abs(values-values[i]),-1)
                    distance[~witness[:,y:end]] = 300; distance[i] = 300
                    novelty[i,y:end] = np.partition(distance,2,axis=0)[2]
        cores = allocate('cores.npy', bool, shape)
        for i in range(n):
            cores[i] = (cv2.erode((selected[i]&valid[i]).astype(np.uint8),np.ones((3,3),np.uint8),
                borderType=cv2.BORDER_CONSTANT,borderValue=0)>0) & (novelty[i]>6) & (novelty[i]<300)
        @lru_cache(maxsize=6)
        def vectors(lo):
            checkpoint()
            if request.get('flow_pairs'):
                path = Path(request['flow_pairs'][lo]['path'])
                with zipfile.ZipFile(path) as archive:
                    infos = archive.infolist()
                    if (len(infos)!=2 or {v.filename for v in infos} != {'forward.npy','backward.npy'}
                            or any(v.file_size > h*w*8+65536 for v in infos)):
                        raise ReviewError('运动缓存超出冻结尺寸')
                with np.load(path,allow_pickle=False) as z:
                    f,b = np.array(z['forward']),np.array(z['backward'])
            else:
                a = cv2.cvtColor(np.asarray(rgb[lo]),cv2.COLOR_RGB2GRAY)
                bgray = cv2.cvtColor(np.asarray(rgb[lo+1]),cv2.COLOR_RGB2GRAY)
                engine = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
                f = engine.calc(a,bgray,None); checkpoint(); b = engine.calc(bgray,a,None)
            if any(v.shape != (h,w,2) or v.dtype != np.float32 or not np.isfinite(v).all() for v in (f,b)):
                raise ReviewError('运动缓存不合法')
            return f,b
        flow_clear=vectors.cache_clear
        def pair(i,j):
            f,b = vectors(min(i,j)); return (f,b) if i<j else (b,f)
        votes = allocate('votes.npy', np.uint8, shape)
        for i in range(n):
            checkpoint('ownership', i)
            votes[i] = _instance_votes(rgb,cores,i,pair,checkpoint)
        after = allocate('eligible.npy', bool, shape); after[:] = initial
        extra = allocate('extra.npy', bool, shape); extra[:] = False
        available = initial.sum(0,dtype=np.int16); frames = []
        for i in range(n):
            checkpoint('regions', i)
            owned = votes[i] >= 2
            def regions(active, use_fraction):
                _, labels, stats, _ = cv2.connectedComponentsWithStats(active.astype(np.uint8),8)
                if len(stats)>10001:
                    raise ReviewError('不确定碎块过多，已保留原结果供复核')
                records=[]
                for label in range(1,len(stats)):
                    checkpoint()
                    x,y,bw,bh,area=(int(v) for v in stats[label]);box=(slice(y,y+bh),slice(x,x+bw));c=labels[box]==label
                    fraction=float(owned[box][c].mean());anchors=int((owned[box]&c).sum());ids=[]
                    if x==0 or y==0 or x+bw==w or y+bh==h:reason='whole_region_reaches_unknown_ROI_boundary'
                    elif (protected[(i,)+box]&c).any():reason='original_background_or_manual_constraint'
                    elif use_fraction and fraction<.7:reason='not_the_selected_instance_across_frames'
                    elif not use_fraction and anchors<3:reason='fewer_than_three_selected_instance_material_anchors'
                    else:
                        visible=(witness[(slice(None),)+box]&~semantic[(slice(None),)+box])[:,c]
                        visible[i]=False;ids=np.flatnonzero(np.all(visible,axis=1)).tolist()
                        reason='same_three_whole_clear_views' if len(ids)>=3 else 'three_whole_clear_views_unavailable'
                    if reason=='same_three_whole_clear_views':
                        delta=c&after[(i,)+box]
                        if ((available[box]-delta)<np.minimum(available[box],3))[delta].any():
                            reason='remaining_real_source_floor'
                        else:
                            after[(i,)+box][c]=False;extra[(i,)+box]|=delta;available[box]-=delta
                    records.append({'box':[x,y,x+bw,y+bh],'pixels':area,'accepted':reason=='same_three_whole_clear_views',
                        'reason':reason,'selected_instance_fraction':fraction,'same_whole_clear_sources':ids,
                        'whole_region_selected_instance_anchor_pixels':anchors})
                return records
            old = regions(proposals[i],True) if proposals is not None else []
            active = valid[i]&~selected[i]&(novelty[i]>6)&(novelty[i]<300)
            new = regions(active,False)
            frames.append({'index':i,'id':request['selection']['ids'][i],
                'retained_proposal_regions':old,'new_instance_owned_regions':new})
        vectors.cache_clear()
        checkpoint('verifying', n)
        for desc in descriptors:
            if _digest(desc['path']) != desc['sha256']:
                raise ReviewError('计算期间输入发生变化，未提交结果')
        for array in mapped:
            if array.flags.writeable:array.flush()
        report = {'algorithm':REVISION,'request_sha256':key,'selection':request['selection'],
            'sources':request['sources'],'geometry':request['geometry'],'selection_state':request['selection_state'],
            'frames':frames,'review_required':True,'quality_accepted':False,'automatic_application_permitted':False,
            'source_images_or_drafts_modified':False,'geometry_is_caller_bound_not_reestimated':True,
            'resource_limits_cover_disk_allocations_not_OS_RSS':True,
            'output_sha256':{name:_digest(stage/name) for name in ['eligible.npy','extra.npy']}}
        close_maps()
        # Only this attempt's intermediate inodes are eligible for cleanup.
        kept={'eligible.npy','extra.npy'}
        cleanup=[entry for entry in created if entry[0].name not in kept]
        for path,identity in cleanup:
            info=path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or (info.st_dev,info.st_ino)!=identity:
                raise ReviewError('临时文件发生变化，已停止提交')
            path.unlink()
        report_bytes=_canonical(report)
        if allocated_bytes+len(report_bytes)>request['limits']['scratch_bytes']:
            raise ReviewError('复核记录达到临时额度')
        if _size(workspace)+len(report_bytes)+4096>request['limits']['workspace_bytes']:
            raise ReviewError('复核记录达到目录额度')
        _write_json(stage/'report.json',report)
        p=stage/'report.json';info=p.stat();created.append((p,(info.st_dev,info.st_ino)))
        _write_json(stage/'commit.json',{'request_sha256':key,'report_sha256':_digest(p)})
        p=stage/'commit.json';info=p.stat();created.append((p,(info.st_dev,info.st_ino)))
        expected={'eligible.npy','extra.npy','report.json','commit.json'}
        if {v.name for v in stage.iterdir()}!=expected:
            raise ReviewError('临时目录出现未知文件，已停止提交')
        checkpoint('ready', n)
        # Progress listeners may run UI or other caller code. Recheck sources
        # and the shared directory quota after that callback, before publish.
        budget_path=workspace/'budget.lock'
        if budget_path.is_symlink():raise ReviewError('复核目录额度锁不合法')
        budget_fd=os.open(budget_path,os.O_RDWR|os.O_CREAT|getattr(os,'O_NOFOLLOW',0),0o600)
        try:
            fcntl.flock(budget_fd,fcntl.LOCK_EX)
            if _size(workspace)+4096>request['limits']['workspace_bytes']:
                raise ReviewError('提交前复核目录额度不足，未清理已有文件')
            if shutil.disk_usage(workspace).free<16*1024**2:
                raise ReviewError('提交前磁盘剩余空间不足')
            for desc in descriptors:
                if _digest(desc['path']) != desc['sha256']:
                    raise ReviewError('提交前输入发生变化，保留原任务供重新检查')
            _cancel(cancel)
            os.rename(stage,result);committed=True
        finally:
            os.close(budget_fd)
        _write_json(job/'state.json',{'status':'completed','request_sha256':key})
        return {'status':'completed','job_id':key,'cached':False,
                'report_path':str(result/'report.json'),'review_required':True}
    except ReviewCancelled:
        close_maps();pending=_owned_cleanup(stage,created)
        _write_json(job/'state.json',{'status':'cancelled','cleanup_pending':pending})
        return {'status':'cancelled','job_id':key,'cached':False,'cleanup_pending':pending}
    except Exception as error:
        close_maps()
        pending=_owned_cleanup(stage,created) if stage.exists() and not committed else []
        _write_json(job/'state.json',{'status':'error','error_type':type(error).__name__,'cleanup_pending':pending})
        raise
    finally:
        if flow_clear is not None:flow_clear()
        with _ACTIVE_LOCK:
            _ACTIVE.discard(active_key)
        os.close(fd)
