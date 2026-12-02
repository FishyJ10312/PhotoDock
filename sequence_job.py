"""Time (sequence) composite as a composition job: checks at submit, the run, the recipe.

A preview and the final image are the same job at two sizes. The preview's
recipe lists the moving subjects, each with an anchor (a frame and a point
inside it). The final job names the subjects to keep by those anchors, not by
number: a number may change between sizes, a point on the subject does not.
A rough smear on one frame adds whatever foreground it touches as a subject.

Or the photographer picks, photo by photo, what goes into the image: listed
subjects on chosen photos ('picks'), and brushed areas added to or erased from
one photo ('paint'). An added area takes in the foreground it touches, so a
rough stroke over a subject brings its whole outline. Erasing wins over picks;
the strokes apply in the order given.

Every frame is decoded twice, once to analyse at preview size and once to lay
the chosen moments at output size, so no full-size frame is kept in memory.
"""
import shutil

import cv2
import numpy as np

import sequence_composite as engine
from sequence_subjects import Subjects

PREVIEW_SIDE = engine.ANALYSIS_SIDE     # a preview shows exactly what was analysed
MAX_KEPT, MAX_STROKES, MAX_STROKE_POINTS = 8, 8, 512
LISTED_SUBJECTS = 12
MAX_PICKS, MAX_PAINT = 16, 64
ANALYSIS_BYTES_PER_PIXEL = 6            # one float16 RGB frame of the temporal stack on disk
OPTIONS = ('count', 'shadows', 'order', 'empty', 'keep', 'strokes', 'moments', 'picks', 'paint')
WARNINGS = {'plate_holes': '底板里可能留有停留过的主体，请检查主体经过的位置；补拍一张空场照片可以避免',
            'moments_overlap': '瞬间之间有重叠，后面的盖住了前面的一部分；可以减少瞬间数量',
            'empty_unusable': '空场照片与连拍的画面或曝光对不上，没有使用'}


def _point(value):
    if (not isinstance(value, list) or len(value) != 2
            or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in value)):
        raise ValueError('时间合成的位置须为画面内 0–1 的坐标')
    return [float(value[0]), float(value[1])]


def _frame(value, total):
    if type(value) is not int or not 0 <= value < total:
        raise ValueError('时间合成指定的照片不在所选连拍里')
    return value


def _stroke(stroke, total):
    points, radius = stroke['points'], stroke['radius']
    if not isinstance(points, list) or not 1 <= len(points) <= MAX_STROKE_POINTS:
        raise ValueError('每处涂抹须有 1–%d 个点' % MAX_STROKE_POINTS)
    if type(radius) not in (int, float) or not 0 < radius <= .25:
        raise ValueError('涂抹笔刷大小无效')
    return {'frame': _frame(stroke['frame'], total), 'points': [_point(p) for p in points], 'radius': float(radius)}


def by_photo(value, total):
    """The per-photo choices ('picks', 'paint') of a submission, checked; (None, []) when not given."""
    picks, paint = value.get('picks'), value.get('paint') or []
    if picks is not None:
        if not isinstance(picks, list) or len(picks) > MAX_PICKS or not all(
                isinstance(p, dict) and set(p) == {'subject', 'frames'} and isinstance(p['subject'], dict)
                and set(p['subject']) == {'frame', 'point'} for p in picks):
            raise ValueError('逐张挑选的主体最多 %d 个' % MAX_PICKS)
        checked = []
        for pick in picks:
            frames = pick['frames']
            if not isinstance(frames, list) or not 1 <= len(frames) <= total or len(set(map(repr, frames))) != len(frames):
                raise ValueError('每个挑选的主体须指定 1 张以上不重复的照片')
            checked.append({'subject': {'frame': _frame(pick['subject']['frame'], total),
                                        'point': _point(pick['subject']['point'])},
                            'frames': sorted(_frame(f, total) for f in frames)})
        picks = checked
    if not isinstance(paint, list) or len(paint) > MAX_PAINT or not all(
            isinstance(s, dict) and set(s) == {'frame', 'points', 'radius', 'erase'} and type(s['erase']) is bool
            for s in paint):
        raise ValueError('逐张涂抹最多 %d 笔' % MAX_PAINT)
    paint = [dict(_stroke(s, total), erase=s['erase']) for s in paint]
    if picks is not None or paint:
        if value.get('keep') is not None or value.get('moments') is not None:
            raise ValueError('逐张挑选时不再按主体和瞬间整组选择，请只用其中一种方式')
        if not paint and not any(p['frames'] for p in picks):
            raise ValueError('请至少在一张照片里挑选要拼进成图的部分')
    return picks, paint


