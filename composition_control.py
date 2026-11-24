"""Per-job cooperative stop requests and a non-cancellable publication boundary."""
import re
import threading


class CompositionCancelled(Exception):
    pass


class CompositionControl:
    def __init__(self):
        self.lock=threading.RLock()
        self.jobs={}

    def admit(self,jid):
        with self.lock:
            self.jobs[jid]={'stop':threading.Event(),'phase':'queued'}

    def _check(self,jid):
        job=self.jobs[jid]
        if job['stop'].is_set():
            raise CompositionCancelled()
        return job

    def started(self,jid,persist):
        with self.lock:
            job=self._check(jid)
            persist()
            job['phase']='preparing'

    def checkpoint(self,jid,phase=None):
        with self.lock:
            job=self._check(jid)
            if phase is not None:job['phase']=phase

    def begin_save(self,jid):
        with self.lock:
            self._check(jid)['phase']='saving'

    def request_stop(self,jid,status,persist):
        if not isinstance(jid,str) or re.fullmatch(r'[0-9a-f]{32}',jid) is None:
            raise ValueError('处理任务编号无效')
        with self.lock:
            current=status()
            if current is None:raise ValueError('处理任务不存在，请刷新处理记录')
            answer={'id':jid,'accepted':current=='cancelled','status':current}
            if current not in ('queued','running','cancelling'):return answer
            job=self.jobs.get(jid)
            if job is None:
                return dict(answer,reason='此任务没有活动的处理线程，请刷新状态')
            if job['phase']=='saving':
                return dict(answer,reason='已进入最终保存，完成后可查看成片')
            if not job['stop'].is_set():
                # Persist first while the same lock blocks the next checkpoint.
                persist()
                job['stop'].set()
            job['phase']='cancelling'
            return {'id':jid,'accepted':True,'status':'cancelling'}

    def retire(self,jid):
        with self.lock:self.jobs.pop(jid,None)

    def snapshot(self):
        with self.lock:
            return {jid:{'phase':job['phase'],'can_cancel':job['phase'] not in ('saving','cancelling')}
                    for jid,job in self.jobs.items()}
