"""Version-preserving XMP second copies and bounded, recorded status.

The local companion is authoritative for this one-way backup. An existing
different NAS companion is never replaced; the latest local bytes are retained
in a content-addressed history directory instead.
"""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
import uuid

from card_import import _pinned_file, _read_hash, stat_identity
from xmp_sidecar import MAX_XMP, RAW_EXTENSIONS, read_sidecar, sync_directory

HISTORY = '.photodock-xmp-versions'
BATCH = 10
RAW_RECHECK_SECONDS = 86400
SUPPORTED_SQL = 'lower(substr(a.path,-4)) IN ('+','.join("'"+ext+"'" for ext in sorted(RAW_EXTENSIONS))+')'


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS xmp_backups (
      asset_id TEXT PRIMARY KEY, generation INTEGER NOT NULL DEFAULT 0,
      raw_path TEXT NOT NULL DEFAULT '', raw_backup_path TEXT NOT NULL DEFAULT '',
      nas_key TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending',
      source_sha TEXT NOT NULL DEFAULT '', snapshot_path TEXT NOT NULL DEFAULT '',
      adjacent_path TEXT NOT NULL DEFAULT '', message TEXT NOT NULL DEFAULT '',
      checked_at REAL NOT NULL DEFAULT 0, raw_verified_at REAL NOT NULL DEFAULT 0,
      raw_proof TEXT NOT NULL DEFAULT '{}')''')


def _key(config):
    return json.dumps([config.get('nas'),config.get('nas_identity')],sort_keys=True)


def supported(asset):
    return asset['kind']=='raw' and Path(asset['path']).suffix.lower() in RAW_EXTENSIONS


def invalidate(lib, aid):
    """A durably committed local edit invalidates earlier backup evidence."""
    with lib.lock:
        if lib.closed or not lib.config.get('nas'): return
        lib.execute('''INSERT INTO xmp_backups(asset_id) VALUES(?)
            ON CONFLICT(asset_id) DO UPDATE SET generation=generation+1,status='pending',checked_at=0''',(aid,))
    lib.backup_wake.set()


def reset(lib):
    lib.db.execute("UPDATE xmp_backups SET generation=generation+1,status='pending',checked_at=0")


def status(lib, asset):
    with lib.lock:
        if not supported(asset): return {'status':'unsupported'}
        if not lib.config.get('nas'): return {'status':'disabled'}
        rows=lib.rows('SELECT * FROM xmp_backups WHERE asset_id=?',(asset['id'],))
        row=rows[0] if rows else {}
        if (row.get('raw_path')!=asset['path']
                or row.get('raw_backup_path')!=asset['backup_path']
                or row.get('nas_key')!=_key(lib.config) or row.get('status')=='pending'
                or (asset['backup']!='done' and row.get('status')!='error')):
            return {'status':'pending'}
        result={k:row[k] for k in ('status','source_sha','snapshot_path','adjacent_path','message',
                                  'checked_at','raw_verified_at')}
        result['checked_label']=time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(row['checked_at']))
        return result


def summary(lib):
    """Only database records; never probe disks from HTTP."""
    with lib.lock:
        if not lib.config.get('nas'):return {}
        rows=lib.rows("""SELECT CASE WHEN x.nas_key=? AND x.raw_path=a.path
            AND x.raw_backup_path=a.backup_path THEN x.status ELSE 'pending' END AS status,
            count(*) AS n FROM assets a LEFT JOIN xmp_backups x ON x.asset_id=a.id
            WHERE a.kind='raw' AND a.backup='done' AND """+SUPPORTED_SQL+" GROUP BY 1",(_key(lib.config),))
        return {r['status']:r['n'] for r in rows}


def _publish(src_dir, src, dst_dir, dst):
    if sys.platform=='darwin':
        import ctypes
        rename=ctypes.CDLL(None,use_errno=True).renameatx_np
        rename.argtypes=(ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint)
        rename.restype=ctypes.c_int
        if rename(src_dir,os.fsencode(src),dst_dir,os.fsencode(dst),0x4):
            error=ctypes.get_errno()
            raise OSError(error,os.strerror(error),dst)
    else:
        os.link(src,dst,src_dir_fd=src_dir,dst_dir_fd=dst_dir,follow_symlinks=False)
        os.unlink(src,dir_fd=src_dir)


def _directory(path, proof):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    st=os.fstat(fd)
    if [st.st_dev,st.st_ino]!=proof['directories'][-1]:
        os.close(fd)
        raise ValueError('RAW 所在目录已变化，未写入 XMP 副本')
    return fd


def _read_snapshot(directory,name,tick=None):
    try: fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
    except FileNotFoundError: return None
    with os.fdopen(fd,'rb') as incoming:
        before=os.fstat(incoming.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or before.st_size>MAX_XMP:
            raise ValueError('XMP 历史版本为链接或非有效普通文件，未覆盖')
        data=bytearray()
        while block:=incoming.read(min(1024*1024,MAX_XMP+1-len(data))):
            data.extend(block)
            if tick is not None:tick()
            if len(data)>MAX_XMP:raise ValueError('XMP 历史版本超过16MB')
        after=os.stat(name,dir_fd=directory,follow_symlinks=False)
        if len(data)!=before.st_size or stat_identity(before)!=stat_identity(after) or stat_identity(before)!=stat_identity(os.fstat(incoming.fileno())):
            raise ValueError('XMP 历史版本读取时变化，未覆盖')
        return bytes(data)


def copy_companion(request):
    # Reuse the existing leased backup attempt for each temporary file.
    from backup import archive_folder, attempt_path, verify_target, mark_owned, report_progress
    request['_temp_created']=False
    source=Path(request['source'])
    target_raw=Path(request['raw_backup_path'])
    folder=archive_folder(request)
    if source.suffix.lower() not in RAW_EXTENSIONS:
        return {'status':'unsupported'}
    if not source.is_absolute() or not target_raw.is_absolute() or target_raw.parent!=folder:
        raise ValueError('原片副本位置与当前 NAS 归档不一致')
    if source.suffix.lower()!=target_raw.suffix.lower():
        raise ValueError('原片副本类型不一致，未备份 XMP')
    tick=lambda:report_progress(request.get('progress_fd'))
    with _pinned_file(source) as (raw,raw_info,raw_current,source_proof):
        if raw_info.st_size!=request['bytes']:raise ValueError('本机 RAW 大小变化，未备份 XMP')
        local_dir=_directory(source.parent,source_proof)
        try:
            body,local_file=read_sidecar(local_dir,source.name,tick)
            if body is None:
                raw_current()
                return {'status':'absent','message':'本机上次检查未发现 XMP；既有历史不会删除。'}
            if not body:raise ValueError('本机 XMP 为空，未备份')
            sha=hashlib.sha256(body).hexdigest()
            verify_target(request)
            with _pinned_file(target_raw) as (remote,remote_info,remote_current,remote_proof):
                if remote_info.st_size!=request['bytes']:
                    request['_raw_invalid']=True
                    raise ValueError('NAS RAW 大小与归档不符')
                proof={'source':stat_identity(raw_info),'target':stat_identity(remote_info),'sha':request['sha']}
                prior=request.get('prior') or {}
                verified=prior.get('raw_verified_at',0)
                if (prior.get('source_sha')!=sha or prior.get('raw_proof')!=proof
                        or not isinstance(verified,(int,float)) or not 0<=time.time()-verified<RAW_RECHECK_SECONDS):
                    for label,stream in (('本机',raw),('NAS',remote)):
                        actual,length=_read_hash(stream,progress=lambda *args:tick())
                        if actual!=request['sha'] or length!=request['bytes']:
                            if label=='NAS':request['_raw_invalid']=True
                            raise ValueError(label+' RAW 完整 SHA-256 校验失败，未备份 XMP')
                    verified=time.time()
                remote_dir=_directory(folder,remote_proof)
                versions=None
                try:
                    def current():
                        raw_current();remote_current();verify_target(request)
                        now,now_file=read_sidecar(local_dir,source.name,tick)
                        if now!=body or now_file!=local_file:
                            raise ValueError('本机 XMP 在备份期间变化，保留旧版本并重试')
                        tick()

                    def put(destination,name):
                        temporary=attempt_path(request).name
                        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=remote_dir)
                        ident=os.fstat(fd)
                        request['_temp_created']=True
                        try:
                            with os.fdopen(fd,'wb') as out:
                                mark_owned(request,folder/temporary,{'device':ident.st_dev,'inode':ident.st_ino})
                                for offset in range(0,len(body),1024*1024):
                                    out.write(body[offset:offset+1024*1024]);tick()
                                out.flush();os.fsync(out.fileno())
                            if _read_snapshot(remote_dir,temporary,tick)!=body:
                                raise ValueError('XMP 临时副本校验失败')
                            current()
                            if destination==versions:
                                v=os.stat(HISTORY,dir_fd=remote_dir,follow_symlinks=False)
                                opened=os.fstat(versions)
                                if not stat.S_ISDIR(v.st_mode) or (v.st_dev,v.st_ino)!=(opened.st_dev,opened.st_ino):
                                    raise ValueError('XMP 版本目录已变化')
                            try:_publish(remote_dir,temporary,destination,name)
                            except FileExistsError:pass
                            sync_directory(destination)
                            sync_directory(remote_dir)
                        finally:
                            try:
                                st=os.stat(temporary,dir_fd=remote_dir,follow_symlinks=False)
                                if (st.st_dev,st.st_ino)==(ident.st_dev,ident.st_ino):
                                    os.unlink(temporary,dir_fd=remote_dir)
                            except FileNotFoundError:pass

                    current()
                    # Check adjacent namespace before creating anything, so a
                    # link or ambiguous pair is never treated as valid.
                    adjacent,adjacent_info=read_sidecar(remote_dir,target_raw.name,tick)
                    try:os.mkdir(HISTORY,0o700,dir_fd=remote_dir)
                    except FileExistsError:pass
                    versions=os.open(HISTORY,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=remote_dir)
                    version_name=request['id']+'-'+sha+'.xmp'
                    existing=_read_snapshot(versions,version_name,tick)
                    if existing is None:put(versions,version_name)
                    if _read_snapshot(versions,version_name,tick)!=body:
                        raise ValueError('NAS XMP 历史版本内容冲突，未覆盖')
                    # Every revision has a durable history copy. The adjacent
                    # file is only created when absent, never replaced.
                    if adjacent is None:
                        current()
                        adjacent,adjacent_info=read_sidecar(remote_dir,target_raw.name,tick)
                        if adjacent is None:put(remote_dir,adjacent_info['name'])
                    adjacent,adjacent_info=read_sidecar(remote_dir,target_raw.name,tick)
                    if adjacent is None:raise ValueError('NAS XMP 相邻副本未建立，历史版本保留待重试')
                    current()
                    v=os.stat(HISTORY,dir_fd=remote_dir,follow_symlinks=False)
                    opened=os.fstat(versions)
                    if (v.st_dev,v.st_ino)!=(opened.st_dev,opened.st_ino) or _read_snapshot(versions,version_name,tick)!=body:
                        raise ValueError('NAS XMP 历史版本校验期间变化')
                    adjacent,adjacent_info=read_sidecar(remote_dir,target_raw.name,tick)
                    if adjacent is None:raise ValueError('NAS 相邻 XMP 在核对期间移除，历史版本保留')
                    current()
                    return dict(status='done' if adjacent==body else 'versioned',source_sha=sha,
                                snapshot_path=str(folder/HISTORY/version_name),adjacent_path=str(folder/adjacent_info['name']),
                                raw_proof=proof,raw_verified_at=verified,
                                message='' if adjacent==body else 'NAS 同名 XMP 内容不同，已保留；本机最新版本另存历史目录。')
                finally:
                    if versions is not None:os.close(versions)
                    os.close(remote_dir)
        finally:os.close(local_dir)


def cycle(lib):
    """Round-robin bounded I/O, separate from RAW completion and HTTP reads."""
    with lib.lock:
        nas=lib.config.get('nas');identity=lib.config.get('nas_identity');key=_key(lib.config)
    if not nas or lib.closing:return
    assets=lib.rows("""SELECT a.* FROM assets a LEFT JOIN xmp_backups x ON x.asset_id=a.id
        WHERE a.kind='raw' AND a.backup='done' AND """+SUPPORTED_SQL+"""
        ORDER BY CASE WHEN x.nas_key=? AND x.raw_path=a.path AND x.raw_backup_path=a.backup_path
            THEN x.checked_at ELSE 0 END, a.rowid LIMIT ?""",(key,BATCH))
    for asset in assets:
        if lib.closing:break
        if not supported(asset):continue
        with lib.lock:
            if _key(lib.config)!=key:break
            lib.execute('INSERT OR IGNORE INTO xmp_backups(asset_id) VALUES(?)',(asset['id'],))
            old=lib.rows('SELECT * FROM xmp_backups WHERE asset_id=?',(asset['id'],))[0]
        prior={}
        if old['nas_key']==key and old['raw_path']==asset['path'] and old['raw_backup_path']==asset['backup_path']:
            try:prior=dict(source_sha=old['source_sha'],raw_verified_at=old['raw_verified_at'],raw_proof=json.loads(old['raw_proof']))
            except (ValueError,TypeError):pass
        request=dict(action='copy',artifact='xmp',schema='photodock-backup-attempt-v1',
                     attempt=uuid.uuid4().hex,nas=nas,identity=identity,source=asset['path'],
                     sha=asset['sha'],bytes=asset['bytes'],raw_backup_path=asset['backup_path'],
                     day=(asset['captured'] or asset['created'])[:10],id=asset['id'],
                     temp_identity=None,media_group=asset['archive_group'],prior=prior)
        try:
            result=lib._backup_attempt(request)
            if result.get('status') not in ('done','versioned','absent','unsupported'):
                raise ValueError('NAS XMP 返回无效验收结果')
        except Exception as error:
            result=dict(status='error',message='NAS XMP 副本超时，保留文件待重试' if isinstance(error,subprocess.TimeoutExpired) else str(error),
                        raw_invalid=getattr(error,'result',{}).get('raw_invalid') is True)
        with lib.lock:
            if _key(lib.config)!=key:break
            now=lib.rows('SELECT path,backup_path,backup,sha FROM assets WHERE id=?',(asset['id'],))
            if not now or any(now[0][k]!=asset[k] for k in ('path','backup_path','backup','sha')):continue
            generation=lib.rows('SELECT generation FROM xmp_backups WHERE asset_id=?',(asset['id'],))
            if not generation or generation[0]['generation']!=old['generation']:continue
            lib.execute('''UPDATE xmp_backups SET raw_path=?,raw_backup_path=?,nas_key=?,status=?,
                source_sha=?,snapshot_path=?,adjacent_path=?,message=?,checked_at=?,raw_verified_at=?,raw_proof=?
                WHERE asset_id=? AND generation=?''',
                (asset['path'],asset['backup_path'],key,result['status'],result.get('source_sha',''),
                 result.get('snapshot_path',''),result.get('adjacent_path',''),result.get('message',''),
                 time.time(),result.get('raw_verified_at',0),json.dumps(result.get('raw_proof',{})),
                 asset['id'],old['generation']))
            if result.get('raw_invalid'):
                lib.execute("UPDATE assets SET backup='error',error=? WHERE id=?",(result['message'],asset['id']))
            if result['status'] in ('error','versioned') and (old['status']!=result['status'] or old['message']!=result.get('message','')):
                lib.event('NAS XMP：'+result.get('message',''),'warning')
