"""Explicitly started read-only imports, with a durable host-side completion ledger."""
from __future__ import annotations
import base64
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import uuid
from datetime import date, datetime
from pathlib import Path
from contextlib import contextmanager
from core import ClosingError, SUPPORTED, digest
from media_metadata import VIDEOS
from import_progress import TransferMeter, ShaReadPipe
from card_import import proof_current, _valid_sha
from rating_io import rating_guard
import import_ledger

SPACE_MARGIN = 512 * 1024 ** 2
STAGING_MARGIN = 256 * 1024 ** 2


def _free_bytes(path):
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None


def _size_text(value):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if value < 1024 or unit == 'GB':
            return (f'{value:.0f} {unit}' if unit == 'B' else f'{value:.1f} {unit}')
        value /= 1024


def space_problem(destination, data_root, entries):
    """Explain why the chosen files may not fit, or return ''.

    Duplicates are only known after reading, so the whole selection is
    counted; an offline destination is reported later by the archive step.
    """
    needed = sum(entry['bytes'] for entry in entries)
    free = _free_bytes(destination)
    if free is not None and free < needed + SPACE_MARGIN:
        return (f'原片位置剩余 {_size_text(free)}，本次所选最多需要 {_size_text(needed)}（另留 512 MB 余量）。'
                '请释放空间、减少所选文件或更换原片位置后再导入；已归档过的重复文件开始前无法排除。')
    largest = max((entry['bytes'] for entry in entries), default=0)
    staging = _free_bytes(data_root)
    if staging is not None and staging < largest + STAGING_MARGIN:
        return (f'Photo Quay 数据目录剩余 {_size_text(staging)}，不足以暂存本次最大的文件（{_size_text(largest)}）。'
                '请释放启动磁盘空间后再导入。')
    return ''


ENTRY_FIELDS = ('source_key','name','kind','bytes','captured','rating','protected','slot')
MERGE_BATCH_SIZE = 128
ARCHIVE_PROGRESS_INTERVAL = .5


def _video(entry):
    return entry.get('kind') == 'video' or Path(entry.get('name','')).suffix.lower() in VIDEOS


def _public_entry(entry, index):
    result = {key:entry.get(key) for key in ENTRY_FIELDS}
    result['selection_index'] = index
    return result


def _stamp():
    return datetime.now().isoformat(timespec='seconds')


def _identifier(value):
    if not isinstance(value, str) or len(value) != 32 or any(c not in '0123456789abcdef' for c in value):
        raise ValueError('导入记录无效，请重新扫描')
    return value


