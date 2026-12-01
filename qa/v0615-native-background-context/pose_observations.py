"""Independent native patch measurements near a separately frozen camera pose.

Inputs already share the original camera canvas. No RGB or geometry is changed.
Every reference query keeps its identity and a recorded observation status;
visibility is checked before tracking, independently of fitted model errors.
"""
from collections import Counter
import cv2
import numpy as np

REVISION = 'native-frozen-pose-patch-observations-v1'


def _distance(visible):
    return cv2.distanceTransform(np.pad(visible.astype(np.uint8), 1), cv2.DIST_L2, 5)[1:-1, 1:-1]


def _inside(coords, distance):
    finite = np.isfinite(coords).all(1)
    safe = np.where(np.isfinite(coords), coords, -100)
    x, y = np.rint(safe).astype(int).T
    bounded = finite & (x >= 0) & (y >= 0) & (x < distance.shape[1]) & (y < distance.shape[0])
    x = np.clip(x, 0, distance.shape[1] - 1); y = np.clip(y, 0, distance.shape[0] - 1)
    return bounded & (distance[y, x] > 12)


def measurements_at_frozen_pose(reference, source):
    if reference['gray'].shape != source['gray'].shape:
        raise ValueError('observations must share the separately frozen camera canvas')
    for obs in [reference, source]:
        if obs['gray'].dtype != np.uint8 or obs['gray'].ndim != 2 or obs['visible'].shape != obs['gray'].shape:
            raise ValueError('native gray and separately bound visibility required')
    points = np.asarray(reference['points'], np.float32)
    if points.ndim != 2 or points.shape[1] != 2 or not np.isfinite(points).all():
        raise ValueError('finite reference query coordinates required')
    n = len(points)
    empty = {k: np.empty((0, 2), np.float32) for k in ['src', 'ref', 'reverse_src', 'reverse_ref']}
    empty.update(reference_indices=np.empty(0, np.int32), cycles=np.empty(0, np.float32))
    status = np.full(n, 'pending', object)
    refdist, srcdist = _distance(reference['visible']), _distance(source['visible'])
    ref_ok, src_ok = _inside(points, refdist), _inside(points, srcdist)
    status[~ref_ok] = 'reference_patch_unobservable'
    status[ref_ok & ~src_ok] = 'source_patch_unobservable'
    ids = np.flatnonzero(ref_ok & src_ok)
    report = lambda: {'revision': REVISION, 'reference_queries': n, 'measured': int(np.sum(status == 'measured')),
                      'query_status': status.tolist(), 'query_status_counts': dict(Counter(status.tolist())),
                      'no_filter_by_fitted_model_error': True, 'old_discovery_and_holdout_roles_not_changed': True,
                      'camera_pose_is_initialization_not_forced_measurement': True}
    if not len(ids):
        return empty, report()
    ra = points[ids].reshape(-1, 1, 2)
    sb = ra.copy()
    options = dict(winSize=(15, 15), maxLevel=0,
                   criteria=(cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 40, .001),
                   flags=cv2.OPTFLOW_USE_INITIAL_FLOW, minEigThreshold=1e-4)
    forward, fs, _ = cv2.calcOpticalFlowPyrLK(source['gray'], reference['gray'], sb, ra.copy(), **options)
    back, bs, _ = cv2.calcOpticalFlowPyrLK(reference['gray'], source['gray'], forward, sb.copy(), **options)
    reverse, rs, _ = cv2.calcOpticalFlowPyrLK(reference['gray'], source['gray'], ra, sb.copy(), **options)
    again, ss, _ = cv2.calcOpticalFlowPyrLK(source['gray'], reference['gray'], reverse, ra.copy(), **options)
    cycles = np.maximum(np.linalg.norm(back[:, 0] - sb[:, 0], axis=1),
                        np.linalg.norm(again[:, 0] - ra[:, 0], axis=1))
    tracked = (fs[:, 0] > 0) & (bs[:, 0] > 0) & (rs[:, 0] > 0) & (ss[:, 0] > 0)
    finite = np.isfinite(cycles)
    for coords in [forward[:, 0], back[:, 0], reverse[:, 0], again[:, 0]]:
        finite &= np.isfinite(coords).all(1)
    status[ids] = 'native_tracking_failed'
    good = tracked & finite
    status[ids[good]] = 'cycle_unreliable'
    good &= cycles <= .3
    status[ids[good]] = 'outside_frozen_pose_search'
    good &= (np.linalg.norm(forward[:, 0] - ra[:, 0], axis=1) <= 2) & (np.linalg.norm(reverse[:, 0] - sb[:, 0], axis=1) <= 2)
    status[ids[good]] = 'refined_patch_unobservable'
    good &= _inside(forward[:, 0], refdist) & _inside(back[:, 0], srcdist)
    good &= _inside(reverse[:, 0], srcdist) & _inside(again[:, 0], refdist)
    status[ids[good]] = 'measured'
    chosen = np.flatnonzero(good)
    measured = {'src': sb[chosen, 0], 'ref': forward[chosen, 0], 'reverse_src': reverse[chosen, 0],
                'reverse_ref': ra[chosen, 0], 'reference_indices': ids[chosen].astype(np.int32), 'cycles': cycles[chosen]}
    return measured, report()
