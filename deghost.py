"""Reference-anchored burst fusion, without trained models or invented pixels.

The first frame determines the pose. Matching background observations can reduce
noise; changing/occluded areas retain reference pixels. This is not person removal
and must not be used for intentional water/cloud trails.
"""
import cv2
import numpy as np


def display_codes(pixels):
    """Continuous sRGB codes for similarity only; fusion stays in linear light."""
    code = np.empty(pixels.shape, np.float32)
    for y in range(0, len(pixels), 128):
        value = np.clip(pixels[y:y+128], 0, 1)
        code[y:y+128] = np.where(value <= .0031308, value*12.92,
                                 1.055*value**(1/2.4)-.055)*255
    return code


class ReferenceMerge:
    def __init__(self, reference, frame_count):
        if (reference.ndim != 3 or reference.shape[-1] != 3 or min(reference.shape[:2]) < 1
                or not np.isfinite(reference).all() or not 2 <= frame_count <= 30):
            raise ValueError('去重影需要完整主图及 2–30 张照片')
        self.shape = reference.shape
        self.expected = frame_count
        self.seen = 1
        self.total = reference.astype(np.float32, copy=True)
        self.weight = np.ones(self.shape[:2], np.float32)
        self.sigma = max(.8, 1.2*max(self.shape[:2])/2000)
        self.radius = max(1, round(2*max(self.shape[:2])/2000))
        self.reference_blur = cv2.GaussianBlur(display_codes(reference), (0, 0), self.sigma)
        self.kernel = np.ones((2*self.radius+1, 2*self.radius+1), np.uint8)
        self.support_kernel = np.ones((2*(int(np.ceil(4*self.sigma))+self.radius)+1,)*2, np.uint8)
        self.reports = []
        self.finished = False

    def add(self, index, pixels, valid):
        if self.finished or index != self.seen or index >= self.expected:
            raise ValueError('去重影帧顺序错误')
        if pixels.shape != self.shape or valid.shape != self.shape[:2]:
            raise ValueError('去重影图像尺寸不一致')
        valid = valid.astype(bool) & np.isfinite(pixels).all(axis=-1)
        # Invalid warped borders must not influence the Gaussian comparison.
        support = cv2.erode(valid.astype(np.uint8), self.support_kernel,
                            borderType=cv2.BORDER_CONSTANT, borderValue=1).astype(bool)
        codes = display_codes(np.where(valid[..., None], pixels, 0))
        codes = cv2.GaussianBlur(codes, (0, 0), self.sigma)
        distance = np.max(np.abs(codes-self.reference_blur), axis=-1)
        del codes
        noise = float(np.median(distance[support])) if support.any() else 0.
        # A global exposure shift or a large moving object must not open the gate.
        threshold = float(np.clip(noise*4, 6, 12))
        ratio = np.minimum(distance/threshold, 8)
        weight = np.exp(-(ratio**4))
        weight[weight < .01] = 0
        weight = cv2.erode(weight, self.kernel)
        weight *= support
        for y in range(0, self.shape[0], 128):
            source = np.where(valid[y:y+128, ..., None], pixels[y:y+128], 0)
            self.total[y:y+128] += source*weight[y:y+128, ..., None]
        self.weight += weight
        self.reports.append({'frame': index, 'similarity_scale_srgb_codes': round(threshold, 4),
                             'suppressed_fraction': round(float(np.mean(weight < .1)), 6),
                             'valid_support_fraction': round(float(support.mean()), 6)})
        self.seen += 1

    def finish(self):
        if self.finished or self.seen != self.expected:
            raise ValueError('去重影帧不完整或已结束')
        for y in range(0, self.shape[0], 128):
            self.total[y:y+128] /= self.weight[y:y+128, ..., None]
        self.finished = True
        return self.total, {
            'method': 'reference-anchored spatially regularized robust linear mean',
            'reference_frame': 0, 'intent': 'preserve reference pose, not remove people',
            'gaussian_sigma_px': self.sigma, 'weight_min_filter_radius_px': self.radius,
            'effective_samples_min': float(self.weight.min()),
            'effective_samples_mean': float(self.weight.mean()),
            'effective_samples_max': float(self.weight.max()), 'frames': self.reports,
            'limitation': 'Motion regions may retain reference noise and blur; unseen background is not reconstructed.'}
