"""Generated helper adversarial IPC tests; no SDK, camera, media or server."""
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Library
from import_service import ImportService
import import_service
from import_progress import READ_FRAME_LIMIT


def wait_for(predicate,seconds=4):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        value=predicate()
        if value:return value
        time.sleep(.01)
    raise AssertionError('Generated helper did not reach expected state')


def exists(pid):
    try:os.kill(pid,0)
    except ProcessLookupError:return False
    status=Path(f'/proc/{pid}/stat')
    try:
        if status.is_file() and status.read_text().rsplit(')',1)[1].split()[0]=='Z':return False
    except (OSError,IndexError):pass
    return True


def fd_count():return len(os.listdir('/dev/fd' if sys.platform=='darwin' else '/proc/self/fd'))


class NoSony:
    def available(self):return {'available':False,'fixture':True}


@unittest.skipUnless(hasattr(os,'fork'),'Private process-group tests require POSIX')
class ReadProgressProcessBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory(prefix='photodock-generated-read-ipc-')
        self.root=Path(self.temporary.name).resolve()
        self.lib=Library(self.root/'isolated-app')
        self.service=ImportService(self.lib,sony=NoSony())
        self.helper=self.root/'generated-helper.py'
        self.processes=[]
        self.real_popen=subprocess.Popen
        self.real_killpg=os.killpg
        self.child=None
        self.cancel=threading.Event()
        self.tid=uuid.uuid4().hex
        self.token=self.service._phase(self.tid,'checking_existing',{'name':'GENERATED.MP4','kind':'video','bytes':16})

    def tearDown(self):
        self.cancel.set()
        for process in self.processes:
            try:self.real_killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            try:process.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                for stream in (process.stdin,process.stdout,process.stderr):
                    if stream is not None:stream.close()
        if self.child is not None:
            try:os.kill(self.child,signal.SIGKILL)
            except ProcessLookupError:pass
        self.service.close()
        self.assertTrue(self.lib.close(timeout=5)['closed'])
        self.temporary.cleanup()

    def launch(self,args,*positional,**options):
        args=list(args);args[1]=str(self.helper)
        process=self.real_popen(args,*positional,**options)
        self.processes.append(process)
        return process

    def call(self):
        with self.service._read_context(self.tid,self.token,16,self.cancel):
            return self.service._card_process('verify_asset',{'asset':{'fixture':True}},self.cancel,timeout=5)

    def held_progress_fd(self,reply):
        marker=self.root/'generated-child.pid'
        self.helper.write_text(
            'import json,os,sys,time\nfrom pathlib import Path\n'
            'request=json.loads(sys.stdin.read())\n'
            "assert request['_read_progress_fd']>=3\n"
            'child=os.fork()\n'
            'if child==0:\n'
            '    devnull=os.open(os.devnull,os.O_RDWR)\n'
            '    for target in (0,1,2):os.dup2(devnull,target)\n'
            '    if devnull>2:os.close(devnull)\n'
            '    time.sleep(30)\n'
            '    os._exit(0)\n'
            'Path('+repr(str(marker))+').write_text(str(child))\n'
            'print('+repr(reply)+',flush=True)\n'
            'os._exit(0)\n')
        before=fd_count()
        with patch.object(import_service.subprocess,'Popen',side_effect=self.launch):
            if reply=='not a JSON response':
                with self.assertRaises(ValueError):self.call()
            else:self.assertEqual(self.call(),{'fixture':True})
        self.assertTrue(marker.exists())
        self.child=int(marker.read_text())
        self.assertIsNotNone(self.processes[0].poll())
        # stdout/stderr are fully closed, so communicate already returned.
        # Only the optional progress pipe remains inherited by this child.
        wait_for(lambda:not exists(self.child),seconds=2)
        self.assertLessEqual(fd_count(),before)

    def test_complete_response_cleans_child_holding_only_progress_pipe(self):
        self.held_progress_fd(json.dumps({'fixture':True}))

    def test_invalid_complete_response_cleans_child_holding_only_progress_pipe(self):
        self.held_progress_fd('not a JSON response')

    def test_complete_normal_reply_with_real_progress_eof_does_not_signal_group(self):
        self.helper.write_text(
            'import json,os,sys\nrequest=json.loads(sys.stdin.read())\n'
            "fd=request['_read_progress_fd']\n"
            "event={'token':request['_read_progress_token'],'stage':'archive','bytes_read':16,'bytes_total':16}\n"
            "os.write(fd,(json.dumps(event)+'\\n').encode())\nos.close(fd)\n"
            "print(json.dumps({'fixture':True}),flush=True)\n")
        before=fd_count()
        with patch.object(import_service.subprocess,'Popen',side_effect=self.launch),patch.object(import_service.os,'killpg',side_effect=AssertionError('Normal private IPC EOF must not signal')) as kill:
            self.assertEqual(self.call(),{'fixture':True})
        kill.assert_not_called()
        self.assertLessEqual(fd_count(),before)

    def test_continuous_valid_frame_flood_cannot_starve_cancel_or_grow_buffer(self):
        marker=self.root/'generated-flood.started'
        self.helper.write_text(
            'import json,os,sys,time\nfrom pathlib import Path\n'
            'request=json.loads(sys.stdin.read())\n'
            "fd=request['_read_progress_fd']\n"
            "frame=(json.dumps({'token':request['_read_progress_token'],'stage':'source','bytes_read':1,'bytes_total':16})+'\\n').encode()\n"
            'Path('+repr(str(marker))+').write_text(str(os.getpid()))\n'
            'while True:\n'
            '    try:os.write(fd,frame*256)\n'
            '    except BlockingIOError:time.sleep(.001)\n')
        result={};pipes=[];callbacks=[]
        original_pipe=import_service.ShaReadPipe
        original_observe=self.service._observe_read
        def pipe(*args,**kwargs):
            value=original_pipe(*args,**kwargs);pipes.append(value);return value
        def observe(*args,**kwargs):
            callbacks.append(time.monotonic());return original_observe(*args,**kwargs)
        def invoke():
            try:self.call()
            except BaseException as error:result['error']=error
        caller=threading.Thread(target=invoke,name='generated-flood-caller',daemon=True)
        before=fd_count();started=time.monotonic()
        try:
            with patch.object(import_service.subprocess,'Popen',side_effect=self.launch),patch.object(import_service,'ShaReadPipe',side_effect=pipe),patch.object(self.service,'_observe_read',side_effect=observe):
                caller.start();wait_for(marker.exists)
                time.sleep(.45)
                requested=time.monotonic();self.cancel.set();caller.join(3)
                self.assertFalse(caller.is_alive())
                self.assertLess(time.monotonic()-requested,1.5)
                self.assertIsInstance(result.get('error'),InterruptedError)
                self.assertTrue(pipes)
                self.assertLessEqual(len(pipes[0].buffer),READ_FRAME_LIMIT)
                self.assertLessEqual(pipes[0].received,1024*1024+8192)
                self.assertLessEqual(len(callbacks),math.ceil((time.monotonic()-started)*5)+3)
                self.assertTrue(all(p.poll() is not None for p in self.processes))
                self.assertLessEqual(fd_count(),before)
        finally:
            self.cancel.set();caller.join(3)

    def test_observer_does_not_take_controller_lock_in_reverse_order(self):
        entered,finished=threading.Event(),threading.Event()
        def report():
            entered.set()
            try:self.service._observe_read(self.tid,self.token,{'stage':'source','bytes_read':1,'bytes_total':16},self.cancel)
            finally:finished.set()
        caller=threading.Thread(target=report,name='generated-observer-lock-caller',daemon=True)
        try:
            with self.service.lock:
                caller.start();self.assertTrue(entered.wait(1))
                observer_finished=finished.wait(.5)
                progress_available=self.service.progress_lock.acquire(timeout=.2)
                if progress_available:self.service.progress_lock.release()
                self.assertTrue(observer_finished,'Observer waited for controller while holding or approaching progress lock')
                self.assertTrue(progress_available,'Observer held progress lock while controller was owned')
            self.assertEqual(self.service._progress_state(self.tid)['current_file']['read_bytes'],1)
        finally:caller.join(3)


if __name__=='__main__':unittest.main()
