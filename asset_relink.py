"""Read-only, cancellable original relocation. Only confirmed DB paths are changed.

Filesystem traversal and hashing run in a bounded disposable child process, so an
unresponsive removable disk cannot block the HTTP thread or application exit.
Plans are memory-only capabilities and intentionally expire on backend restart.
"""
from __future__ import annotations
import hashlib
import json
import os
import secrets
import select
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path


class Cancelled(Exception):
    pass


def identity(s):
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def open_relative(root_fd, relative):
    parts = Path(relative).parts
    if not parts or any(p in ('', '.', '..', '/') for p in parts) or Path(relative).is_absolute():
        raise ValueError('候选位置无效，请重新扫描')
    directory = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory); directory = child
        return os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)


def hash_fd(fd, progress=lambda n: None):
    before = os.fstat(fd)
    if not stat.S_ISREG(before.st_mode):
        raise ValueError('候选不是普通文件')
    h = hashlib.sha256()
    while block := os.read(fd, 4 * 1024 * 1024):
        h.update(block); progress(len(block))
    if identity(before) != identity(os.fstat(fd)):
        raise ValueError('文件在核验期间发生变化，请重新扫描')
    return h.hexdigest(), identity(before)


def emit(message):
    print(json.dumps(message, ensure_ascii=False), flush=True)


def worker(request):
    root_fd = os.open(request['root'], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        action = request['action']
        if action == 'verify':
            checked = []
            for item in request['candidates']:
                fd = open_relative(root_fd, item['relative'])
                try:
                    sha, stamp = hash_fd(fd, lambda n: emit({'type': 'tick', 'bytes': n}))
                    if sha != item['sha'] or stamp != item['identity']:
                        raise ValueError('候选文件已变化，原片位置记录未更新；请重新扫描')
                    checked.append(item['id'])
                finally: os.close(fd)
            for row in request['rows']:
                try:os.stat(row['path'],follow_symlinks=False)
                except FileNotFoundError:pass
                else:raise ValueError('原位置已重新出现文件，请重新扫描，避免覆盖新的关联')
            emit({'type': 'verified', 'ids': checked})
            return
        expected = {int(row['bytes']) for row in request['rows']}
        # Record original presence before scanning. Stat errors are not missing.
        missing = []
        for row in request['rows']:
            try: os.stat(row['path'], follow_symlinks=False)
            except FileNotFoundError: missing.append(row['id'])
            except OSError as error: raise ValueError('无法确认原位置：'+str(error)) from None
        emit({'type': 'scope', 'missing': missing})
        missing_set = set(missing)
        expected = {int(row['bytes']) for row in request['rows'] if row['id'] in missing_set}
        if not expected: return
        count = 0; stack = ['']
        while stack:
            relative_dir = stack.pop()
            dir_fd = os.dup(root_fd) if not relative_dir else open_relative_dir(root_fd, relative_dir)
            try:
                with os.scandir(dir_fd) as entries:
                    for entry in entries:
                        relative = str(Path(relative_dir) / entry.name)
                        if entry.is_symlink(): continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(relative); continue
                        if not entry.is_file(follow_symlinks=False): continue
                        count += 1
                        if count > 1_000_000: raise ValueError('扫描文件超过一百万，请选择更具体的文件夹')
                        emit({'type': 'progress', 'files': count})
                        info = entry.stat(follow_symlinks=False)
                        if info.st_size not in expected: continue
                        fd = open_relative(root_fd, relative)
                        try: sha, stamp = hash_fd(fd, lambda n: emit({'type': 'tick', 'bytes': n}))
                        finally: os.close(fd)
                        emit({'type': 'file', 'relative': relative, 'sha': sha, 'identity': stamp})
            finally: os.close(dir_fd)
    finally: os.close(root_fd)


def open_relative_dir(root_fd, relative):
    directory = os.dup(root_fd)
    try:
        for part in Path(relative).parts:
            if part in ('', '.', '..', '/'): raise ValueError('文件夹位置无效')
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory); directory = child
        return directory
    except BaseException:
        os.close(directory); raise