def options(value, ids):
    """The 'sequence' object of a submission, checked and with defaults filled in."""
    value = {} if value is None else value
    if not isinstance(value, dict) or set(value) - set(OPTIONS):
        raise ValueError('时间合成选项无效')
    count = value.get('count', 5)
    if type(count) is not int or not 2 <= count <= engine.MAX_FRAMES:
        raise ValueError('瞬间数量须在 2–%d 之间' % engine.MAX_FRAMES)
    shadows, order, empty = value.get('shadows', True), value.get('order', 'later'), value.get('empty')
    if type(shadows) is not bool:
        raise ValueError('保留影子选项须为布尔值')
    if order not in ('later', 'earlier'):
        raise ValueError('瞬间叠放顺序须为后者在上或前者在上')
    if empty is not None and (not isinstance(empty, str) or empty in ids):
        raise ValueError('空场照片须是所选连拍之外的一张照片')
    keep = value.get('keep')
    if keep is not None:
        if not isinstance(keep, list) or not 1 <= len(keep) <= MAX_KEPT or not all(
                isinstance(k, dict) and set(k) == {'frame', 'point'} for k in keep):
            raise ValueError('请选择 1–%d 个要保留的主体' % MAX_KEPT)
        keep = [{'frame': _frame(k['frame'], len(ids)), 'point': _point(k['point'])} for k in keep]
    strokes = value.get('strokes') or []
    if not isinstance(strokes, list) or len(strokes) > MAX_STROKES or not all(
            isinstance(s, dict) and set(s) == {'frame', 'points', 'radius'} for s in strokes):
        raise ValueError('涂抹最多 %d 处' % MAX_STROKES)
    checked = [_stroke(stroke, len(ids)) for stroke in strokes]
    moments = value.get('moments')
    if moments is not None:
        if (not isinstance(moments, list) or not 2 <= len(moments) <= engine.MAX_FRAMES
                or len(set(map(repr, moments))) != len(moments)):
            raise ValueError('请选择至少 2 个不重复的瞬间')
        moments = sorted(_frame(m, len(ids)) for m in moments)
    picks, paint = by_photo(value, len(ids))
    return {'count': count, 'shadows': shadows, 'order': order, 'empty': empty, 'keep': keep,
            'strokes': checked, 'moments': moments, 'picks': picks, 'paint': paint}


