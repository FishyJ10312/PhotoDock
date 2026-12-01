"""Time (sequence) composite: several moments of a moving subject over one clean background.

Analysis runs at preview size. A temporal MAD plate (stacking.TemporalStack) is
the background; whatever differs from it in a frame is that frame's foreground.
Rendering then streams the frames once at output size: the background is the
mean of every sample outside the foreground, and the chosen moments are laid
over it with a soft edge. Only measured pixels are used, nothing is generated.

This is for a fixed camera and a subject that travels across the frame. A
panning camera is refused; a subject that stays where it is for a large part of
the burst is reported, because no frame then shows the background behind it.
"""
import math

import cv2
import numpy as np

import exposure_match
from deghost import display_codes
from stacking import TemporalStack

MIN_FRAMES, MAX_FRAMES = 5, 60
ANALYSIS_SIDE = 1600
CONTESTED_SHARE = .35       # foreground in this share of frames: the background there was not really seen
PLATE_HOLE_LIMIT = .005     # contested share of the picture that triggers the plate_holes warning
MOVING_CAMERA_SHARE = .3    # median share of a frame that differs from the plate before we call it camera motion
OVERLAP_MAX = .15           # neighbouring moments may share this much of the smaller one
DIFFERENCE_FLOOR = 6.       # sRGB codes; below this a difference is noise or compression
UNSTABLE_CODES = 5.         # typical difference from the plate above this: the background itself is changing


