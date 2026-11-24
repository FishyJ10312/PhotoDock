"""Read-only card scanning and owned-inbox copies; no library database writes.

The caller persists tasks and runs this worker in bounded child processes.
Never pass an entry's source path to Library.enqueue; only enqueue copy()['path'].
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import re
import stat
import subprocess
import sys
import uuid
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from media_metadata import read_metadata, RAWS, VIDEOS
from import_progress import ShaReadWriter
from xmp_sidecar import MAX_XMP, RAW_EXTENSIONS, parse_rating, read_sidecar, sync_directory

SUPPORTED = {'.jpg', '.jpeg', '.png', '.tif', '.tiff', '.heic', '.heif', '.hif'} | RAWS | VIDEOS


class CardImportError(ValueError):
    pass


def stat_identity(info):
    return {'device': info.st_dev, 'inode': info.st_ino, 'bytes': info.st_size,
            'mtime_ns': info.st_mtime_ns, 'ctime_ns': info.st_ctime_ns}


def directory_identity(path):
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode):
        raise CardImportError('来源目录已离线')
    identity = {'path': str(path), 'device': info.st_dev, 'inode': info.st_ino}
    parts = path.parts
    if sys.platform == 'darwin' and len(parts) >= 3 and parts[:2] == ('/', 'Volumes'):
        mount = Path('/Volumes') / parts[2]
        try:
            process = subprocess.run(['/usr/sbin/diskutil', 'info', '-plist', str(mount)],
                                     capture_output=True, timeout=2, check=False)
            if process.returncode == 0 and len(process.stdout) <= 256 * 1024:
                data = plistlib.loads(process.stdout)
                if Path(data.get('MountPoint', '')).resolve() == mount.resolve():
                    value = data.get('VolumeUUID') or data.get('FileSystemUUID')
                    if isinstance(value, str) and value:
                        identity.update(volume_uuid=value, mount_path=str(mount))
        except (OSError, subprocess.TimeoutExpired, ValueError, plistlib.InvalidFileException):
            pass
    return identity


def _mounted_uuid(mount, device):
    """Read the current Darwin volume UUID and exact mount point from an open FD."""
    import ctypes
    import struct
    import uuid

    # sys/attr.h: ATTR_VOL_INFO | ATTR_VOL_MOUNTPOINT | ATTR_VOL_UUID.
    class AttrList(ctypes.Structure):
        _fields_ = [('count', ctypes.c_ushort), ('reserved', ctypes.c_uint16),
                    ('common', ctypes.c_uint32), ('volume', ctypes.c_uint32),
                    ('directory', ctypes.c_uint32), ('file', ctypes.c_uint32),
                    ('fork', ctypes.c_uint32)]

    try:
        function = ctypes.CDLL(None, use_errno=True).fgetattrlist
        function.argtypes = (ctypes.c_int, ctypes.POINTER(AttrList), ctypes.c_void_p,
                             ctypes.c_size_t, ctypes.c_ulong)
        function.restype = ctypes.c_int
        attrs = AttrList(5, 0, 0, 0x80041000, 0, 0, 0)
        data = ctypes.create_string_buffer(4096)
        fd = os.open(mount, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            before = os.fstat(fd)
            if before.st_dev != device or function(fd, ctypes.byref(attrs), data, len(data), 0) != 0:
                return None
            size, offset, length, value = struct.unpack_from('=IiI16s', data.raw)
            # attrreference offsets are relative to the reference at byte 4.
            start = 4 + offset
            if not (28 <= start <= size <= len(data) and 0 < length <= size - start):
                return None
            if data.raw[start:start+length] != os.fsencode(mount) + b'\x00':
                return None
            after = mount.lstat()
            captured = uuid.UUID(bytes=value)
            if (not stat.S_ISDIR(after.st_mode) or (after.st_dev, after.st_ino) !=
                    (before.st_dev, before.st_ino) or captured.int == 0):
                return None
            return str(captured).upper()
        finally:
            os.close(fd)
    except (OSError, AttributeError, ValueError, struct.error):
        # Volume attributes are optional. The original diskutil path remains
        # authoritative for unsupported filesystems and unexpected responses.
        return None


def directory_identity_matches(path, expected):
    # Scans continue to capture the diskutil identity. During each transfer,
    # accept the local syscall only when it agrees with that exact identity.
    parts = path.parts
    if (sys.platform == 'darwin' and len(parts) >= 3 and parts[:2] == ('/', 'Volumes')
            and set(expected) == {'path', 'device', 'inode', 'volume_uuid', 'mount_path'}):
        mount = Path('/Volumes') / parts[2]
        if expected['path'] == str(path) and expected['mount_path'] == str(mount):
            info = path.stat()
            if (not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino) !=
                    (expected['device'], expected['inode'])):
                return False
            actual_uuid = _mounted_uuid(mount, info.st_dev)
            if actual_uuid is not None and actual_uuid == expected['volume_uuid']:
                after = path.stat()
                return stat.S_ISDIR(after.st_mode) and (after.st_dev, after.st_ino) == (
                    info.st_dev, info.st_ino)
    return directory_identity(path) == expected


def _cancelled(cancel):
    return bool(cancel() if callable(cancel) else cancel.is_set() if hasattr(cancel, 'is_set') else cancel)


def _valid_sha(value):
    return isinstance(value,str) and len(value)==64 and all(c in '0123456789abcdef' for c in value)


@contextmanager
def _pinned_file(path, expected=None):
    """Open every path component without links, and recheck the anchored chain."""
    path=Path(path)
    if not path.is_absolute() or '..' in path.parts or len(path.parts)<2:
        raise CardImportError('核对路径无效')
    directories=[]
    incoming=None
    try:
        flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_NONBLOCK
        fd=os.open(path.anchor,flags)
        directories.append((path.anchor,fd,os.fstat(fd)))
        for part in path.parts[1:-1]:
            fd=os.open(part,flags,dir_fd=fd)
            directories.append((part,fd,os.fstat(fd)))
        input_fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        incoming=os.fdopen(input_fd,'rb')
        before=os.fstat(incoming.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size<1:
            raise CardImportError('核对对象不是完整普通文件')
        if expected is not None and stat_identity(before)!=expected:
            raise CardImportError('来源文件已变化，请重新扫描')
        proof={'path':str(path),'file':stat_identity(before),
               'directories':[[info.st_dev,info.st_ino] for _,_,info in directories]}

        def current():
            after=os.fstat(incoming.fileno())
            actual=os.stat(path.name,dir_fd=directories[-1][1],follow_symlinks=False)
            if not stat.S_ISREG(actual.st_mode) or stat_identity(after)!=stat_identity(before) or stat_identity(actual)!=stat_identity(before):
                raise CardImportError('核对文件在读取中变化')
            for index,(part,opened,info) in enumerate(directories):
                now=os.stat(part,dir_fd=directories[index-1][1] if index else None,follow_symlinks=False)
                if not stat.S_ISDIR(now.st_mode) or (now.st_dev,now.st_ino)!=(info.st_dev,info.st_ino):
                    raise CardImportError('核对目录在读取中变化')
            return proof

        yield incoming,before,current,proof
    finally:
        if incoming is not None:incoming.close()
        for _,fd,_ in reversed(directories):os.close(fd)


def proof_current(proof):
    """Only reuse a complete SHA proof while its no-link path and version match."""
    if not isinstance(proof,dict) or not isinstance(proof.get('file'),dict):return False
    try:
        with _pinned_file(proof.get('path',''),proof['file']) as (_,_,current,opened):
            return opened==proof and current()==proof
    except (OSError,ValueError,TypeError):return False


def _read_hash(incoming,cancel=None,progress=None,stage=None,total=None):
    checksum=hashlib.sha256();size=0
    def observed():
        if progress is not None:
            try:progress(stage,size,total)
            except Exception:pass  # Optional read telemetry never proves SHA.
    observed()
    while True:
        if _cancelled(cancel):raise CardImportError('已取消核对，卡内原文件保留')
        block=incoming.read(1024*1024)
        if not block:break
        checksum.update(block);size+=len(block);observed()
    if _cancelled(cancel):raise CardImportError('已取消核对，卡内原文件保留')
    return checksum.hexdigest(),size


def _companion_rating(data):
    try:
        ratings = parse_rating(data)[1]
        value = ratings[0]['value'] if ratings else None
        return value if type(value) is int and 0 <= value <= 5 else None
    except ValueError:
        # Import preserves even XMP we cannot interpret. Rating editing has
        # its own stricter validation; never reserialize an incoming companion.
        return None


def _read_companion(incoming, info):
    if info.st_size > MAX_XMP:
        raise CardImportError('XMP 旁车超过16MB，请单独核对')
    data = incoming.read(MAX_XMP + 1)
    if len(data) != info.st_size or len(data) > MAX_XMP:
        raise CardImportError('XMP 旁车读取期间变化，请重新扫描')
    return data


def _companion_names(names, stem):
    raws, xmps = [], []
    for name in names:
        part = Path(name)
        if part.stem.casefold() != stem: continue
        if part.suffix.lower() in RAWS | RAW_EXTENSIONS: raws.append(name)
        if part.suffix.lower() == '.xmp': xmps.append(name)
    return raws, xmps


def _publish_companion(directory, temporary, target):
    if sys.platform == 'darwin':
        # Exclusive same-directory rename is atomic even if the worker is
        # terminated immediately after publication (no two-name link window).
        import ctypes
        rename = ctypes.CDLL(None, use_errno=True).renameatx_np
        rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                           ctypes.c_char_p, ctypes.c_uint)
        rename.restype = ctypes.c_int
        if rename(directory, os.fsencode(temporary), directory, os.fsencode(target), 0x4):
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error), target)
    else:
        # Development/test platforms retain the no-overwrite link semantics.
        os.link(temporary, target, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        os.unlink(temporary, dir_fd=directory)


class CardBackend:
    def __init__(self, app_root, library_path, nas_path='',progress=None):
        self.progress=progress
        self.app_root = Path(app_root).resolve()
        self.inbox = self.app_root / 'inbox'
        self.library_path=Path(library_path).resolve()
        self.blocked = [self.app_root, self.library_path]
        if nas_path:
            self.blocked.append(Path(nas_path).resolve())

    def _source(self, value):
        path = Path(value).expanduser()
        if not path.is_absolute() or path.is_symlink():
            raise CardImportError('请选择真实、已挂载的来源文件夹')
        try:
            path = path.resolve(strict=True)
        except OSError as error:
            raise CardImportError('来源目录已离线') from error
        if not path.is_dir():
            raise CardImportError('来源不是文件夹')
        for blocked in self.blocked:
            if path == blocked or path in blocked.parents or blocked in path.parents:
                raise CardImportError('来源不能与应用、原片或 NAS 目录相同或互相包含')
        return path

    def browse(self, value):
        path = Path(value).expanduser()
        if not path.is_absolute() or path.is_symlink():
            raise CardImportError('请选择真实来源文件夹')
        path = path.resolve(strict=True)
        if not path.is_dir():
            raise CardImportError('来源不是文件夹')
        entries = []
        with os.scandir(path) as items:
            for index, item in enumerate(items):
                if index >= 5000:
                    raise CardImportError('此目录项目过多，请选择更具体的来源')
                if not item.name.startswith('.') and item.is_dir(follow_symlinks=False):
                    entries.append({'name': item.name, 'path': str(path / item.name)})
        selectable, reason = True, ''
        try:
            self._source(path)
        except CardImportError as error:
            selectable, reason = False, str(error)
        return {'path': str(path), 'parent': str(path.parent) if path.parent != path else None,
                'folders': sorted(entries, key=lambda item: item['name'].casefold())[:300],
                'identity': directory_identity(path), 'selectable': selectable,
                'reason': reason, 'can_create': False,
                'favorites': [{'name': '相机卡与磁盘', 'path': '/Volumes'},
                              {'name': '个人文件夹', 'path': str(Path.home())}]}

    def discover(self):
        volumes = Path('/Volumes')
        if not volumes.is_dir():
            return []
        rows = []
        with os.scandir(volumes) as items:
            for index, item in enumerate(items):
                if index >= 100:
                    break
                if not item.name.startswith('.') and item.is_dir(follow_symlinks=False):
                    path = Path(item.path)
                    if any((path / name).is_dir() and not (path / name).is_symlink()
                           for name in ('DCIM', 'PRIVATE')):
                        try:
                            path = self._source(path)
                            rows.append({'name': item.name, 'path': str(path), 'identity': directory_identity(path)})
                        except (OSError, CardImportError):
                            pass
        return rows

    def scan(self, source, scope='today', day=None, cancel=None):
        if scope not in ('today', 'all', 'date'):
            raise CardImportError('请选择当日、全部或指定日期')
        day = day or datetime.now().date().isoformat()
        try:
            if date.fromisoformat(day).isoformat() != day:
                raise ValueError()
        except (ValueError, TypeError):
            raise CardImportError('日期需为 YYYY-MM-DD')
        source = self._source(source)
        identity = directory_identity(source)
        entries, warnings, ignored = [], [], 0
        visited = xmp_count = 0
        for current, directories, files in os.walk(source, followlinks=False):
            if _cancelled(cancel):
                raise CardImportError('已取消扫描')
            # One pass per directory. Sidecars belong only to an unambiguous
            # same-stem RAW, not to an independently selected media row.
            companions, raw_names = {}, {}
            for name in files + directories:
                if name.startswith('.'): continue
                part = Path(name)
                if part.suffix.lower() == '.xmp':
                    companions.setdefault(part.stem.casefold(), []).append(name)
                elif part.suffix.lower() in RAWS | RAW_EXTENSIONS:
                    raw_names.setdefault(part.stem.casefold(), []).append(name)
            directories[:] = sorted(name for name in directories if not name.startswith('.')
                                    and not (Path(current) / name).is_symlink())
            for name in sorted(files):
                if _cancelled(cancel):
                    raise CardImportError('已取消扫描')
                visited += 1
                if visited > 100000:
                    raise CardImportError('来源项目超过扫描上限，请选择更具体的目录')
                path = Path(current) / name
                if not name.startswith('.') and path.suffix.lower() == '.xmp':
                    xmp_count += 1
                if name.startswith('.') or path.suffix.lower() not in SUPPORTED:
                    ignored += 1
                    continue
                if path.is_symlink():
                    warnings.append('跳过链接文件：' + name)
                    continue
                before = path.stat()
                if not stat.S_ISREG(before.st_mode) or before.st_size == 0:
                    warnings.append('跳过空文件或特殊文件：' + name)
                    continue
                metadata = read_metadata(path)
                after = path.stat()
                if stat_identity(before) != stat_identity(after):
                    raise CardImportError('来源文件在扫描中变化，请重新扫描')
                captured = metadata.get('captured', '')
                kind = 'video' if path.suffix.lower() in VIDEOS else 'raw' if path.suffix.lower() in RAWS else 'image'
                selected = scope == 'all' or bool(captured and captured[:10] == day)
                relative = str(path.relative_to(source))
                stamp = stat_identity(after)
                # A previously completed name is not proof that a newly shot
                # file with that name is already imported. Key the source
                # version; the downstream library still deduplicates contents.
                version = {'source': identity.get('volume_uuid', str(source)), 'path': relative,
                           'bytes': after.st_size, 'mtime_ns': after.st_mtime_ns,
                           'ctime_ns': after.st_ctime_ns, 'inode': after.st_ino,
                           'captured': captured}
                sidecar, issue = None, ''
                matches = companions.get(path.stem.casefold(), [])
                if path.suffix.lower() in RAW_EXTENSIONS and matches:
                    if len(matches) != 1 or len(raw_names.get(path.stem.casefold(), [])) != 1:
                        issue = '同名 RAW 或 XMP 旁车不唯一，请分目录后重新扫描'
                    else:
                        companion_path = path.with_name(matches[0])
                        try:
                            with _pinned_file(companion_path) as (incoming, info, verify, _):
                                data = _read_companion(incoming, info)
                                verify()
                            sidecar = {'path': str(companion_path.relative_to(source)),
                                       'stat_identity': stat_identity(info),
                                       'sha256': hashlib.sha256(data).hexdigest()}
                            value = _companion_rating(data)
                            if value is not None:
                                metadata['rating'] = value
                        except (OSError, CardImportError) as error:
                            issue = 'XMP 旁车无法安全读取：' + str(error)
                    if sidecar is not None:
                        # Like the RAW key, omit the transient mount device
                        # number. The current scan still records it in the
                        # pinned read proof used by the worker.
                        version['sidecar'] = {k:sidecar[k] for k in ('path','sha256')}
                        version['sidecar'].update({
                            k:sidecar['stat_identity'][k]
                            for k in ('inode','bytes','mtime_ns','ctime_ns')})
                    if issue:
                        version['sidecar_issue'] = issue
                        if len(warnings) < 100: warnings.append(name + '：' + issue)
                key = hashlib.sha256(json.dumps(version, sort_keys=True).encode()).hexdigest()
                for warning in metadata.get('warnings', []):
                    if len(warnings) < 100:
                        warnings.append(name + '：' + warning)
                entry = {'source_key': key, 'name': name, 'path': relative,
                                'source_identity': identity, 'stat_identity': stamp,
                                'bytes': after.st_size, 'kind': kind, 'captured': captured,
                                'date_source': metadata.get('date_source', 'unknown'),
                                'rating': metadata.get('rating'), 'protected': metadata.get('protected'),
                                'warnings': metadata.get('warnings', []), 'selected': selected}
                if sidecar is not None: entry['sidecar'] = sidecar
                if issue: entry['sidecar_issue'] = issue
                entries.append(entry)
        if not directory_identity_matches(source, identity):
            raise CardImportError('来源目录或相机卡已变化，请重新扫描')
        selected = [entry for entry in entries if entry['selected']]
        unknown = [entry for entry in entries if not entry['captured']]
        paired = sum(bool(entry.get('sidecar')) for entry in selected)
        if paired:
            warnings.append(f'已识别 {paired} 份 RAW 的 XMP 旁车；随选中 RAW 原样保存，不单独计数；启用 NAS 后单独核对 XMP 副本。')
        unpaired = xmp_count - sum(bool(entry.get('sidecar')) for entry in entries)
        if unpaired > 0:
            warnings.append(f'{unpaired} 份 XMP 未找到唯一支持的 RAW 关联，不作为独立媒体导入。')
        return {'source': str(source), 'source_identity': identity, 'scope': scope, 'day': day,
                'entries': entries, 'selected': selected, 'unknown': unknown,
                'excluded': [entry for entry in entries if not entry['selected']],
                'warnings': warnings, 'ignored_count': ignored,
                'total_bytes': sum(entry['bytes'] for entry in selected)}

    def _entry_source(self,entry):
        identity = entry.get('source_identity', {})
        source = self._source(identity.get('path', ''))
        if not directory_identity_matches(source, identity):
            raise CardImportError('来源目录或相机卡已变化，请重新扫描')
        relative = Path(entry.get('path', ''))
        if relative.is_absolute() or not relative.parts or any(part in ('..', '.') for part in relative.parts):
            raise CardImportError('来源路径无效')
        return source,relative,identity

    def _asset_path(self,asset):
        if not isinstance(asset,dict) or not _valid_sha(asset.get('sha')) or type(asset.get('bytes')) is not int or asset['bytes']<1:
            raise CardImportError('已导入原片记录无效')
        if not isinstance(asset.get('path'),str):raise CardImportError('已导入原片路径无效')
        path=Path(asset['path'])
        if not path.is_absolute() or '..' in path.parts:
            raise CardImportError('已导入原片路径无效')
        try:relative=path.relative_to(self.library_path)
        except ValueError:raise CardImportError('已导入原片不在当前存储位置') from None
        if not relative.parts:raise CardImportError('已导入原片路径无效')
        return path

    def verify_asset(self,asset,cancel=None):
        if _cancelled(cancel):raise CardImportError('已取消核对')
        try:
            path=self._asset_path(asset)
            with _pinned_file(path) as (incoming,info,current,proof):
                if info.st_size!=asset['bytes']:
                    return {'match':False,'bytes':info.st_size,'sha256':None,'asset_proof':None}
                sha,size=_read_hash(incoming,cancel,self.progress,'archive',info.st_size)
                current()
                match=size==asset['bytes'] and sha==asset['sha']
                return {'match':match,'bytes':size,'sha256':sha,'asset_proof':proof if match else None}
        except (OSError,CardImportError):
            if _cancelled(cancel):raise CardImportError('已取消核对') from None
            return {'match':False,'bytes':None,'sha256':None,'asset_proof':None}

    def verify_readonly(self,entry,asset,cancel=None):
        if _cancelled(cancel):raise CardImportError('已取消核对')
        if not isinstance(entry.get('stat_identity'),dict):
            raise CardImportError('来源文件版本记录无效，请重新扫描')
        source,relative,identity=self._entry_source(entry)
        with _pinned_file(source/relative,entry.get('stat_identity')) as (incoming,info,current,source_proof):
            if type(entry.get('bytes')) is not int or info.st_size!=entry['bytes']:
                raise CardImportError('来源文件大小与扫描不一致')
            sha,size=_read_hash(incoming,cancel,self.progress,'source',info.st_size)
            current()
            result={'bytes':size,'sha256':sha,'match':False,'asset_proof':None,'source_proof':source_proof}
            if not isinstance(asset,dict) or sha!=asset.get('sha') or size!=asset.get('bytes'):
                return result
            verified=self.verify_asset(asset,cancel)
            current()
            if not directory_identity_matches(source,identity):
                raise CardImportError('相机卡在核对中变化，请重新扫描')
            if _cancelled(cancel):raise CardImportError('已取消核对')
            if verified['match']:
                result.update(match=True,asset_proof=verified['asset_proof'])
            return result

    def import_companion(self, entry, asset, cancel=None):
        """Install a verified companion beside the actual archived RAW.

        No overwrite path exists. A repeated request accepts only identical
        existing bytes; uncertain associations stop the import for review.
        """
        source, relative, identity = self._entry_source(entry)
        pair = entry.get('sidecar')
        if not isinstance(pair, dict) or not _valid_sha(pair.get('sha256')):
            raise CardImportError('XMP 旁车记录无效，请重新扫描')
        companion = Path(pair.get('path', ''))
        if (companion.is_absolute() or not companion.parts or '..' in companion.parts
                or companion.parent != relative.parent
                or companion.stem.casefold() != relative.stem.casefold()
                or companion.suffix.lower() != '.xmp'
                or relative.suffix.lower() not in RAW_EXTENSIONS):
            raise CardImportError('XMP 旁车配对无效，请重新扫描')
        raw = self._asset_path(asset)
        if raw.suffix.lower() != relative.suffix.lower():
            raise CardImportError('归档 RAW 类型不一致，未写入 XMP 旁车')
        with _pinned_file(source / relative, entry['stat_identity']) as (_, _, source_current, source_proof), \
                _pinned_file(source / companion, pair.get('stat_identity')) as (incoming, info, companion_current, _), \
                _pinned_file(raw) as (archived, archive_info, archive_current, proof):
            data = _read_companion(incoming, info)
            if hashlib.sha256(data).hexdigest() != pair['sha256']:
                raise CardImportError('XMP 旁车内容已变化，请重新扫描')
            sha, size = _read_hash(archived, cancel)
            if sha != asset['sha'] or size != asset['bytes']:
                raise CardImportError('归档 RAW 校验失败，未写入 XMP 旁车')
            directory = os.open(raw.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            temporary = None
            temporary_stat = None
            try:
                opened = os.fstat(directory)
                if [opened.st_dev, opened.st_ino] != proof['directories'][-1]:
                    raise CardImportError('归档目录已变化，未写入 XMP 旁车')

                def verify_current():
                    if _cancelled(cancel): raise CardImportError('已取消 XMP 旁车导入')
                    source_current(); companion_current(); archive_current()
                    if not directory_identity_matches(source, identity):
                        raise CardImportError('相机卡在核对中变化，请重新扫描')
                    source_dir=os.open(source/relative.parent, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                    try:
                        opened_source=os.fstat(source_dir)
                        if [opened_source.st_dev, opened_source.st_ino] != source_proof['directories'][-1]:
                            raise CardImportError('来源目录已变化，请重新扫描')
                        with os.scandir(source_dir) as siblings:
                            names, xmps = _companion_names((e.name for e in siblings), relative.stem.casefold())
                        if names != [relative.name] or xmps != [companion.name]:
                            raise CardImportError('XMP 旁车配对已变化，请重新扫描')
                    finally:
                        os.close(source_dir)

                previous, target = read_sidecar(directory, raw.name)
                if previous is not None and previous != data:
                    raise CardImportError('目标已有不同内容的 XMP 旁车，两个版本均保留；请核对后重试：'
                                          + str(raw.parent/target['name']))
                if previous is None:
                    temporary = '.photodock-import-xmp-' + uuid.uuid4().hex + '.tmp'
                    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                 0o644, dir_fd=directory)
                    temporary_stat = os.fstat(fd)
                    with os.fdopen(fd, 'wb') as out:
                        out.write(data); out.flush(); os.fsync(out.fileno())
                    verify_current()
                    latest, latest_target = read_sidecar(directory, raw.name)
                    if latest is not None or latest_target != target:
                        raise CardImportError('目标 XMP 旁车已变化，请核对后重试')
                    try:
                        _publish_companion(directory, temporary, target['name'])
                    except FileExistsError:
                        raise CardImportError('目标 XMP 旁车已出现，未覆盖；请核对后重试') from None
                    temporary = None
                sync_directory(directory)
                actual, actual_target = read_sidecar(directory, raw.name)
                if actual != data or actual_target['sha'] != pair['sha256']:
                    raise CardImportError('XMP 旁车归档校验失败，现有版本保留')
                verify_current()
                return {'sha256': pair['sha256'], 'rating': _companion_rating(data),
                        'status': 'unchanged' if previous is not None else 'created'}
            finally:
                if temporary is not None and temporary_stat is not None:
                    try:
                        info = os.stat(temporary, dir_fd=directory, follow_symlinks=False)
                        if (info.st_dev, info.st_ino) == (temporary_stat.st_dev, temporary_stat.st_ino):
                            os.unlink(temporary, dir_fd=directory)
                    except OSError:
                        pass
                os.close(directory)

    def copy(self, entry, destination, cancel=None):
        source,relative,identity=self._entry_source(entry)
        destination = Path(destination)
        inbox_real = self.inbox.resolve(strict=True)
        parent = destination.parent
        direct = parent.resolve(strict=True) == inbox_real
        nested = (parent.parent.resolve(strict=True) == inbox_real
                  and re.fullmatch(r'import-[0-9a-f]{32}', parent.name) is not None
                  and destination.name == 'owned.part')
        if not destination.is_absolute() or not (direct or nested):
            raise CardImportError('复制目标必须在应用自己的接收暂存目录')
        if self.inbox.is_symlink() or parent.is_symlink() or destination.is_symlink():
            raise CardImportError('接收暂存路径不能是链接')
        directory_fds = []
        output_fd = None
        out_stat = None
        owned = False
        try:
            current_fd = os.open(source, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            directory_fds.append(current_fd)
            root_info = os.fstat(current_fd)
            if (root_info.st_dev, root_info.st_ino) != (identity['device'], identity['inode']):
                raise CardImportError('来源目录已变化')
            for part in relative.parts[:-1]:
                current_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current_fd)
                directory_fds.append(current_fd)
            input_fd = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=current_fd)
            with os.fdopen(input_fd, 'rb') as incoming:
                before = os.fstat(incoming.fileno())
                if not stat.S_ISREG(before.st_mode) or stat_identity(before) != entry.get('stat_identity'):
                    raise CardImportError('来源文件已变化，请重新扫描')
                inbox_fd = os.open(self.inbox, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                directory_fds.append(inbox_fd)
                if nested:
                    output_directory_fd = os.open(parent.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                                  dir_fd=inbox_fd)
                    directory_fds.append(output_directory_fd)
                else:
                    output_directory_fd = inbox_fd
                output_fd = os.open(destination.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                    0o600, dir_fd=output_directory_fd)
                owned = True
                out_stat = os.fstat(output_fd)
                hasher, copied = hashlib.sha256(), 0
                with os.fdopen(output_fd, 'wb') as outgoing:
                    output_fd = None
                    while True:
                        if _cancelled(cancel):
                            raise CardImportError('已取消复制，卡内原文件保留')
                        chunk = incoming.read(1024 * 1024)
                        if not chunk:
                            break
                        outgoing.write(chunk)
                        hasher.update(chunk)
                        copied += len(chunk)
                    outgoing.flush()
                    os.fsync(outgoing.fileno())
                after = os.fstat(incoming.fileno())
                current = os.stat(relative.name, dir_fd=current_fd, follow_symlinks=False)
                if stat_identity(before) != stat_identity(after) or stat_identity(after) != stat_identity(current):
                    raise CardImportError('来源文件在复制中变化，请重新扫描')
                if copied != entry.get('bytes') or copied != before.st_size:
                    raise CardImportError('复制长度不一致')
                fd = os.open(destination.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=output_directory_fd)
                with os.fdopen(fd, 'rb') as copied_file:
                    actual = os.fstat(copied_file.fileno())
                    if (actual.st_dev, actual.st_ino) != (out_stat.st_dev, out_stat.st_ino):
                        raise CardImportError('接收暂存文件已变化')
                    verifier = hashlib.sha256()
                    for chunk in iter(lambda: copied_file.read(1024 * 1024), b''):
                        verifier.update(chunk)
                if verifier.hexdigest() != hasher.hexdigest():
                    raise CardImportError('复制校验失败')
                if not directory_identity_matches(source, identity):
                    raise CardImportError('相机卡在复制中变化，请重新扫描')
                inbox_now = self.inbox.stat()
                inbox_open = os.fstat(inbox_fd)
                if self.inbox.is_symlink() or (inbox_now.st_dev, inbox_now.st_ino) != (inbox_open.st_dev, inbox_open.st_ino):
                    raise CardImportError('接收暂存目录在复制中变化')
                parent_now = parent.stat()
                parent_open = os.fstat(output_directory_fd)
                if parent.is_symlink() or (parent_now.st_dev, parent_now.st_ino) != (parent_open.st_dev, parent_open.st_ino):
                    raise CardImportError('本次复制目录在复制中变化')
                os.fsync(output_directory_fd)
                return {'path': str(destination), 'bytes': copied, 'sha256': hasher.hexdigest()}
        except Exception:
            if owned and out_stat is not None:
                try:
                    actual = os.stat(destination.name, dir_fd=output_directory_fd, follow_symlinks=False)
                    if stat.S_ISREG(actual.st_mode) and (actual.st_dev, actual.st_ino) == (out_stat.st_dev, out_stat.st_ino):
                        os.unlink(destination.name, dir_fd=output_directory_fd)
                except OSError:
                    pass
            raise
        finally:
            if output_fd is not None:
                os.close(output_fd)
            for fd in reversed(directory_fds):
                os.close(fd)


def _worker(request,progress=None):
    backend = CardBackend(request['app_root'], request['library_path'], request.get('nas_path', ''),progress)
    action = request.get('action')
    if action == 'browse':
        return backend.browse(request['path'])
    if action == 'discover':
        return {'sources': backend.discover()}
    if action == 'scan':
        return backend.scan(request['source'], request.get('scope', 'today'), request.get('day'))
    if action == 'copy':
        return backend.copy(request['entry'], request['destination'])
    if action == 'verify_readonly':
        return backend.verify_readonly(request['entry'],request['asset'])
    if action == 'verify_asset':
        return backend.verify_asset(request['asset'])
    if action == 'import_companion':
        return backend.import_companion(request['entry'], request['asset'])
    raise CardImportError('未知拷卡操作')


def worker(request):
    progress=None
    fd=request.get('_read_progress_fd')
    if request.get('action') in ('verify_readonly','verify_asset') and type(fd) is int and fd>=3:
        try:progress=ShaReadWriter(fd,request.get('_read_progress_token'))
        except (OSError,ValueError,RuntimeError):pass
        finally:
            # This private inherited descriptor is provided only by our
            # driver. The writer owns its independent duplicate until exit.
            if progress is not None:os.close(fd)
    try:return _worker(request,progress)
    finally:
        if progress is not None:progress.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', action='store_true', required=True)
    parser.parse_args()
    try:
        data = sys.stdin.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise CardImportError('拷卡请求过大')
        print(json.dumps(worker(json.loads(data)), ensure_ascii=False))
    except Exception as error:
        print(json.dumps({'error': str(error)}, ensure_ascii=False))
        raise SystemExit(1)
