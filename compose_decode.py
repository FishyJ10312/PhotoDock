"""Decode composition inputs (JPEG/PNG/TIFF, HEIF and Sony ARW) into oriented sRGB.

Originals are only read. RAW files go through LibRaw (rawpy) with fixed,
frame-independent settings so every frame in a burst gets the same tone curve:
camera white balance, no auto-brightening, sRGB primaries and the sRGB-like
gamma. When LibRaw cannot read a file (for example a camera newer than the
bundled LibRaw) and on all HEIF files, macOS ImageIO is used through ``sips``
to write a temporary PNG, which is then read with its embedded profile.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from pixels import srgb_image

PLAIN = ('.jpg', '.jpeg', '.png', '.tif', '.tiff')
HEIF = ('.heic', '.heif', '.hif')
RAW = ('.arw',)
SUPPORTED = PLAIN + HEIF + RAW
UNSUPPORTED_MESSAGE = '合成支持 JPEG、PNG、TIFF、HEIF（HEIC/HIF）和 Sony ARW；请先导出为 TIFF 或 JPEG'
SIPS_TIMEOUT = 120


def format_family(path) -> str:
    suffix = Path(path).suffix.lower()
    return {'.jpeg': '.jpg', '.tif': '.tiff', '.heif': '.heic', '.hif': '.heic'}.get(suffix, suffix)


def supported(path) -> bool:
    return Path(path).suffix.lower() in SUPPORTED


def _sips():
    tool = shutil.which('sips') or ('/usr/bin/sips' if os.path.exists('/usr/bin/sips') else None)
    return tool


def _sips_to_png(path, directory):
    tool = _sips()
    if tool is None:
        raise ValueError('这台电脑无法解码此 HEIF/RAW 文件（需要 macOS 系统解码器），请先导出为 TIFF 或 JPEG')
    out = Path(directory) / 'decoded.png'
    try:
        subprocess.run([tool, '-s', 'format', 'png', str(path), '--out', str(out)],
                       check=True, capture_output=True, timeout=SIPS_TIMEOUT)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as error:
        raise ValueError('系统解码器无法读取 %s，请确认文件完整，或先导出为 TIFF 后重试' % Path(path).name) from error
    if not out.is_file() or out.stat().st_size == 0:
        raise ValueError('系统解码器没有输出 %s 的图像' % Path(path).name)
    return out


def _rawpy_rgb(path, half_size):
    import rawpy
    with rawpy.imread(str(path)) as raw:
        rgb = raw.postprocess(use_camera_wb=True, no_auto_bright=True, output_bps=16,
                              output_color=rawpy.ColorSpace.sRGB, gamma=(2.4, 12.92),
                              half_size=half_size, user_flip=None)
    # The composition workspace is 8-bit sRGB; round, don't truncate.
    return ((rgb.astype(np.uint32) * 255 + 32767) // 65535).astype(np.uint8)


def _rawpy_size(path):
    import rawpy
    with rawpy.imread(str(path)) as raw:
        w, h, flip = raw.sizes.width, raw.sizes.height, raw.sizes.flip
    return (h, w) if flip in (5, 6) else (w, h)


def _sips_size(path):
    tool = _sips()
    if tool is None:
        raise ValueError('这台电脑无法读取此 HEIF/RAW 文件的尺寸（需要 macOS 系统解码器）')
    try:
        result = subprocess.run([tool, '-g', 'pixelWidth', '-g', 'pixelHeight', '-g', 'orientation', str(path)],
                                check=True, capture_output=True, text=True, timeout=30)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as error:
        raise ValueError('系统解码器无法读取 %s 的尺寸' % Path(path).name) from error
    values = {}
    for line in result.stdout.splitlines():
        key, _, value = line.strip().partition(':')
        values[key.strip()] = value.strip()
    try:
        w, h = int(values['pixelWidth']), int(values['pixelHeight'])
    except (KeyError, ValueError) as error:
        raise ValueError('系统解码器没有返回 %s 的尺寸' % Path(path).name) from error
    return (h, w) if values.get('orientation') in ('5', '6', '7', '8') else (w, h)


def oriented_size(path):
    """Display size after EXIF orientation, without decoding all pixels."""
    suffix = Path(path).suffix.lower()
    if suffix in PLAIN:
        with Image.open(path) as source:
            size = source.size
            if source.getexif().get(274, 1) in (5, 6, 7, 8):
                size = (size[1], size[0])
        return size
    if suffix in RAW:
        try:
            return _rawpy_size(path)
        except Exception:
            return _sips_size(path)
    if suffix in HEIF:
        return _sips_size(path)
    raise ValueError(UNSUPPORTED_MESSAGE)


def open_srgb(path, max_side=None):
    """Return an oriented 8-bit sRGB PIL image; the caller closes it."""
    suffix = Path(path).suffix.lower()
    if suffix in PLAIN:
        with Image.open(path) as src:
            return srgb_image(src, None)
    if suffix in RAW:
        try:
            half = False
            if max_side is not None:
                w, h = _rawpy_size(path)
                half = max(w, h) >= 2 * max_side
            return Image.fromarray(_rawpy_rgb(path, half))
        except ImportError:
            pass
        except Exception:
            pass  # Fall back to the system decoder (newer camera models).
    elif suffix not in HEIF:
        raise ValueError(UNSUPPORTED_MESSAGE)
    with tempfile.TemporaryDirectory(prefix='photodock-decode-') as directory:
        decoded = _sips_to_png(path, directory)
        with Image.open(decoded) as src:
            image = srgb_image(src, None)
            image.load()
            return image
