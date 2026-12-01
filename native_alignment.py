"""User-selected static detail alignment; one bounded planar affine.

The caller samples the original RGB and matching masks with this transform
only inside the explicit detail ROI. No source image is changed and no local
flow, sharpening, invented pixels, or automatic depth-plane choice is used.
"""
import cv2
import numpy as np

TILE_MIN = 64
TILE_MAX = 128
MAX_TILES_PER_SPLIT = 6
MAX_TRANSLATION_PX = 32.
MAX_TILE_DISAGREEMENT_PX = .35
MIN_TRANSLATION_PX = .08
MAX_SCALE_DELTA = .02
MAX_ANISOTROPY = 1.035
MAX_ROTATION_DEGREES = 1.5
FIT_LONG_EDGE = 1024


def detail_bounds(shape, roi):
    """Return one canonical native rectangle or reject an invalid selection."""
    if len(shape) != 3 or shape[2] != 3 or roi is None:
        raise ValueError('请选择一个静态背景细节区域')
    try:
        if len(roi) != 4 or any(isinstance(value, (bool, np.bool_)) for value in roi):
            raise ValueError('invalid rectangle')
        values = np.asarray(roi, np.float64)
    except (TypeError, ValueError):
        raise ValueError('静态细节选区无效，请重新框选') from None
    if (not np.isfinite(values).all() or np.any(values < 0) or np.any(values > 1)
            or values[2] <= values[0] or values[3] <= values[1]):
        raise ValueError('静态细节选区无效，请重新框选')
    if (values[2]-values[0])*(values[3]-values[1]) > .25+1e-12:
        raise ValueError('静态细节选区不能超过画面的四分之一')
    h, w = shape[:2]
    x1, y1 = np.floor(values[:2] * [w, h]).astype(int)
    x2, y2 = np.ceil(values[2:] * [w, h]).astype(int)
    return int(x1), int(y1), min(w, int(x2)), min(h, int(y2))


