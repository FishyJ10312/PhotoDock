"""Keep the measured time average of dynamic backgrounds after person exclusion.

Streaming float32 accumulators preserve ordinary smooth fusion bit-for-bit at
pixels with no excluded observation. Optional attached-shadow checks reread only
bounded local tiles; they never select a static moment for water or invent RGB.
"""
import numpy as np


class PersonExcludedMean:
    def __init__(self, frame_count, shape, *, shadow_cleanup=False, parent=None):
        if not 5 <= frame_count <= 30 or len(shape) != 3 or shape[2] != 3:
            raise ValueError('保留流水的人像清除需要 5–30 张 RGB 图像')
        self.expected, self.shape, self.seen = frame_count, tuple(shape), 0
        self.acc = np.zeros(shape, np.float32)
        self.count = np.zeros(shape[:2], np.float32)
        self.affected = np.zeros(shape[:2], bool)
        self.reference = None
        self.observations = self.excluded = 0
        self.shadows = None
        if shadow_cleanup:
            from attached_shadows import AttachedShadowCleanup
            self.shadows = AttachedShadowCleanup(parent, frame_count, shape)

    def add(self, index, pixels, valid, exclude, *, support=None):
        if index != self.seen or index >= self.expected:
            raise ValueError('清除流水采样顺序错误')
        if (pixels.shape != self.shape or valid.shape != self.shape[:2]
                or exclude.shape != valid.shape or valid.dtype != bool or exclude.dtype != bool):
            raise ValueError('清除流水的像素或选区尺寸不一致')
        if not np.isfinite(pixels[valid]).all():
            raise ValueError('清除流水存在无效采样')
        if index == 0:
            if not valid.all():
                raise ValueError('主图必须覆盖完整画面')
            self.reference = pixels.astype(np.float32, copy=True)
        if self.shadows is not None:
            self.shadows.record(index, valid, exclude, support)
        # A model miss can still leak a person here; retain the explicit opt-in.
        # Keep all clear samples, including changing water, instead of selecting
        # the most common color or the quietest moment of a splash.
        eligible = valid & ~exclude
        for y in range(0, self.shape[0], 128):
            end = min(y+128, self.shape[0])
            self.acc[y:end] += np.where(eligible[y:end, :, None], pixels[y:end], 0)
        self.count += eligible
        self.affected |= valid & exclude
        self.observations += int(valid.sum())
        self.excluded += int((valid & exclude).sum())
        self.seen += 1

    def finish(self, progress=None, *, shadow_loader=None):
        if self.seen != self.expected:
            raise ValueError('清除流水采样不完整')
        missing = self.count == 0
        self.acc /= np.maximum(self.count, 1)[..., None]
        self.acc[missing] = self.reference[missing]
        unsupported = int(missing.sum())
        person_excluded = self.excluded
        shadow_report = None
        if self.shadows is not None:
            shadow_report = self.shadows.finish(self.acc, shadow_loader, self.count, self.affected, progress)
            self.excluded += shadow_report['accepted_shadow_samples']
        report = {
            'method': 'person-excluded continuous linear mean',
            'minimum_samples': 5, 'preserve_motion': True,
            'edited_pixel_fraction': round(float(self.affected.mean()), 6),
            'outside_person_regions': 'bit-identical to continuous linear mean',
            'person_excluded_fraction': round(person_excluded / max(1, self.observations), 6),
            'fallback_pixels': unsupported, 'fallback_fraction': round(float(missing.mean()), 6),
            'fallback_policy': 'reference RGB where all observations are person-masked',
            'single_clear_observation_pixels': int((self.count == 1).sum()),
            'minimum_clear_samples': int(self.count.min()), 'maximum_clear_samples': int(self.count.max()),
            'shadow_cleanup': self.shadows is not None, 'inpainting': False,
            'seam_repair': {'method': 'disabled to preserve dynamic-background time average'},
            'limitations': 'missed people and their shadows may remain; occlusion shortens local integration time',
        }
        if shadow_report is not None:
            report['method'] = 'person-and-confirmed-shadow-excluded continuous linear mean'
            report['person_and_shadow_excluded_fraction'] = round(self.excluded / max(1, self.observations), 6)
            report['shadow_excluded_fraction'] = round(shadow_report['accepted_shadow_samples'] / max(1, self.observations), 6)
            report['attached_shadow_cleanup'] = shadow_report
            report['outside_person_and_confirmed_shadow_regions'] = 'bit-identical to continuous linear mean'
            report.pop('outside_person_regions')
            report['limitations'] = 'missed people, unsupported shadows and dynamic-ground shadows may remain; occlusion shortens local integration time'
        if progress:
            progress(1.)
        return self.acc, report

    def close(self):
        if self.shadows is not None:
            self.shadows.close();self.shadows = None
        self.acc = self.count = self.reference = self.affected = None