class RelinkService:
    def __init__(self, lib):
        self.lib = lib; self.lock = threading.RLock(); self.tasks = {}; self.closed = False

    def _get(self, data):
        tid=data.get('id')
        if not isinstance(tid,str) or len(tid)!=32:raise ValueError('关联任务编号无效，请重新扫描')
        task = self.tasks.get(tid)
        if task is None: raise ValueError('关联检查已过期或服务已重启，请重新扫描')
        return task

    def status(self, data):
        with self.lock:
            t = self._get(data)
            return {k: t[k] for k in ('id', 'scope', 'status', 'root', 'files', 'hashed_bytes', 'error', 'results', 'updated', 'warnings', 'present_count')}

    def scan(self, data):
        scope = data.get('scope', 'missing')
        if scope not in ('missing', 'selected'): raise ValueError('请选择检查范围')
        folder = data.get('path')
        if not isinstance(folder, str) or not folder.startswith('/') or len(folder)>4096 or '\x00' in folder:
            raise ValueError('请选择新文件夹')
        if scope == 'selected':
            ids = data.get('ids')
            if not isinstance(ids, list) or not ids or len(ids)>5000 or any(not isinstance(i,str) for i in ids):
                raise ValueError('请选择 1 至 5000 个记录')
            ids = sorted(set(ids))
            rows = self.lib.rows('SELECT * FROM assets WHERE id IN ('+','.join('?' for _ in ids)+')', ids)
            if len(rows)!=len(ids): raise ValueError('选片记录已变化，请刷新后重试')
        else: rows = self.lib.rows('SELECT * FROM assets ORDER BY id')
        with self.lock:
            if self.closed: raise ValueError('应用正在关闭')
            live = [t for t in self.tasks.values() if t['status'] in ('scanning','applying','cancelling','finishing')]
            if live: raise ValueError('已有原片关联任务，请完成或取消后重试')
            # Bound retained capability/match state. Busy tasks are never evicted.
            if len(self.tasks)>=8: self.tasks.pop(next(iter(self.tasks)))
            tid = secrets.token_hex(16)
            task = dict(id=tid, scope=scope, root=os.path.abspath(folder), status='scanning', rows=rows,
                        files=0, hashed_bytes=0, error='', results=[], candidates={}, updated=0,
                        warnings=[], present_count=0, cancel=threading.Event(), apply_key=None)
            self.tasks[tid]=task
            self.lib.start_task(self._scan, (task,), 'relink-scan:'+tid)
            return self.status({'id':tid})

    def _run(self, task, request, on_message):
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve())],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        try:
            process.stdin.write(json.dumps(request).encode()+b'\n');process.stdin.close()
            buffer=b''; last=time.monotonic()
            while True:
                if task['cancel'].is_set(): raise Cancelled()
                ready,_,_=select.select([process.stdout],[],[],.15)
                if ready:
                    block=os.read(process.stdout.fileno(),64*1024)
                    if not block: break
                    buffer+=block;last=time.monotonic()
                    while b'\n' in buffer:
                        line,buffer=buffer.split(b'\n',1)
                        message=json.loads(line)
                        if message['type']=='error': raise ValueError(message['error'])
                        on_message(message)
                if time.monotonic()-last>15: raise ValueError('磁盘响应超时；检查连接后重新扫描，位置记录保持不变')
            process.wait(timeout=2)
            if process.returncode: raise ValueError('读取磁盘失败，请检查连接并重新扫描')
        finally:
            if process.poll() is None: process.kill()
            process.wait(timeout=3)
            process.stdout.close();process.stderr.close()

    def _scan(self, t):
        missing=set(); matches={}; expected_by_sha={}
        def message(m):
            with self.lock:
                if m['type']=='scope':
                    missing.update(m['missing']);expected_by_sha.update({r['sha']:r['bytes'] for r in t['rows'] if r['id'] in missing});t['present_count']=len(t['rows'])-len(missing)
                elif m['type']=='progress': t['files']=m['files']
                elif m['type']=='tick': t['hashed_bytes']+=m['bytes']
                elif m['type']=='file':
                    # Only full content identity can be a candidate. Names never decide.
                    if expected_by_sha.get(m['sha'])==m['identity'][2]:
                        cid=secrets.token_hex(12);candidate=dict(m,id=cid,path=str(Path(t['root'])/m['relative']))
                        t['candidates'][cid]=candidate;matches.setdefault(m['sha'],[]).append(cid)
        try:
            self._run(t,dict(action='scan',root=t['root'],rows=[{k:r[k] for k in ('id','path','bytes','sha')} for r in t['rows']]),message)
            with self.lock:
                for row in t['rows']:
                    if t['scope']=='missing' and row['id'] not in missing:continue
                    candidates=[{'id':cid,'path':t['candidates'][cid]['path']} for cid in matches.get(row['sha'],[])] if row['id'] in missing else []
                    state='present' if row['id'] not in missing else 'unique' if len(candidates)==1 else 'multiple' if candidates else 'missing'
                    t['results'].append(dict(id=row['id'],name=row['name'],old_path=row['path'],status=state,candidates=candidates))
                t['status']='cancelled' if t['cancel'].is_set() else 'ready'
        except Cancelled:
            with self.lock:t['status']='cancelled'
        except Exception as error:
            with self.lock:t.update(status='error',error=str(error))

    def cancel(self, data):
        with self.lock:
            t=self._get(data)
            if t['status'] in ('scanning','applying','cancelling'):
                t['cancel'].set();t['status']='cancelling'
            elif t['status']=='ready': t['cancel'].set();t['status']='cancelled'
            return self.status(data)

    def apply(self, data):
        with self.lock:
            t=self._get(data); choices=data.get('choices')
            if not isinstance(choices,dict) or not choices or any(not isinstance(k,str) or not isinstance(v,str) for k,v in choices.items()):
                raise ValueError('请明确选择需要关联的候选文件')
            key=json.dumps(choices,sort_keys=True)
            if t['status'] in ('done','applying','finishing') and key==t['apply_key']: return self.status(data)
            if t['status']!='ready': raise ValueError('请重新扫描后确认关联')
            results={r['id']:r for r in t['results']}
            for aid,cid in choices.items():
                if aid not in results or cid not in {c['id'] for c in results[aid]['candidates']}:
                    raise ValueError('匹配候选无效，请重新检查')
            t.update(status='applying',apply_key=key)
            self.lib.start_task(self._apply,(t,dict(choices)),'relink-apply:'+t['id'])
            return self.status(data)

    def _apply(self,t,choices):
        try:
            rows={r['id']:r for r in t['rows']}; verified=set()
            candidates=[t['candidates'][cid] for cid in set(choices.values())]
            def message(m):
                if m['type']=='verified':verified.update(m['ids'])
                elif m['type']=='tick':
                    with self.lock:t['hashed_bytes']+=m['bytes']
            self._run(t,dict(action='verify',root=t['root'],rows=[rows[a] for a in choices],candidates=candidates),message)
            if verified!=set(choices.values()):raise ValueError('候选核验不完整，请重新扫描')
            # No disk I/O inside the DB transaction. All selected records commit together.
            with self.lock, self.lib.lock:
                if t['cancel'].is_set():raise Cancelled()
                try:
                    self.lib.db.execute('BEGIN IMMEDIATE')
                    for aid,cid in choices.items():
                        current=self.lib.db.execute('SELECT * FROM assets WHERE id=?',(aid,)).fetchone()
                        if current is None or dict(current)!=rows[aid]:
                            raise ValueError('照片记录已被其他任务更改，本批关联全部停止；请重新扫描')
                        self.lib.db.execute('UPDATE assets SET path=? WHERE id=?',(t['candidates'][cid]['path'],aid))
                    self.lib.db.commit();t['updated']=len(choices);t['status']='finishing'
                except BaseException:self.lib.db.rollback();raise
            # Thumbnail creation is independent cache work. Existing caches are retained.
            for aid,cid in choices.items():self._thumbnail(t,rows[aid],t['candidates'][cid]['path'])
            with self.lock:t['status']='done'
        except Cancelled:
            with self.lock:t['status']='cancelled'
        except Exception as error:
            with self.lock:t.update(status='error',error=str(error))

    def _thumbnail(self,t,row,path):
        target=self.lib.root/'previews'/(row['id']+'.jpg')
        if row['kind']=='video':return
        if target.is_file():
            if not row['preview']:self.lib.execute('UPDATE assets SET preview=1 WHERE id=? AND path=? AND sha=?',(row['id'],path,row['sha']))
            return
        request=dict(path=path,kind=row['kind'],target=str(target))
        try:
            result=subprocess.run([sys.executable,str(Path(__file__).resolve()),'thumbnail'],input=json.dumps(request),text=True,capture_output=True,timeout=20)
            if result.returncode:raise ValueError('缩略图暂未生成')
            if target.is_file():self.lib.execute('UPDATE assets SET preview=1 WHERE id=? AND path=? AND sha=?',(row['id'],path,row['sha']))
        except Exception:
            with self.lock:t['warnings'].append(row['name']+'：位置已关联，缩略图稍后重试')

    def close(self):
        with self.lock:
            self.closed=True
            for t in self.tasks.values():
                if t['status'] in ('scanning','applying','cancelling'):t['cancel'].set()


def thumbnail(request):
    from PIL import Image
    from pixels import srgb_image
    from raw_preview import arw_preview
    from tempfile import NamedTemporaryFile
    if request['kind']=='raw':image=arw_preview(Path(request['path']))
    else:
        with Image.open(request['path']) as source:image=srgb_image(source,720)
    if image is None:raise ValueError('没有可用预览')
    destination=Path(request['target'])
    temporary=None
    try:
        with image:
            with NamedTemporaryFile(dir=destination.parent,suffix='.jpg',delete=False) as f:temporary=Path(f.name)
            image.save(temporary,'JPEG',quality=88);os.replace(temporary,destination)
    finally:
        if temporary:temporary.unlink(missing_ok=True)


if __name__=='__main__':
    try:
        request=json.loads(sys.stdin.readline())
        if len(sys.argv)>1 and sys.argv[1]=='thumbnail':thumbnail(request)
        else:worker(request)
    except Exception as error:
        emit({'type':'error','error':str(error)});sys.exit(1)
