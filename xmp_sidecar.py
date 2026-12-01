"""Bounded RAW-sidecar worker. Patch one XMP property without reserializing XML."""
from __future__ import annotations
import fcntl
import hashlib
import errno
import json
import os
from pathlib import Path
import re
import stat
import sys
import xml.parsers.expat as expat

XMP = 'http://ns.adobe.com/xap/1.0/'
RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
RAW_EXTENSIONS = {'.arw', '.srf', '.sr2', '.nef', '.nrw', '.crw', '.cr2', '.cr3', '.raf', '.orf', '.rw2', '.pef', '.rwl', '.3fr', '.iiq', '.erf', '.dcr', '.kdc', '.mos', '.mrw'}
MAX_XMP = 16 * 1024 * 1024


def emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def stamp(s):
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def tag_end(data, start):
    quote = None
    for pos in range(start, len(data)):
        ch = data[pos]
        if quote:
            if ch == quote: quote = None
        elif ch in (34, 39): quote = ch
        elif ch == 62: return pos
    raise ValueError('XMP 标签未闭合')


def _rating(text):
    if not text.strip(): return None
    try: value = float(text)
    except ValueError: raise ValueError('已有 XMP 星级格式不支持，未改动文件') from None
    if not (value == -1 or 0 <= value <= 5): raise ValueError('已有 XMP 星级超出范围')
    return int(value) if value.is_integer() else value


def parse_rating(data):
    """Expat supplies namespace identity and byte offsets; all other bytes survive."""
    if len(data) > MAX_XMP: raise ValueError('XMP 超过16MB，未改动文件')
    try: data.decode('utf-8-sig')
    except UnicodeError: raise ValueError('仅支持 UTF-8 XMP，请先在 Lightroom 重新保存元数据') from None
    parser = expat.ParserCreate(namespace_separator='|')
    stack, pending, descriptions, ratings = [], {}, [], []
    def reject(*args): raise ValueError('不处理含 DTD 或实体声明的 XMP，原文件保持不变')
    parser.StartDoctypeDeclHandler = reject
    parser.EntityDeclHandler = reject
    parser.ExternalEntityRefHandler = lambda *args: 0
    def declaration(version, encoding, standalone):
        if encoding and encoding.lower().replace('-', '') not in ('utf8', 'ascii', 'usascii'):
            raise ValueError('仅支持 UTF-8 XMP，请先在 Lightroom 重新保存元数据')
    parser.XmlDeclHandler = declaration
    parser.StartNamespaceDeclHandler = lambda prefix, uri: pending.__setitem__(prefix or '', uri)
    def start(name, attrs):
        if len(stack) >= 96: raise ValueError('XMP 嵌套过深，未改动文件')
        if any('rating' in x for x in stack): raise ValueError('复杂评级结构暂不支持，未改动 XMP')
        begin = parser.CurrentByteIndex; end = tag_end(data, begin)
        ns = dict(stack[-1]['ns']) if stack else {}; ns.update(pending); pending.clear()
        frame = dict(name=name, begin=begin, end=end, ns=ns)
        if not stack and name not in ('adobe:ns:meta/|xmpmeta', RDF+'|RDF'):
            raise ValueError('不是可识别的 XMP 文档')
        if name == RDF+'|RDF' and len(stack)>1:raise ValueError('嵌套 RDF 图暂不支持，未改动 XMP')
        if name == RDF+'|Description' and stack and stack[-1]['name'] == RDF+'|RDF':
            if attrs.get(RDF+'|about', '') != '':
                raise ValueError('XMP 含非默认主体，暂不修改以免关联错误')
            frame['description'] = True; descriptions.append(frame)
            for match in re.finditer(rb'([^\s=<>/]+)\s*=\s*([\x22\x27])(.*?)\2', data[begin:end+1], re.S):
                parts = match[1].split(b':', 1)
                if len(parts) == 2 and parts[1] == b'Rating' and ns.get(parts[0].decode('utf-8')) == XMP:
                    value = attrs.get(XMP+'|Rating')
                    ratings.append(dict(value=_rating(value), start=begin+match.start(3), stop=begin+match.end(3)))
        if name == XMP+'|Rating':
            if not stack or not stack[-1].get('description') or attrs:
                raise ValueError('复杂评级结构暂不支持，未改动 XMP')
            frame['rating'] = dict(value='', start=end+1, stop=None)
            frame['selfclosing'] = data[begin:end].rstrip().endswith(b'/')
        stack.append(frame)
    def chars(text):
        if stack and 'rating' in stack[-1]: stack[-1]['rating']['value'] += text
    def end(name):
        frame = stack.pop()
        if 'rating' in frame:
            item = frame['rating']; item['value'] = _rating(item['value'])
            if frame['selfclosing']:
                item.update(start=frame['begin'], stop=frame['end']+1, empty_tag=data[frame['begin']:frame['end']+1])
            else: item['stop'] = parser.CurrentByteIndex
            ratings.append(item)
    parser.StartElementHandler = start; parser.CharacterDataHandler = chars; parser.EndElementHandler = end
    try: parser.Parse(data, True)
    except expat.ExpatError: raise ValueError('XMP XML 不完整或格式有误，未改动文件') from None
    if not descriptions: raise ValueError('XMP 缺少 RDF 描述，未改动文件')
    if len(ratings) > 1: raise ValueError('XMP 含重复评级字段，请先在 Lightroom 重新保存')
    return descriptions, ratings