class ImportService:
    def __init__(self, lib, sony=None, card_runner=None):
        self.lib = lib
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.scans = {}
        self.auth = {}
        self.cancels = {}
        self.threads = {}
        self.asset_checks = {}
        self.existing_asset_checks = {}
        self.progress_lock = threading.Lock()
        self.progress = {}
        self.read_local=threading.local()
        self.card_runner = card_runner or self._card_process
        if sony is None:
            from sony_sdk import SonyBackend
            sony = SonyBackend()
        self.sony = sony
        lib.execute('''CREATE TABLE IF NOT EXISTS import_tasks (
          id TEXT PRIMARY KEY,backend TEXT,source TEXT,filters TEXT,destination TEXT,
          manifest TEXT,status TEXT,watch INTEGER,created TEXT,error TEXT DEFAULT '')''')
        lib.execute('''CREATE TABLE IF NOT EXISTS import_items (
          task_id TEXT,source_key TEXT,entry TEXT,status TEXT,receipt_id TEXT DEFAULT '',sha TEXT DEFAULT '',
          error TEXT DEFAULT '',PRIMARY KEY(task_id,source_key))''')
        lib.execute("CREATE INDEX IF NOT EXISTS import_items_completed_source ON import_items(source_key) WHERE status IN ('done','duplicate')")
        # The task prefix also keeps rowid-ordered pages cheap on large cards;
        # this adds schema metadata only, without rewriting import records.
        lib.execute("CREATE INDEX IF NOT EXISTS import_items_task_rows ON import_items(task_id)")
        import_ledger.ensure_history_revision(lib)
        # Explicit start authorization persists, but a new app instance must not
        # silently connect using credentials or assume a remounted card identity.
        lib.execute("UPDATE import_tasks SET status='paused',error='软件已重启，请核对来源后继续；索尼需重新连接验证' WHERE status IN ('running','waiting','scanning','queued')")

    def _card_process(self, action, payload, cancel=None, timeout=300):
        request = dict(payload, action=action, app_root=str(self.lib.root),
                       library_path=self.lib.config['library'], nas_path=self.lib.config['nas'])
        request.pop('_read_progress_fd',None);request.pop('_read_progress_token',None)
        observer=None;process=None
        context=getattr(self.read_local,'context',None)
        if action in ('verify_readonly','verify_asset') and context:
            try:
                observer=ShaReadPipe(context['token'],context['total'],context['report'])
                request.update(_read_progress_fd=observer.write_fd,_read_progress_token=context['token'])
            except (OSError,ValueError):observer=None
        started = time.monotonic()
        received=False
        try:
            options={'pass_fds':(observer.write_fd,)} if observer is not None else {}
            process = subprocess.Popen([sys.executable, str(Path(__file__).with_name('card_import.py')), '--worker'],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                       start_new_session=True,**options)
            if observer is not None:observer.writer_started()
            body = json.dumps(request, ensure_ascii=False)
            while True:
                if self.stop.is_set() or (cancel is not None and cancel.is_set()):
                    raise InterruptedError('导入已暂停')
                if time.monotonic() - started > timeout:
                    raise TimeoutError('存储卡响应超时，保留已完成文件；可重新连接后继续')
                if observer is not None:observer.drain()
                try:
                    output, _ = process.communicate(input=body, timeout=.2)
                    received=True
                    if observer is not None:observer.drain()
                    break
                except subprocess.TimeoutExpired:
                    body = None
            result = json.loads(output)
            if not isinstance(result, dict):
                raise ValueError('存储卡返回无效结果')
            if process.returncode or result.get('error'):
                raise ValueError(result.get('error', '存储卡读取失败'))
            return result
        finally:
            # This session belongs only to the worker we just started. Stop
            # its disk/metadata helpers too, including when the parent exited
            # but a child still holds its stdout pipe open.
            try:
                if process is not None and (not received or (observer is not None and not observer.eof)):
                    try:os.killpg(process.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    try:process.communicate(timeout=2)
                    except subprocess.TimeoutExpired:
                        for stream in (process.stdin,process.stdout,process.stderr):
                            if stream is not None:stream.close()
            finally:
                if observer is not None:observer.close()

    @contextmanager
    def _read_context(self,tid,token,total,cancel=None):
        previous=getattr(self.read_local,'context',None)
        self.read_local.context={'token':token,'total':total,
                                 'report':lambda sample,tid=tid,token=token,cancel=cancel:self._observe_read(tid,token,sample,cancel)}
        try:yield
        finally:self.read_local.context=previous

    def browse(self, path):
        return self.card_runner('browse', {'path': path or '/Volumes'}, timeout=5)

    def discover(self, backend):
        if backend == 'card':
            result = self.card_runner('discover', {}, timeout=8)
            entries = result.get('sources', result.get('result', []))
            if isinstance(entries, dict): entries = entries.get('sources', [])
            return {'sources': entries, 'warnings': result.get('warnings', [])}
        if backend == 'sony':
            return {'sources': self.sony.discover(), 'warnings': ['A7M5 的 SDK 扫卡与重连尚待实机验证']}
        raise ValueError('请选择导入方式')

    def _filters(self, body):
        backend = body.get('backend')
        source = body.get('source')
        if backend not in ('card', 'sony') or not isinstance(source, str) or not source or len(source) > 4096:
            raise ValueError('请选择存储卡或索尼相机')
        scope = body.get('scope', 'today')
        if scope not in ('today', 'date', 'all'):
            raise ValueError('请选择今天、指定日期或全部')
        day = body.get('day') or date.today().isoformat()
        if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
            raise ValueError('拍摄日期无效')
        rating = body.get('min_rating', 0)
        protected = body.get('protected_only', False)
        if isinstance(rating, bool) or not isinstance(rating, int) or not 0 <= rating <= 5 or not isinstance(protected, bool):
            raise ValueError('保护或星级筛选无效')
        if backend == 'card' and (rating or protected):
            raise ValueError('拷卡入口暂不支持机身保护与星级筛选；请使用索尼扫卡')
        media = body.get('media', 'all')
        if media not in ('all','photo','video'):
            raise ValueError('请选择照片与视频、仅照片或仅视频')
        return backend, source, {'scope': scope, 'day': day, 'media': media, 'min_rating': rating, 'protected_only': protected}

    def _workers(self):
        # Registration covers startup and the worker's final cleanup, even
        # when its preview or persistent task has already changed status.
        with self.lib.lock:
            return set(self.lib.task_threads)

    @staticmethod
    def _activity(workers):
        return {'scans':sum(name.startswith('import-scan:') for name in workers),
                'tasks':sum(name.startswith(('import:','import-progress:')) for name in workers)}

    def _require_idle(self, scanning=False):
        if self.stop.is_set():
            raise ClosingError('导入服务已关闭，不能启动新任务')
        activity=self._activity(self._workers())
        if activity['scans']:
            raise ValueError('来源扫描仍在退出或读取，请等待扫描结束后继续')
        if activity['tasks'] or any(t.is_alive() for t in self.threads.values()):
            raise ValueError('请先暂停当前导入，再扫描新的来源' if scanning else '已有导入任务正在运行或退出')

    def _revoke_preview(self, sid, record, status):
        record.update(status=status,entries=[],summary={},warnings=[],error='',details={})
        record.pop('all_entries',None)
        record.pop('identity',None)
        self.auth.pop(sid,None)

    @staticmethod
    def _preview_state(record, workers):
        active='import-scan:'+record['scan_id'] in workers
        status=record['status']
        # The target has returned, but Library still owns the thread until its
        # wrapper completes. A cancelled preview stays visibly busy that long.
        if status in ('cancelled','cancelling'):
            status='cancelling' if active else 'cancelled'
            if not active:record['status']='cancelled'
        return {'scan_id':record['scan_id'],'status':status,'worker_active':active,
                'can_cancel':not record.get('task_id') and status in ('scanning','ready')}

    def scan(self, body):
        backend, source, filters = self._filters(body)
        auth = body.get('auth') or {}
        if not isinstance(auth, dict): raise ValueError('相机连接信息无效')
        auth = {k: auth.get(k, '') for k in ('username','password','fingerprint')}
        if any(not isinstance(v,str) or len(v)>512 for v in auth.values()):
            raise ValueError('相机连接信息无效')
        sid = uuid.uuid4().hex
        record = {'scan_id': sid, 'backend': backend, 'source': source, 'filters': filters,
                  'status': 'scanning', 'entries': [], 'summary': {}, 'warnings': [], 'error': '', 'details': {}}
        with self.lock:
            self._require_idle(scanning=True)
            # Completed preview manifests can be large on sports-shooting cards.
            # Keep the same eight previews exposed by state(), not an unbounded
            # copy of every scan and its camera credentials for the whole run.
            while len(self.scans)>=8:
                previous=next(iter(self.scans))
                self.scans.pop(previous)
                self.auth.pop(previous,None)
                self.cancels.pop(previous,None)
            self.scans[sid] = record
            self.auth[sid] = auth
            cancel = self.cancels[sid] = threading.Event()
            try:
                # Keep registration atomic with other scans, starts and cancel
                # requests. The target acquires this same lock before reading.
                self.lib.start_task(self._scan_task, (sid,cancel), 'import-scan:'+sid)
            except Exception as error:
                record.update(status='error',error=str(error))
                self.auth.pop(sid,None)
                self.cancels.pop(sid,None)
                raise
        return {'scan_id': sid, 'status':'scanning'}

    def cancel_scan(self, body):
        sid=_identifier(body.get('scan_id'))
        with self.lock:
            record=self.scans.get(sid)
            if record is None:raise ValueError('扫描记录不存在或已过期，请重新扫描')
            if record.get('task_id'):
                raise ValueError('这次扫描已创建导入任务，请使用任务的暂停或取消按钮')
            cancel=self.cancels.get(sid)
            if cancel is not None:cancel.set()
            workers=self._workers()
            status='cancelling' if 'import-scan:'+sid in workers else 'cancelled'
            self._revoke_preview(sid,record,status)
            return self._preview_state(record,workers)

    def _check_read_cancel(self, cancel):
        if self.stop.is_set() or (cancel is not None and cancel.is_set()):
            raise InterruptedError('来源读取已取消')

    def _read_scan(self, backend, source, filters, auth, cancel):
        self._check_read_cancel(cancel)
        if backend == 'card':
            result = self.card_runner('scan', {'source':source,'scope':filters['scope'],'day':filters['day']}, cancel, timeout=120)
            self._check_read_cancel(cancel)
            all_entries = result['entries']
            entries = result.get('selected', [e for e in all_entries if e.get('selected')])
            warnings = result.get('warnings', [])
            identity = result.get('identity') or result.get('source_identity')
        else:
            source_entries=self.sony.scan(source, auth, cancel)
            self._check_read_cancel(cancel)
            all_entries=[]
            for entry in source_entries:
                self._check_read_cancel(cancel)
                if Path(entry.get('name','')).suffix.lower() in SUPPORTED:all_entries.append(entry)
            entries = []
            for entry in all_entries:
                self._check_read_cancel(cancel)
                captured = entry.get('captured') or ''
                selected = filters['scope']=='all' or captured[:10]==filters['day']
                if filters['protected_only']: selected = selected and entry.get('protected') is True
                if filters['min_rating']: selected = selected and (entry.get('rating') or 0)>=filters['min_rating']
                if selected: entries.append(entry)
            warnings = ['索尼 SDK 功能尚待 A7M5 实机验证；换电池后需相机重新建立连接']
            identity = {'device':source}
        media = filters.get('media','all')
        eligible=[]
        unknown=0
        for entry in all_entries:
            self._check_read_cancel(cancel)
            if media=='all' or _video(entry)==(media=='video'):
                eligible.append(entry)
                unknown+=not entry.get('captured')
        filtered=[]
        for entry in entries:
            self._check_read_cancel(cancel)
            if media=='all' or _video(entry)==(media=='video'):filtered.append(entry)
        entries=filtered
        # Persist only data needed for re-reading and downloading, never auth.
        keys = set()
        photos=videos=total_bytes=0
        for entry in entries:
            self._check_read_cancel(cancel)
            if not isinstance(entry.get('source_key'),str) or not entry['source_key']:
                material=json.dumps({k:entry.get(k) for k in ('path','name','bytes','captured','stat_identity','slot')},sort_keys=True)
                entry['source_key']=hashlib.sha256(material.encode()).hexdigest()
            if not isinstance(entry.get('bytes'),int) or entry['bytes']<1:
                raise ValueError('来源包含空文件或无效大小，请检查后重新扫描')
            if entry['source_key'] in keys:
                raise ValueError('来源文件标识重复，请重新扫描确认')
            keys.add(entry['source_key'])
            videos+=bool(_video(entry))
            photos+=not _video(entry)
            total_bytes+=entry['bytes']
        if len(entries)>100000:
            raise ValueError('符合条件文件过多，请缩小日期或类型范围后扫描')
        summary={'total':len(eligible),'source_total':len(all_entries),'selected':len(entries),
                 'unknown':unknown,'photos':photos,'videos':videos,'bytes':total_bytes,
                 'destination_free':_free_bytes(self.lib.config['library'])}
        if summary['unknown'] and filters['scope']!='all':
            warnings.append('日期不明的文件未自动选为当天，可切换全部查看')
        return {'entries':entries,'all_entries':all_entries,'summary':summary,'warnings':warnings,'identity':identity}

    def _scan_task(self, sid, cancel):
        with self.lock:
            record=self.scans.get(sid)
            if record is None:return
            if cancel.is_set() or self.stop.is_set() or record['status']!='scanning':
                self._revoke_preview(sid,record,'cancelled');return
            auth=dict(self.auth.get(sid,{}))
        try:
            result=self._read_scan(record['backend'],record['source'],record['filters'],auth,cancel)
            with self.lock:
                if cancel.is_set() or self.stop.is_set() or record['status']!='scanning':
                    self._revoke_preview(sid,record,'cancelled')
                else:record.update(result,status='ready')
        except Exception as error:
            with self.lock:
                if cancel.is_set() or self.stop.is_set() or record['status']!='scanning':
                    self._revoke_preview(sid,record,'cancelled')
                else:record.update(status='error',error=str(error),details=getattr(error,'details',{}) or {})

    def entries(self, body):
        sid = _identifier(body.get('scan_id'))
        page, size = body.get('page',0), body.get('page_size',100)
        if type(page) is not int or type(size) is not int or page<0 or not 1<=size<=100:
            raise ValueError('文件列表页码无效，请重新打开列表')
        with self.lock:
            record = self.scans.get(sid)
            if not record or record['status']!='ready':
                raise ValueError('请先完成一次扫描')
            total = len(record['entries'])
            pages = max(1,(total+size-1)//size)
            if page>=pages:raise ValueError('文件列表页码已超出范围')
            offset = page*size
            return {'scan_id':sid,'page':page,'page_size':size,'total':total,'total_pages':pages,
                    'entries':[_public_entry(e,i) for i,e in enumerate(record['entries'][offset:offset+size],offset)],
                    'summary':dict(record['summary'])}

    @staticmethod
    def _selection(record, body):
        selection = body.get('selection',{'mode':'all'})
        if not isinstance(selection,dict):raise ValueError('选片记录无效，请重新扫描')
        mode = selection.get('mode')
        entries = record['entries']
        if mode=='all':
            if set(selection)!={'mode'}:raise ValueError('选片记录无效，请重新扫描')
            return entries, {'mode':'all','review_total':len(entries),'excluded_count':0}
        if mode!='fixed' or set(selection)!={'mode','total','bits'}:
            raise ValueError('选片记录无效，请重新扫描')
        total, encoded = selection['total'], selection['bits']
        if type(total) is not int or total!=len(entries) or not isinstance(encoded,str):
            raise ValueError('选片清单已变化，请重新扫描确认')
        expected = (total+7)//8
        if len(encoded)!=4*((expected+2)//3):raise ValueError('选片记录无效，请重新扫描')
        try:bits=base64.b64decode(encoded,validate=True)
        except (ValueError,UnicodeError):raise ValueError('选片记录无效，请重新扫描') from None
        if len(bits)!=expected or base64.b64encode(bits).decode()!=encoded:
            raise ValueError('选片记录无效，请重新扫描')
        if total%8 and bits[-1] & ~((1<<(total%8))-1):
            raise ValueError('选片记录无效，请重新扫描')
        chosen = [e for i,e in enumerate(entries) if bits[i>>3] & (1<<(i%8))]
        if not chosen:raise ValueError('请至少选择一个文件')
        return chosen, {'mode':'fixed','keys':[e['source_key'] for e in chosen],
                        'review_total':total,'excluded_count':total-len(chosen)}

    def start(self, body):
        sid=_identifier(body.get('scan_id'))
        watch=body.get('watch',False)
        if not isinstance(watch,bool):raise ValueError('自动补传设置无效')
        with self.lock:
            record=self.scans.get(sid)
            if not record or record['status']!='ready': raise ValueError('请先完成一次扫描')
            if not record['entries']:raise ValueError('当前筛选没有可导入文件')
            self._require_idle()
            if record.get('task_id'):raise ValueError('这次扫描已开始导入，请使用任务的继续按钮')
            chosen, selection = self._selection(record, body)
            tid=uuid.uuid4().hex
            destination=self.lib.config['library']
            problem=space_problem(destination,self.lib.root,chosen)
            if problem:raise ValueError(problem)
            manifest={'identity':record.get('identity'),'scan_id':sid,'selection':selection}
            with self.lib.lock:
                try:
                    self.lib.db.execute('BEGIN IMMEDIATE')
                    self.lib.db.execute('INSERT INTO import_tasks VALUES(?,?,?,?,?,?,?,?,?,?)',
                         (tid,record['backend'],record['source'],json.dumps(record['filters']),destination,
                          json.dumps(manifest), 'queued',int(watch),_stamp(),''))
                    self.lib.db.executemany('INSERT INTO import_items(task_id,source_key,entry,status) VALUES(?,?,?,?)',
                        [(tid,entry['source_key'],json.dumps(entry,ensure_ascii=False),'queued') for entry in chosen])
                    self.lib.db.commit()
                except Exception:
                    self.lib.db.rollback();raise
            self.auth[tid]=self.auth[sid]
            record['task_id']=tid
            self._launch(tid)
            return {'id':tid}

    @contextmanager
    def _merge_transaction(self,cancel=None):
        # A control acknowledgement and a batch commit share this lock order.
        # SAVEPOINT also avoids committing a caller-owned outer transaction.
        with self.lock,self.lib.lock:
            self._check_read_cancel(cancel)
            if self.lib.closed:raise ClosingError('照片库已关闭')
            name='import_merge_'+uuid.uuid4().hex
            self.lib.db.execute('SAVEPOINT '+name)
            try:
                yield
                self._check_read_cancel(cancel)
                self.lib.db.execute('RELEASE SAVEPOINT '+name)
            except BaseException:
                try:
                    self.lib.db.execute('ROLLBACK TO SAVEPOINT '+name)
                    self.lib.db.execute('RELEASE SAVEPOINT '+name)
                except sqlite3.Error:pass
                raise

    def _merge_chunk(self,tid,encoded,cancel=None):
        with self._merge_transaction(cancel):
            keys=[item[0] for item in encoded]
            placeholders=','.join('?' for _ in keys)
            rows=self.lib.rows('SELECT source_key,entry,status FROM import_items '
                               'WHERE task_id=? AND source_key IN ('+placeholders+')',(tid,*keys))
            existing={row['source_key']:row for row in rows}
            updates=[];inserts=[]
            for key,entry,serialized in encoded:
                self._check_read_cancel(cancel)
                prior=existing.get(key)
                if prior is None:
                    inserts.append((tid,key,serialized,'queued'))
                elif (prior['status'] in ('queued','error','excluded') or
                      (prior['status']=='archiving' and entry.get('sidecar'))) and prior['entry']!=serialized:
                    try:same=json.loads(prior['entry'])==entry
                    except (ValueError,TypeError):same=False
                    if not same:updates.append((serialized,tid,key))
            if updates:self.lib.db.executemany('UPDATE import_items SET entry=? WHERE task_id=? AND source_key=?',updates)
            if inserts:self.lib.db.executemany('INSERT INTO import_items(task_id,source_key,entry,status) VALUES(?,?,?,?)',inserts)

    def _merge_items(self,tid,entries,cancel=None,token=None):
        self._check_read_cancel(cancel)
        total=len(entries)
        if token is None:
            with self.lock:
                self._check_read_cancel(cancel)
                token=self._phase(tid,'preparing')
        self._observe_preparation(tid,token,'entries',0,total,cancel)
        checked=0
        for offset in range(0,total,MERGE_BATCH_SIZE):
            self._check_read_cancel(cancel)
            encoded=[]
            # Serialization and per-entry comparisons stay bounded; no lock is
            # held while building the next batch or reporting its observation.
            for entry in entries[offset:offset+MERGE_BATCH_SIZE]:
                self._check_read_cancel(cancel)
                encoded.append((entry['source_key'],entry,json.dumps(entry,ensure_ascii=False)))
            self._merge_chunk(tid,encoded,cancel)
            checked+=len(encoded)
            self._observe_preparation(tid,token,'entries',checked,total,cancel)
            if checked<total:time.sleep(0)
        self._check_read_cancel(cancel)

    def _launch(self,tid):
        cancel=self.cancels[tid]=threading.Event()
        thread=self.lib.start_task(self._run,(tid,cancel),'import:'+tid)
        self.threads[tid]=thread

    def _transition(self,tid,cancel,status,error=''):
        # Control writes the terminal state and sets this attempt's event
        # under the same lock. A late scan/copy/receipt must not undo it.
        with self.lock:
            if self.stop.is_set() or cancel.is_set():return False
            self.lib.execute('UPDATE import_tasks SET status=?,error=? WHERE id=?',(status,error,tid))
            return True

    def control(self,body):
        tid=_identifier(body.get('id'));action=body.get('action')
        with self.lock:
            rows=self.lib.rows('SELECT * FROM import_tasks WHERE id=?',(tid,))
            if not rows:raise ValueError('导入任务不存在')
            task=rows[0]
            if action in ('pause','cancel'):
                self.lib.execute('UPDATE import_tasks SET status=?,error=? WHERE id=?',
                    ('cancelled' if action=='cancel' else 'paused','',tid))
                if tid in self.cancels:self.cancels[tid].set()
                with self.progress_lock:
                    current=self.progress.get(tid)
                    if current and current['phase']=='checking_existing':
                        current['token']=uuid.uuid4().hex
                        current['current_file'].update(check_stage=None,read_bytes=None,read_total=None,
                                                       read_progress=None,read_measurement='none')
                    elif current and current['phase']=='preparing':
                        current['token']=uuid.uuid4().hex
                        current['preparation']=None
            elif action=='resume':
                if self.threads.get(tid) and self.threads[tid].is_alive():raise ValueError('暂停正在完成，请稍后继续')
                self._require_idle()
                if task['status']=='cancelled':raise ValueError('此任务已取消，请重新扫描')
                if task['backend']=='sony' and tid not in self.auth:raise ValueError('软件已重启，请重新输入相机连接信息并扫描')
                self.lib.execute("UPDATE import_tasks SET status='queued',error='' WHERE id=?",(tid,))
                self._launch(tid)
            else:raise ValueError('请选择暂停、继续或取消')
        return {'ok':True}

    def _asset_intact(self,sha):
        rows=self.lib.rows('SELECT path FROM assets WHERE sha=?',(sha,))
        if not rows:return False
        path=Path(rows[0]['path'])
        try:
            st=path.stat();signature=(str(path),st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
            if self.asset_checks.get(sha)==signature:return True
            intact=path.is_file() and digest(path)==sha
            if intact:self.asset_checks[sha]=signature
            return intact
        except OSError:return False

    def _existing_asset(self,sha,size):
        if not _valid_sha(sha) or type(size) is not int or size<1:return None
        rows=self.lib.rows('SELECT path,bytes FROM assets WHERE sha=?',(sha,))
        if not rows or rows[0]['bytes']!=size or not isinstance(rows[0]['path'],str):return None
        path=Path(rows[0]['path'])
        # Settings already store the validated absolute destination. Keep the
        # controller's check lexical; mounted-path I/O belongs outside its lock.
        root=Path(self.lib.config['library'])
        if not path.is_absolute() or '..' in path.parts:return None
        try:relative=path.relative_to(root)
        except ValueError:return None
        if not relative.parts:return None
        return {'path':str(path),'sha':sha,'bytes':size}

    @staticmethod
    def _current_asset_proof(asset,proof):
        return (isinstance(proof,dict) and proof.get('path')==asset['path']
                and isinstance(proof.get('file'),dict) and proof['file'].get('bytes')==asset['bytes']
                and proof_current(proof))

    def _existing_intact(self,item,entry,cancel):
        asset=self._existing_asset(item['sha'],entry['bytes'])
        if asset is None:return False
        proof=self.existing_asset_checks.get(item['sha'])
        # This cache is populated only by our complete target SHA read. Its
        # no-link chain and complete file version must still match on reuse.
        if self._current_asset_proof(asset,proof):return True
        token=self._phase(item['task_id'],'checking_existing',entry)
        with self._read_context(item['task_id'],token,entry['bytes'],cancel):
            result=self.card_runner('verify_asset',{'asset':asset},cancel,timeout=600)
        self._check_read_cancel(cancel)
        proof=result.get('asset_proof')
        if result.get('match') is True and result.get('sha256')==asset['sha'] and result.get('bytes')==asset['bytes'] and self._current_asset_proof(asset,proof):
            self.existing_asset_checks[asset['sha']]=proof
            return True
        return False

    def _complete_companion(self,task,item,entry,cancel):
        if task['backend']!='card' or not (entry.get('sidecar') or entry.get('sidecar_issue')):
            return
        try:
            self._check_read_cancel(cancel)
            if entry.get('sidecar_issue'):
                raise ValueError(entry['sidecar_issue']+'；RAW 已归档保留，XMP 未导入')
            asset=self._existing_asset(item['sha'],entry['bytes'])
            rows=self.lib.rows('SELECT id FROM assets WHERE sha=?',(item['sha'],))
            if asset is None or not rows:
                raise ValueError('归档 RAW 不在当前目标目录，XMP 未导入')
            aid=rows[0]['id']
            # Serialize only this asset with explicit rating intents. Do not
            # hold the shared library/controller locks during source I/O.
            with rating_guard(self.lib,[aid]):
                if task['destination']!=self.lib.config['library']:
                    raise ValueError('目标存储位置已改变，XMP 未导入')
                self._phase(item['task_id'],'archiving',entry)
                result=self.card_runner('import_companion',{'entry':entry,'asset':asset},cancel,timeout=600)
                self._check_read_cancel(cancel)
                if (result.get('sha256')!=entry['sidecar']['sha256']
                        or result.get('status') not in ('created','unchanged')):
                    raise ValueError('XMP 旁车校验失败，未计入完成')
                rating=result.get('rating')
                with self.lib.lock:
                    self._check_read_cancel(cancel)
                    if task['destination']!=self.lib.config['library'] or self._existing_asset(item['sha'],entry['bytes'])!=asset:
                        raise ValueError('归档位置已改变，XMP 旁车需要重新核对')
                    # Adopting existing metadata never queues a new write or
                    # replaces a photographer's previously chosen rating.
                    if type(rating) is int and 0<=rating<=5:
                        self.lib.execute('''INSERT OR IGNORE INTO asset_notes(asset_id,rating,revision,updated)
                            SELECT ?,?,1,? WHERE NOT EXISTS(SELECT 1 FROM xmp_auto WHERE asset_id=?)''',
                            (aid,rating,_stamp(),aid))
                    from xmp_backup import invalidate
                    invalidate(self.lib,aid)
        except InterruptedError:
            raise
        except Exception as error:
            self._check_read_cancel(cancel)
            self.lib.execute("UPDATE import_items SET status='error',error=? WHERE task_id=? AND source_key=?",
                             (str(error),item['task_id'],item['source_key']))
            raise

    def _try_existing(self,task,item,entry,cancel):
        if task['backend']!='card' or not isinstance(entry.get('stat_identity'),dict):return False
        candidates=self.lib.rows("""SELECT i.sha FROM import_items i JOIN import_tasks t ON t.id=i.task_id
            WHERE i.source_key=? AND i.task_id<>? AND i.status IN ('done','duplicate') AND t.backend='card'
            ORDER BY i.rowid DESC LIMIT 1""",(item['source_key'],task['id']))
        if not candidates:return False
        sha=candidates[0]['sha']
        asset=self._existing_asset(sha,entry['bytes'])
        if asset is None:return False
        # A prior source key is only a candidate. Every new fast skip reads the
        # source and target contents again; legacy stat/SHA caches prove none
        # of this decision.
        token=self._phase(task['id'],'checking_existing',entry)
        with self._read_context(task['id'],token,entry['bytes'],cancel):
            result=self.card_runner('verify_readonly',{'entry':entry,'asset':asset},cancel,timeout=600)
        self._check_read_cancel(cancel)
        proof=result.get('asset_proof')
        if result.get('match') is not True or result.get('sha256')!=sha or result.get('bytes')!=entry['bytes']:
            return False
        if not self._current_asset_proof(asset,proof):return False
        self._check_read_cancel(cancel)
        source_proof=result.get('source_proof')
        source_path=str(Path(entry.get('source_identity',{}).get('path',''))/entry.get('path',''))
        if not isinstance(source_proof,dict) or source_proof.get('path')!=source_path or source_proof.get('file')!=entry['stat_identity'] or not proof_current(source_proof):
            raise ValueError('来源文件已变化，请重新扫描确认')
        self._complete_companion(task,dict(item,sha=sha),entry,cancel)
        with self.lock,self.lib.lock:
            self._check_read_cancel(cancel)
            if task['destination']!=self.lib.config['library']:
                raise ValueError('目标存储位置已改变，请重新扫描后导入')
            if self._existing_asset(sha,entry['bytes'])!=asset:
                return False
            self.lib.execute("UPDATE import_items SET status='duplicate',receipt_id='',sha=?,error='' WHERE task_id=? AND source_key=?",
                             (sha,task['id'],item['source_key']))
            self.existing_asset_checks[sha]=proof
            return True

    def _phase(self,tid,phase,entry=None):
        token=uuid.uuid4().hex
        current=None
        if entry is not None:
            current={key:entry.get(key) for key in ('name','kind','slot')}
            current.update(bytes_total=entry['bytes'],bytes_done=None,speed_bps=None,progress=None,
                           measurement='local_staged_bytes' if phase=='copying' else 'none',
                           check_stage=None,read_bytes=None,read_total=None,read_progress=None,read_measurement='none')
        with self.progress_lock:
            self.progress[tid]={'token':token,'phase':phase,'current_file':current,'preparation':None}
        return token

    def _observe_preparation(self,tid,token,stage,checked,total,cancel=None):
        if self.stop.is_set() or (cancel is not None and cancel.is_set()):return
        if stage not in ('entries','scope') or type(checked) is not int or type(total) is not int or not 0<=checked<=total:return
        with self.progress_lock:
            if self.stop.is_set() or (cancel is not None and cancel.is_set()):return
            current=self.progress.get(tid)
            if not current or current['token']!=token or current['phase']!='preparing':return
            before=current.get('preparation')
            if before and (before['stage']=='scope' and stage=='entries'):return
            if before and before['stage']==stage and (before['total']!=total or checked<before['checked']):return
            current['preparation']={'stage':stage,'checked':checked,'total':total,
                                    'measurement':'ledger_entries_checked','progress':checked/max(1,total)}

    def _observe(self,tid,token,sample):
        with self.progress_lock:
            current=self.progress.get(tid)
            if current and current['token']==token and current['phase']=='copying':
                current['current_file'].update(sample)

    def _observe_read(self,tid,token,sample,cancel=None):
        # Never acquire the controller lock here: control/state use the order
        # controller -> progress. Cancellation also revokes the token there.
        if self.stop.is_set() or (cancel is not None and cancel.is_set()):return
        if not isinstance(sample,dict) or set(sample)!={'stage','bytes_read','bytes_total'}:return
        stage,size,total=sample['stage'],sample['bytes_read'],sample['bytes_total']
        if stage not in ('source','archive') or type(size) is not int or type(total) is not int or not 0<=size<=total or total<1:return
        with self.progress_lock:
            if self.stop.is_set() or (cancel is not None and cancel.is_set()):return
            current=self.progress.get(tid)
            if not current or current['token']!=token or current['phase']!='checking_existing':return
            file=current['current_file']
            if total!=file['bytes_total']:return
            if file['check_stage']=='archive' and stage=='source':return
            if file['check_stage']==stage and file['read_bytes'] is not None and size<file['read_bytes']:return
            file.update(check_stage=stage,read_bytes=size,read_total=total,read_progress=size/total,
                        read_measurement=stage+'_sha_read_bytes')

    def _progress_state(self,tid):
        with self.progress_lock:
            value=self.progress.get(tid)
            if not value:return {'phase':None,'current_file':None,'preparation':None}
            preparation=value.get('preparation') if value['phase']=='preparing' else None
            return {'phase':value['phase'],'current_file':dict(value['current_file']) if value['current_file'] else None,
                    'preparation':dict(preparation) if preparation else None}

    @staticmethod
    def _same_source(before,after):
        if not isinstance(before,dict) or not isinstance(after,dict):return before==after
        if before.get('volume_uuid') and after.get('volume_uuid'):
            return before['volume_uuid']==after['volume_uuid'] and before.get('path')==after.get('path')
        return before==after

    def _scope_chunk(self,tid,after,upper,selected,cancel=None):
        with self._merge_transaction(cancel):
            rows=self.lib.rows('SELECT rowid AS row_id,source_key,status FROM import_items '
                               'WHERE task_id=? AND rowid>? AND rowid<=? ORDER BY rowid LIMIT ?',
                               (tid,after,upper,MERGE_BATCH_SIZE))
            updates=[]
            for item in rows:
                self._check_read_cancel(cancel)
                if item['status'] in ('queued','error') and item['source_key'] not in selected:
                    updates.append(('excluded',tid,item['source_key']))
                elif item['status']=='excluded' and item['source_key'] in selected:
                    updates.append(('queued',tid,item['source_key']))
            if updates:self.lib.db.executemany('UPDATE import_items SET status=?,error=\'\' WHERE task_id=? AND source_key=?',updates)
            return len(rows),rows[-1]['row_id'] if rows else after

    def _preparation_values(self,values,cancel=None):
        # The large in-memory passes must stop as well as the SQL batches.
        # Keep the task/control lock free; also check empty and final batches.
        self._check_read_cancel(cancel)
        for index,value in enumerate(values,1):
            yield value
            if index%MERGE_BATCH_SIZE==0:self._check_read_cancel(cancel)
        self._check_read_cancel(cancel)

    def _refresh_items(self,task,result,cancel=None):
        with self.lock:
            self._check_read_cancel(cancel)
            token=self._phase(task['id'],'preparing')
        manifest=json.loads(task['manifest'])
        self._check_read_cancel(cancel)
        original=manifest.get('identity')
        if task['backend']=='card' and not self._same_source(original,result.get('identity')):
            raise ValueError('存储卡身份变化，请核对后重新扫描')
        entries=result['entries']
        selection=manifest.get('selection',{})
        if selection.get('mode')=='fixed':
            wanted=set(self._preparation_values(selection['keys'],cancel))
            existing={e.get('source_key') for e in self._preparation_values(result['all_entries'],cancel)}
            after=0
            while True:
                self._check_read_cancel(cancel)
                unfinished=self.lib.rows("SELECT rowid AS row_id,source_key FROM import_items WHERE task_id=? AND rowid>? AND status IN ('queued','error') ORDER BY rowid LIMIT ?",(task['id'],after,MERGE_BATCH_SIZE))
                if not unfinished:break
                if any(i['source_key'] in wanted and i['source_key'] not in existing for i in unfinished):
                    raise ValueError('手选的来源文件已变化或不在来源中，请重新扫描确认；已归档原片保留')
                after=unfinished[-1]['row_id']
            entries=[e for e in self._preparation_values(entries,cancel) if e['source_key'] in wanted]
        self._merge_items(task['id'],entries,cancel,token)
        selected={e['source_key'] for e in self._preparation_values(entries,cancel)}
        self._check_read_cancel(cancel)
        with self.lib.lock:
            bounds=self.lib.rows('SELECT COUNT(*) AS n,COALESCE(MAX(rowid),0) AS upper FROM import_items WHERE task_id=?',(task['id'],))[0]
        total,upper=bounds['n'],bounds['upper'];checked=after=0
        self._observe_preparation(task['id'],token,'scope',0,total,cancel)
        while after<upper:
            self._check_read_cancel(cancel)
            count,after=self._scope_chunk(task['id'],after,upper,selected,cancel)
            if not count:break
            checked+=count
            self._observe_preparation(task['id'],token,'scope',checked,total,cancel)
            if checked<total:time.sleep(0)
        self._check_read_cancel(cancel)

    def _retryable(self,task,error):
        code=getattr(error,'code','')
        if code in ('fingerprint_required','fingerprint_mismatch','authentication_failed','connection_rejected','invalid_authentication','invalid_device','invalid_address','not_installed','protocol_error','invalid_destination','file_changed','identity_changed','size_mismatch'):
            return False
        message=str(error)
        if any(t in message for t in ('身份变化','存储位置已改变','来源文件已变化','来源文件在扫描中变化','归档失败','校验失败','来源路径无效','无效结果')):return False
        if task['backend']=='sony':return code in ('device_not_found','connection_failed','connection_timeout','download_failed','timeout','device_unavailable','camera_busy')
        return isinstance(error,(OSError,TimeoutError)) or '离线' in message or 'No such file' in message or '超时' in message

    def _reconcile(self,tid,cancel=None,*,committed_only=False):
        if committed_only:
            # Refresh live progress from completed archive receipts only. The
            # original SHA checks still run before an item counts as completed.
            items=self.lib.rows("""SELECT i.* FROM import_items AS i
                JOIN receipts AS r ON r.id=i.receipt_id
                WHERE i.task_id=? AND i.status='archiving' AND r.status IN ('done','duplicate')""",(tid,))
        else:
            items=self.lib.rows("SELECT * FROM import_items WHERE task_id=? AND status!='excluded'",(tid,))
        task=None
        for item in items:
            # A receipt can commit before pause/cancel reaches the importer.
            # Reconcile those already-archived originals without changing the
            # task's terminal status. New content checks handle cancellation
            # inside their own bounded worker and never create a completion.
            if item['receipt_id']:
                receipts=self.lib.rows('SELECT status,error,stage FROM receipts WHERE id=?',(item['receipt_id'],))
                if receipts:
                    receipt=receipts[0]
                    if receipt['status'] in ('done','duplicate') and self._asset_intact(item['sha']):
                        if item['status'] not in ('done','duplicate'):
                            entry=json.loads(item['entry'])
                            if entry.get('sidecar') or entry.get('sidecar_issue'):
                                if task is None:task=self.lib.rows('SELECT * FROM import_tasks WHERE id=?',(tid,))[0]
                                self._complete_companion(task,item,entry,cancel)
                        self.lib.execute('UPDATE import_items SET status=?,error=? WHERE task_id=? AND source_key=?',
                            (receipt['status'],'',tid,item['source_key']))
                        continue
                    if receipt['status'] in ('queued','processing','error') and Path(receipt['stage']).is_file():
                        self.lib.execute('UPDATE import_items SET status=?,error=? WHERE task_id=? AND source_key=?',
                            ('archiving',receipt.get('error',''),tid,item['source_key']))
                        continue
            if item['status']=='duplicate' and not item['receipt_id']:
                if self._existing_intact(item,json.loads(item['entry']),cancel):continue
            elif item['status'] in ('done','duplicate') and self._asset_intact(item['sha']):continue
            self.lib.execute("UPDATE import_items SET status='queued',receipt_id='',error='' WHERE task_id=? AND source_key=?",(tid,item['source_key']))

    def _cycle(self,tid,cancel):
        task=self.lib.rows('SELECT * FROM import_tasks WHERE id=?',(tid,))[0]
        if task['destination']!=self.lib.config['library']:
            raise ValueError('目标存储位置已改变，请重新扫描后导入')
        self._reconcile(tid,cancel)
        pending=self.lib.rows("SELECT * FROM import_items WHERE task_id=? AND status IN ('queued','archiving')",(tid,))
        if not self._transition(tid,cancel,'running'):raise InterruptedError('Import stopped')
        next_archive_refresh = time.monotonic()
        for item in pending:
            if self.stop.is_set() or cancel.is_set():raise InterruptedError('导入已暂停')
            entry=json.loads(item['entry'])
            if item['status']=='archiving':
                self._phase(tid,'archiving',entry)
                receipt=self.lib.rows('SELECT status,error FROM receipts WHERE id=?',(item['receipt_id'],))[0]
                if receipt['status']=='error': raise ValueError('原文件已完整接收，归档失败：'+receipt['error']+'；请在收件箱重试')
                continue
            if self._try_existing(task,item,entry,cancel):continue
            inbox=self.lib.root/'inbox'
            folder=inbox/('import-'+uuid.uuid4().hex)
            folder.mkdir(mode=0o700)
            folder_fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            folder_identity=os.fstat(folder_fd)
            owned=folder/'owned.part'
            complete=False
            try:
                if task['backend']=='card':
                    token=self._phase(tid,'copying',entry)
                    # The meter's FD belongs to this attempt's private folder.
                    # It never opens a source file or determines completion.
                    meter=None
                    try:
                        try:
                            meter=TransferMeter(folder_fd,entry['bytes'],lambda sample,tid=tid,token=token:self._observe(tid,token,sample))
                            meter.start(self.lib,'import-progress:'+tid+':'+token)
                        except (OSError,RuntimeError) as error:
                            if isinstance(error,ClosingError):raise
                            if meter is not None:meter.close()
                            meter=None  # No observer is safer than failing a copy.
                        result=self.card_runner('copy',{'entry':entry,'destination':str(owned)},cancel,timeout=600)
                    finally:
                        if meter is not None:meter.close()
                else:
                    self._phase(tid,'receiving',entry)
                    result=self.sony.download(entry,owned,self.auth[tid],cancel)
                self._phase(tid,'verifying',entry)
                current_folder=folder.lstat()
                if not stat.S_ISDIR(current_folder.st_mode) or (current_folder.st_dev,current_folder.st_ino)!=(folder_identity.st_dev,folder_identity.st_ino):
                    raise ValueError('接收暂存目录已变化，未计入完成')
                fd=os.open('owned.part',os.O_RDONLY|os.O_NOFOLLOW,dir_fd=folder_fd)
                with os.fdopen(fd,'rb') as staged:
                    info=os.fstat(staged.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_size!=entry['bytes']:
                        raise ValueError('下载长度与来源不一致，未计入完成')
                    checksum=hashlib.sha256()
                    for block in iter(lambda:staged.read(1024*1024),b''):checksum.update(block)
                    sha=checksum.hexdigest()
                    after=os.fstat(staged.fileno())
                    if (after.st_size,after.st_mtime_ns,after.st_ctime_ns)!=(info.st_size,info.st_mtime_ns,info.st_ctime_ns):
                        raise ValueError('接收暂存文件已变化，未计入完成')
                if result.get('sha256') and result['sha256']!=sha:raise ValueError('复制校验失败')
                complete=True
                source_guard={'parent':(folder_identity.st_dev,folder_identity.st_ino),'file':(info.st_dev,info.st_ino),'bytes':info.st_size,'sha':sha}
                metadata={'captured':entry.get('captured') or '', 'date_source':entry.get('date_source') or '',
                          'layout':'date_media','library':task['destination']}
                self._phase(tid,'archiving',entry)
                rid=self.lib.enqueue(owned,entry['name'],'拷卡导入' if task['backend']=='card' else '索尼 SDK 导入',metadata,source_guard)
                self.lib.execute('UPDATE import_items SET status=?,receipt_id=?,sha=?,error=? WHERE task_id=? AND source_key=?',
                    ('archiving',rid,sha,'',tid,item['source_key']))
            except InterruptedError:raise
            except Exception as error:
                if getattr(error,'code','')=='cancelled' or cancel.is_set() or self.stop.is_set():
                    raise InterruptedError('导入已暂停') from error
                self.lib.execute("UPDATE import_items SET status='error',error=? WHERE task_id=? AND source_key=?",(str(error),tid,item['source_key']))
                raise
            finally:
                # A verified complete copy can be referenced by a durable
                # receipt even if enqueue fails. Keep it for recovery.
                # Cleanup stays in this call's pinned, initially empty folder;
                # a replacement directory is never traversed or deleted.
                if not complete:
                    try:
                        info=os.stat('owned.part',dir_fd=folder_fd,follow_symlinks=False)
                        if stat.S_ISREG(info.st_mode):os.unlink('owned.part',dir_fd=folder_fd)
                    except FileNotFoundError:pass
                os.close(folder_fd)
                try:
                    now=folder.lstat()
                    if stat.S_ISDIR(now.st_mode) and (now.st_dev,now.st_ino)==(folder_identity.st_dev,folder_identity.st_ino):folder.rmdir()
                except OSError:pass
            if time.monotonic() >= next_archive_refresh:
                self._reconcile(tid, cancel, committed_only=True)
                next_archive_refresh = time.monotonic() + ARCHIVE_PROGRESS_INTERVAL
        self._reconcile(tid,cancel)
        remaining=self.lib.rows("SELECT count(*) n FROM import_items WHERE task_id=? AND status NOT IN ('done','duplicate','excluded')",(tid,))[0]['n']
        if remaining:
            cancel.wait(.3);return False
        selection=json.loads(task['manifest']).get('selection',{})
        if not task['watch'] or selection.get('mode')=='fixed':
            if not self._transition(tid,cancel,'done'):raise InterruptedError('Import stopped')
            return True
        self._phase(tid,'waiting_new')
        if not self._transition(tid,cancel,'waiting'):raise InterruptedError('Import stopped')
        if cancel.wait(5) or self.stop.is_set():raise InterruptedError('导入已暂停')
        filters=json.loads(task['filters'])
        # "Today" is the date the photographer reviewed, including after
        # midnight, resume or a battery swap. A new scan opts into a new date.
        self._phase(tid,'rescanning')
        result=self._read_scan(task['backend'],task['source'],filters,self.auth.get(tid,{}),cancel)
        self._refresh_items(task,result,cancel)
        return False

    def _run(self,tid,cancel):
        reconnect=True
        try:
            while not self.stop.is_set() and not cancel.is_set():
                task=self.lib.rows('SELECT * FROM import_tasks WHERE id=?',(tid,))[0]
                try:
                    if reconnect:
                        self._phase(tid,'rescanning')
                        filters=json.loads(task['filters'])
                        result=self._read_scan(task['backend'],task['source'],filters,self.auth.get(tid,{}),cancel)
                        self._refresh_items(task,result,cancel)
                        # A successful refresh stays valid while receipts are
                        # archived locally. Watch polling refreshes in _cycle;
                        # only a source disconnect needs this branch again.
                        reconnect=False
                    if self._cycle(tid,cancel):return
                except InterruptedError:break
                except Exception as error:
                    if cancel.is_set() or self.stop.is_set():break
                    if task['watch'] and self._retryable(task,error) and not cancel.is_set() and not self.stop.is_set():
                        self._phase(tid,'waiting_source')
                        if not self._transition(tid,cancel,'waiting',str(error)):break
                        reconnect=True
                        if cancel.wait(5):break
                    else:
                        self._transition(tid,cancel,'paused',str(error));return
        finally:
            with self.progress_lock:self.progress.pop(tid,None)
            with self.lock:
                rows=self.lib.rows('SELECT status FROM import_tasks WHERE id=?',(tid,))
                if rows and rows[0]['status'] in ('queued','running','waiting'):
                    self.lib.execute("UPDATE import_tasks SET status='paused' WHERE id=?",(tid,))

    def _public_task(self, task, counts):
        """Decorate an already projected task; no source or media I/O."""
        task.update({key:counts[key] for key in ('total','done','duplicates','failed','bytes_done','error_count')})
        task['progress']=(task['done']+task['duplicates'])/max(1,task['total'])
        worker=self.threads.get(task['id'])
        worker_active=bool(worker and worker.is_alive())
        with self.lib.lock:
            registered=self.lib.task_threads.get('import:'+task['id'])
            worker_active=worker_active or bool(registered and registered.is_alive())
        needs_auth=task['backend']=='sony' and task['id'] not in self.auth
        task.update(worker_active=worker_active,needs_auth=needs_auth,
                    can_resume=task['status']=='paused' and not worker_active and not needs_auth)
        task.update(self._progress_state(task['id']))
        return task

    def task_entries(self, body):
        if not isinstance(body,dict):raise ValueError('导入明细请求无效')
        tid=_identifier(body.get('id'))
        page,size=body.get('page',0),body.get('page_size',100)
        filter_name=body.get('filter','all')
        if type(page) is not int or type(size) is not int or page<0 or not 1<=size<=100:
            raise ValueError('导入明细页码无效')
        if not isinstance(filter_name,str) or filter_name not in import_ledger.FILTERS:
            raise ValueError('请选择有效的导入明细筛选')
        with self.lock,import_ledger.snapshot(self.lib):
            tasks=import_ledger.tasks(self.lib,tid)
            if not tasks:raise ValueError('找不到这项导入任务')
            counts=import_ledger.summary(self.lib,tid)
            total,pages,entries=import_ledger.page(self.lib,tid,filter_name,page,size)
            return {'task':self._public_task(tasks[0],counts),'summary':counts,
                    'filter':filter_name,'page':page,'page_size':size,
                    'total':total,'total_pages':pages,'entries':entries}

    def task_history(self, body):
        if not isinstance(body,dict):raise ValueError('导入历史请求无效')
        page,size=body.get('page',0),body.get('page_size',20)
        filter_name=body.get('filter','all')
        if type(page) is not int or type(size) is not int or page<0 or not 1<=size<=20:
            raise ValueError('导入历史页码无效')
        if not isinstance(filter_name,str) or filter_name not in import_ledger.HISTORY_FILTERS:
            raise ValueError('请选择有效的导入历史筛选')
        expected=body.get('revision')
        if expected is not None and (not isinstance(expected,str) or not expected.isascii() or
            not expected.isdigit() or len(expected)>19 or str(int(expected))!=expected or
            int(expected)>9223372036854775807):
            raise ValueError('历史任务修订号无效，请重新读取第一页')
        with self.lock,import_ledger.snapshot(self.lib):
            revision=import_ledger.history_revision(self.lib,filter_name)
            reason=('catalog_changed' if expected is not None and expected!=revision else
                    'revision_required' if page>0 and expected is None else None)
            total,pages,actual,tasks=import_ledger.history(self.lib,filter_name,0 if reason else page,size)
            if reason is None and actual!=page:reason='page_out_of_range'
            public=[self._public_task(task,import_ledger.summary(self.lib,task['id'])) for task in tasks]
            return {'filter':filter_name,'page':actual,'page_requested':page,
                    'page_reset':reason is not None,'reset_reason':reason,'revision':revision,
                    'page_size':size,'total':total,'total_pages':pages,'tasks':public}

    def state(self):
        with self.lock:
            workers=self._workers()
            scans=[]
            for r in list(self.scans.values())[-8:]:
                scans.append({k:v for k,v in r.items() if k not in ('filters','all_entries','identity','task_id') and k!='entries'})
                scans[-1]['entries']=[_public_entry(e,i) for i,e in enumerate(r.get('entries',[])[:200])]
                scans[-1].update(self._preview_state(r,workers))
                if self.stop.is_set():scans[-1]['can_cancel']=False
            tasks=[]
            with import_ledger.snapshot(self.lib):
                priority=[]
                for name,worker in self.lib.task_threads.items():
                    if (name.startswith('import:') and len(name)==39 and
                        all(c in '0123456789abcdef' for c in name[7:]) and worker.is_alive()):
                        priority.append(name[7:])
                for task in import_ledger.tasks(self.lib,priority=priority):
                    tasks.append(self._public_task(task,import_ledger.summary(self.lib,task['id'])))
            # Database status changes before a cancelled/paused worker exits.
            # Include the registered workers so upgrade checks can wait for it;
            # scan previews have no persistent import_task row at all.
            activity=self._activity(workers)
            return {'available':{'card':{'available':True},'sony':self.sony.available()},'scans':scans,'tasks':tasks,'activity':activity,
                    'destination':self.lib.config['library'],'layout':'date_media'}

    def close(self):
        self.stop.set()
        with self.lock:
            for cancel in self.cancels.values():cancel.set()
            workers=self._workers()
            for sid,record in self.scans.items():
                if not record.get('task_id'):
                    self._revoke_preview(sid,record,'cancelling' if 'import-scan:'+sid in workers else 'cancelled')
