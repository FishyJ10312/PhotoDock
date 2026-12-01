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
MOVING_CAMERA_SHARE = .3    # median share of a frame that differs from the plate before we call it camera motion
OVERLAP_MAX = .15           # moments that share at most this much of the smaller one count as separate
OVERLAP_CROWDED = .4        # the most two moments may share when the requested number does not fit otherwise
DIFFERENCE_FLOOR = 6.       # sRGB codes; below this a difference is noise or compression
UNSTABLE_CODES = 5.         # typical difference from the plate above this: the background itself is changing
FLICKER_FACTOR = 3.         # a pixel must differ by this many times its usual flicker to count as foreground
NOISE_FACTOR = (3., 12.)    # times the frame's typical difference: to belong to a region, and to start one
SHADOW_RANGE = (.1, .92)    # brightness relative to the plate that can be a cast shadow
SHADOW_TINT = .2            # largest change of colour balance a shadow may show ...
SHADOW_SKY = (.3, .6)       # ... plus this much less red and more blue: a shadow in sunlight is lit by the sky


class SequenceRefused(ValueError):
    """No usable composite can be made; code is stable, the message is for the photographer."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def edge_radius(shape):
    return max(2, round(max(shape[:2]) / 500))


def _ellipse(radius):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))


def foreground_mask(difference, valid, flicker=None):
    """Pixels of an aligned frame that differ from the plate, as whole filled regions.

    difference: largest per-channel difference of the blurred sRGB codes.
    flicker: how much a pixel typically changes from one frame to the next;
    leaves, water and blinking lights raise their own threshold instead of
    becoming subject.
    Hysteresis: a region has to contain plainly different pixels, and then
    takes in the faintly different ones attached to them (a dark leg against
    dark grass), which on their own would be noise. Also returns the typical (median) difference the threshold adapts
    to: when that is large the whole background differs and the mask means little.
    """
    measured = difference[valid]
    if not measured.size:
        return np.zeros(valid.shape, bool), 0.
    typical = float(np.median(measured))
    low, high = (max(floor, factor * typical) for floor, factor in
                 zip((DIFFERENCE_FLOOR, 2 * DIFFERENCE_FLOOR), NOISE_FACTOR))
    if flicker is not None:
        low, high = np.maximum(low, FLICKER_FACTOR * flicker), np.maximum(high, 2 * FLICKER_FACTOR * flicker)
    weak = ((difference > low) & valid).astype(np.uint8)
    _, labels = cv2.connectedComponents(weak, connectivity=8)
    strong = np.unique(labels[(difference > high) & valid])
    kept = np.isin(labels, strong[strong > 0]).astype(np.uint8)
    kept = cv2.morphologyEx(kept, cv2.MORPH_CLOSE, _ellipse(edge_radius(valid.shape)))
    contours, _ = cv2.findContours(kept, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    least = max(24., .0002 * kept.size)
    filled = np.zeros_like(kept)
    cv2.drawContours(filled, [c for c in contours if cv2.contourArea(c) >= least], -1, 1, cv2.FILLED)
    return filled.astype(bool) & valid, typical


def shadow_like(frame, plate, mask):
    """Foreground pixels that are the background, only darker: same colour balance, less light."""
    weights = np.array([.2126, .7152, .0722], np.float32)
    ratio = (frame @ weights) / (plate @ weights + 1e-4)
    result = mask & (ratio > SHADOW_RANGE[0]) & (ratio < SHADOW_RANGE[1])
    limits = ((1 - SHADOW_TINT - SHADOW_SKY[0], 1 + SHADOW_TINT), (1 - SHADOW_TINT, 1 + SHADOW_TINT),
              (1 - SHADOW_TINT, 1 + SHADOW_TINT + SHADOW_SKY[1]))
    for channel, (low, high) in enumerate(limits):
        relative = frame[..., channel] / (plate[..., channel] + 1e-4) / np.maximum(ratio, 1e-4)
        result &= (relative > low) & (relative < high)
    return result


def regions(mask, frame, shadow, clear):
    """Label map and measurements of every connected foreground region of one frame.

    clear marks the pixels that differ plainly; a region's shadow share is taken
    over those, because the soft rim of a mask is neither shadow nor subject.
    """
    count, labels, stats, centres = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    flat = labels.ravel()
    area = np.bincount(flat, minlength=count).astype(np.float64)
    colour = np.stack([np.bincount(flat, weights=channel.ravel(), minlength=count)
                       for channel in np.moveaxis(display_codes(frame), -1, 0)], axis=1) / area[:, None]
    plain = np.bincount(flat, weights=clear.ravel(), minlength=count)
    shaded = np.bincount(flat, weights=(shadow & clear).ravel(), minlength=count) / np.maximum(plain, 1)
    height, width = mask.shape
    found = []
    for label in range(1, count):
        x, y, w, h, pixels = (int(v) for v in stats[label])
        found.append({'label': label, 'area': pixels, 'centre': (float(centres[label][0]), float(centres[label][1])),
                      'box': (x, y, x + w, y + h), 'colour': tuple(float(v) for v in colour[label]),
                      'shadow': float(shaded[label]),
                      'edge': x == 0 or y == 0 or x + w == width or y + h == height})
    return labels.astype(np.uint16), found


def centroid(mask):
    ys, xs = np.nonzero(mask)
    return np.array([xs.mean(), ys.mean()]) if len(xs) else None


def overlap(a, b):
    smaller = min(int(a.sum()), int(b.sum()))
    return float((a & b).sum()) / smaller if smaller else 0.


def touches_border(mask):
    return bool(mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any())


def _clear(masks, chosen, limit):
    return all(overlap(masks[a], masks[b]) <= limit for position, a in enumerate(chosen) for b in chosen[position + 1:])


def pick_frames(masks, count):
    """Frames whose subject positions are evenly spaced along its path.

    masks: one boolean mask (or None) per frame. Moments cut off by the picture
    edge are skipped when enough whole ones exist. The requested number comes
    first: moments that barely overlap if they fit, moments that overlap up to
    OVERLAP_CROWDED otherwise (the later one covers the earlier), and only then
    fewer moments. Every pair is checked, not only neighbours, so a path that
    comes back does not put two moments on one spot. With fewer than two the
    subject's positions cannot be told apart and SequenceRefused is raised.
    """
    if type(count) is not int or not 2 <= count <= MAX_FRAMES:
        raise ValueError('瞬间数量须在 2–%d 之间' % MAX_FRAMES)
    present = [i for i, mask in enumerate(masks) if mask is not None and mask.any()]
    whole = [i for i in present if not touches_border(masks[i])]
    candidates = whole if len(whole) >= 3 else present
    if len(candidates) >= 2:
        centres = np.array([centroid(masks[i]) for i in candidates])
        if len(centres) >= 3:   # a mask that gains or loses a piece for one frame must not count as travel
            padded = np.concatenate([centres[:1], centres, centres[-1:]])
            centres = np.median(np.stack([padded[:-2], padded[1:-1], padded[2:]]), axis=0)
        along = np.concatenate([[0.], np.cumsum(np.linalg.norm(np.diff(centres, axis=0), axis=1))])
        for wanted in range(min(count, len(candidates)), 1, -1):
            chosen = []
            for target in np.linspace(0, along[-1], wanted):
                frame = candidates[int(np.abs(along - target).argmin())]
                if frame not in chosen:
                    chosen.append(frame)
            for limit in (OVERLAP_MAX, OVERLAP_CROWDED):
                if len(chosen) == wanted and _clear(masks, chosen, limit):
                    return chosen
        # The path doubles back (a jump on the spot, a half-pipe): keep, in time order, what stays clear of the rest.
        for limit in (OVERLAP_MAX, OVERLAP_CROWDED):
            chosen = []
            for frame in candidates:
                if _clear(masks, chosen + [frame], limit):
                    chosen.append(frame)
            if len(chosen) >= 2:
                if len(chosen) > count:
                    chosen = [chosen[round(position)] for position in np.linspace(0, len(chosen) - 1, count)]
                return chosen
    raise SequenceRefused('little_motion', '主体的各个瞬间几乎叠在同一个位置，排不开两个能分清的瞬间。'
                          '常见原因是主体移动的距离相对它在画面里的大小太小，或者正对着镜头运动。'
                          '请选择主体横穿画面的连拍；原地动作可以补拍一张空场后再试。')


def crowding(masks, chosen):
    """Largest share any two chosen moments have in common."""
    return max([overlap(masks[a], masks[b]) for position, a in enumerate(chosen) for b in chosen[position + 1:]],
               default=0.)


class SequenceAnalysis:
    """Plate and per-frame foreground at analysis size. Frames are linear RGB, already aligned.

    After finish(): plate, and per frame (None for a frame left out) masks,
    labels (uint16 map of connected regions), regions (their measurements,
    see regions()) and shadows (shadow-like foreground pixels).
    """
    def __init__(self, parent, frame_count, shape):
        if type(frame_count) is not int or not MIN_FRAMES <= frame_count <= MAX_FRAMES:
            raise ValueError('时间合成需要 %d–%d 张连拍' % (MIN_FRAMES, MAX_FRAMES))
        if len(shape) != 3 or shape[2] != 3 or min(shape[:2]) < 16:
            raise ValueError('时间合成需要 RGB 图像')
        self.shape = tuple(shape)
        self.stack = TemporalStack(parent, frame_count, self.shape)
        self.plate = self.empty = None
        self.empty_used = False
        self.masks, self.labels, self.regions, self.shadows, self.gains, self.warnings = [], [], [], [], [], []

    def add(self, index, pixels, valid):
        if pixels.shape != self.shape or valid.shape != self.shape[:2] or valid.dtype != bool:
            raise ValueError('时间合成的图像尺寸不一致')
        self.stack.add(index, pixels, valid)

    def add_empty(self, pixels, valid):
        """A separate shot of the scene without the subject, from the same position.

        It replaces the temporal plate, so a subject that stays in one place
        for most of the burst can still be told from the background.
        """
        if pixels.shape != self.shape or valid.shape != self.shape[:2] or valid.dtype != bool:
            raise ValueError('空场照片的尺寸与连拍不一致')
        self.empty = (pixels.astype(np.float32, copy=True), valid.copy())

    def finish(self, progress=None):
        try:
            return self._finish(progress)
        finally:
            self.close()

    def _load(self, index):
        frame = np.load(self.stack.frames[index], allow_pickle=False).astype(np.float32)
        valid = np.isfinite(frame).all(axis=-1)
        frame[~valid] = 0
        if self.gains[index] is not None:
            exposure_match.apply(frame, self.gains[index])
        return frame, valid

    def _use_empty(self):
        empty, valid = self.empty
        gains, matched = exposure_match.channel_gains(exposure_match.sample(self.plate), exposure_match.sample(empty),
                                                      valid[::exposure_match.STRIDE, ::exposure_match.STRIDE])
        if gains is not None:
            exposure_match.apply(empty, gains)
        # It must be the same view: where the burst saw the background, the two have to agree.
        apart = np.abs(display_codes(empty) - display_codes(self.plate)).max(axis=-1)[valid]
        if (gains is None and matched.get('out_of_range')) or not apart.size or float(np.median(apart)) > UNSTABLE_CODES:
            self.warnings.append('empty_unusable')
            return {'used': False, 'reason': matched.get('reason') if gains is None and matched.get('out_of_range')
                    else '空场照片与连拍的画面或曝光对不上，未使用'}
        empty[~valid] = self.plate[~valid]
        self.plate, self.empty_used = empty, True
        return {'used': True, 'exposure_ev': matched.get('ev', 0.) if gains is not None else 0.}

    def _finish(self, progress):
        count = len(self.stack.frames)
        step = (lambda done: progress(done)) if progress else (lambda done: None)
        self.plate, plate_report = self.stack.finish(lambda f: step(.5 * f))
        temporal_sample = exposure_match.sample(self.plate)
        empty_report = self._use_empty() if self.empty is not None else None
        self.empty = None
        sigma = max(.8, 1.2 * max(self.shape[:2]) / 2000)
        plate_codes = cv2.GaussianBlur(display_codes(self.plate), (0, 0), sigma)
        differences, steps, valids, typical, frames = [], [], [], [], []
        previous = None
        for index in range(count):
            raw = np.load(self.stack.frames[index], allow_pickle=False).astype(np.float32)
            valid = np.isfinite(raw).all(axis=-1)
            raw[~valid] = 0
            # A flickering light or drifting auto exposure must not read as foreground.
            gains, matched = exposure_match.channel_gains(temporal_sample, exposure_match.sample(raw),
                                                          valid[::exposure_match.STRIDE, ::exposure_match.STRIDE])
            report = {'frame': index}
            self.gains.append(gains)
            if gains is None and matched.get('out_of_range'):
                differences.append(None)
                report.update(used=False, reason=matched['reason'])
            else:
                if gains is not None:
                    exposure_match.apply(raw, gains)
                codes = cv2.GaussianBlur(display_codes(raw), (0, 0), sigma)
                difference = np.abs(codes - plate_codes).max(axis=-1)
                if previous is not None:
                    change = np.abs(codes - previous[0]).max(axis=-1)
                    change[~(valid & previous[1])] = 0
                    steps.append(np.minimum(np.ceil(change), 255).astype(np.uint8))
                previous = (codes, valid)
                typical.append(float(np.median(difference[valid])) if valid.any() else 0.)
                differences.append(np.minimum(np.ceil(difference), 255).astype(np.uint8))
                report.update(used=True, typical_difference=round(typical[-1], 3),
                              exposure_ev=matched.get('ev', 0.) if gains is not None else 0.)
            valids.append(valid)
            frames.append(report)
            step(.5 + .25 * (index + 1) / count)
        used = [index for index in range(count) if differences[index] is not None]
        if len(used) < MIN_FRAMES:
            raise SequenceRefused('exposure', '曝光一致的照片不足 %d 张，无法做时间合成。请固定曝光后重拍，或去掉过亮过暗的照片。' % MIN_FRAMES)
        moving = SequenceRefused('camera_moving', '画面背景在帧与帧之间变化太大，看起来是跟拍或摇镜。'
                                 '时间合成目前只支持固定机位，请使用三脚架拍摄的连拍。')
        if float(np.median(typical)) > UNSTABLE_CODES:
            raise moving
        # Frame-to-frame change, not difference from the plate: a subject that stands still for most of the
        # burst is no flicker, and one passing through touches too few frames to move the median.
        flicker = np.median(np.stack(steps), axis=0).astype(np.float32)
        del steps
        flicker = cv2.dilate(flicker, _ellipse(edge_radius(self.shape)))
        shares = []
        for index in range(count):
            if differences[index] is None:
                for kept in (self.masks, self.labels, self.regions, self.shadows):
                    kept.append(None)
                continue
            mask, _ = foreground_mask(differences[index].astype(np.float32), valids[index], flicker)
            frame, _ = self._load(index)
            shadow = shadow_like(frame, self.plate, mask)
            labels, found = regions(mask, frame, shadow, differences[index] >= 2 * DIFFERENCE_FLOOR)
            self.masks.append(mask)
            self.labels.append(labels)
            self.regions.append(found)
            self.shadows.append(shadow)
            shares.append(float(mask.sum()) / max(1, int(valids[index].sum())))
            frames[index].update(foreground_fraction=round(shares[-1], 6), regions=len(found))
            step(.75 + .25 * (index + 1) / count)
        if float(np.median(shares)) > MOVING_CAMERA_SHARE:
            raise moving
        if not any(self.regions[index] for index in used):
            raise SequenceRefused('no_subject', '没有识别到运动主体，请确认连拍里有物体在固定背景前移动。')
        seen = np.sum([self.masks[index] for index in used], axis=0, dtype=np.int32)
        contested = float((seen >= max(2, math.ceil(CONTESTED_SHARE * len(used)))).mean())
        report = {'method': 'temporal MAD plate, flicker-aware hysteresis difference foreground',
                  'analysis_size': [self.shape[1], self.shape[0]], 'frames': frames,
                  'frames_used': len(used), 'contested_fraction': round(contested, 6),
                  'contested_share_of_frames': CONTESTED_SHARE, 'warnings': list(self.warnings),
                  'plate': plate_report}
        if empty_report is not None:
            report['empty_scene'] = empty_report
        return report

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
