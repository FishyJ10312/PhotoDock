"""Frozen v0.3.1 algorithm, for reproducible before/after evaluation only."""
import cv2
import numpy as np

def align_to(ref, img):
    if img.shape != ref.shape:
        raise ValueError('请选择相同尺寸、相同方向的一组照片')
    h, w = ref.shape[:2]
    scale = min(1, 1400 / max(h, w))
    a = cv2.resize(ref, None, fx=scale, fy=scale)
    b = cv2.resize(img, None, fx=scale, fy=scale)
    detector = cv2.ORB_create(3500)
    ka, da = detector.detectAndCompute(cv2.cvtColor(a, cv2.COLOR_RGB2GRAY), None)
    kb, db = detector.detectAndCompute(cv2.cvtColor(b, cv2.COLOR_RGB2GRAY), None)
    if da is None or db is None:
        raise ValueError('背景纹理不足，无法可靠对齐；固定机位素材可关闭对齐')
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(db, da, k=2)
    good = [m[0] for m in pairs if len(m) == 2 and m[0].distance < .72 * m[1].distance]
    if len(good) < 15:
        raise ValueError('可靠背景匹配不足，建议缩小拍摄间隔或使用固定机位')
    p = np.float32([kb[m.queryIdx].pt for m in good])
    q = np.float32([ka[m.trainIdx].pt for m in good])
    mat, mask = cv2.estimateAffinePartial2D(p, q, method=cv2.RANSAC, ransacReprojThreshold=2.5)
    if mat is None or mask.sum() < 12 or mask.mean() < .30:
        raise ValueError('对齐置信度不足，本次没有生成结果')
    zoom = float(np.hypot(mat[0, 0], mat[0, 1]))
    if not .92 < zoom < 1.08:
        raise ValueError('检测到明显变焦或视角变化，v1 暂不支持')
    mat[:, 2] /= scale
    warped = cv2.warpAffine(img, mat, (w, h), flags=cv2.INTER_LINEAR)
    coverage = cv2.warpAffine(np.ones((h, w), np.float32), mat, (w, h), flags=cv2.INTER_LINEAR)
    valid = coverage > .999
    return warped, valid, mat.tolist()

