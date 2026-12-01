"""Bounded, read-only capture metadata; no decoder, network or new dependency.

Classic TIFF/Exif headers cover ARW/NEF/DNG/CR2 metadata, not RAW decoding.
BMFF integer dates have ambiguous camera-local timezone and remain unknown.
References: https://exiftool.org/TagNames/EXIF.html
https://exiftool.org/TagNames/QuickTime.html (QuickTimeUTC caveat).
Sony XML support is restricted to matching NonRealTimeMeta CreationDate/@value.
"""
from __future__ import annotations

import io
import os
import re
import stat
import struct
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

MAX_READ = 2 * 1024 * 1024
MAX_XML = 128 * 1024
VIDEOS = {'.mp4', '.mov', '.crm', '.nev'}
RAWS = {'.arw', '.cr2', '.cr3', '.nef', '.nrw', '.raf', '.rw2', '.orf', '.dng'}


class MetadataError(ValueError):
    pass


class Reader:
    def __init__(self, stream, size):
        self.stream, self.size, self.used = stream, size, 0

    def at(self, offset, size):
        if offset < 0 or size < 0 or offset + size > self.size or self.used + size > MAX_READ:
            raise MetadataError('元数据超出读取范围')
        self.used += size
        self.stream.seek(offset)
        data = self.stream.read(size)
        if len(data) != size:
            raise MetadataError('元数据读取中断')
        return data


def _timestamp(value, offset=None):
    if not isinstance(value, str) or len(value) > 128:
        return ''
    value = value.strip().rstrip('\x00')
    try:
        if re.match(r'^\d{4}:\d{2}:\d{2} ', value):
            value = value[:10].replace(':', '-') + 'T' + value[11:]
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if offset and result.tzinfo is None:
            if not re.fullmatch(r'[+-]\d{2}:\d{2}', offset):
                return result.isoformat()
            result = datetime.fromisoformat(result.isoformat() + offset)
        return result.isoformat()
    except ValueError:
        return ''


def _tiff(reader, base=0, length=None):
    end = reader.size if length is None else base + length
    header = reader.at(base, 8)
    endian = '<' if header[:2] == b'II' else '>' if header[:2] == b'MM' else None
    if not endian or struct.unpack(endian + 'H', header[2:4])[0] != 42:
        raise MetadataError('暂不支持此 RAW／TIFF 元数据结构')
    root_offset = struct.unpack(endian + 'I', header[4:8])[0]
    sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1}

    def ifd(relative):
        if relative < 8 or base + relative + 2 > end:
            raise MetadataError('Exif 目录偏移无效')
        count = struct.unpack(endian + 'H', reader.at(base + relative, 2))[0]
        if count > 512 or base + relative + 2 + count * 12 > end:
            raise MetadataError('Exif 目录过大或不完整')
        table = reader.at(base + relative + 2, count * 12)
        values = {}
        for index in range(count):
            item = table[index * 12:(index + 1) * 12]
            tag, kind, number = struct.unpack(endian + 'HHI', item[:8])
            if tag not in (34665, 36867, 36881, 18246, 700) + tuple(CAMERA_TAGS) or kind not in sizes:
                continue
            size = number * sizes[kind]
            if size > (MAX_XML if tag == 700 else 512):
                continue
            offset = base + struct.unpack(endian + 'I', item[8:12])[0]
            if size > 4 and (offset < base or offset + size > end):
                continue
            payload = item[8:8 + size] if size <= 4 else reader.at(offset, size)
            if kind == 2:
                values[tag] = payload.rstrip(b'\x00').decode('ascii', 'replace')
            elif tag == 700:
                values[tag] = payload
            elif number == 1 and kind in (3, 4):
                values[tag] = struct.unpack(endian + ('H' if kind == 3 else 'I'), payload)[0]
            elif number == 1 and kind == 5:
                values[tag] = struct.unpack(endian + 'II', payload)
        return values

    root = ifd(root_offset)
    nested = {}
    warnings = []
    if isinstance(root.get(34665), int):
        try:
            nested = ifd(root[34665])
        except (MetadataError, struct.error):
            warnings.append('嵌套 Exif 日期不可读')
    captured = _timestamp(nested.get(36867), nested.get(36881))
    source = 'Exif.DateTimeOriginal' if captured else 'unknown'
    if not captured:
        captured = _timestamp(root.get(36867), root.get(36881))
        if captured:
            source = 'Exif.DateTimeOriginal.top_level'
    rating = root.get(18246)
    if not isinstance(rating, int) or not 0 <= rating <= 5:
        rating = None
    if rating is None and isinstance(root.get(700), bytes):
        rating = _xmp_rating(root[700])
    return {'captured': captured, 'date_source': source, 'rating': rating,
            'protected': None, 'warnings': warnings, 'camera': _camera(root, nested)}


CAMERA_TAGS = {271: 'make', 272: 'model', 33434: 'exposure', 33437: 'aperture', 34855: 'iso',
               37386: 'focal_length', 41989: 'focal_length_35mm', 42036: 'lens'}


def _number(value):
    text = f'{value:.1f}'
    return text[:-2] if text.endswith('.0') else text


