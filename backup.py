"""Bounded subprocess for one verified copy; never imports or opens the app database."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import uuid
from pathlib import Path


def reveal_original(request):
    """Locate a recorded regular file in Finder; do not open or modify media."""
    if sys.platform != 'darwin':
        raise ValueError('仅 macOS 支持 Finder 定位')
    path = Path(request['path'])
    if not path.is_absolute():
        raise ValueError('归档位置无效，请检查原片路径')
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        raise ValueError('记录中的文件暂不可用，可能已移动或磁盘未连接；请检查原片路径') from None
    except PermissionError:
        raise ValueError('没有权限访问原片位置，请检查磁盘权限') from None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('记录中的位置不再是普通原片文件，请检查路径')
    if info.st_size != request['bytes']:
        raise ValueError('当前位置的文件大小与归档记录不同，请检查原片；本次未定位')
    try:
        result = subprocess.run(['/usr/bin/open', '-R', str(path)], capture_output=True, timeout=3)
    except subprocess.TimeoutExpired:
        raise ValueError('Finder 尚未回应，请检查后重试') from None
    if result.returncode:
        raise ValueError('Finder 未能显示此位置，请复制原片路径检查')
    return dict(requested=True, content_reverified=False)


def directory_identity(path):
    p = Path(path)
    if not p.is_dir():
        raise ValueError('NAS 目录离线，保留本地原片并等待重试')
    st = p.stat()
    return {'device': st.st_dev, 'inode': st.st_ino}


def digest(path, progress_fd=None, expected_size=None):
    h = hashlib.sha256()
    total = 0
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            total += len(block)
            if expected_size is not None and total > expected_size:
                raise ValueError('NAS 副本长度与原片不符')
            h.update(block)
            report_progress(progress_fd)
    return h.hexdigest()


def report_progress(fd):
    if fd is not None:
        try:
            os.write(fd, b'+')
        except BlockingIOError:
            pass  # A full pipe already contains pending progress.


class CopyProgress:
    """Forward copy writes and notify the parent after data is written."""
    def __init__(self, stream, fd, expected_size):
        self.stream = stream
        self.fd = fd
        self.expected_size = expected_size
        self.total = 0

    def write(self, block):
        self.total += len(block)
        if self.expected_size is not None and self.total > self.expected_size:
            raise ValueError('副本来源长度已变化，保留原片')
        count = self.stream.write(block)
        report_progress(self.fd)
        return count

    def flush(self):
        self.stream.flush()

    def tell(self):
        return self.stream.tell()


def probe_paths(request):
    root = Path(request['root'])
    result = {}
    for key, value in request['paths'].items():
        if key not in ('library', 'nas'):
            raise ValueError('未知存储路径')
        if key == 'nas' and not value:
            result.update(nas='', nas_identity=None)
            continue
        p = Path(value).expanduser()
        if not p.is_absolute() or not p.is_dir():
            raise ValueError('请选择已存在且可访问的目录；NAS 需要先在 Finder 中连接')
        p = p.resolve()
        if not os.access(p, os.W_OK):
            raise ValueError('目录不可写')
        if p == root or p in root.parents or any(p == root/n or root/n in p.parents for n in ('inbox','spool','previews','exports','backup-attempts')):
            raise ValueError('不能把应用内部目录作为存储位置')
        result[key] = str(p)
        if key == 'nas':
            result['nas_identity'] = directory_identity(p)
    return result


def browse_folders(request):
    """Read-only directory picker, run in the same bounded child as NAS probes."""
    target = request.get('target')
    if target not in ('library', 'nas', 'relink'):
        raise ValueError('请选择原片目录或 NAS 目录')
    value = request.get('path')
    if not isinstance(value, str) or not value or len(value) > 4096:
        raise ValueError('目录路径无效')
    folder = Path(value).expanduser()
    if not folder.is_absolute():
        raise ValueError('请选择绝对路径')
    folder = folder.resolve(strict=True)
    if not folder.is_dir():
        raise ValueError('此位置不是文件夹')
    entries, truncated = [], False
    # Network directory access can block: the caller imposes a process timeout.
    with os.scandir(folder) as scan:
        for count, entry in enumerate(scan):
            if count >= 5000:
                truncated = True
                break
            if entry.name.startswith('.'):
                continue
            try:
                if entry.is_dir():
                    entries.append({'name': entry.name, 'path': str(folder / entry.name)})
            except OSError:
                continue
    entries.sort(key=lambda row: row['name'].casefold())
    truncated = truncated or len(entries) > 300
    selectable, reason = True, ''
    try:
        if target == 'relink':
            return {'path':str(folder),'parent':str(folder.parent) if folder.parent!=folder else None,
                    'folders':entries[:300], 'truncated':truncated, 'favorites':[{'name':'个人文件夹','path':str(Path.home())},{'name':'磁盘与 NAS','path':'/Volumes'}],
                    'selectable':True,'reason':'','can_create':False,'identity':directory_identity(folder)}
        probe_paths({'root': request['root'], 'paths': {target: str(folder)}})
        other = request.get('other')
        if other:
            other = Path(other).resolve()
            if folder == other or folder in other.parents or other in folder.parents:
                raise ValueError('原片和 NAS 目录不能相同或相互嵌套')
    except (ValueError, OSError) as error:
        selectable, reason = False, str(error)
    favorites = [{'name': '个人文件夹', 'path': str(Path.home())},
                 {'name': '图片', 'path': str(Path.home() / 'Pictures')},
                 {'name': '磁盘与 NAS', 'path': '/Volumes'}]
    if request.get('current'):
        favorites.insert(0, {'name': '当前存储位置', 'path': request['current']})
    return {'path': str(folder), 'parent': str(folder.parent) if folder.parent != folder else None,
            'folders': entries[:300], 'truncated': truncated, 'favorites': favorites,
            'selectable': selectable, 'reason': reason,
            'identity': directory_identity(folder),
            'can_create': os.access(folder, os.W_OK) and not creation_parent_blocked(folder, Path(request['root']))}


def creation_parent_blocked(folder, root):
    # Never manufacture a missing mount point or folders in private work areas.
    return folder in (Path('/'), Path('/Volumes'), root) or any(
        folder == root/n or root/n in folder.parents
        for n in ('inbox', 'spool', 'previews', 'exports', 'backup-attempts'))


def create_folder(request):
    """Create exactly one new directory in the parent the picker inspected."""
    target, name, value = request.get('target'), request.get('name'), request.get('path')
    if target not in ('library', 'nas'):
        raise ValueError('请选择原片目录或 NAS 目录')
    if (not isinstance(name, str) or not name or name != name.strip()
            or name.startswith('.') or len(name.encode('utf-8')) > 240
            or any(c in '/\\:' or ord(c) < 32 or ord(c) == 127 for c in name)):
        raise ValueError('请输入文件夹名称，不含路径、开头的点或特殊控制字符')
    if not isinstance(value, str) or not value or len(value) > 4096 or not Path(value).is_absolute():
        raise ValueError('请先打开要新建文件夹的位置')
    folder = Path(value).resolve(strict=True)
    root = Path(request['root']).resolve()
    if creation_parent_blocked(folder, root):
        raise ValueError('请进入个人目录或已挂载的磁盘，再新建文件夹')
    destination = folder / name
    other = request.get('other')
    if other:
        other = Path(other).resolve()
        if destination == other or destination in other.parents or other in destination.parents:
            raise ValueError('原片和 NAS 目录不能相同或相互嵌套')
    if destination == root or destination in root.parents:
        raise ValueError('不能把应用内部目录作为存储位置')
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if request.get('identity') != {'device': st.st_dev, 'inode': st.st_ino}:
            raise ValueError('此目录已变化或重新挂载，请重新打开后再创建')
        # No parents=True, exist_ok, replace, or cleanup: existing files are untouched.
        try:
            os.mkdir(name, mode=0o755, dir_fd=fd)
        except FileExistsError:
            raise ValueError('同名文件或文件夹已存在，请换个名称')
        except PermissionError:
            raise ValueError('此位置没有新建文件夹的权限')
    finally:
        os.close(fd)
    return {'path': str(destination), 'created': True}


def archive_folder(request):
    if not Path(request['nas']).is_absolute():
        raise ValueError('副本目标必须是绝对路径')
    day = request['day']
    import datetime
    if datetime.date.fromisoformat(day).isoformat() != day:
        raise ValueError('副本日期无效')
    group = request.get('media_group', '')
    if group not in ('', 'Photos', 'Videos'):
        raise ValueError('副本分类无效')
    return Path(request['nas']) / day / group


def attempt_path(request):
    token, aid = request['attempt'], request['id']
    if any(len(x) != 32 or any(c not in '0123456789abcdef' for c in x) for x in (token, aid)):
        raise ValueError('副本临时文件标识无效')
    return archive_folder(request) / ('.' + aid + '-' + token + '.part')


def verify_target(request):
    if not request['identity'] or directory_identity(request['nas']) != request['identity']:
        raise ValueError('NAS 目录身份变化，请重新确认挂载目录后保存设置')


def mark_owned(request, tmp, identity):
    # The inherited lease survives a parent crash until this child exits.
    fd = request['lease_fd']
    os.lseek(fd, 0, os.SEEK_SET)
    record = json.loads(os.read(fd, 65536))
    if not isinstance(record, dict) or record.get('schema') != 'photodock-backup-attempt-v1' or attempt_path(record) != tmp or record['identity'] != request['identity']:
        raise ValueError('副本归属记录不匹配')
    record['temp_identity'] = identity
    payload = json.dumps(record).encode()
    os.lseek(fd, 0, os.SEEK_SET)
    os.ftruncate(fd, 0)
    written = 0
    while written < len(payload):
        written += os.write(fd, payload[written:])
    os.fsync(fd)


def cleanup_one(request):
    if request.get('schema') != 'photodock-backup-attempt-v1':
        raise ValueError('未知副本归属记录；未清理')
    tmp = attempt_path(request)
    verify_target(request)
    try:
        st = tmp.lstat()
    except FileNotFoundError:
        return {'cleaned':True}
    identity = {'device':st.st_dev, 'inode':st.st_ino}
    if not stat.S_ISREG(st.st_mode) or identity != request.get('temp_identity'):
        raise ValueError('临时文件归属无法确认，保留供检查')
    tmp.unlink()
    return {'cleaned':True}


def copy_one(request):
    if request.get('artifact')=='xmp':
        from xmp_backup import copy_companion
        result=copy_companion(request)
        return dict(result,temp_created=request['_temp_created'])
    legacy = 'attempt' not in request and 'lease_fd' not in request
    if legacy:
        request['attempt'] = uuid.uuid4().hex
    request['_temp_created'] = False
    progress_fd = request.get('progress_fd')
    expected_size = request.get('bytes')
    verify_target(request)
    src = Path(request['source'])
    folder = archive_folder(request)
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / src.name
    if dst.exists():
        if digest(dst, progress_fd, expected_size) != request['sha']:
            raise ValueError('NAS 目标已存在不同内容，不覆盖')
    else:
        tmp = attempt_path(request)
        owned = False
        try:
            with src.open('rb') as f, tmp.open('xb') as out:
                st = os.fstat(out.fileno())
                temp_identity = {'device':st.st_dev,'inode':st.st_ino}
                owned = True
                request['_temp_created'] = True
                if not legacy:
                    mark_owned(request, tmp, temp_identity)
                shutil.copyfileobj(f, CopyProgress(out, progress_fd, expected_size), 1024 * 1024)
                out.flush()
                os.fsync(out.fileno())
            if digest(tmp, progress_fd, expected_size) != request['sha']:
                raise ValueError('NAS 副本校验失败')
            verify_target(request)
            if dst.exists():
                if digest(dst, progress_fd, expected_size) != request['sha']:
                    raise ValueError('NAS 目标已存在不同内容，不覆盖')
            else:
                os.replace(tmp, dst)
        finally:
            if owned:
                cleanup_one(dict(request, schema='photodock-backup-attempt-v1',
                                 temp_identity=temp_identity))
    verify_target(request)
    return {'path': str(dst), 'temp_created':request['_temp_created']}


def main():
    request, action = {}, None
    try:
        request = json.load(sys.stdin)
        action = request.get('action', 'copy')
        handler = {'copy':copy_one, 'probe':probe_paths, 'cleanup':cleanup_one, 'browse':browse_folders, 'mkdir':create_folder, 'reveal':reveal_original}[action]
        print(json.dumps(handler(request)))
    except Exception as error:
        result = {'error':str(error)}
        if action == 'copy':
            result['temp_created'] = request.get('_temp_created', False)
            if request.get('artifact')=='xmp':
                result['raw_invalid']=request.get('_raw_invalid',False)
        print(json.dumps(result))
        sys.exit(1)


if __name__ == '__main__':
    main()