def patch_rating(data, rating):
    if type(rating) is not int or not 0 <= rating <= 5: raise ValueError('星级必须为0至5')
    if data is None:
        fresh = ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
                 '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
                 ' <rdf:RDF xmlns:rdf="'+RDF+'">\n'
                 '  <rdf:Description rdf:about="" xmlns:xmp="'+XMP+'" xmp:Rating="'+str(rating)+'"/>\n'
                 ' </rdf:RDF>\n</x:xmpmeta>\n<?xpacket end="w"?>\n').encode('utf-8')
        return fresh, None
    descriptions, ratings = parse_rating(data)
    old = ratings[0]['value'] if ratings else None
    if old == rating: return data, old
    value = str(rating).encode('ascii')
    if ratings:
        item = ratings[0]; replacement = value
        if 'empty_tag' in item:
            raw = item['empty_tag']; qname = raw[1:].split(None, 1)[0].rstrip(b'/>')
            replacement = raw[:-2]+b'>'+value+b'</'+qname+b'>'
        result = data[:item['start']]+replacement+data[item['stop']:]
    else:
        desc = descriptions[0]; aliases = [p for p, uri in desc['ns'].items() if p and uri == XMP]
        prefix = aliases[0] if aliases else 'pd_xmp'; declare = ''
        if not aliases:
            while prefix in desc['ns']: prefix += '_'
            declare = ' xmlns:'+prefix+'="'+XMP+'"'
        addition = (declare+' '+prefix+':Rating="'+str(rating)+'"').encode('utf-8')
        at = desc['end']-1 if data[desc['end']-1:desc['end']] == b'/' else desc['end']
        result = data[:at]+addition+data[at:]
    if parse_rating(result)[1][0]['value'] != rating: raise ValueError('评级修改核验失败')
    return result, old