def _camera(root, nested):
    """Shooting parameters as display-ready text; unreadable values are omitted."""
    merged = {**{k: v for k, v in root.items() if k in CAMERA_TAGS},
              **{k: v for k, v in nested.items() if k in CAMERA_TAGS}}
    result = {}
    for tag, key in CAMERA_TAGS.items():
        value = merged.get(tag)
        if isinstance(value, str):
            value = ' '.join(value.split())[:80]
            if value:
                result[key] = value
        elif isinstance(value, tuple) and len(value) == 2 and value[1]:
            numerator, denominator = value
            number = numerator / denominator
            if not 0 < number < 100000:
                continue
            if key == 'exposure':
                result[key] = (f'1/{round(denominator / numerator)}' if number < 0.5 else _number(number)) + ' s'
            elif key == 'aperture':
                result[key] = 'f/' + _number(number)
            else:
                result[key] = _number(number) + ' mm'
        elif isinstance(value, int) and 0 < value < 10 ** 7:
            result[key] = str(value) + (' mm' if key == 'focal_length_35mm' else '')
    make, model = result.get('make', ''), result.get('model', '')
    if make and model.lower().startswith(make.split()[0].lower()):
        result.pop('make')
    return result


def _xmp_rating(data):
    if len(data) > MAX_XML or b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
        return None
    try:
        root = ET.fromstring(data)
        values = []
        for node in root.iter():
            if node.tag == '{http://ns.adobe.com/xap/1.0/}Rating':
                values.append(node.text)
            values.extend(value for key, value in node.attrib.items()
                          if key == '{http://ns.adobe.com/xap/1.0/}Rating')
        if len(values) == 1:
            rating = int(values[0])
            return rating if 0 <= rating <= 5 else None
    except (ET.ParseError, ValueError, TypeError):
        pass
    return None


def _jpeg(reader):
    position = 2
    rating = None
    metadata = None
    for _ in range(256):
        marker = reader.at(position, 2)
        if marker[0] != 255:
            raise MetadataError('JPEG 元数据标记无效')
        position += 2
        if marker[1] in (0xda, 0xd9):
            break
        if marker[1] in (0x01,) or 0xd0 <= marker[1] <= 0xd7:
            continue
        length = int.from_bytes(reader.at(position, 2), 'big')
        if length < 2:
            raise MetadataError('JPEG 元数据长度无效')
        if marker[1] == 0xe1 and length <= MAX_XML:
            payload = reader.at(position + 2, length - 2)
            if payload.startswith(b'Exif\x00\x00'):
                try:
                    metadata = _tiff(Reader(io.BytesIO(payload[6:]), len(payload) - 6))
                except MetadataError:
                    pass
            elif payload.startswith(b'http://ns.adobe.com/xap/1.0/\x00'):
                rating = _xmp_rating(payload.split(b'\x00', 1)[1])
        position += length
        if position >= reader.size:
            break
    result = metadata or {'captured': '', 'date_source': 'unknown', 'rating': None,
                          'protected': None, 'warnings': []}
    if result['rating'] is None:
        result['rating'] = rating
    return result


def _png(reader):
    position = 8
    for _ in range(1024):
        length, tag = struct.unpack('>I4s', reader.at(position, 8))
        if position + 12 + length > reader.size:
            raise MetadataError('PNG 元数据长度无效')
        if tag == b'eXIf' and length <= MAX_XML:
            payload = reader.at(position + 8, length)
            return _tiff(Reader(io.BytesIO(payload), len(payload)))
        if tag == b'IEND':
            break
        position += 12 + length
    return {'captured': '', 'date_source': 'unknown', 'rating': None, 'protected': None, 'warnings': []}


def _atoms(reader, start, end):
    position = start
    for _ in range(4096):
        if position == end:
            return
        if position + 8 > end:
            raise MetadataError('视频元数据结构不完整')
        size, tag = struct.unpack('>I4s', reader.at(position, 8))
        header = 8
        if size == 1:
            size = struct.unpack('>Q', reader.at(position + 8, 8))[0]
            header = 16
        elif size == 0:
            size = end - position
        if size < header or position + size > end:
            raise MetadataError('视频元数据长度无效')
        yield tag, position + header, position + size
        position += size
    raise MetadataError('视频元数据条目过多')


def _bmff_meta(reader, start, end):
    keys, items = {}, []
    for tag, begin, finish in _atoms(reader, start + 4, end):
        if tag == b'keys':
            count = int.from_bytes(reader.at(begin + 4, 4), 'big')
            if count > 128:
                raise MetadataError('视频日期键过多')
            position = begin + 8
            for index in range(1, count + 1):
                size, namespace = struct.unpack('>I4s', reader.at(position, 8))
                if not 8 <= size <= 512 or position + size > finish:
                    raise MetadataError('视频日期键无效')
                if namespace == b'mdta':
                    keys[index] = reader.at(position + 8, size - 8).decode('utf-8', 'replace')
                position += size
        elif tag == b'ilst':
            items = list(_atoms(reader, begin, finish))
    for index, begin, finish in items:
        if keys.get(int.from_bytes(index, 'big')) != 'com.apple.quicktime.creationdate':
            continue
        for tag, payload, last in _atoms(reader, begin, finish):
            if tag == b'data' and 8 <= last - payload <= 256:
                data = reader.at(payload, last - payload)
                if int.from_bytes(data[:4], 'big') & 0xffffff != 1:
                    continue
                captured = _timestamp(data[8:].decode('utf-8', 'replace'))
                if captured and datetime.fromisoformat(captured).tzinfo is not None:
                    return captured
    return ''


