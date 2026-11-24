"""Validated camera-pan alignment for local cleanup with partial overlap."""

import cv2
import numpy as np


class PerspectiveAlignment:
    def __init__(self, reference_gray, clean_roi):
        self.gray = reference_gray
        self.size = np.array(reference_gray.shape[::-1])
        self.clean_roi = clean_roi
        self.features = None
        self.bridge = None

    @staticmethod
    def _features(gray):
        points, descriptors = cv2.SIFT_create(nfeatures=5000, contrastThreshold=.006).detectAndCompute(gray, None)
        if descriptors is None:
            raise ValueError('透视对齐找不到足够的背景特征')
        root = np.sqrt(descriptors / np.maximum(descriptors.sum(axis=1, keepdims=True), 1))
        return points, root

    @staticmethod
    def _matches(source, target):
        sp, sd = source
        tp, td = target
        matcher = cv2.BFMatcher(cv2.NORM_L2)
        reverse = {a.queryIdx: a.trainIdx for pair in matcher.knnMatch(td, sd, k=2)
                   if len(pair) == 2 for a, b in [pair] if a.distance < .8*b.distance}
        matches = [a for pair in matcher.knnMatch(sd, td, k=2) if len(pair) == 2 for a, b in [pair]
                   if a.distance < .8*b.distance and reverse.get(a.trainIdx) == a.queryIdx]
        return (np.float32([sp[m.queryIdx].pt for m in matches]).reshape(-1, 2),
                np.float32([tp[m.trainIdx].pt for m in matches]).reshape(-1, 2))

    def _spread(self, points):
        cells = np.clip(np.floor(points / self.size * 4).astype(int), 0, 3)
        return (len(np.unique(np.rint(points / 2).astype(int), axis=0)) >= 12
                and len(np.unique(cells, axis=0)) >= 4
                and min(np.ptp(points, axis=0) / self.size) >= .32)

    def _fit(self, source, target):
        if len(source) < 16:
            raise ValueError('透视对齐的共同特征不足')
        matrix, consensus = cv2.findHomography(source, target, cv2.USAC_MAGSAC, 2.5,
                                               maxIters=10000, confidence=.999)
        if matrix is None or consensus is None:
            raise ValueError('无法确认透视变换')
        inliers = consensus.ravel().astype(bool)
        if inliers.sum() < 14 or inliers.mean() < .55 or not self._spread(target[inliers]):
            raise ValueError('透视特征的置信度或空间分布不足')
        return matrix, int(inliers.sum())

    def _validate_geometry(self, matrix):
        w, h = self.size
        if not np.isfinite(matrix).all() or abs(matrix[2, 2]) < 1e-8:
            raise ValueError('透视变换数值无效')
        matrix = matrix / matrix[2, 2]
        corners = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        denominator = corners @ matrix[2, :2] + 1
        if denominator.min() < .65 or denominator.max() > 1.55:
            raise ValueError('透视变形过大')
        mapped = cv2.perspectiveTransform(corners[None], matrix)[0]
        area = cv2.contourArea(mapped, oriented=True) / (w*h)
        if (not cv2.isContourConvex(mapped) or not .65 <= area <= 1.55
                or np.linalg.norm(mapped - corners, axis=1).max() > .5*w):
            raise ValueError('透视变换超出可接受的视角范围')
        return matrix

    def _validate_background(self, gray, matrix):
        w, h = map(int, self.size)
        warped = cv2.warpPerspective(gray, matrix, (w, h))
        valid = cv2.warpPerspective(np.ones_like(gray, dtype=np.float32), matrix, (w, h)) > .999
        if valid.mean() < .60:
            raise ValueError('透视对齐后重叠区域不足 60%')
        valid = cv2.erode(valid.astype(np.uint8), np.ones((17, 17), np.uint8),
                          borderType=cv2.BORDER_CONSTANT, borderValue=0).astype(bool)
        x0, y0, x1, y1 = (int(p*s) for p, s in zip(self.clean_roi, (w, h, w, h)))
        valid[y0:y1, x0:x1] = False

        def bandpass(image):
            image = image.astype(np.float32)
            return cv2.GaussianBlur(image, (0, 0), 1) - cv2.GaussianBlur(image, (0, 0), 4)

        def correlation(a, b):
            a = a - a.mean()
            b = b - b.mean()
            return float(np.dot(a, b) / max(np.linalg.norm(a)*np.linalg.norm(b), 1e-8))

        ref, raw, aligned = map(bandpass, (self.gray, gray, warped))
        correlations, gains, support = [], [], []
        for row in range(4):
            for col in range(6):
                tile = np.s_[row*h//4:(row+1)*h//4, col*w//6:(col+1)*w//6]
                mask = valid[tile]
                if mask.mean() < .5:
                    continue
                before, unwarped, after = (image[tile][mask] for image in (ref, raw, aligned))
                if min(before.std(), after.std()) < .65:
                    continue
                agreement = correlation(before, after)
                correlations.append(agreement)
                gains.append(agreement - correlation(before, unwarped))
                if agreement >= .4:
                    support.append((row, col))
        if (len(support) < max(6, .6*len(correlations))
                or len({r for r, _ in support}) < 3 or len({c for _, c in support}) < 3
                or np.median(correlations) < .4 or np.median(gains) < .2):
            raise ValueError('透视对齐的独立背景核验未通过')
        return {'background_tiles':len(correlations), 'confirmed_tiles':len(support),
                'median_background_correlation':round(float(np.median(correlations)), 4),
                'median_background_gain':round(float(np.median(gains)), 4)}

    def _via_bridge(self, source, direct):
        bridge_features, to_reference = self.bridge
        via, inliers = self._fit(*self._matches(source, bridge_features))
        matrix = self._validate_geometry(to_reference @ via)
        # Matches to the main frame did not participate in fitting the bridge.
        p, q = direct
        if len(p) < 12:
            raise ValueError('缺少可独立核对的主图匹配')
        residual = np.linalg.norm(cv2.perspectiveTransform(p[None], matrix)[0]-q, axis=1)
        check = residual <= 3
        if check.sum() < max(12, .38*len(p)) or not self._spread(q[check]):
            raise ValueError('透视中间帧与主图的直接匹配不一致')
        return matrix, inliers

    def estimate(self, image):
        w, h = map(int, self.size)
        gray = cv2.cvtColor(cv2.resize(image, (w, h), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
        source = self._features(gray)
        if self.features is None:
            self.features = self._features(self.gray)
        direct = self._matches(source, self.features)
        bridge_used = self.bridge is not None
        if bridge_used:
            try:
                matrix, inliers = self._via_bridge(source, direct)
                report = self._validate_background(gray, matrix)
            except ValueError:
                bridge_used = False
        if not bridge_used:
            matrix, inliers = self._fit(*direct)
            matrix = self._validate_geometry(matrix)
            report = self._validate_background(gray, matrix)
            if self.bridge is None and inliers >= 25:
                self.bridge = (source, matrix)
        sx, sy = w/image.shape[1], h/image.shape[0]
        resize = np.array([[sx, 0, (sx-1)/2], [0, sy, (sy-1)/2], [0, 0, 1]])
        return np.linalg.inv(resize) @ matrix @ resize, {
            'method':'validated perspective with partial overlap', 'perspective_fallback':True,
            'via_verified_source':bridge_used, 'inliers':inliers, **report}
