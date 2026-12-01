"""16-bit helpers for full-size long exposure: ICC matrix/TRC decoding and a TIFF writer.

Pillow cannot hold 16-bit RGB, so 16-bit inputs are read with OpenCV and
converted to linear sRGB here using the source's own matrix/TRC ICC profile
(sRGB, Display P3, Adobe RGB, ProPhoto and similar). Profiles built from
lookup tables are rejected with a clear message instead of guessed.
"""
from __future__ import annotations

import struct

import numpy as np

# Linear sRGB (D65) relative to the ICC D50 PCS, Bradford-adapted (ICC v4 sRGB).
_SRGB_D50 = np.array([[0.4360747, 0.3850649, 0.1430804],
                      [0.2225045, 0.7168786, 0.0606169],
                      [0.0139322, 0.0971045, 0.7141733]], np.float64)
_XYZ_D50_TO_SRGB = np.linalg.inv(_SRGB_D50)


class UnsupportedProfile(ValueError):
    pass


def _s15(data, offset):
    return struct.unpack_from('>i', data, offset)[0] / 65536.0


def _tags(profile):
    if len(profile) < 132 or profile[36:40] != b'acsp':
        raise UnsupportedProfile('输入色彩配置无效')
    count = struct.unpack_from('>I', profile, 128)[0]
    if count > 200:
        raise UnsupportedProfile('输入色彩配置无效')
    tags = {}
    for i in range(count):
        sig, offset, size = struct.unpack_from('>4sII', profile, 132 + 12 * i)
        if offset + size > len(profile):
            raise UnsupportedProfile('输入色彩配置无效')
        tags[sig] = profile[offset:offset + size]
    return tags


def _xyz(tag):
    if tag[:4] != b'XYZ ' or len(tag) < 20:
        raise UnsupportedProfile('输入色彩配置不是矩阵型')
    return [_s15(tag, 8), _s15(tag, 12), _s15(tag, 16)]


def _curve(tag):
    """Return a vectorised function mapping encoded [0,1] to linear [0,1]."""
    kind = tag[:4]
    if kind == b'curv':
        n = struct.unpack_from('>I', tag, 8)[0]
        if n == 0:
            return lambda x: x
        if n == 1:
            gamma = struct.unpack_from('>H', tag, 12)[0] / 256.0
            return lambda x: np.power(x, gamma)
        table = np.frombuffer(tag, '>u2', n, 12).astype(np.float64) / 65535.0
        grid = np.linspace(0, 1, n)
        return lambda x: np.interp(x, grid, table)
    if kind == b'para':
        function = struct.unpack_from('>H', tag, 8)[0]
        counts = {0: 1, 1: 3, 2: 4, 3: 5, 4: 7}
        if function not in counts:
            raise UnsupportedProfile('输入色彩配置的色调曲线类型不受支持')
        p = [_s15(tag, 12 + 4 * i) for i in range(counts[function])]
        g = p[0]
        if function == 0:
            return lambda x: np.power(x, g)
        if function == 1:
            a, b = p[1], p[2]
            return lambda x: np.where(x >= -b / a, np.power(np.maximum(a * x + b, 0), g), 0)
        if function == 2:
            a, b, c = p[1], p[2], p[3]
            return lambda x: np.where(x >= -b / a, np.power(np.maximum(a * x + b, 0), g) + c, c)
        if function == 3:
            a, b, c, d = p[1], p[2], p[3], p[4]
            return lambda x: np.where(x >= d, np.power(np.maximum(a * x + b, 0), g), c * x)
        a, b, c, d, e, f = p[1:7]
        return lambda x: np.where(x >= d, np.power(np.maximum(a * x + b, 0), g) + e, c * x + f)
    raise UnsupportedProfile('输入色彩配置的色调曲线类型不受支持')


def profile_to_linear_srgb(profile):
    """Return (curves, 3x3 matrix) converting encoded RGB to linear sRGB."""
    tags = _tags(profile)
    if profile[16:20] != b'RGB ' or profile[20:24] != b'XYZ ':
        raise UnsupportedProfile('16 位输入只支持 RGB 矩阵型色彩配置（sRGB、Display P3、Adobe RGB、ProPhoto）')
    try:
        columns = np.array([_xyz(tags[b'rXYZ']), _xyz(tags[b'gXYZ']), _xyz(tags[b'bXYZ'])], np.float64).T
        curves = [_curve(tags[k]) for k in (b'rTRC', b'gTRC', b'bTRC')]
    except KeyError as error:
        raise UnsupportedProfile('16 位输入只支持 RGB 矩阵型色彩配置（sRGB、Display P3、Adobe RGB、ProPhoto）') from error
    return curves, _XYZ_D50_TO_SRGB @ columns


def srgb_decode(x):
    return np.where(x <= .04045, x / 12.92, np.power((x + .055) / 1.055, 2.4))


