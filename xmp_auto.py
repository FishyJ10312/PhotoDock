"""Durable rating outbox. Only explicit rating intents enqueue sidecar writes."""
from __future__ import annotations
from contextlib import contextmanager
import json
from pathlib import Path
import secrets
import threading
import time
from rating_io import rating_guard


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS xmp_auto (
      asset_id TEXT PRIMARY KEY, generation INTEGER NOT NULL, rating INTEGER NOT NULL,
      revision INTEGER NOT NULL, status TEXT NOT NULL, source TEXT NOT NULL,
      due REAL NOT NULL, updated REAL NOT NULL, message TEXT NOT NULL DEFAULT '',
      target TEXT NOT NULL DEFAULT '', backup TEXT NOT NULL DEFAULT '',
      saved_revision INTEGER NOT NULL DEFAULT -1)''')


def source_record(lib, aid):
    from review_workspace import asset_info
    info=asset_info(lib,{'id':aid}); asset=lib.asset(aid)
    return dict(asset, rating=info['rating'], rating_revision=info['rating_revision'])


def encoded_source(asset):
    return json.dumps({k:asset[k] for k in ('id','name','path','sha','bytes','kind')},sort_keys=True)


def enqueue(lib, aid, force=False):
    """Called inside the same SQLite transaction as asset_notes; never commits."""
    a=source_record(lib,aid); encoded=encoded_source(a)
    previous=lib.db.execute('SELECT * FROM xmp_auto WHERE asset_id=?',(aid,)).fetchone()
    if previous and previous['revision']==a['rating_revision'] and previous['rating']==a['rating'] and previous['source']==encoded and (previous['status'] in ('pending','writing','unsupported') or previous['status']=='saved' and not force):
        return
    generation=previous['generation']+1 if previous else 1; now=time.time()
    lib.db.execute('''INSERT INTO xmp_auto(asset_id,generation,rating,revision,status,source,due,updated,message)
      VALUES(?,?,?,?,'pending',?,?,?,'') ON CONFLICT(asset_id) DO UPDATE SET
      generation=excluded.generation,rating=excluded.rating,revision=excluded.revision,
      status='pending',source=excluded.source,due=excluded.due,updated=excluded.updated,message='' ''',
      (aid,generation,a['rating'],a['rating_revision'],encoded,now+.2,now))


def notify(lib):
    service=getattr(lib,'xmp_auto',None)
    if service is not None:service.wake()


class AutoXmpService:
    def __init__(self,lib,io=None):
        from xmp_sync import XmpSyncService
        self.lib=lib;self.io=io if io is not None else XmpSyncService(lib)
        self.lock=threading.RLock();self.stop=threading.Event();self.active=False;self.closed=False
        lib.xmp_auto=self
        with lib.lock,lib.db:
            lib.db.execute("UPDATE xmp_auto SET status='pending',generation=generation+1,message='上次保存中断，继续保存最新星级',due=? WHERE status='writing'",(time.time(),))
        self.wake()

    def wake(self):
        with self.lock:
            if self.closed or self.active:return
            if not self.lib.rows("SELECT asset_id FROM xmp_auto WHERE status='pending' LIMIT 1"):return
            self.active=True
            try:self.lib.start_task(self._drain,(), 'xmp-auto:'+secrets.token_hex(8))
            except Exception:
                self.active=False
                self.lib.execute("UPDATE xmp_auto SET status='error',message='自动保存后台未能启动，请重试' WHERE status='pending'")

    def _current(self,item):
        a=source_record(self.lib,item['asset_id'])
        state=self.lib.rows('SELECT generation FROM xmp_auto WHERE asset_id=?',(item['asset_id'],))
        if not state or state[0]['generation']!=item['generation'] or a['rating_revision']!=item['revision'] or a['rating']!=item['rating']:
            raise ValueError('星级已更新，旧版本未写入')
        if encoded_source(a)!=item['source']:raise ValueError('原片关联或内容记录已变化，请重试以保存到当前原片位置')
        return a

    @contextmanager
    def _commit_guard(self,item):
        # Other photos and FTP remain unblocked. Only this asset's final rename
        # serializes with rating changes; hashing/parsing never holds this guard.
        with rating_guard(self.lib,[item['asset_id']]):
            self._current(item)
            yield

    def _drain(self):
        try:
            while not self.stop.is_set():
                with self.lock:
                    rows=self.lib.rows("SELECT * FROM xmp_auto WHERE status='pending' ORDER BY due,asset_id LIMIT 1")
                    if not rows:return
                    item=rows[0]
                if item['due']>time.time():self.stop.wait(min(.25,item['due']-time.time()));continue
                self.lib.execute("UPDATE xmp_auto SET status='writing',updated=? WHERE asset_id=? AND generation=? AND status='pending'",(time.time(),item['asset_id'],item['generation']))
                # A new intent between selection and claim is harmless: _current
                # and the commit guard reject it without writing the older star.
                try:
                    row=self._current(item)
                    backup=self.lib.root/'xmp-auto-backups'/item['asset_id']/(str(item['generation'])+'.xmp')
                    result=self.io._run({'cancel':self.stop},dict(action='auto',row=row,nonce='auto-'+item['asset_id']+'-'+str(item['generation']),backup=str(backup)),commit_guard=lambda:self._commit_guard(item))
                    with rating_guard(self.lib,[item['asset_id']]):
                        self._current(item)
                        unsupported=result['action']=='skipped'
                        self.lib.execute('''UPDATE xmp_auto SET status=?,message=?,target=?,backup=?,saved_revision=?,updated=?
                            WHERE asset_id=? AND generation=?''',
                            ('unsupported' if unsupported else 'saved',result.get('message','XMP 已自动保存'),result.get('target',''),result.get('backup') or '',-1 if unsupported else item['revision'],time.time(),item['asset_id'],item['generation']))
                        if not unsupported:
                            from xmp_backup import invalidate
                            invalidate(self.lib,item['asset_id'])
                except Exception as error:
                    if self.stop.is_set():
                        self.lib.execute("UPDATE xmp_auto SET status='pending',generation=generation+1,due=?,message='保存中断，重启后继续最新星级' WHERE asset_id=? AND generation=?",(time.time(),item['asset_id'],item['generation']))
                        return
                    self.lib.execute("UPDATE xmp_auto SET status='error',message=?,updated=? WHERE asset_id=? AND generation=?",(str(error) or 'XMP 保存失败，请重试',time.time(),item['asset_id'],item['generation']))
        finally:
            with self.lock:self.active=False
            # Close a race with a new rating admitted just as the last worker exits.
            if not self.closed and not self.stop.is_set():self.wake()

    def status(self,data):
        from review_workspace import valid_id
        if not isinstance(data,dict) or set(data)!={'ids'} or not isinstance(data['ids'],list) or len(data['ids'])>500 or any(not valid_id(i) for i in data['ids']):raise ValueError('保存状态的照片编号无效')
        ids=list(dict.fromkeys(data['ids']));rows=[]
        if ids:rows=self.lib.rows('SELECT * FROM xmp_auto WHERE asset_id IN ('+','.join('?' for _ in ids)+')',ids)
        states={a['status']:a['n'] for a in self.lib.rows('SELECT status,count(*) n FROM xmp_auto GROUP BY status')}
        failures=self.lib.rows("SELECT q.asset_id,q.rating,q.revision,q.status,q.message,a.name FROM xmp_auto q LEFT JOIN assets a ON a.id=q.asset_id WHERE q.status='error' ORDER BY q.updated DESC LIMIT 50")
        def public(a):return {k:a[k] for k in ('asset_id','rating','revision','status','message','target','backup','saved_revision','updated')}
        return dict(assets=[public(a) for a in rows],summary=states,failures=failures)

    def retry(self,data):
        from review_workspace import valid_id
        if not isinstance(data,dict) or set(data)!={'ids'} or not isinstance(data['ids'],list) or not 1<=len(data['ids'])<=500 or any(not valid_id(i) for i in data['ids']):raise ValueError('请选择需要重试的文件')
        ids=list(dict.fromkeys(data['ids']))
        with rating_guard(self.lib,ids),self.lib.lock:
            records=[self.lib.db.execute('SELECT * FROM xmp_auto WHERE asset_id=?',(aid,)).fetchone() for aid in ids]
            if any(r is None for r in records):raise ValueError('只能重试已有的自动保存任务，不会加入其他文件')
            with self.lib.db:
                for aid,r in zip(ids,records):
                    if r['status']=='error':enqueue(self.lib,aid)
        self.wake();return self.status({'ids':ids})

    def close(self):
        with self.lock:self.closed=True;self.stop.set()
