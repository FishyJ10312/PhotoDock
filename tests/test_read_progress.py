"""Actual SHA read telemetry with generated media, never physical devices."""
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from card_import import _read_hash
from core import Library,digest
from import_progress import ShaReadPipe,ShaReadWriter
from import_service import ImportService
from test_import_service import FakeSony,wait_for
from test_import_existing import generated,tree


class Clock:
    def __init__(self):self.now=0
    def __call__(self):return self.now


class ReadPipeTests(unittest.TestCase):
    def setUp(self):
        self.events=[];self.clock=Clock();self.token='a'*32
        self.pipe=ShaReadPipe(self.token,100,self.events.append,self.clock)
    def tearDown(self):self.pipe.close()
    def send(self,stage='source',size=50,total=100,token=None,**extra):
        event=dict(token=token or self.token,stage=stage,bytes_read=size,bytes_total=total,**extra)
        os.write(self.pipe.write_fd,(json.dumps(event)+'\n').encode());self.pipe.drain()

    def test_atomic_stage_switch_monotonic_counts_and_five_hz_dispatch(self):
        self.send();self.assertEqual(self.events[-1],dict(stage='source',bytes_read=50,bytes_total=100))
        self.send('source',100);self.send('archive',0)
        self.assertEqual(len(self.events),1)
        self.clock.now=.2;self.pipe.drain()
        self.assertEqual(self.events[-1],dict(stage='archive',bytes_read=0,bytes_total=100))
        self.clock.now=.4;self.send('source',100);self.assertEqual(len(self.events),2)
        self.send('archive',90);self.assertEqual(self.events[-1]['bytes_read'],90)
        self.clock.now=.6;self.send('archive',10);self.assertEqual(len(self.events),3)

    def test_malformed_stale_boolean_nonfinite_oversized_and_fragmented_frames(self):
        for changed in ({'token':'b'*32},{'size':True},{'size':-1},{'size':101},{'total':99},
                        {'stage':'copying'},{'extra':'not-public'},{'size':float('nan')}):
            self.send(**changed)
        os.write(self.pipe.write_fd,b'x'*700+b'\n'+b'{"token":"'+self.token.encode()+b'","token":"'+self.token.encode()+b'"}\n')
        self.pipe.drain();self.assertEqual(self.events,[])
        valid=(json.dumps(dict(token=self.token,stage='source',bytes_read=20,bytes_total=100))+'\n').encode()
        os.write(self.pipe.write_fd,valid[:30]);self.pipe.drain();self.assertEqual(self.events,[])
        os.write(self.pipe.write_fd,valid[30:]);self.pipe.drain();self.assertEqual(self.events[-1]['bytes_read'],20)
        self.pipe.writer_started();self.pipe.drain();self.assertTrue(self.pipe.eof)

    def test_optional_report_error_and_closed_pipe_do_not_fail_data_path(self):
        self.pipe.report=lambda event:(_ for _ in ()).throw(RuntimeError('generated unavailable UI'))
        self.send();self.assertEqual(self.pipe.latest['bytes_read'],50)
        fd=self.pipe.read_fd;self.pipe.close();self.pipe.close()
        with self.assertRaises(OSError):os.fstat(fd)

    def test_pipe_and_writer_initialization_errors_close_only_owned_descriptors(self):
        fds=[];real_pipe=os.pipe
        def allocated():
            value=real_pipe();fds.extend(value);return value
        with patch('import_progress.os.pipe',allocated),patch('import_progress.os.set_blocking',side_effect=OSError('generated flags failure')):
            with self.assertRaises(OSError):ShaReadPipe(self.token,100,lambda event:None)
        for fd in fds:
            with self.assertRaises(OSError):os.fstat(fd)
        duplicated=[];real_dup=os.dup
        def copy(fd):
            value=real_dup(fd);duplicated.append(value);return value
        with patch('import_progress.os.dup',copy),patch('import_progress.os.set_blocking',side_effect=OSError('generated writer failure')):
            with self.assertRaises(OSError):ShaReadWriter(self.pipe.write_fd,self.token)
        for fd in duplicated:
            with self.assertRaises(OSError):os.fstat(fd)
        os.fstat(self.pipe.write_fd)

    def test_worker_writer_coalesces_real_samples_and_does_not_block_full_pipe(self):
        writer=ShaReadWriter(self.pipe.write_fd,self.token)
        try:
            self.pipe.writer_started()
            observed=[]
            self.pipe.report=lambda event:observed.append((time.monotonic(),event))
            self.pipe.clock=time.monotonic
            for size in range(101):writer('source',size,100)
            deadline=time.monotonic()+.5
            while time.monotonic()<deadline:self.pipe.drain();time.sleep(.01)
            writer('archive',0,100)
            time.sleep(.22);self.pipe.drain()
            writer('archive',100,100)
            time.sleep(.22);self.pipe.drain()
            self.assertEqual(observed[-1][1]['bytes_read'],100)
            self.assertEqual(observed[-1][1]['stage'],'archive')
            self.assertTrue(all(b[0]-a[0]>=.19 for a,b in zip(observed,observed[1:])))
            # No parent is consuming now. Single pending memory and NB writes
            # mean a million-byte media reader never waits on the UI pipe.
            started=time.monotonic()
            for _ in range(10000):writer('archive',100,100)
            self.assertLess(time.monotonic()-started,1)
        finally:writer.close()
        self.assertFalse(writer.thread.is_alive())
        with self.assertRaises(OSError):os.fstat(writer.fd)

    def test_hash_callback_matches_actual_reads_and_observer_error_is_optional(self):
        body=b'generated-read-oracle'*100000;events=[]
        sha,size=_read_hash(io.BytesIO(body),progress=lambda stage,size,total:events.append((stage,size,total)),stage='source',total=len(body))
        self.assertEqual((sha,size),(hashlib.sha256(body).hexdigest(),len(body)))
        self.assertEqual(events[0],('source',0,len(body)));self.assertEqual(events[-1],('source',len(body),len(body)))
        self.assertEqual([event[1] for event in events],[0,1024*1024,2*1024*1024,len(body)])
        def broken(*args):raise OSError('generated unavailable telemetry')
        self.assertEqual(_read_hash(io.BytesIO(body),progress=broken,stage='archive',total=len(body)),(sha,size))


class ReadProgressIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve()
        self.source=self.root/'card';self.body=generated(self.source/'VIDEO.MP4',16*1024*1024)
        self.before=tree(self.source);self.lib=Library(self.root/'data')
        self.settings=digest(self.lib.config_path);self.service=ImportService(self.lib,FakeSony())
        self.eof=self.root/'generated-archive-eof';self.release=self.root/'generated-release'
        self.script=self.root/'generated-slow-worker.py'
        self.script.write_text('''import json,sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import card_import
real=card_import._read_hash
class Slow:
 def __init__(self,stream):self.stream=stream
 def read(self,size):
  block=self.stream.read(size)
  if block:time.sleep(.04)
  return block
def slow(stream,*args,**kwargs):
 result=real(Slow(stream),*args,**kwargs)
 stage=kwargs.get('stage') or (args[2] if len(args)>2 else None)
 if stage=='archive':
  Path(sys.argv[2]).write_text('actual archive SHA read reached EOF')
  while not Path(sys.argv[3]).exists():time.sleep(.02)
 return result
card_import._read_hash=slow
print(json.dumps(card_import.worker(json.loads(sys.stdin.read()))))
''')
        self.first=self.import_once()
    def tearDown(self):
        self.service.close();self.release.touch();self.lib.close()
        self.assertEqual(tree(self.source),self.before);self.assertEqual(digest(self.lib.config_path),self.settings)
        self.temp.cleanup()
    def state(self,tid):return next(t for t in self.service.state()['tasks'] if t['id']==tid)
    def scan(self):
        sid=self.service.scan({'backend':'card','source':str(self.source),'scope':'all'})['scan_id']
        wait_for(lambda:self.service.scans[sid]['status']=='ready' and self.service.state()['activity']['scans']==0)
        return sid
    def import_once(self):
        tid=self.service.start({'scan_id':self.scan()})['id']
        wait_for(lambda:self.state(tid)['status']=='done' and not self.state(tid)['worker_active'])
        return tid
    def popen(self,args,**kwargs):
        return self.real_popen([sys.executable,'-B',str(self.script),str(Path(__file__).resolve().parents[1]),str(self.eof),str(self.release)],**kwargs)
    def test_actual_source_archive_eof_waits_for_proof_without_copy_or_completion(self):
        seen=[];observe=self.service._observe_read
        def recorded(tid,token,sample,cancel=None):
            observe(tid,token,sample,cancel);seen.append(dict(sample))
        self.real_popen=subprocess.Popen
        sid=self.scan()
        with patch('import_service.subprocess.Popen',self.popen),patch.object(self.service,'_observe_read',recorded):
            tid=self.service.start({'scan_id':sid})['id']
            wait_for(self.eof.is_file)
            wait_for(lambda:self.state(tid)['current_file']['read_progress']==1)
            state=self.state(tid);current=state['current_file']
            self.assertEqual(current['check_stage'],'archive')
            self.assertEqual(current['read_measurement'],'archive_sha_read_bytes')
            self.assertEqual((current['read_bytes'],current['read_total']),(len(self.body),len(self.body)))
            self.assertIsNone(current['progress']);self.assertIsNone(current['bytes_done']);self.assertIsNone(current['speed_bps'])
            self.assertEqual((state['done'],state['duplicates'],state['bytes_done'],state['progress']),(0,0,0,0))
            self.assertTrue(state['worker_active']);self.assertEqual(self.service.state()['activity']['tasks'],1)
            self.assertEqual(list((self.lib.root/'inbox').iterdir()),[])
            self.assertEqual(len(self.lib.rows('SELECT * FROM receipts')),1)
            self.assertTrue(any(e['stage']=='source' and 0<e['bytes_read']<len(self.body) for e in seen))
            self.assertTrue(any(e['stage']=='archive' and 0<e['bytes_read']<len(self.body) for e in seen))
            self.release.touch();wait_for(lambda:not self.state(tid)['worker_active'])
        self.assertEqual(self.state(tid)['duplicates'],1);self.assertIsNone(self.state(tid)['current_file'])
        self.assertEqual(len(self.lib.rows('SELECT * FROM receipts')),1)
    def test_pause_cancels_real_worker_and_revokes_actual_captured_callback(self):
        captured=[];context=self.service._read_context
        # Capture the driver's real bound callback rather than synthesizing
        # _observe_read with a hand-written token.
        original=self.service.card_runner
        def runner(action,payload,cancel=None,timeout=300):
            if action=='verify_readonly':captured.append(self.service.read_local.context['report'])
            return original(action,payload,cancel,timeout)
        self.service.card_runner=runner;self.real_popen=subprocess.Popen;sid=self.scan()
        with patch('import_service.subprocess.Popen',self.popen):
            tid=self.service.start({'scan_id':sid})['id']
            wait_for(lambda:self.state(tid)['current_file'] and self.state(tid)['current_file']['read_bytes'] not in (None,0))
            self.service.control({'id':tid,'action':'pause'})
            wait_for(lambda:not self.state(tid)['worker_active'])
        self.assertEqual(self.state(tid)['status'],'paused');self.assertEqual(self.state(tid)['duplicates'],0)
        self.assertEqual(self.service.state()['activity']['tasks'],0)
        token=self.service._phase(tid,'checking_existing',dict(name='NEXT.MP4',kind='video',bytes=len(self.body)))
        captured[0](dict(stage='archive',bytes_read=len(self.body),bytes_total=len(self.body)))
        self.assertIsNone(self.state(tid)['current_file']['read_bytes'])
        self.service._phase(tid,'copying',dict(name='NEXT.MP4',kind='video',bytes=len(self.body)))
        self.service._observe_read(tid,token,dict(stage='source',bytes_read=1,bytes_total=len(self.body)))
        self.assertIsNone(self.state(tid)['current_file']['read_bytes'])
        self.service.progress.pop(tid,None)


if __name__=='__main__':unittest.main()