def to_linear_srgb(encoded, profile=None, rows=256):
    """encoded: HxWx3 float in [0,1]. Returns float32 linear sRGB (may exceed [0,1])."""
    out = np.empty(encoded.shape, np.float32)
    if profile:
        curves, matrix = profile_to_linear_srgb(profile)
    for y in range(0, encoded.shape[0], rows):
        tile = encoded[y:y + rows].astype(np.float64)
        if profile:
            lin = np.stack([curves[c](tile[..., c]) for c in range(3)], -1)
            # macOS Accelerate can raise spurious floating-point flags from
            # matmul on finite input; check the result instead of the flags.
            with np.errstate(all='ignore'):
                converted = lin @ matrix.T
            if not np.isfinite(converted).all():
                raise UnsupportedProfile('输入色彩配置转换出现无效数值')
            out[y:y + rows] = converted
        else:
            out[y:y + rows] = srgb_decode(tile)
    return out


def encode16(linear, rows=256):
    """Linear sRGB float -> sRGB-encoded uint16 with the exact sRGB curve."""
    out = np.empty(linear.shape, np.uint16)
    for y in range(0, linear.shape[0], rows):
        t = np.clip(linear[y:y + rows].astype(np.float64), 0, 1)
        e = np.where(t <= .0031308, 12.92 * t, 1.055 * np.power(t, 1 / 2.4) - .055)
        out[y:y + rows] = np.round(np.clip(e, 0, 1) * 65535)
    return out


def write_tiff16(stream, rgb, icc_profile, software='PhotoDock'):
    """Write a baseline, uncompressed, little-endian 16-bit RGB TIFF with an ICC profile."""
    if rgb.dtype != np.uint16 or rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError('16 位 TIFF 需要 HxWx3 的 uint16 图像')
    h, w = rgb.shape[:2]
    rows_per_strip = max(1, (1 << 20) // (w * 6))
    strips = [(y, min(rows_per_strip, h - y)) for y in range(0, h, rows_per_strip)]
    software_bytes = software.encode('ascii') + b'\0'
    entries = []  # (tag, type, count, value-bytes)
    def add(tag, kind, values):
        fmt = {3: 'H', 4: 'I', 2: 'B', 5: 'I', 7: 'B'}[kind]
        if kind in (2, 7):
            data = bytes(values)
        else:
            data = struct.pack('<%d%s' % (len(values), fmt), *values)
        count = len(values) // 2 if kind == 5 else len(values)
        entries.append((tag, kind, count, data))
    add(256, 4, [w]); add(257, 4, [h]); add(258, 3, [16, 16, 16]); add(259, 3, [1])
    add(262, 3, [2]); add(273, 4, [0] * len(strips)); add(274, 3, [1]); add(277, 3, [3])
    add(278, 4, [rows_per_strip]); add(279, 4, [n * w * 6 for _, n in strips])
    add(282, 5, [300, 1]); add(283, 5, [300, 1]); add(284, 3, [1]); add(296, 3, [2])
    add(305, 2, list(software_bytes))
    if icc_profile:
        add(34675, 7, list(icc_profile))
    entries.sort()
    ifd_offset = 8
    ifd_size = 2 + 12 * len(entries) + 4
    extra_offset = ifd_offset + ifd_size
    extra = bytearray()
    placed = {}
    for tag, kind, count, data in entries:
        if len(data) > 4:
            if (extra_offset + len(extra)) % 2:
                extra.append(0)
            placed[tag] = extra_offset + len(extra)
            extra += data
    pixel_offset = extra_offset + len(extra)
    if pixel_offset % 2:
        extra.append(0); pixel_offset += 1
    offsets = []
    position = pixel_offset
    for _, n in strips:
        offsets.append(position); position += n * w * 6
    # Patch strip offsets now that the layout is known.
    for i, (tag, kind, count, data) in enumerate(entries):
        if tag == 273:
            data = struct.pack('<%dI' % len(offsets), *offsets)
            entries[i] = (tag, kind, count, data)
            if len(data) > 4:
                start = placed[tag] - extra_offset
                extra[start:start + len(data)] = data
    header = b'II*\0' + struct.pack('<I', ifd_offset)
    ifd = bytearray(struct.pack('<H', len(entries)))
    for tag, kind, count, data in entries:
        if len(data) > 4:
            ifd += struct.pack('<HHII', tag, kind, count, placed[tag])
        else:
            ifd += struct.pack('<HHI', tag, kind, count) + data.ljust(4, b'\0')
    ifd += struct.pack('<I', 0)
    stream.write(header); stream.write(ifd); stream.write(extra)
    little = rgb.astype('<u2', copy=False)
    for y, n in strips:
        stream.write(np.ascontiguousarray(little[y:y + n]).tobytes())
