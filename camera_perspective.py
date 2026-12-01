"""Small global perspective from independently checked static-background evidence.

Used only by unmasked long-exposure modes. No optical-flow deformation, output
filtering, learned model, reference substitution or alignment-off fallback.
"""
import cv2
import numpy as np


class CameraPerspective:
    def __init__(self, reference_cache, *, verify_every_frame=False):
        self.cache = reference_cache
        self.size = np.array(reference_cache.size, dtype=np.float64)
        self.last = None
        self.verify_every_frame = verify_every_frame

    @staticmethod
    def _matches(source, reference):
        source_points, source_desc = source
        ref_points, ref_desc = reference
        if source_desc is None or ref_desc is None:
            raise ValueError('透视背景特征不足')
        matcher = cv2.BFMatcher(cv2.NORM_L2)
        reverse = {m.queryIdx:m.trainIdx for pair in matcher.knnMatch(ref_desc,source_desc,k=2)
                   if len(pair)==2 for m,n in [pair] if m.distance < .75*n.distance}
        good = [m for pair in matcher.knnMatch(source_desc,ref_desc,k=2)
                if len(pair)==2 for m,n in [pair]
                if m.distance < .75*n.distance and reverse.get(m.trainIdx)==m.queryIdx]
        return (np.float32([source_points[m.queryIdx].pt for m in good]).reshape(-1,2),
                np.float32([ref_points[m.trainIdx].pt for m in good]).reshape(-1,2))

    @staticmethod
    def _fit(p, q):
        matrix, support = cv2.findHomography(p,q,cv2.USAC_MAGSAC,1.5,maxIters=5000,confidence=.995)
        if (matrix is None or support is None or not np.isfinite(matrix).all()
                or abs(float(matrix[2,2]))<1e-8):
            raise ValueError('无法确认背景透视变换')
        return matrix/matrix[2,2], support.ravel().astype(bool)

    def _spread(self, points):
        cells = np.clip((points/self.size*4).astype(int),0,3)
        return (len(points)>=30 and len(np.unique(np.rint(points/2).astype(int),axis=0))>=24
                and len(np.unique(cells,axis=0))>=6
                and min(np.ptp(points,axis=0)/self.size)>=.35)

    def _geometry(self, matrix):
        w,h = self.size
        probes = np.float64([[0,0],[w-1,0],[w-1,h-1],[0,h-1],[w/2,h/2]])
        denominator = probes @ matrix[2,:2] + 1
        if denominator.min()<.85 or denominator.max()>1.15:
            raise ValueError('透视变形超出小抖动范围')
        mapped = cv2.perspectiveTransform(probes[None],matrix)[0]
        if np.linalg.norm(mapped-probes,axis=1).max()>.15*max(self.size):
            raise ValueError('透视相机移动过大')
        for point, target, den in zip(probes,mapped,denominator):
            jacobian = (matrix[:2,:2]-np.outer(target,matrix[2,:2]))/den
            scales = np.linalg.svd(jacobian,compute_uv=False)
            if np.linalg.det(jacobian)<=0 or scales.min()<=.92 or scales.max()>=1.08:
                raise ValueError('透视局部缩放超出小抖动范围')

    def _holdout(self, p, q, matrix, inliers):
        cells = np.clip((q/self.size*np.array([8,6])).astype(int),0,[7,5])
        first = cells.sum(axis=1)%2 == 0
        # Geometric comparison stays in the observed background's convex hull;
        # the untextured moving water cannot supply held-out correspondences.
        hull = cv2.convexHull(q[inliers]).reshape(-1,2)
        checks=[]
        for fit in (first,~first):
            test=~fit
            if min(int(fit.sum()),int(test.sum()))<30:
                raise ValueError('透视空间留出样本不足')
            trial, support = self._fit(p[fit],q[fit])
            error=np.linalg.norm(cv2.perspectiveTransform(p[test][None],trial)[0]-q[test],axis=1)
            consensus=error<=1.5
            difference=np.linalg.norm(cv2.perspectiveTransform(hull[None],trial)[0]-
                                      cv2.perspectiveTransform(hull[None],matrix)[0],axis=1)
            if (support.mean()<.70 or consensus.mean()<.70 or consensus.sum()<24
                    or float(np.median(error))>.65 or np.quantile(error,.9)>1.5
                    or difference.max()>2.):
                raise ValueError('透视空间留出核验未通过')
            checks.append({'heldout_matches':int(test.sum()),'heldout_consensus':int(consensus.sum()),
                           'heldout_fraction':round(float(consensus.mean()),4),
                           'heldout_median_px':round(float(np.median(error)),4),
                           'max_observed_hull_difference_px':round(float(difference.max()),4)})
        return checks

    def _pixels(self, source, matrix):
        w,h = map(int,self.size)
        warped=cv2.warpPerspective(source,matrix,(w,h))
        valid=cv2.warpPerspective((self.cache.mask>0).astype(np.float32),matrix,(w,h))>.999
        valid &= self.cache.mask>0
        valid=cv2.erode(valid.astype(np.uint8),np.ones((9,9),np.uint8)).astype(bool)
        # Only evidence is differentiated; exported RGB is never filtered.
        def gradient(a):
            return np.stack([cv2.Sobel(a,cv2.CV_32F,1,0,ksize=3),
                             cv2.Sobel(a,cv2.CV_32F,0,1,ksize=3)],axis=-1)
        a,b=gradient(self.cache.gray),gradient(warped)
        confirmed=[]
        for row in range(6):
            for col in range(8):
                tile=np.s_[row*h//6:(row+1)*h//6,col*w//8:(col+1)*w//8]
                mask=valid[tile]
                if mask.mean()<.80:continue
                x,y=a[tile][mask].ravel(),b[tile][mask].ravel()
                x=x.astype(np.float64);y=y.astype(np.float64)
                x=x-x.mean();y=y-y.mean()
                norm=float(np.sqrt(np.sum(x*x,dtype=np.float64)*np.sum(y*y,dtype=np.float64)))
                if min(float(x.std()),float(y.std()))<3 or norm<1e-8:continue
                correlation=float(np.sum(x*y,dtype=np.float64)/norm)
                if correlation>=.65:confirmed.append((row,col,correlation))
        if (len(confirmed)<6 or len({r for r,_,_ in confirmed})<2
                or len({c for _,c,_ in confirmed})<3):
            raise ValueError('透视背景纹理的独立像素核验未通过')
        return {'confirmed_background_tiles':len(confirmed),
                'background_tile_grid':[8,6],
                'confirmed_tile_coordinates':[[r,c] for r,c,_ in confirmed],
                'median_gradient_correlation':round(float(np.median([v for _,_,v in confirmed])),4)}

    def estimate(self, image, baseline=None):
        from stacking import _balanced_features
        gray=cv2.cvtColor(cv2.resize(image,tuple(map(int,self.size)),interpolation=cv2.INTER_AREA),cv2.COLOR_RGB2GRAY)
        detector=cv2.SIFT_create(nfeatures=0,contrastThreshold=.025)
        reference=self.cache.detect_balanced(.025,detector)
        source=_balanced_features(gray,self.cache.mask,detector)
        p,q=self._matches(source,reference)
        if len(p)<60:raise ValueError('透视背景可靠匹配不足')
        matrix,inliers=self._fit(p,q)
        if inliers.mean()<.70 or not self._spread(q[inliers]):
            raise ValueError('透视背景支持度或空间分布不足')
        self._geometry(matrix)
        checks=self._holdout(p,q,matrix,inliers)
        evidence=self._pixels(gray,matrix)
        sx,sy=self.size/image.shape[1::-1]
        resize=np.array([[sx,0,(sx-1)/2],[0,sy,(sy-1)/2],[0,0,1]])
        error=np.linalg.norm(cv2.perspectiveTransform(p[None],matrix)[0]-q,axis=1)
        report={'method':'balanced SIFT + independently verified small perspective',
                'background_perspective_fallback':True,'matches':len(p),'inliers':int(inliers.sum()),
                'inlier_ratio':round(float(inliers.mean()),4),
                'feature_residual_px':round(float(np.median(error[inliers]))/min(sx,sy),4),
                'spatial_split_validation':checks,**evidence}
        if baseline is not None:
            full=np.vstack([baseline,[0,0,1]])
            old=resize @ full @ np.linalg.inv(resize)
            prior_error=np.linalg.norm(cv2.perspectiveTransform(p[None],old)[0]-q,axis=1)
            before=float(np.median(prior_error));after=float(np.median(error))
            if before-after<.15 or after>.6*before:
                raise ValueError('透视模型没有独立于原对齐的足够改善')
            report.update(refined_existing_affine=True,prior_median_residual_px=round(before/min(sx,sy),4))
        return np.linalg.inv(resize) @ matrix @ resize, report