def _bmff(reader):
    candidates, integer_hints = [], []
    count = 0
    def walk(start, end, depth=0):
        nonlocal count
        if depth > 5:
            raise MetadataError('视频元数据嵌套过深')
        for tag, begin, finish in _atoms(reader, start, end):
            count += 1
            if count > 4096:
                raise MetadataError('视频元数据条目过多')
            if tag in (b'moov', b'udta'):
                walk(begin, finish, depth + 1)
            elif tag == b'meta':
                captured = _bmff_meta(reader, begin, finish)
                if captured:
                    candidates.append(captured)
            elif tag == b'mvhd' and finish - begin >= 12:
                version = reader.at(begin, 1)[0]
                size = 8 if version == 1 else 4 if version == 0 else 0
                if size:
                    seconds = int.from_bytes(reader.at(begin + 4, size), 'big')
                    if seconds:
                        try:
                            integer_hints.append((datetime(1904, 1, 1) + timedelta(seconds=seconds)).isoformat())
                        except OverflowError:
                            pass
    walk(0, reader.size)
    unique = sorted(set(candidates))
    captured = unique[0] if len(unique) == 1 else ''
    warnings = []
    if len(unique) > 1:
        warnings.append('视频含冲突的拍摄时间，暂不自动按日期筛选')
    elif not captured and integer_hints:
        warnings.append('视频整数创建时间未确认相机时区，暂不自动按日期筛选')
    return {'captured': captured, 'date_source': 'QuickTime.Keys.CreationDate' if captured else 'unknown',
            'rating': None, 'protected': None, 'warnings': warnings,
            'ambiguous_create_times': integer_hints}


def _sidecar_date(path):
    candidates, warnings = [], []
    for name in (path.stem + 'M01.XML', path.stem + '.XML', path.stem + 'M01.xml', path.stem + '.xml'):
        sidecar = path.with_name(name)
        try:
            fd = os.open(sidecar, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            continue
        except OSError:
            warnings.append('视频日期侧文件不可读')
            continue
        with os.fdopen(fd, 'rb') as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_XML:
                continue
            data = source.read(MAX_XML + 1)
        if len(data) > MAX_XML or b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
            warnings.append('视频日期侧文件格式不支持')
            continue
        try:
            root = ET.fromstring(data)
            if root.tag.rsplit('}', 1)[-1] != 'NonRealTimeMeta' or not root.tag.startswith('{urn:schemas-professionalDisc:nonRealTimeMeta:'):
                continue
            values = [node.attrib.get('value') for node in root.iter()
                      if node.tag.rsplit('}', 1)[-1] == 'CreationDate']
            if len(values) == 1:
                captured = _timestamp(values[0])
                if captured:
                    candidates.append(captured)
        except (ET.ParseError, ValueError):
            warnings.append('视频日期侧文件格式不支持')
    unique = sorted(set(candidates))
    if len(unique) > 1:
        warnings.append('视频日期侧文件互相冲突')
    return unique[0] if len(unique) == 1 else '', warnings


def read_metadata(path):
    path = Path(path)
    result = {'captured': '', 'date_source': 'unknown', 'rating': None,
              'protected': None, 'warnings': []}
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise MetadataError('来源不是普通媒体文件')
            reader = Reader(stream, info.st_size)
            magic = reader.at(0, min(8, info.st_size))
            if magic.startswith(b'\xff\xd8'):
                result = _jpeg(reader)
            elif magic == b'\x89PNG\r\n\x1a\n':
                result = _png(reader)
            elif magic[:2] in (b'II', b'MM'):
                result = _tiff(reader)
            elif path.suffix.lower() in VIDEOS or path.suffix.lower() == '.cr3':
                result = _bmff(reader)
            else:
                result['warnings'].append('此格式的拍摄日期尚不能可靠读取')
    except (OSError, MetadataError, struct.error, ValueError, OverflowError) as error:
        result['warnings'].append('拍摄日期不可读：' + str(error))
    if path.suffix.lower() in VIDEOS:
        sidecar, warnings = _sidecar_date(path)
        result['warnings'].extend(warnings)
        if sidecar:
            result['warnings'] = [warning for warning in result['warnings']
                                  if warning != '视频整数创建时间未确认相机时区，暂不自动按日期筛选']
            if result['captured'] and result['captured'] != sidecar:
                result['warnings'].append('内嵌日期与 Sony 日期侧文件不一致，采用对应侧文件的相机时间')
            result.update(captured=sidecar, date_source='Sony.XML.CreationDate')
    # Never infer camera protection from FAT/macOS permissions or file names.
    return result
