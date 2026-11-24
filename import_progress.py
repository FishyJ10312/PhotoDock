"""Observe owned copy writes and carry actual SHA-read counts over private IPC.

This is a UI measurement, never evidence of transfer integrity or completion.
The observers never read or write media; the private pipe carries counters only.
Camera SDK file sizes are deliberately not measured: preallocation is unverified.
"""
import os
import json
import math
import stat
import threading
import time

READ_STAGES=('source','archive')
READ_FRAME_LIMIT=512


def _read_event(value,token,total=None):
    if not isinstance(value,dict) or set(value)!={'token','stage','bytes_read','bytes_total'}:return None
    if value['token']!=token or value['stage'] not in READ_STAGES:return None
    size,limit=value['bytes_read'],value['bytes_total']
    if type(size) is not int or type(limit) is not int or not 0<=size<=limit or limit<1:return None
    if total is not None and limit!=total:return None
    return {key:value[key] for key in ('stage','bytes_read','bytes_total')}


class ShaReadWriter:
    """A single coalesced snapshot; slow/full telemetry never blocks SHA reads."""
    def __init__(self,fd,token,interval=.2):
        if type(fd) is not int or fd<3 or not stat.S_ISFIFO(os.fstat(fd).st_mode):raise ValueError('Invalid progress pipe')
        if not isinstance(token,str) or len(token)!=32 or any(c not in '0123456789abcdef' for c in token):raise ValueError('Invalid progress token')
        if type(interval) not in (int,float) or not math.isfinite(interval) or interval<=0:raise ValueError('Invalid progress interval')
        self.fd=os.dup(fd)
        try:os.set_blocking(self.fd,False)
        except Exception:os.close(self.fd);raise
        self.token=token;self.interval=max(.2,interval)
        self.condition=threading.Condition();self.pending=None;self.stopped=False
        self.thread=threading.Thread(target=self._run,name='sha-read-pipe',daemon=True)
        try:self.thread.start()
        except Exception:os.close(self.fd);raise

    def __call__(self,stage,size,total):
        event={'token':self.token,'stage':stage,'bytes_read':size,'bytes_total':total}
        if _read_event(event,self.token) is None:return
        with self.condition:
            if not self.stopped:self.pending=event;self.condition.notify()

    def _run(self):
        next_write=0
        try:
            while True:
                with self.condition:
                    while not self.stopped:
                        delay=next_write-time.monotonic()
                        if self.pending is not None and delay<=0:break
                        self.condition.wait(max(0,delay) if self.pending is not None else None)
                    if self.stopped:return
                    event=self.pending;self.pending=None
                body=(json.dumps(event,separators=(',',':'))+'\n').encode()
                next_write=time.monotonic()+self.interval
                if len(body)>READ_FRAME_LIMIT:continue
                try:os.write(self.fd,body)
                except (BlockingIOError,BrokenPipeError):pass
                except OSError:return
        finally:os.close(self.fd)

    def close(self):
        with self.condition:self.stopped=True;self.condition.notify_all()
        self.thread.join(1)


