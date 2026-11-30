"""Disk and memory checks for a composition, from the output size known at submit time.

The checks run before any photo is decoded, so an export that cannot fit fails
in seconds with the numbers, instead of after the whole merge with a system
error. A disk that fills up during the save is reported the same way.
"""
import errno
import os
import shutil
from pathlib import Path

DISK_MARGIN = 256 * 1024**2
# Upper bounds of bytes written per output pixel: the image, the full-size
# 8-bit reference PNG used for comparison, and for 16-bit TIFF the display JPEG.
EXPORT_BYTES_PER_PIXEL = {'tiff16': 6 + 3 + 2, 'png': 3 + 3, 'jpg': 2 + 3}
# Peak process memory of a full-size 16-bit long exposure, per output pixel and
# independent of the number of photos (frames are accumulated one at a time).
# Measured: 33 MP Display P3 TIFF on an M4 Pro 3.1 GB (~95 B/px including the
# runtime); 33 MP sRGB TIFF on Linux 1.8 GB. Rounded up.
FULL_SIZE_BYTES_PER_PIXEL = 100
# Refuse above this share of physical memory: macOS would page heavily.
MEMORY_SHARE = .8
DISK_FULL_MESSAGE = '磁盘空间不足，成片没有保存；未完成的文件已清理，原片和已有成片没有改动。请释放空间后重试。'


def output_size(width, height, output_format, preview):
    """Pixels of the exported image: preview 1400 px, JPEG/PNG 4000 px, 16-bit TIFF full size."""
    limit = 1400 if preview else None if output_format == 'tiff16' else 4000
    if limit is None or max(width, height) <= limit:
        return width, height
    scale = limit / max(width, height)
    return max(1, round(width * scale)), max(1, round(height * scale))


def human(size):
    return '%.1f GB' % (size / 1024**3) if size >= 1024**3 else '%d MB' % max(1, round(size / 1024**2))


def export_bytes(width, height, output_format):
    return EXPORT_BYTES_PER_PIXEL['jpg' if output_format == 'jpeg' else output_format] * width * height


def check_disk(root, width, height, output_format):
    root = Path(root)
    while not root.exists() and root != root.parent:
        root = root.parent
    need = export_bytes(width, height, output_format)
    free = shutil.disk_usage(root).free
    if free < need + DISK_MARGIN:
        raise ValueError('磁盘空间不足：这次成片约需 %s（另需留出 %s 余量），资料库所在磁盘只剩 %s。请释放空间后重试%s。'
                         % (human(need), human(DISK_MARGIN), human(free),
                            '，或改用 JPEG/PNG（最长边 4000px）' if output_format == 'tiff16' else ''))


def physical_memory():
    try:
        return os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')
    except (AttributeError, ValueError, OSError):
        return None


def check_memory(width, height):
    """Only the full-size path scales with the photo; the 4000 px paths are bounded."""
    total = physical_memory()
    need = FULL_SIZE_BYTES_PER_PIXEL * width * height
    if total and need > MEMORY_SHARE * total:
        raise ValueError('原尺寸 16 位处理这组 %d 万像素照片约需 %s 内存，这台电脑共 %s，可能非常慢甚至卡住。'
                         '请改用 JPEG/PNG（最长边 4000px）后重试。' % (round(width * height / 1e4), human(need), human(total)))


def disk_full(error):
    return isinstance(error, OSError) and error.errno in (errno.ENOSPC, getattr(errno, 'EDQUOT', errno.ENOSPC))
