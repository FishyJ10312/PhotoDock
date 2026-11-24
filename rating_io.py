"""Serialize each asset's rating intent with its final XMP rename, not disk reads."""
from contextlib import contextmanager
import threading


@contextmanager
def rating_guard(lib, ids):
    with lib.lock:
        if not hasattr(lib, '_rating_guards'): lib._rating_guards = {}
        locks = [lib._rating_guards.setdefault(aid, threading.RLock()) for aid in sorted(set(ids))]
    acquired=[]
    try:
        for lock in locks: lock.acquire(); acquired.append(lock)
        yield
    finally:
        for lock in reversed(acquired): lock.release()