class ShaReadPipe:
    """Bounded, optional IPC. Events cannot prove content matches or completion."""
    def __init__(self,token,total,report,clock=time.monotonic):
        self.read_fd,self.write_fd=os.pipe()
        try:os.set_blocking(self.read_fd,False);os.set_blocking(self.write_fd,False)
        except Exception:os.close(self.read_fd);os.close(self.write_fd);raise
        self.token=token;self.total=total;self.report=report;self.clock=clock
        self.buffer=b'';self.discard=False;self.received=0;self.frames=0;self.disabled=False
        self.latest=None;self.pending=None;self.last_report=None
        self.eof=False

    def writer_started(self):
        if self.write_fd is not None:os.close(self.write_fd);self.write_fd=None

    def _accept(self,line):
        self.frames+=1
        if self.frames>10000:self.disabled=True;return
        if not line or len(line)>READ_FRAME_LIMIT:return
        try:
            def pairs(items):
                result={}
                for key,value in items:
                    if key in result:raise ValueError('Repeated progress field')
                    result[key]=value
                return result
            def invalid(value):raise ValueError('Invalid progress number')
            value=json.loads(line,object_pairs_hook=pairs,parse_constant=invalid)
        except (ValueError,UnicodeError):return
        event=_read_event(value,self.token,self.total)
        if event is None:return
        if self.latest is not None:
            if self.latest['stage']=='archive' and event['stage']=='source':return
            if self.latest['stage']==event['stage'] and event['bytes_read']<self.latest['bytes_read']:return
        self.latest=event;self.pending=event

    def drain(self):
        if self.read_fd is None or self.disabled:return
        # One bounded read lets the caller re-check cancellation and timeout,
        # even if a faulty child continuously floods this optional channel.
        parts=[];remaining=8192
        while remaining>0:
            try:part=os.read(self.read_fd,min(4096,remaining))
            except (BlockingIOError,OSError):break
            if not part:self.eof=True;break
            parts.append(part);remaining-=len(part)
        data=b''.join(parts)
        self.received+=len(data)
        if self.received>1024*1024:self.disabled=True;return
        for byte in data:
            if byte==10:
                if not self.discard:self._accept(self.buffer)
                self.buffer=b'';self.discard=False
                if self.disabled:return
            elif not self.discard:
                if len(self.buffer)>=READ_FRAME_LIMIT:self.buffer=b'';self.discard=True
                else:self.buffer+=bytes((byte,))
        now=self.clock()
        if self.pending is not None and (self.last_report is None or now-self.last_report>=.2):
            event=self.pending;self.pending=None;self.last_report=now
            try:self.report(dict(event))
            except Exception:pass

    def close(self):
        for field in ('read_fd','write_fd'):
            fd=getattr(self,field)
            if fd is not None:os.close(fd);setattr(self,field,None)


class TransferMeter:
    def __init__(self, folder_fd, total, report, interval=.2, clock=time.monotonic):
        if type(total) is not int or total<1:
            raise ValueError('Invalid local-copy size')
        self.fd=os.dup(folder_fd)
        self.total=total;self.report=report;self.interval=interval;self.clock=clock
        self.stop=threading.Event();self.thread=None;self.identity=None
        self.previous_bytes=None;self.previous_time=None;self.invalid=False
        self.closed=False

    def _emit(self, result):
        if not self.stop.is_set():
            try:self.report(result)
            except Exception:pass  # Optional UI observation cannot fail a copy.
        return result

    def sample(self):
        unknown={'bytes_done':None,'progress':None,'speed_bps':None}
        if self.closed or self.invalid or self.stop.is_set():return self._emit(unknown)
        fd=None
        try:
            info=os.stat('owned.part',dir_fd=self.fd,follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode):
                self.invalid=True;return self._emit(unknown)
            fd=os.open('owned.part',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=self.fd)
            opened=os.fstat(fd)
            identity=(opened.st_dev,opened.st_ino)
            if not stat.S_ISREG(opened.st_mode) or identity!=(info.st_dev,info.st_ino):
                self.invalid=True;return self._emit(unknown)
            if self.identity is not None and self.identity!=identity:
                self.invalid=True;return self._emit(unknown)
            size=opened.st_size
            if size>self.total or (self.previous_bytes is not None and size<self.previous_bytes):
                self.invalid=True;return self._emit(unknown)
            self.identity=identity
            now=self.clock();speed=None
            if self.previous_time is not None and now>self.previous_time and size>self.previous_bytes:
                speed=(size-self.previous_bytes)/(now-self.previous_time)
            self.previous_time=now;self.previous_bytes=size
            return self._emit({'bytes_done':size,'progress':size/self.total,'speed_bps':speed})
        except FileNotFoundError:
            if self.identity is not None:self.invalid=True
            return self._emit(unknown)
        except OSError:
            return self._emit(unknown)
        finally:
            if fd is not None:os.close(fd)

    def _run(self):
        try:
            while not self.stop.is_set():
                self.sample()
                self.stop.wait(self.interval)
        finally:
            os.close(self.fd);self.closed=True

    def start(self, lib, name):
        if self.thread is not None or self.closed:raise ValueError('Meter already started')
        try:self.thread=lib.start_task(self._run,(),name)
        except Exception:
            os.close(self.fd);self.closed=True;raise
        return self

    def close(self):
        self.stop.set()
        if self.thread is not None:
            self.thread.join(1)
            # If a filesystem call is slow, _run retains its own descriptor and
            # closes it on exit. Never close a descriptor beneath its observer.
        elif not self.closed:
            os.close(self.fd);self.closed=True