def validate(lib, params, version):
    """Normalised job parameters, or ValueError with a message for the photographer. Nothing is decoded."""
    ids = params.get('ids', [])
    if (not isinstance(ids, list) or not engine.MIN_FRAMES <= len(ids) <= engine.MAX_FRAMES
            or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids)):
        raise ValueError('时间合成请选择 %d–%d 张不重复的连拍照片' % (engine.MIN_FRAMES, engine.MAX_FRAMES))
    align, preview = params.get('align', True), params.get('preview', False)
    if type(align) is not bool or type(preview) is not bool:
        raise ValueError('对齐和预览开关须为布尔值')
    output_format = params.get('format', 'jpg')
    if output_format not in ('jpg', 'jpeg', 'png', 'tiff16'):
        raise ValueError('导出格式仅支持 JPEG、PNG 或原尺寸 16 位 TIFF')
    extra = set(params) - {'ids', 'mode', 'align', 'preview', 'format', 'sequence'}
    if extra:
        raise ValueError('时间合成不使用这些选项：' + '、'.join(sorted(extra)))
    chosen = options(params.get('sequence'), ids)
    from compose_decode import UNSUPPORTED_MESSAGE, format_family, oriented_size, supported
    everything = ids + ([chosen['empty']] if chosen['empty'] else [])
    assets = [lib.asset(aid) for aid in everything]
    if not all(supported(a['path']) for a in assets):
        raise ValueError(UNSUPPORTED_MESSAGE)
    if len({format_family(a['path']) for a in assets}) != 1:
        raise ValueError('ARW 请单独成组合成，不要和 JPEG、PNG、TIFF、HEIF 混选，否则色调不一致')
    dimensions = [oriented_size(a['path']) for a in assets]
    if len(set(dimensions)) != 1:
        raise ValueError('照片尺寸或 EXIF 方向不一致，请选择同一组连拍' + ('（空场照片也要同样尺寸）' if chosen['empty'] else ''))
    from job_resources import DISK_MARGIN, check_disk, check_memory, human
    saved = 'jpg' if preview or output_format == 'jpeg' else output_format
    width, height = output_size(*dimensions[0], saved, preview)
    check_disk(lib.root / 'exports', width, height, saved)
    if saved == 'tiff16':
        check_memory(width, height)
    small = analysis_size(height, width)
    scratch = ANALYSIS_BYTES_PER_PIXEL * small[0] * small[1] * len(ids)
    root = lib.root / 'exports'
    while not root.exists() and root != root.parent:
        root = root.parent
    free = shutil.disk_usage(root).free
    if free < scratch + DISK_MARGIN:
        raise ValueError('磁盘空间不足：分析这 %d 张连拍约需 %s 临时空间，资料库所在磁盘只剩 %s。请释放空间或减少张数后重试。'
                         % (len(ids), human(scratch), human(free)))
    inputs = [{'id': aid, 'name': a['name'], 'sha': a['sha']} for aid, a in zip(everything, assets)]
    return {'ids': list(ids), 'mode': 'sequence', 'align': align, 'preview': preview, 'format': saved,
            'sequence': chosen, 'inputs': inputs[:len(ids)], 'empty_input': inputs[len(ids)] if chosen['empty'] else None,
            'comparison_reference': 'png_output', 'input_resampling': 'linear_area_v1', 'version': version}


def output_size(width, height, output_format, preview):
    limit = PREVIEW_SIDE if preview else None if output_format == 'tiff16' else 4000
    if limit is None or max(width, height) <= limit:
        return width, height
    scale = limit / max(width, height)
    return max(1, round(width * scale)), max(1, round(height * scale))


def analysis_size(height, width):
    scale = min(1., engine.ANALYSIS_SIDE / max(height, width))
    return max(1, round(height * scale)), max(1, round(width * scale))


