"""Synthetic pixel observations only: independently controlled light and motion."""
import numpy as np


def fixtures():
    rng = np.random.default_rng(6162026)
    y, x = np.indices((192, 256), dtype=np.float64)
    gray = np.clip(np.rint(115 + 32 * np.sin(x / 4.3) + 26 * np.cos(y / 5.1)
                          + 15 * np.sin((x + 1.7 * y) / 6.2) + rng.normal(0, 3, x.shape)), 5, 245).astype(np.uint8)
    points = np.array([[xx, yy] for yy in range(24, 170, 16) for xx in range(24, 234, 16) if abs(xx - 128) > 16], np.float32)
    visible = np.ones(gray.shape, bool)
    def obs(image, mask=None):
        return {'gray': image, 'points': points.copy(), 'visible': visible.copy() if mask is None else mask}
    def light(a, gain, bias):
        return np.clip(np.rint(a.astype(float) * gain + bias), 0, 255).astype(np.uint8)
    def case(name, source, shift=(0, 0), mask=None, expect='all_positive'):
        return {'name': name, 'reference': obs(gray.copy()), 'source': obs(source, mask),
                'true_reference_to_source_translation': np.array(shift, float), 'expectation': expect}
    regional = gray.copy(); regional[:, :128] = light(gray[:, :128], .55, 52); regional[:, 128:] = light(gray[:, 128:], 1.15, -18)
    shifted = np.roll(gray, 1, axis=1)
    cases = [case('unchanged_static', gray.copy()), case('independent_affine_light', light(gray, .55, 52)),
             case('two_independent_light_regions', regional), case('one_pixel_real_shift', shifted, (1, 0)),
             case('light_plus_one_pixel_shift', light(shifted, .55, 52), (1, 0))]
    hidden = visible.copy(); hidden[60:145, 80:175] = False
    occluded = gray.copy(); occluded[60:145, 80:175] = rng.integers(0, 256, (85, 95), np.uint8)
    cases.append(case('known_occlusion', occluded, mask=hidden, expect='only_predeclared_visible'))
    tiled = np.tile(gray[:32, :32], (6, 8))
    repeat = case('repeated_texture', tiled.copy()); repeat['reference'] = obs(tiled.copy()); cases.append(repeat)
    flat = case('unobservable_flat_patch', np.full(gray.shape, 120, np.uint8), expect='unobservable')
    flat['reference'] = obs(np.full(gray.shape, 120, np.uint8)); cases.append(flat)
    return cases
