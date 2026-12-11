"""On-demand AppKit directory panel in a bounded, cancellable child process.

The child does not load the database or save settings. It uses the bundled
AppKit helper; no compiler or third-party GUI bridge is needed at runtime.
"""
from __future__ import annotations
import json
import subprocess
import sys
import threading
from pathlib import Path


class NativeFolderPicker:
    def __init__(self, library):
        self.lib = library
        self.lock = threading.RLock()
        self.jobs = {}

    def start(self, body):
        target, key = body.get('target'), body.get('id')
        if target not in ('library','nas','relink','source'):
            raise ValueError('文件夹用途无效')
        if not isinstance(key,str) or len(key)!=32 or any(c not in '0123456789abcdef' for c in key):
            raise ValueError('文件夹选择编号无效')
        path = body.get('path') or ''
        if not isinstance(path,str) or len(path)>4096 or '\0' in path or (path and not Path(path).is_absolute()):
            raise ValueError('起始目录无效')
        if sys.platform != 'darwin':
            return {'unsupported':True}
        with self.lock:
            if key in self.jobs:
                job = self.jobs[key]
                if (job['target'],job['path'])!=(target,path):
                    raise ValueError('选择编号已用于其他位置，请重新选择')
                return self.status({'id':key})
            if any(j['status']=='running' for j in self.jobs.values()):
                raise ValueError('系统文件夹窗口已经打开，请先选择或取消')
            if len(self.jobs)>=32:
                del self.jobs[next(iter(self.jobs))]
            self.jobs[key] = {'id':key,'target':target,'path':path,'status':'running','cancelled':False,'process':None}
            try:
                self.lib.start_task(self._run, (key,), 'native-folder:'+key)
            except Exception:
                self.jobs.pop(key,None)
                raise
            return self.status({'id':key})

    def status(self, body):
        with self.lock:
            job = self.jobs.get(body.get('id'))
            if not job:
                raise ValueError('文件夹窗口已结束，请重新选择')
            return {k:v for k,v in job.items() if k in ('id','status','result','error')}

    def cancel(self, body):
        with self.lock:
            job = self.jobs.get(body.get('id'))
            if not job:
                raise ValueError('文件夹窗口已结束')
            if job['status']=='running':
                job['cancelled']=True
                if job['process'] and job['process'].poll() is None:
                    job['process'].terminate()
            return self.status(body)

    def _run(self, key):
        job = self.jobs[key]
        process = None
        try:
            with self.lib.operation('native-folder'):
                with self.lock:
                    if job['cancelled']:
                        job.update(status='cancelled');return
                    backend = Path(__file__).resolve().parent
                    bundled = backend.parent.parent.name == 'Contents' and backend.parent.name == 'Resources'
                    location = backend.parent.parent/'Helpers' if bundled else backend/'native'
                    helper = location/'PhotoDockFolderPicker.app/Contents/MacOS/PhotoDockFolderPicker'
                    if not helper.is_file():
                        raise ValueError('系统选择器组件缺失，请使用完整的 Photo Quay 安装包')
                    process = subprocess.Popen([str(helper),json.dumps({'target':job['target'],'path':job['path']})],
                                               stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                    job['process'] = process
                stdout,_ = process.communicate(timeout=180)
                if job['cancelled']:
                    job.update(status='cancelled');return
                if process.returncode:
                    raise ValueError('系统文件夹窗口未能完成，请重试；现有位置未改变')
                result = json.loads(stdout)
                if result.get('cancelled'):
                    job.update(status='cancelled');return
                path = result.get('path')
                if not isinstance(path,str) or not Path(path).is_absolute() or len(path)>4096 or '\0' in path:
                    raise ValueError('系统返回的文件夹无效，现有位置未改变')
                with self.lib.lock:
                    cfg = dict(self.lib.config)
                if job['target'] in ('library','nas'):
                    checked = self.lib._storage_process({'action':'probe','root':str(self.lib.root),'paths':{job['target']:path}},5)
                    path = checked[job['target']]
                    other = cfg['nas' if job['target']=='library' else 'library']
                    if other:
                        a,b=Path(path),Path(other)
                        if a==b or a in b.parents or b in a.parents:
                            raise ValueError('原片和副本目录不能相同或相互嵌套')
                else:
                    checked = self.lib._storage_process({'action':'browse','root':str(self.lib.root),'target':'relink','path':path},5)
                    path = checked['path']
                with self.lock:
                    job.update(status='cancelled' if job['cancelled'] else 'done',result={'path':path})
        except subprocess.TimeoutExpired:
            if process:
                process.kill();process.communicate()
            job.update(status='error',error='选择窗口已超时，请重新选择；现有位置未改变')
        except Exception as error:
            job.update(status='cancelled' if job['cancelled'] else 'error',error=str(error))
        finally:
            if process and process.poll() is None:
                process.kill();process.communicate()
            with self.lock:
                job['process']=None
