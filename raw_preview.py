"""Bounded embedded JPEG thumbnails for Sony's classic TIFF ARW files."""
import io
import os
import stat
import struct
from pathlib import Path

from PIL import Image

from media_metadata import MetadataError, Reader
from pixels import srgb_image


THUMBNAIL_SIZE = (720, 540)
MAX_IFDS = 16
MAX_JPEG_BYTES = 12 * 1024 * 1024
MAX_TOTAL_JPEG_BYTES = 24 * 1024 * 1024
MAX_JPEG_PIXELS = 40_000_000
MAX_DRAFT_PIXELS = 4_000_000

_SCALAR_TAGS = {259, 262, 273, 274, 279, 513, 514}
_PREVIEW_ERRORS = (OSError, ValueError, TypeError, SyntaxError, EOFError, IndexError,
                   KeyError, OverflowError, struct.error, Image.DecompressionBombError)


def _ifd(reader, order, offset):
    if offset < 8:
        raise MetadataError('无效的 ARW 图像目录偏移')
    count, = struct.unpack(order + 'H', reader.at(offset, 2))
    if count > 512:
        raise MetadataError('ARW 图像目录过大')
    table = reader.at(offset + 2, count * 12 + 4)
    tags = {}
    for tag, kind, length, field in struct.iter_unpack(order + 'HHI4s', table[:-4]):
        if tag in _SCALAR_TAGS and length == 1 and kind in (3, 4):
            tags[tag], = struct.unpack_from(order + ('H' if kind == 3 else 'I'), field)
        elif tag == 271 and kind == 2 and 0 < length <= 16:
            data = field[:length] if length <= 4 else reader.at(struct.unpack(order + 'I', field)[0], length)
            tags[tag] = data.strip(b'\x00 ').upper()
        elif tag == 330 and kind in (4, 13) and 0 < length <= MAX_IFDS:
            data = field if length == 1 else reader.at(struct.unpack(order + 'I', field)[0], length * 4)
            tags[tag] = struct.unpack(order + f'{length}I', data)
    return tags, struct.unpack_from(order + 'I', table, count * 12)[0]


def _jpeg_ranges(reader):
    header = reader.at(0, 8)
    order = {b'II': '<', b'MM': '>'}.get(header[:2])
    if order is None or struct.unpack_from(order + 'H', header, 2)[0] != 42:
        return []
    root, = struct.unpack_from(order + 'I', header, 4)
    root_tags, next_ifd = _ifd(reader, order, root)
    if root_tags.get(271) != b'SONY':
        return []

    candidates = {}
    seen = {root}
    pending = [next_ifd, *root_tags.get(330, ())]
    tags = root_tags
    while True:
        orientation = tags.get(274, root_tags.get(274, 1))
        ranges = [(tags.get(513, 0), tags.get(514, 0))]
        # A self-contained JPEG strip can be used; RAW sensor strips and
        # multi-strip tiled/abbreviated JPEGs do not form standalone previews.
        if tags.get(259) == 7 and tags.get(262) in (None, 1, 2, 6):
            ranges.append((tags.get(273, 0), tags.get(279, 0)))
        for offset, size in ranges:
            if offset >= 8 and 4 <= size <= MAX_JPEG_BYTES and offset + size <= reader.size:
                candidates.setdefault((offset, size), orientation)

        while pending and (pending[0] in seen or pending[0] == 0):
            pending.pop(0)
        if not pending or len(seen) >= MAX_IFDS:
            break
        offset = pending.pop(0)
        seen.add(offset)
        try:
            tags, next_ifd = _ifd(reader, order, offset)
        except MetadataError:
            tags, next_ifd = {}, 0
        pending.extend((next_ifd, *tags.get(330, ())))
    return sorted(candidates.items(), key=lambda entry: entry[0][1])


def _decode(payload, orientation):
    with Image.open(io.BytesIO(payload), formats=('JPEG',)) as image:
        if image.width * image.height > MAX_JPEG_PIXELS:
            return None
        exif = image.getexif()
        if exif.get(274) not in range(1, 9) and orientation in range(2, 9):
            exif[274] = orientation
        rotated = exif.get(274, 1) in (5, 6, 7, 8)
        bounds = THUMBNAIL_SIZE[::-1] if rotated else THUMBNAIL_SIZE
        sufficient = any(n >= limit for n, limit in zip(image.size, bounds))
        image.draft('RGB', bounds)
        if image.width * image.height > MAX_DRAFT_PIXELS:
            return None
        thumbnail = srgb_image(image, max_side=None)
        thumbnail.thumbnail(THUMBNAIL_SIZE, Image.Resampling.LANCZOS)
        return thumbnail, sufficient


def arw_preview(path):
    """Return an oriented RGB thumbnail from a Sony ARW, or None."""
    if Path(path).suffix.lower() != '.arw':
        return None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                return None
            fallback = None
            budget = MAX_TOTAL_JPEG_BYTES
            for (offset, size), orientation in _jpeg_ranges(Reader(stream, info.st_size)):
                if size > budget:
                    break
                budget -= size
                stream.seek(offset)
                payload = stream.read(size)
                if len(payload) != size or not payload.startswith(b'\xff\xd8'):
                    continue
                try:
                    decoded = _decode(payload, orientation)
                except _PREVIEW_ERRORS:
                    continue
                if decoded is None:
                    continue
                thumbnail, sufficient = decoded
                if sufficient:
                    return thumbnail
                if fallback is None or max(thumbnail.size) > max(fallback.size):
                    fallback = thumbnail
            return fallback
    except _PREVIEW_ERRORS:
        return None


def extract_arw_jpeg(path):
    """Return the largest valid embedded JPEG's bytes and display orientation."""
    if Path(path).suffix.lower() != '.arw':
        return None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                return None
            best = None
            best_pixels = 0
            budget = MAX_TOTAL_JPEG_BYTES
            for (offset, size), orientation in _jpeg_ranges(Reader(stream, info.st_size)):
                if size > budget:
                    break
                budget -= size
                stream.seek(offset)
                payload = stream.read(size)
                if len(payload) != size or not payload.startswith(b'\xff\xd8'):
                    continue
                try:
                    with Image.open(io.BytesIO(payload), formats=('JPEG',)) as image:
                        pixels = image.width * image.height
                        if pixels <= best_pixels or pixels > MAX_JPEG_PIXELS:
                            continue
                        embedded_orientation = image.getexif().get(274)
                        if embedded_orientation in range(1, 9):
                            orientation = embedded_orientation
                        elif orientation not in range(1, 9):
                            orientation = 1
                        # JPEG draft still walks the complete entropy stream,
                        # while avoiding a full-resolution bitmap allocation.
                        image.draft('RGB', THUMBNAIL_SIZE)
                        if image.width * image.height > MAX_DRAFT_PIXELS:
                            continue
                        image.load()
                except _PREVIEW_ERRORS:
                    continue
                best = payload, orientation
                best_pixels = pixels
            return best
    except _PREVIEW_ERRORS:
        return None
