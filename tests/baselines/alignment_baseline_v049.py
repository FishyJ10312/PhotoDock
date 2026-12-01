"""Frozen v0.4.9 estimator for generated cache equivalence benchmarks."""
import cv2
import numpy as np

def estimate_alignment(ref, image, exclude_roi=None):
    if image.shape != ref.shape:
        raise ValueError('请选择相同尺寸、相同方向的一组照片')
    h, w = ref.shape[:2]
    scale = min(1., 1400 / max(h, w))
    size = (round(w * scale), round(h * scale))
    a, b = [cv2.cvtColor(cv2.resize(x, size, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY) for x in (ref, image)]
    mask = np.full(a.shape, 255, np.uint8)
    if exclude_roi:
        x1, y1, x2, y2 = exclude_roi
        # A margin accounts for movement near the user-selected subject.
        x1, x2 = max(0, int((x1-.03)*size[0])), min(size[0], int((x2+.03)*size[0]))
        y1, y2 = max(0, int((y1-.03)*size[1])), min(size[1], int((y2+.03)*size[1]))
        mask[y1:y2, x1:x2] = 0
    def matches_at(contrast):
        detector = cv2.SIFT_create(nfeatures=5000, contrastThreshold=contrast)
        ka, da = detector.detectAndCompute(a, mask)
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