def _tiles(ref, bounds):
    x1, y1, x2, y2 = bounds
    rw, rh = x2-x1, y2-y1
    size = min(TILE_MAX, rw//4, rh//4)
    if size < TILE_MIN:
        return [], size
    groups = [[], []]
    for row in range(4):
        for col in range(4):
            x = x1+round((col+.5)*rw/4-size/2)
            y = y1+round((row+.5)*rh/4-size/2)
            a = cv2.cvtColor(ref[y:y+size, x:x+size], cv2.COLOR_RGB2GRAY).astype(np.float32)/255
            gx = cv2.Sobel(a, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(a, cv2.CV_32F, 0, 1, ksize=3)
            tensor = np.array([[np.mean(gx*gx), np.mean(gx*gy)],
                               [np.mean(gx*gy), np.mean(gy*gy)]])
            eigen = np.linalg.eigvalsh(tensor)
            if eigen[0] < .00005 or eigen[0]/max(eigen[1], 1e-12) < .04:
                continue
            groups[(row+col) % 2].append({'row': row, 'col': col, 'x': x, 'y': y,
                'a': a, 'texture': float(eigen[0])})
    # Position selection uses only the main frame, before reading the target.
    return [tile for group in groups for tile in sorted(group,
        key=lambda tile: (-tile['texture'], tile['row'], tile['col']))[:MAX_TILES_PER_SPLIT]], size


def _spread(tiles, bounds, size):
    if len(tiles) < 4 or len({p['row'] for p in tiles}) < 3 or len({p['col'] for p in tiles}) < 3:
        return False
    x1, y1, x2, y2 = bounds
    centers = np.array([[p['x']+size/2, p['y']+size/2] for p in tiles])
    return min(np.ptp(centers, axis=0)/[x2-x1, y2-y1]) >= .45


def _warp(gray, matrix, tile, size):
    local = np.array(matrix, np.float64, copy=True)
    local[:, 2] -= [tile['x'], tile['y']]
    return cv2.warpAffine(gray, local, (size, size), flags=cv2.INTER_LINEAR).astype(np.float32)/255


def _gradient_error(a, b, check):
    ax = cv2.Sobel(a, cv2.CV_32F, 1, 0, ksize=3)
    ay = cv2.Sobel(a, cv2.CV_32F, 0, 1, ksize=3)
    bx = cv2.Sobel(b, cv2.CV_32F, 1, 0, ksize=3)
    by = cv2.Sobel(b, cv2.CV_32F, 0, 1, ksize=3)
    return float(np.mean((ax[check]-bx[check])**2+(ay[check]-by[check])**2))


def _initial_phase(ref, gray, matrix, bounds, fit_tiles, tile_size):
    a, b, mask, frame, size = _fit_views(ref, gray, matrix, bounds, fit_tiles, tile_size, edge=512)
    support = mask > 0
    if np.count_nonzero(support) < 256:
        raise cv2.error('静态细节选区的独立训练纹理面积不足')
    # The held-out pixels are not used even to choose an initialization basin.
    # Mean removal prevents the shared binary mask from producing a false
    # zero-shift peak through its DC/rectangle edges.
    a = (a-float(a[support].mean()))*support
    b = (b-float(b[support].mean()))*support
    hann = cv2.createHanningWindow(size, cv2.CV_32F)
    shift, response = cv2.phaseCorrelate(a.astype(np.float32), b.astype(np.float32), hann)
    return np.asarray(shift, np.float64)/[frame[0, 0], frame[1, 1]], float(response), size


def _fit_views(ref, gray, matrix, bounds, fit_tiles, tile_size, edge=FIT_LONG_EDGE):
    x1, y1, x2, y2 = bounds
    rw, rh = x2-x1, y2-y1
    scale = min(1., edge/max(rw, rh))
    size = (round(rw*scale), round(rh*scale))
    sx, sy = size[0]/rw, size[1]/rh
    frame = np.array([[sx, 0, -x1*sx+(sx-1)/2],
                      [0, sy, -y1*sy+(sy-1)/2], [0, 0, 1]])
    a = cv2.cvtColor(ref[y1:y2, x1:x2], cv2.COLOR_RGB2GRAY)
    a = cv2.resize(a, size, interpolation=cv2.INTER_AREA).astype(np.float32)/255
    b = cv2.warpAffine(gray, (frame@np.vstack([matrix, [0, 0, 1]]))[:2], size).astype(np.float32)/255
    mask = np.zeros(a.shape, np.uint8)
    native_margin = max(6, int(np.ceil(3/min(sx, sy))))
    for tile in fit_tiles:
        # Leave a native margin around each fixed training tile so blur/resize
        # kernels do not bring the neighbouring held-out tile into the fit.
        points = np.float64([[tile['x']+native_margin, tile['y']+native_margin],
                            [tile['x']+tile_size-native_margin, tile['y']+tile_size-native_margin]])[None]
        p = cv2.transform(points, frame[:2])[0]
        xa, ya = np.ceil(p[0]).astype(int)
        xb, yb = np.floor(p[1]).astype(int)
        mask[max(0, ya):min(size[1], yb), max(0, xa):min(size[0], xb)] = 255
    return a, b, mask, frame, size


def estimate_detail_alignment(ref, image, global_mat, detail_roi):
    """Return (raw-to-reference matrix, diagnostic), never an RGB result.

    None is a strict opt-out. Rejected or failed evidence returns the exact
    supplied global matrix. Fixed spatial holdout tiles must all validate;
    their locations never depend on which target region improves the most.
    """
    if detail_roi is None:
        return global_mat, None
    report = {'method': 'user-selected static detail / bounded planar affine',
        'attempted': False, 'accepted': False, 'reason': 'insufficient_native_texture',
        'max_translation_px': MAX_TRANSLATION_PX, 'max_tiles': 12,
        'phase_calls': 0, 'ecc_calls': 0, 'source_written': False,
        'fit_sampling': 'direct raw grayscale probes', 'rgb_sampling_owned_by_caller': True}
    report.update(max_scale_delta=MAX_SCALE_DELTA, max_anisotropy=MAX_ANISOTROPY,
                  max_rotation_degrees=MAX_ROTATION_DEGREES,
                  max_native_residual_px=MAX_TILE_DISAGREEMENT_PX)
    if (image.shape != ref.shape or ref.dtype != np.uint8 or image.dtype != np.uint8
            or np.shape(global_mat) != (2, 3)
            or not np.isfinite(global_mat).all()):
        report['reason'] = 'invalid_input'
        return global_mat, report
    bounds = detail_bounds(ref.shape, detail_roi)
    report['bounds'] = list(bounds)
    max_translation = min(MAX_TRANSLATION_PX, min(bounds[2]-bounds[0], bounds[3]-bounds[1])/4)
    report['max_translation_px'] = max_translation
    pool, size = _tiles(ref, bounds)
    report['tile_size'] = size
    fit = [p for p in pool if (p['row']+p['col']) % 2 == 0]
    held = [p for p in pool if (p['row']+p['col']) % 2 == 1]
    if not _spread(fit, bounds, size) or not _spread(held, bounds, size):
        return global_mat, report
    report.update(attempted=True, tiles_selected=len(pool), fit_tiles=len(fit), holdout_tiles=len(held))
    h, w = ref.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    inverse = cv2.invertAffineTransform(np.asarray(global_mat, np.float64))
    guard = int(np.ceil(max_translation))+3
    report['phase_calls'] += 1
    try:
        shift, response, phase_size = _initial_phase(ref, gray, global_mat, bounds, fit, size)
    except cv2.error:
        report['reason'] = 'native_phase_failed'
        return global_mat, report
    report.update(phase_size=list(phase_size), phase_response=response if np.isfinite(response) else None,
                  phase_initial_translation_px=(-shift).tolist() if np.isfinite(shift).all() else None,
                  phase_initialization_scope='fixed training tiles only')
    if not np.isfinite(response) or not np.isfinite(shift).all() or response < .35:
        report['reason'] = 'ambiguous_native_match'
        return global_mat, report
    if np.linalg.norm(shift) > max_translation:
        report['reason'] = 'native_correction_exceeds_limit'
        return global_mat, report
    # All fixed tiles must initially have room for the bounded correction.
    # None is dropped just because a different plane would be easier to fit.
    for tile in pool:
        corners = np.array([[tile['x'], tile['y']], [tile['x']+size-1, tile['y']],
            [tile['x'], tile['y']+size-1], [tile['x']+size-1, tile['y']+size-1]], np.float64)
        source = cv2.transform(corners[None], inverse)[0]
        if (source[:, 0].min() < guard or source[:, 1].min() < guard
                or source[:, 0].max() > w-guard-1 or source[:, 1].max() > h-guard-1):
            report['reason'] = 'selection_crosses_source_border'
            return global_mat, report
    try:
        af, bf, fit_mask, frame, fit_size = _fit_views(ref, gray, global_mat, bounds, fit, size)
        if np.count_nonzero(fit_mask) < 4096:
            report['reason'] = 'insufficient_fit_pixels'
            return global_mat, report
        report.update(fit_size=list(fit_size), fit_pixels_work=int(np.count_nonzero(fit_mask)))
        initial = np.float32([[1, 0, shift[0]*frame[0, 0]], [0, 1, shift[1]*frame[1, 1]]])
        report['ecc_calls'] += 1
        correlation, correction = cv2.findTransformECC(af, bf, initial, cv2.MOTION_AFFINE,
            (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 40, 1e-5), fit_mask, 3)
        if not np.isfinite(correction).all() or not np.isfinite(correlation) or correlation < .90:
            report['reason'] = 'native_photometric_disagreement'
            return global_mat, report
        native_delta = np.linalg.inv(frame)@np.linalg.inv(np.vstack([correction, [0, 0, 1]]))@frame
        scales = np.linalg.svd(native_delta[:2, :2], compute_uv=False)
        angle = abs(float(np.degrees(np.arctan2(native_delta[1, 0]-native_delta[0, 1],
                                               native_delta[0, 0]+native_delta[1, 1]))))
        report.update(fit_correlation=float(correlation), scale_min=float(scales.min()),
                      scale_max=float(scales.max()), rotation_degrees=angle,
                      correction_matrix=native_delta[:2].tolist())
        if (np.linalg.det(native_delta[:2, :2]) <= 0 or scales.min() < 1-MAX_SCALE_DELTA
                or scales.max() > 1+MAX_SCALE_DELTA or scales.max()/scales.min() > MAX_ANISOTROPY
                or angle > MAX_ROTATION_DEGREES):
            report['reason'] = 'native_shape_exceeds_limit'
            return global_mat, report
        x1, y1, x2, y2 = bounds
        corners = np.float64([[x1, y1], [x2-1, y1], [x1, y2-1], [x2-1, y2-1]])[None]
        max_change = float(np.linalg.norm(cv2.transform(corners, native_delta[:2])-corners, axis=-1).max())
        report['max_corner_change_px'] = max_change
        if max_change > max_translation:
            report['reason'] = 'native_correction_exceeds_limit'
            return global_mat, report
        candidate = (native_delta@np.vstack([global_mat, [0, 0, 1]]))[:2]
    except (cv2.error, np.linalg.LinAlgError):
        report['reason'] = 'native_fit_failed'
        return global_mat, report
    if max_change < MIN_TRANSLATION_PX:
        report['reason'] = 'already_aligned'
        return global_mat, report
    scores = []
    native_inverse = cv2.invertAffineTransform(candidate)
    check = np.zeros((size, size), bool)
    check[6:-6, 6:-6] = True
    for tile in held:
        corners = np.float64([[tile['x'], tile['y']], [tile['x']+size-1, tile['y']],
            [tile['x'], tile['y']+size-1], [tile['x']+size-1, tile['y']+size-1]])[None]
        source = cv2.transform(corners, native_inverse)[0]
        if (source[:, 0].min() < 3 or source[:, 1].min() < 3
                or source[:, 0].max() > w-4 or source[:, 1].max() > h-4):
            report['reason'] = 'selection_crosses_source_border'
            return global_mat, report
        a = tile['a']
        b = _warp(gray, global_mat, tile, size)
        updated = _warp(gray, candidate, tile, size)
        try:
            report['ecc_calls'] += 1
            held_corr, residual = cv2.findTransformECC(a, updated, np.eye(2, 3, dtype=np.float32),
                cv2.MOTION_TRANSLATION, (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 30, 1e-5),
                check.astype(np.uint8)*255, 3)
        except cv2.error:
            report['reason'] = 'native_holdout_fit_failed'
            return global_mat, report
        if not np.isfinite(residual).all() or not np.isfinite(held_corr) or held_corr < .90:
            report['reason'] = 'native_holdout_photometric_disagreement'
            return global_mat, report
        remaining = float(np.linalg.norm(residual[:, 2]))
        if remaining > MAX_TILE_DISAGREEMENT_PX:
            report.update(reason='conflicting_native_motion', remaining_native_shift_px=remaining,
                          conflicting_tile=[tile['row'], tile['col']])
            return global_mat, report
        scores.append({'row': tile['row'], 'col': tile['col'],
            'remaining_native_shift_px': remaining,
            'raw_before': float(np.mean((a[check]-b[check])**2)),
            'raw_after': float(np.mean((a[check]-updated[check])**2)),
            'gradient_before': _gradient_error(a, b, check),
            'gradient_after': _gradient_error(a, updated, check)})
    report['holdout'] = scores
    if not all(s['raw_after'] < s['raw_before']*.995 and
               s['gradient_after'] < s['gradient_before']*.995 for s in scores):
        report['reason'] = 'holdout_did_not_improve'
        return global_mat, report
    report.update(accepted=True, reason='independent_native_tiles_agree', matrix=candidate.tolist(),
                  holdout_pixels_native=int(check.sum())*len(held),
                  max_remaining_native_shift_px=max(s['remaining_native_shift_px'] for s in scores))
    return candidate, report