def stroke_mask(stroke, shape):
    """The smear as the analysis sees it: a polyline of the given brush radius, both in 0–1 of the longer side."""
    height, width = shape
    canvas = np.zeros(shape, np.uint8)
    points = np.round(np.array(stroke['points']) * (width - 1, height - 1)).astype(np.int32)
    thickness = max(1, round(2 * stroke['radius'] * max(shape)))
    if len(points) == 1:
        cv2.circle(canvas, tuple(int(v) for v in points[0]), max(1, thickness // 2), 1, -1)
    else:
        cv2.polylines(canvas, [points], False, 1, thickness)
    return canvas.astype(bool)


def subject_at(subjects, frame, point):
    """The listed subject whose mask holds this point of this frame, or None."""
    if subjects.analysis.regions[frame] is None:
        return None
    height, width = subjects.analysis.labels[frame].shape
    x, y = min(width - 1, round(point[0] * (width - 1))), min(height - 1, round(point[1] * (height - 1)))
    for sid in subjects.groups:
        mask = subjects.mask(sid, frame)
        if mask is not None and mask[y, x]:
            return sid
    return None


def pieces(subjects, chosen, shape):
    """The photographer's per-photo choices as masks: (with shadows, without) per frame, None where nothing.

    Also returns the subject ids used and, per frame, what went into it.
    """
    total = len(subjects.analysis.regions)
    kept, tops, used, report = [None] * total, [None] * total, [], {}

    def entry(frame):
        return report.setdefault(frame, {'frame': frame, 'subjects': [], 'painted': 0, 'erased': 0})

    def add(frame, mask, top):
        kept[frame] = mask if kept[frame] is None else kept[frame] | mask
        tops[frame] = top if tops[frame] is None else tops[frame] | top

    for pick in chosen['picks'] or []:
        sid = subject_at(subjects, pick['subject']['frame'], pick['subject']['point'])
        if sid is None:
            raise ValueError('挑选的主体在这次分析里没有找到，请重新生成预览后再选择。')
        missing = [f for f in pick['frames'] if subjects.mask(sid, f) is None]
        if missing:
            raise ValueError('主体 %d 不在第 %s 张里，请重新生成预览后再选择。' % (sid, '、'.join(str(f + 1) for f in missing)))
        if sid not in used:
            used.append(sid)
        for frame in pick['frames']:
            add(frame, subjects.mask(sid, frame, chosen['shadows']), subjects.mask(sid, frame, False))
            if sid not in entry(frame)['subjects']:
                entry(frame)['subjects'].append(sid)
    for stroke in chosen['paint']:
        frame = stroke['frame']
        if subjects.analysis.regions[frame] is None:
            raise ValueError('第 %d 张的曝光和其他照片差得太多，没有参与合成，不能在它上面挑选。' % (frame + 1))
        area = stroke_mask(stroke, shape)
        if stroke['erase']:
            entry(frame)['erased'] += 1
            if kept[frame] is not None:
                kept[frame], tops[frame] = kept[frame] & ~area, tops[frame] & ~area
            continue
        # A rough stroke over a subject brings its whole outline in this photo, and fills what the outline missed.
        labels = subjects.analysis.labels[frame]
        touched = np.unique(labels[area & (labels > 0)])
        area = area | np.isin(labels, touched[touched > 0])
        add(frame, area, area)
        entry(frame)['painted'] += 1
    for frame in range(total):
        if kept[frame] is not None and not kept[frame].any():
            kept[frame] = tops[frame] = None
    frames = [f for f in range(total) if kept[f] is not None]
    if not frames:
        raise ValueError('挑选的部分都被擦掉了，请至少在一张照片里留下要拼进成图的部分。')
    listed = []
    for frame in frames:
        item = report.get(frame, {'frame': frame, 'subjects': [], 'painted': 0, 'erased': 0})
        item['subjects'].sort()
        listed.append(item)
    return kept, tops, sorted(used), listed


def describe(subjects):
    """What the interface needs to list the subjects: where each one is, and an anchor to name it by later."""
    listed = []
    for entry in subjects.listing()[:LISTED_SUBJECTS]:
        sid, main = entry['id'], subjects.groups[entry['id']][0]
        # A frame in which it is alone: where it is merged with something, a point names both.
        alone = [f for f in entry['frames'] if f not in entry['merged_frames']] or entry['frames']
        frame = alone[len(alone) // 2]
        mask = subjects.mask(sid, frame, shadows=False)
        if not mask.any():
            mask = subjects.mask(sid, frame)
        height, width = mask.shape
        # The point deepest inside the subject: it stays on it when the mask moves by a pixel at another size.
        depth = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 3)
        y, x = np.unravel_index(int(depth.argmax()), depth.shape)
        boxes = {str(f): [round(v, 4) for v in (b[0] / width, b[1] / height, b[2] / width, b[3] / height)]
                 for f, b in ((f, main['obs'][f]['box']) for f in entry['frames'])}
        listed.append(dict(entry, anchor={'frame': frame, 'point': [round(x / (width - 1), 5), round(y / (height - 1), 5)]},
                           boxes=boxes))
    return listed


def run(composer, jid, params):
    """Decode, align, analyse, choose and render. Returns (path of the saved image, warning codes)."""
    from PIL import ImageCms
    from alignment_geometry import warp_frame
    from core import digest
    from export_bundle import save_export_bundle
    from imaging import align_to, encode, linear, read_rgb
    lib, control = composer.lib, composer.control
    ids, chosen = params['ids'], params['sequence']
    high_depth = params['format'] == 'tiff16' and not params['preview']
    max_side = PREVIEW_SIDE if params['preview'] else None if high_depth else 4000

    def progress(fraction):
        control.checkpoint(jid)
        lib.execute('UPDATE jobs SET progress=? WHERE id=?', (round(float(fraction), 4), jid))

    def decode(entry):
        """(8-bit sRGB for alignment and the reference, linear float32) of one archived original."""
        control.checkpoint(jid, 'preparing')
        asset = lib.asset(entry['id'])
        if digest(asset['path']) != entry['sha']:
            raise ValueError('原片内容已变化，请恢复原片或重新导入后合成')
        if high_depth:
            from compose_decode import open_linear
            pixels = open_linear(asset['path'], max_side)
            rgb = encode(pixels)
        else:
            rgb = read_rgb(asset['path'], max_side)
            pixels = linear(rgb)
        if expected and rgb.shape != expected[0]:
            raise ValueError('照片尺寸或方向不一致')
        return rgb, pixels

    expected = []
    reference, first = decode(params['inputs'][0])
    expected.append(reference.shape)
    height, width = reference.shape[:2]
    everywhere = np.ones((height, width), bool)
    small = analysis_size(height, width)

    def shrink(pixels, valid):
        if small == (height, width):
            return pixels, valid
        size = (small[1], small[0])
        return (cv2.resize(pixels, size, interpolation=cv2.INTER_AREA),
                cv2.resize(valid.astype(np.float32), size, interpolation=cv2.INTER_AREA) > .999)

    cache = None
    if params['align']:
        from stacking import AlignmentReference
        cache = AlignmentReference(reference, None)

    def place(rgb, pixels, report):
        """Aligned to the first frame: (linear pixels, valid, matrix or None)."""
        if not params['align']:
            report['method'] = 'fixed camera; alignment disabled'
            return pixels, everywhere, None
        control.checkpoint(jid, 'aligning')
        return align_to(reference, rgb, linear_output=True, diagnostics=report, reference_cache=cache,
                        linear_source=pixels)

    warnings = []
    analysis = engine.SequenceAnalysis(lib.root / 'exports', len(ids), small + (3,))
    try:
        analysis.add(0, *shrink(first, everywhere))
        del first
        matrices, reports, failures = [None], [{'reference': True}], []
        for index, entry in enumerate(params['inputs'][1:], 1):
            rgb, pixels = decode(entry)
            report = {}
            reports.append(report)
            try:
                pixels, valid, matrix = place(rgb, pixels, report)
            except ValueError as error:
                if not params['align']:
                    raise
                # Keep checking the rest, so every frame that cannot be aligned is named at once.
                failures.append((index, entry.get('name') or entry['id'], str(error)))
                continue
            finally:
                del rgb
            matrices.append(matrix)
            if not failures:
                analysis.add(index, *shrink(pixels, valid))
            del pixels, valid
            progress(.4 * index / len(ids))
        if failures:
            names = '、'.join('第 %d 张（%s）' % (index + 1, name) for index, name, _ in failures[:5])
            raise ValueError('%s%s无法与第 1 张对齐：%s。时间合成需要固定机位；三脚架拍摄可以关闭“对齐轻微相机抖动”后重试，'
                             '手持的连拍请去掉这些照片。' % (names, ' 等 %d 张' % len(failures) if len(failures) > 5 else '',
                                                   failures[0][2].rstrip('。')))
        empty_report = None
        if params['empty_input']:
            empty_report = {}
            rgb, pixels = decode(params['empty_input'])
            try:
                pixels, valid, _ = place(rgb, pixels, empty_report)
                analysis.add_empty(*shrink(pixels, valid))
                del pixels, valid
            except ValueError as error:     # it cannot be aligned to the burst: carry on without it, and say so
                empty_report['unusable'] = str(error)
                warnings.append('empty_unusable')
        control.checkpoint(jid, 'subjects')
        analysed = analysis.finish(lambda fraction: progress(.4 + .15 * fraction))
    finally:
        analysis.close()
    warnings += [w for w in analysis.warnings if w not in warnings]
    subjects = Subjects(analysis)
    smeared = []
    for stroke in chosen['strokes']:
        sid = subjects.from_stroke(stroke['frame'], stroke_mask(stroke, small))
        if sid not in smeared:
            smeared.append(sid)
    subjects.require()
    picked = None
    if chosen['picks'] is not None or chosen['paint']:
        kept, tops, keep, picked = pieces(subjects, chosen, small)
        moments = [entry['frame'] for entry in picked]
        bodies = tops
    elif chosen['keep'] is not None:
        keep = []
        for anchor in chosen['keep']:
            sid = subject_at(subjects, anchor['frame'], anchor['point'])
            if sid is None:
                raise ValueError('要保留的主体在这次分析里没有找到，请重新生成预览后再选择。')
            if sid not in keep:
                keep.append(sid)
    else:
        keep = smeared or [1]
    listed = describe(subjects)
    if picked is None:
        kept, tops = subjects.masks(keep, chosen['shadows']), subjects.masks(keep, False)
        bodies = subjects.moments(keep)
        if chosen['moments'] is not None:
            moments = chosen['moments']
            missing = [m for m in moments if kept[m] is None or not kept[m].any()]
            if missing:
                raise ValueError('第 ' + '、'.join(str(m + 1) for m in missing) + ' 张里没有要保留的主体，请改选其他瞬间。')
        else:
            moments = engine.pick_frames(bodies, chosen['count'], tops)
    measured = [mask if mask is not None else top for mask, top in zip(bodies, tops)]
    crowded = engine.crowding(measured, moments, tops)
    if crowded > engine.OVERLAP_MAX:
        warnings.append('moments_overlap')
    warnings += [w for w in subjects.warnings(keep[0] if keep else None) if w not in warnings]
    progress(.6)

    control.checkpoint(jid, 'merging')
    render = engine.SequenceRender((height, width, 3), analysis.masks, {m: kept[m] for m in moments}, analysis.plate,
                                   gains=analysis.gains, later_on_top=chosen['order'] == 'later',
                                   shadows={m: kept[m] & ~tops[m] for m in moments} if chosen['shadows'] else None)
    for index, entry in enumerate(params['inputs']):
        if analysis.masks[index] is None:       # left out for its exposure: nothing of it is used
            render.add(index, np.zeros((height, width, 3), np.float32), everywhere)
        else:
            _, pixels = decode(entry)
            valid = everywhere
            if matrices[index] is not None:
                valid = warp_frame(np.ones((height, width), np.float32), matrices[index], (width, height)) > .999
                pixels = warp_frame(pixels, matrices[index], (width, height))
            render.add(index, pixels, valid)
            del pixels
        progress(.6 + .35 * (index + 1) / len(ids))
    output, _, rendered = render.finish()
    del render
    result = encode(output)
    if high_depth:
        from hidepth import encode16
        result_high = encode16(output)
    del output

    fusion = {'method': 'time composite: temporal plate, difference foreground, tracked subjects, real-pixel moments',
              'analysis': {key: analysed[key] for key in ('analysis_size', 'frames_used', 'contested_fraction', 'plate')
                           if key in analysed},
              'frames': analysed['frames'], 'subjects': listed, 'subjects_found': len(subjects.groups),
              'kept': keep, 'smeared': smeared,
              'moments': {'requested': None if chosen['moments'] is not None or picked is not None else chosen['count'],
                          'frames': moments, 'largest_overlap': round(crowded, 4)},
              'pieces': picked,
              'render': rendered, 'warnings': warnings, 'person_model': None}
    if empty_report is not None:
        fusion['empty_scene'] = dict(empty_report, **analysed.get('empty_scene', {}))
    recipe = dict(params, transforms=matrices, width=width, height=height,
                  alignment_revision=composer.alignment_revision, color_space='sRGB', working_bits=32,
                  input_bits=16 if high_depth else 8, output_bits=16 if high_depth else 8, full_size=high_depth,
                  alignment=reports, fusion_report=fusion,
                  reference={'format': 'png', 'width': width, 'height': height, 'resolution': 'output'},
                  note='时间合成：背景取各帧里没有被任何运动物体挡住的真实像素的平均，保留的瞬间是原片像素加羽化边缘，'
                       '不生成任何内容；没有选中的运动物体不会出现在成片里。对比参考是选片第 1 张。'
                       + ('影子铺在所有瞬间下面。' if chosen['shadows'] else '已去掉离主体较远的影子，贴着主体的一截会保留。')
                       + ('线性光 32 位浮点合成，原尺寸输出 16 位 TIFF。' if high_depth else '线性光 32 位浮点合成，输入与输出 8 位。')
                       + '主体按与背景的差异识别，深色主体在深色背景前可能不完整，请放大检查。')
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
    settings = ({'format': 'PNG'} if params['format'] == 'png' else {'format': 'TIFF16'} if high_depth
                else {'format': 'JPEG', 'quality': 88 if params['preview'] else 97, 'subsampling': 0})
    control.begin_save(jid)
    out = save_export_bundle(lib.root / 'exports', jid, result_high if high_depth else result, reference, recipe,
                             settings, profile, display=result if high_depth else None)
    return out, warnings