class SequenceRefused(ValueError):
    """No usable composite can be made; code is stable, the message is for the photographer."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def edge_radius(shape):
    return max(2, round(max(shape[:2]) / 500))


def _ellipse(radius):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))


def foreground_mask(frame_codes, plate_codes, valid):
    """Pixels of an aligned frame that differ from the plate, as whole filled regions.

    Both inputs are blurred sRGB codes. Hysteresis keeps a faint edge only when
    it belongs to a clearly different region, so noise does not become subject.
    Also returns the typical (median) difference, which the threshold adapts to:
    when that is large the whole background differs and the mask means little.
    """
    difference = np.abs(frame_codes - plate_codes).max(axis=-1)
    measured = difference[valid]
    if not measured.size:
        return np.zeros(valid.shape, bool), 0.
    typical = float(np.median(measured))
    low = max(DIFFERENCE_FLOOR, 4 * 1.4826 * typical)
    weak = ((difference > low) & valid).astype(np.uint8)
    _, labels = cv2.connectedComponents(weak, connectivity=8)
    strong = np.unique(labels[(difference > 2 * low) & valid])
    kept = np.isin(labels, strong[strong > 0]).astype(np.uint8)
    kept = cv2.morphologyEx(kept, cv2.MORPH_CLOSE, _ellipse(edge_radius(valid.shape)))
    contours, _ = cv2.findContours(kept, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    least = max(24., .0002 * kept.size)
    filled = np.zeros_like(kept)
    cv2.drawContours(filled, [c for c in contours if cv2.contourArea(c) >= least], -1, 1, cv2.FILLED)
    return filled.astype(bool) & valid, typical


def centroid(mask):
    ys, xs = np.nonzero(mask)
    return np.array([xs.mean(), ys.mean()]) if len(xs) else None


def overlap(a, b):
    smaller = min(int(a.sum()), int(b.sum()))
    return float((a & b).sum()) / smaller if smaller else 0.


def touches_border(mask):
    return bool(mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any())


def pick_frames(masks, count):
    """Frames whose subject positions are evenly spaced along its path and barely overlap.

    masks: one boolean mask (or None) per frame. Moments cut off by the picture
    edge are skipped when enough whole ones exist. Fewer moments are returned
    when `count` of them would overlap; with fewer than two the subject has not
    travelled far enough for a sequence and SequenceRefused is raised.
    """
    if type(count) is not int or not 2 <= count <= MAX_FRAMES:
        raise ValueError('瞬间数量须在 2–%d 之间' % MAX_FRAMES)
    present = [i for i, mask in enumerate(masks) if mask is not None and mask.any()]
    whole = [i for i in present if not touches_border(masks[i])]
    candidates = whole if len(whole) >= 3 else present
    if len(candidates) >= 2:
        centres = np.array([centroid(masks[i]) for i in candidates])
        along = np.concatenate([[0.], np.cumsum(np.linalg.norm(np.diff(centres, axis=0), axis=1))])
        for wanted in range(min(count, len(candidates)), 1, -1):
            chosen = []
            for target in np.linspace(0, along[-1], wanted):
                frame = candidates[int(np.abs(along - target).argmin())]
                if frame not in chosen:
                    chosen.append(frame)
            if len(chosen) == wanted and all(overlap(masks[a], masks[b]) <= OVERLAP_MAX
                                             for a, b in zip(chosen, chosen[1:])):
                return chosen
    raise SequenceRefused('little_motion', '主体在画面里移动的距离太小，排不开两个互不重叠的瞬间。'
                          '请选择主体横穿画面的连拍；原地动作可以补拍一张空场后再试。')


class SequenceAnalysis:
    """Plate and per-frame foreground at analysis size. Frames are linear RGB, already aligned."""
    def __init__(self, parent, frame_count, shape):
        if type(frame_count) is not int or not MIN_FRAMES <= frame_count <= MAX_FRAMES:
            raise ValueError('时间合成需要 %d–%d 张连拍' % (MIN_FRAMES, MAX_FRAMES))
        if len(shape) != 3 or shape[2] != 3 or min(shape[:2]) < 16:
            raise ValueError('时间合成需要 RGB 图像')
        self.shape = tuple(shape)
        self.stack = TemporalStack(parent, frame_count, self.shape)
        self.plate = self.contested = None
        self.masks, self.gains, self.warnings = [], [], []

    def add(self, index, pixels, valid):
        if pixels.shape != self.shape or valid.shape != self.shape[:2] or valid.dtype != bool:
            raise ValueError('时间合成的图像尺寸不一致')
        self.stack.add(index, pixels, valid)

    def finish(self, progress=None):
        try:
            return self._finish(progress)
        finally:
            self.close()

    def _finish(self, progress):
        self.plate, plate_report = self.stack.finish((lambda f: progress(.6 * f)) if progress else None)
        sigma = max(.8, 1.2 * max(self.shape[:2]) / 2000)
        plate_codes = cv2.GaussianBlur(display_codes(self.plate), (0, 0), sigma)
        plate_sample = exposure_match.sample(self.plate)
        shares, typical, frames = [], [], []
        for index, path in enumerate(self.stack.frames):
            frame = np.load(path, allow_pickle=False).astype(np.float32)
            valid = np.isfinite(frame).all(axis=-1)
            frame[~valid] = 0
            # A flickering light or drifting auto exposure must not read as foreground.
            gains, matched = exposure_match.channel_gains(plate_sample, exposure_match.sample(frame),
                                                          valid[::exposure_match.STRIDE, ::exposure_match.STRIDE])
            report = {'frame': index}
            if gains is None and matched.get('out_of_range'):
                self.masks.append(None)
                self.gains.append(None)
                report.update(used=False, reason=matched['reason'])
            else:
                if gains is not None:
                    exposure_match.apply(frame, gains)
                mask, level = foreground_mask(cv2.GaussianBlur(display_codes(frame), (0, 0), sigma), plate_codes, valid)
                typical.append(level)
                self.masks.append(mask)
                self.gains.append(gains)
                shares.append(float(mask.sum()) / max(1, int(valid.sum())))
                report.update(used=True, foreground_fraction=round(shares[-1], 6), typical_difference=round(level, 3),
                              exposure_ev=matched.get('ev', 0.) if gains is not None else 0.)
            frames.append(report)
            if progress:
                progress(.6 + .4 * (index + 1) / len(self.stack.frames))
        used = [mask for mask in self.masks if mask is not None]
        if len(used) < MIN_FRAMES:
            raise SequenceRefused('exposure', '曝光一致的照片不足 %d 张，无法做时间合成。请固定曝光后重拍，或去掉过亮过暗的照片。' % MIN_FRAMES)
        if float(np.median(typical)) > UNSTABLE_CODES or float(np.median(shares)) > MOVING_CAMERA_SHARE:
            raise SequenceRefused('camera_moving', '画面背景在帧与帧之间变化太大，看起来是跟拍或摇镜。'
                                  '时间合成目前只支持固定机位，请使用三脚架拍摄的连拍。')
        if not any(mask.any() for mask in used):
            raise SequenceRefused('no_subject', '没有识别到运动主体，请确认连拍里有物体在固定背景前移动。')
        seen = np.sum(used, axis=0, dtype=np.int32)
        self.contested = seen >= max(2, math.ceil(CONTESTED_SHARE * len(used)))
        contested = float(self.contested.mean())
        if contested > PLATE_HOLE_LIMIT:
            self.warnings.append('plate_holes')
        return {'method': 'temporal MAD plate, hysteresis difference foreground',
                'analysis_size': [self.shape[1], self.shape[0]], 'frames': frames,
                'frames_used': len(used), 'contested_fraction': round(contested, 6),
                'contested_share_of_frames': CONTESTED_SHARE, 'warnings': list(self.warnings),
                'plate': plate_report}

    def close(self):
        self.stack.close()


class SequenceRender:
    """Streams frames once at output size: clean background plus the chosen moments.

    foreground: analysis-size masks per frame (None = frame left out). Every
    foreground pixel is kept out of the background, kept or not, which is why a
    mover that is not chosen simply disappears.
    chosen: frame index -> analysis-size mask of the moment to keep.
    """
    def __init__(self, shape, foreground, chosen, plate, *, gains=None, later_on_top=True):
        if len(shape) != 3 or shape[2] != 3:
            raise ValueError('时间合成需要 RGB 图像')
        if not chosen or any(not 0 <= i < len(foreground) or foreground[i] is None for i in chosen):
            raise ValueError('要保留的瞬间必须来自参与合成的照片')
        self.shape, self.foreground, self.chosen = tuple(shape), foreground, dict(chosen)
        self.gains = gains if gains is not None else [None] * len(foreground)
        self.later_on_top = later_on_top
        self.small = plate.shape[:2]
        self.plate = plate
        self.scale = max(shape[:2]) / max(self.small)
        self.acc = np.zeros(self.shape, np.float32)
        self.count = np.zeros(self.shape[:2], np.float32)
        self.layer = np.zeros(self.shape, np.float32)       # premultiplied
        self.alpha = np.zeros(self.shape[:2], np.float32)
        self.seen = 0
        self.instances = []

    def _enlarge(self, mask, radius):
        grown = cv2.dilate(mask.astype(np.uint8), _ellipse(radius)).astype(np.float32)
        if grown.shape == self.shape[:2]:
            return grown
        return cv2.resize(grown, (self.shape[1], self.shape[0]), interpolation=cv2.INTER_LINEAR)

    def add(self, index, pixels, valid):
        if index != self.seen or index >= len(self.foreground):
            raise ValueError('时间合成帧顺序错误')
        if pixels.shape != self.shape or valid.shape != self.shape[:2] or valid.dtype != bool:
            raise ValueError('时间合成的图像尺寸不一致')
        self.seen += 1
        mask = self.foreground[index]
        if mask is None:
            return
        if self.gains[index] is not None:
            pixels = exposure_match.apply(pixels.astype(np.float32, copy=True), self.gains[index])
        radius = edge_radius(self.small)
        # Motion blur and soft edges reach past the mask; keep them out of the background too.
        clear = valid & (self._enlarge(mask, 2 * radius) == 0)
        for y in range(0, self.shape[0], 128):
            rows = np.s_[y:y + 128]
            self.acc[rows] += np.where(clear[rows][..., None], pixels[rows], 0)
        self.count += clear
        if index in self.chosen:
            self._lay(index, pixels, valid, radius)

    def _lay(self, index, pixels, valid, radius):
        soft = self._enlarge(self.chosen[index], radius)
        ys, xs = np.nonzero(soft)
        if not len(ys):
            return
        pad = math.ceil(3 * radius * self.scale) + 1
        box = np.s_[max(0, ys.min() - pad):ys.max() + pad + 1, max(0, xs.min() - pad):xs.max() + pad + 1]
        alpha = cv2.GaussianBlur(soft[box], (0, 0), max(.5, radius * self.scale / 2)) * valid[box]
        source = pixels[box] * alpha[..., None]
        if self.later_on_top:
            self.layer[box] = source + self.layer[box] * (1 - alpha[..., None])
            self.alpha[box] = alpha + self.alpha[box] * (1 - alpha)
        else:
            under = 1 - self.alpha[box]
            self.layer[box] += source * under[..., None]
            self.alpha[box] += alpha * under
        self.instances.append({'frame': index, 'pixels': int((alpha > .5).sum())})

    def finish(self):
        """Returns (composite, background, report); both images are linear RGB."""
        if self.seen != len(self.foreground):
            raise ValueError('时间合成帧不完整')
        missing = self.count == 0
        self.acc /= np.maximum(self.count, 1)[..., None]
        if missing.any():
            # Never seen clear: fall back to the low-resolution plate, the best measured estimate.
            plate = self.plate if self.small == self.shape[:2] else cv2.resize(
                self.plate, (self.shape[1], self.shape[0]), interpolation=cv2.INTER_LINEAR)
            self.acc[missing] = plate[missing]
        output = self.layer
        for y in range(0, self.shape[0], 128):
            rows = np.s_[y:y + 128]
            output[rows] += self.acc[rows] * (1 - self.alpha[rows])[..., None]
        report = {'method': 'foreground-excluded linear mean background, feathered real-pixel moments',
                  'order': 'later_on_top' if self.later_on_top else 'earlier_on_top',
                  'instances': self.instances, 'inpainting': False,
                  'minimum_clear_samples': int(self.count.min()), 'fallback_pixels': int(missing.sum()),
                  'fallback_fraction': round(float(missing.mean()), 6),
                  'fallback_policy': 'low-resolution temporal plate where no frame shows the background'}
        return output, self.acc, report
