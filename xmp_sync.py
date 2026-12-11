"""Explicit, frozen-selection XMP export with bounded I/O and per-file reports."""
from __future__ import annotations
import json
from contextlib import ExitStack
import os
from pathlib import Path
import re
import secrets
import select
import subprocess
import sys
import tempfile
import threading
import time
from review_workspace import NOTE_FIELDS, valid_id

ACTIVE = ('checking', 'syncing', 'cancelling')


class SyncCancelled(Exception): pass


class XmpSyncService:
    def __init__(self, lib):
        self.lib=lib; self.lock=threading.RLock(); self.tasks={}; self.closed=False
        self.root=lib.root/'xmp-sync'; self.root.mkdir(mode=0o700,exist_ok=True)

    def _get(self, data):
        if not isinstance(data,dict) or set(data)!={'id'} or not isinstance(data['id'],str) or re.fullmatch('[0-9a-f]{32}',data['id']) is None:
            raise ValueError('XMP 任务编号无效')
        tid=data['id']
        if tid not in self.tasks:
            path=self.root/tid/'report.json'
            if not path.is_file(): raise ValueError('同步任务不存在，请重新检查')
            report=json.loads(path.read_text())
            if report['status'] in (*ACTIVE,'ready'): report.update(status='interrupted',message='服务已重启，请重新检查；已写入的旁车和备份保留')
            return report
        return self.tasks[tid]

    def _public(self,t):
        items=[{k:v for k,v in a.items() if k!='plan'} for a in t['items']]
        return dict(id=t['id'],status=t['status'],message=t.get('message',''),items=items,
                    total=len(items),checked=sum(a['action']!='pending' for a in items),
                    syncable=sum(a['action'] in ('create','update','unchanged') for a in items),
                    completed=sum(a['status'] in ('synced','unchanged') for a in items),
                    failed=sum(a['status']=='error' for a in items),skipped=sum(a['status']=='skipped' for a in items))

    def status(self,data):
        with self.lock:
            t=self._get(data)
            return self._public(t) if 'rows' in t else t

    def latest(self,data):
        if data != {}: raise ValueError('读取记录不接受其他参数')
        with self.lock:
            reports=[p for p in self.root.glob('*/report.json') if re.fullmatch('[0-9a-f]{32}',p.parent.name)]
            if not reports: return {'task':None}
            latest=max(reports,key=lambda p:p.stat().st_mtime_ns)
            return {'task':self.status({'id':latest.parent.name})}

    def _save(self,t):
        folder=self.root/t['id']; folder.mkdir(mode=0o700,exist_ok=True)
        target=folder/'report.json'; stage=folder/'report.tmp'
        with stage.open('w') as f:
            os.chmod(stage,0o600); json.dump(self._public(t),f,ensure_ascii=False); f.flush(); os.fsync(f.fileno())
        os.replace(stage,target)

    def plan(self,data):
        if not isinstance(data,dict) or set(data)!={'items'} or not isinstance(data['items'],list) or not 1<=len(data['items'])<=500:
            raise ValueError('请选择1至500个文件')
        items=data['items']
        if any(not isinstance(a,dict) or set(a)!={'id','revision'} or not valid_id(a['id']) or type(a['revision']) is not int or a['revision']<0 for a in items):
            raise ValueError('选片或评级版本无效，请刷新后重试')
        if len({a['id'] for a in items})!=len(items): raise ValueError('选片不能重复')
        rows=[]
        with self.lib.lock:
            for item in items:
                found=self.lib.rows('SELECT assets.*'+NOTE_FIELDS+' FROM assets WHERE id=?',(item['id'],))
                if not found or found[0]['rating_revision']!=item['revision']: raise ValueError('星级已变化，请重新选择并检查')
                rows.append({k:found[0][k] for k in ('id','name','path','bytes','sha','kind','rating','rating_revision')})
        with self.lock:
            if self.closed: raise ValueError('应用正在退出')
            if any(t['status'] in ACTIVE for t in self.tasks.values()): raise ValueError('已有 XMP 任务，请等待完成或取消')
            if len(self.tasks)>=8:
                stale=next(k for k,v in self.tasks.items() if v['status'] not in ACTIVE); self.tasks.pop(stale)
            tid=secrets.token_hex(16)
            t=dict(id=tid,status='checking',rows=rows,items=[dict(id=a['id'],name=a['name'],rating=a['rating'],action='pending',status='pending',message='等待检查') for a in rows],cancel=threading.Event())
            self.tasks[tid]=t
            try:self._save(t)
            except OSError:
                self.tasks.pop(tid,None);raise ValueError('无法保存同步任务，请检查 Photo Quay 资料库磁盘空间') from None
            self.lib.start_task(self._check,(t,),'xmp-check:'+tid)
            return self._public(t)

    def _run(self,t,request,commit_guard=None):
        # A regular input file avoids blocking a writer on a full subprocess pipe.
        with tempfile.TemporaryFile() as payload:
            payload.write(json.dumps(request).encode()); payload.seek(0)
            command=[sys.executable,str(Path(__file__).with_name('xmp_sidecar.py'))]+(['--guarded'] if commit_guard else [])
            p=subprocess.Popen(command,stdin=subprocess.PIPE if commit_guard else payload,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
            guards=ExitStack()
            try:
                if commit_guard:p.stdin.write(json.dumps(request).encode()+b'\n');p.stdin.flush()
                buffer=b''; last=time.monotonic(); result=None
                while True:
                    if t['cancel'].is_set(): raise SyncCancelled()
                    ready,_,_=select.select([p.stdout],[],[],.15)
                    if ready:
                        block=os.read(p.stdout.fileno(),65536)
                        if not block: break
                        buffer+=block; last=time.monotonic()
                        while b'\n' in buffer:
                            line,buffer=buffer.split(b'\n',1); m=json.loads(line)
                            if m['type']=='commit':
                                try:guards.enter_context(commit_guard());permission={'allow':True}
                                except Exception as error:permission={'allow':False,'error':str(error)}
                                p.stdin.write(json.dumps(permission).encode()+b'\n');p.stdin.flush()
                            if m['type']=='committed':guards.close()
                            if m['type']=='error': raise ValueError(m['error'])
                            if m['type']=='result': result=m['result']
                    if time.monotonic()-last>15: raise ValueError('磁盘响应超时；结果未确认，请重新检查，原片不会改写')
                p.wait(timeout=2)
                if p.returncode or result is None: raise ValueError('磁盘读取未完成，请重新检查')
                return result
            finally:
                if p.poll() is None: p.kill()
                p.wait(timeout=3); p.stdout.close(); guards.close()
                if commit_guard:p.stdin.close()

    def _check(self,t):
        try:
            for row,item in zip(t['rows'],t['items']):
                if t['cancel'].is_set(): raise SyncCancelled()
                try:
                    plan=self._run(t,dict(action='inspect',row=row))
                    with self.lock:
                        item.update(action=plan['action'],status='skipped' if plan['action']=='skipped' else 'planned',message=plan.get('message',''),target=plan.get('target',''),previous_rating=plan.get('previous_rating'),plan=plan)
                except SyncCancelled: raise
                except Exception as e:
                    with self.lock: item.update(action='error',status='error',message=str(e))
                with self.lock: self._save(t)
            with self.lock: t['status']='ready'
        except SyncCancelled:
            with self.lock: t.update(status='cancelled',message='已取消检查；没有写入旁车')
        except Exception as error:
            with self.lock:t.update(status='error',message=str(error))
        finally:
            with self.lock:
                try:self._save(t)
                except OSError:t.update(status='error',message='同步报告未能保存，请检查资料库磁盘空间并重新检查')

    def _assert_current(self,row):
        current=self.lib.rows('SELECT assets.*'+NOTE_FIELDS+' FROM assets WHERE id=?',(row['id'],))
        if not current or any(current[0][k]!=row[k] for k in ('path','bytes','sha','kind','rating','rating_revision')):
            raise ValueError('原片关联或 Photo Quay 星级已变化，请重新检查')

    def apply(self,data):
        with self.lock:
            if self.closed:raise ValueError('应用正在退出')
            t=self._get(data)
            if t['status'] in ('syncing','done'): return self._public(t) if 'rows' in t else t
            if t['status']!='ready' or 'rows' not in t: raise ValueError('请重新检查后再同步')
            if any(a['status'] in ACTIVE for a in self.tasks.values()): raise ValueError('已有 XMP 任务正在进行')
            if not any(a['status']=='planned' for a in t['items']): raise ValueError('本批没有可以同步的 RAW')
            t['status']='syncing'
            try:self._save(t)
            except OSError:
                t['status']='ready';raise ValueError('无法保存同步任务，未开始写入 XMP') from None
            self.lib.start_task(self._apply,(t,),'xmp-sync:'+t['id'])
            return self._public(t)

    def _apply(self,t):
        try:
            for row,item in zip(t['rows'],t['items']):
                if t['cancel'].is_set(): raise SyncCancelled()
                if item['status']!='planned': continue
                try:
                    self._assert_current(row)
                    request=dict(action='apply',row=row,plan=item['plan'],nonce=t['id']+'-'+row['id'],backup=str(self.root/t['id']/'backups'/(row['id']+'.xmp')))
                    saved=self._run(t,request)
                    self._assert_current(row)
                    from xmp_backup import invalidate
                    invalidate(self.lib,row['id'])
                    with self.lock: item.update(status=saved['status'],backup=saved.get('backup'),message='星级已写入 XMP' if saved['status']=='synced' else 'XMP 星级已经相同，未重复写入')
                except SyncCancelled: raise
                except Exception as e:
                    with self.lock: item.update(status='error',message=str(e))
                with self.lock: self._save(t)
            with self.lock: t.update(status='done',message='仅已列出的文件完成处理；XMP 写入不代表 Lightroom 已读取')
        except SyncCancelled:
            with self.lock: t.update(status='cancelled',message='已取消后续文件；已完成的 XMP 与原始旁车备份保留，当前文件请重新检查')
        except Exception as error:
            with self.lock:t.update(status='error',message=str(error))
        finally:
            with self.lock:
                try:self._save(t)
                except OSError:t.update(status='error',message='同步报告未能保存；已写入文件和备份保留，请重新检查')

    def cancel(self,data):
        with self.lock:
            t=self._get(data)
            if 'rows' not in t: return t
            if t['status'] in ACTIVE: t['cancel'].set(); t['status']='cancelling'
            elif t['status']=='ready': t.update(status='cancelled',message='已取消，未写入旁车')
            self._save(t); return self._public(t)

    def close(self):
        with self.lock:
            self.closed=True
            for t in self.tasks.values():
                if t['status'] in ACTIVE: t['cancel'].set()