def raw_fd(directory, row):
    fd = os.open(Path(row['path']).name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size != row['bytes']:
            raise ValueError('原片位置或大小已变化，未写 XMP')
        digest = hashlib.sha256()
        while block := os.read(fd, 4*1024*1024): digest.update(block); emit({'type':'tick'})
        if digest.hexdigest() != row['sha'] or stamp(before) != stamp(os.fstat(fd)):
            raise ValueError('原片内容已变化，未写 XMP')
        return fd, stamp(before)
    except BaseException: os.close(fd); raise


def read_sidecar(directory, raw_name, progress=None):
    stem = Path(raw_name).stem.casefold(); names = []; siblings = []
    with os.scandir(directory) as entries:
        for e in entries:
            if Path(e.name).stem.casefold() != stem: continue
            suffix = Path(e.name).suffix.lower()
            if suffix == '.xmp': names.append(e.name)
            if suffix in RAW_EXTENSIONS: siblings.append(e.name)
    if len(names)>1 or len(siblings)>1: raise ValueError('同名文件共用 XMP 位置，请分目录后再同步')
    name = names[0] if names else str(Path(raw_name).with_suffix('.xmp'))
    if not names: return None, dict(name=name, sha=None, stamp=None, mode=0o644)
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        s = os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_size>MAX_XMP:
            raise ValueError('XMP 为链接、非普通文件或超过16MB，未改动')
        data = bytearray()
        while block := os.read(fd, min(1024*1024, MAX_XMP+1-len(data))):
            data.extend(block)
            if progress is not None:progress()
            if len(data)>MAX_XMP: raise ValueError('XMP 超过16MB')
        if stamp(s)!=stamp(os.fstat(fd)): raise ValueError('XMP 读取期间发生变化，请重新检查')
        return bytes(data), dict(name=name, sha=hashlib.sha256(data).hexdigest(), stamp=stamp(s), mode=stat.S_IMODE(s.st_mode))
    finally: os.close(fd)


def sync_directory(fd):
    try:os.fsync(fd)
    except OSError as error:
        if error.errno not in (errno.EINVAL,errno.ENOTSUP):raise


def work(request, authorize=None, committed=None):
    row = request['row']; raw = Path(row['path'])
    if row['kind']!='raw' or raw.suffix.lower() not in RAW_EXTENSIONS:
        return dict(action='skipped', message='仅支持使用 XMP 旁车的专有 RAW；JPEG、DNG 和视频暂不同步')
    directory = os.open(raw.parent, os.O_RDONLY | os.O_DIRECTORY)
    fd = None; temporary = None
    try:
        fd, original = raw_fd(directory, row)
        data, target = read_sidecar(directory, raw.name)
        patched, old_rating = patch_rating(data, row['rating'])
        action = 'create' if data is None else 'unchanged' if patched==data else 'update'
        result = dict(action=action, target=str(raw.parent/target['name']), snapshot=target, previous_rating=old_rating, after_sha=hashlib.sha256(patched).hexdigest())
        if request['action']=='inspect': return result
        expected = result if request['action']=='auto' else request['plan']
        if target != expected['snapshot'] or result['after_sha'] != expected['after_sha']:
            raise ValueError('XMP 已被 Lightroom 或其他程序更改，请重新检查；本文件未覆盖')
        if action=='unchanged': return dict(result, status='unchanged')
        if data is not None and not target['mode'] & 0o222: raise ValueError('已有 XMP 为只读，未改动')
        lock_fd = None
        try:
            if data is not None:
                lock_fd = os.open(target['name'], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                backup = Path(request['backup']); backup.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                with backup.open('xb') as f: os.chmod(backup,0o600); f.write(data); f.flush(); os.fsync(f.fileno())
                backup_dir=os.open(backup.parent,os.O_RDONLY | os.O_DIRECTORY)
                try:sync_directory(backup_dir)
                finally:os.close(backup_dir)
            temporary = '.photodock-xmp-'+request['nonce']+'.tmp'
            out = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, target['mode'], dir_fd=directory)
            with os.fdopen(out,'wb') as f:
                if data is not None: os.fchmod(f.fileno(),target['mode'])
                f.write(patched); f.flush(); os.fsync(f.fileno())
            latest, latest_target = read_sidecar(directory, raw.name)
            if latest_target != target or latest != data: raise ValueError('提交前 XMP 已变化，请重新检查；本文件未覆盖')
            if stamp(os.fstat(fd))!=original or stamp(os.stat(raw.name,dir_fd=directory,follow_symlinks=False))!=original:
                raise ValueError('提交前原片已变化，未写 XMP')
            if authorize is not None:authorize()
            if data is None:
                os.link(temporary,target['name'],src_dir_fd=directory,dst_dir_fd=directory,follow_symlinks=False)
                os.unlink(temporary,dir_fd=directory)
            else: os.replace(temporary,target['name'],src_dir_fd=directory,dst_dir_fd=directory)
            temporary = None
            if committed is not None:committed()
            sync_directory(directory)
            with os.fdopen(os.open(target['name'],os.O_RDONLY | os.O_NOFOLLOW,dir_fd=directory),'rb') as f:
                if hashlib.sha256(f.read(MAX_XMP+1)).hexdigest()!=result['after_sha']:
                    raise ValueError('写入后 XMP 又发生变化，请重新检查；保留了写入前备份')
            return dict(result,status='synced',backup=request['backup'] if data is not None else None)
        finally:
            if lock_fd is not None: os.close(lock_fd)
    finally:
        if temporary:
            try: os.unlink(temporary,dir_fd=directory)
            except OSError: pass
        if fd is not None: os.close(fd)
        os.close(directory)


if __name__=='__main__':
    try:
        guarded='--guarded' in sys.argv
        def authorize():
            emit({'type':'commit'})
            permission=json.loads(sys.stdin.readline())
            if not permission.get('allow'):raise ValueError(permission.get('error','评级已更新，旧版本未写入'))
        request=json.loads(sys.stdin.readline()) if guarded else json.load(sys.stdin)
        emit({'type':'result','result':work(request,authorize if guarded else None,(lambda:emit({'type':'committed'})) if guarded else None)})
    except Exception as error:
        message=str(error) or 'XMP 保存失败'
        if isinstance(error,FileNotFoundError):message='原片或磁盘当前不可用，请连接原片所在磁盘后重试'
        elif isinstance(error,PermissionError):message='没有权限读取原片或保存 XMP，请检查目录权限后重试'
        elif isinstance(error,OSError) and error.errno==errno.EROFS:message='原片所在磁盘为只读，XMP 未保存'
        emit({'type':'error','error':message});sys.exit(1)
