"""Delete only registered, closed FTP fragments with a verified archive replacement.

No recursive discovery/deletion. Unknown legacy files are deliberately retained.
The receiver never reuses a physical STOR path. All operations fail closed.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import threading


def identity(s):
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_nlink]


def stream_hash(f):
    f.seek(0)
    h = hashlib.sha256()
    for block in iter(lambda: f.read(1024 * 1024), b''):
        h.update(block)
    return h.hexdigest()


def retry_name(fragment_name, archived_name):
    old, new = Path(fragment_name), Path(archived_name)
    # Sony uses numeric suffixes; Canon also documents _a1 after a failed retry.
    # A single ASCII letter plus digits is intentionally narrower than arbitrary
    # suffix stripping. Names only narrow candidates;
    # they never replace the full hash and exact prefix checks below.
    return (old.suffix.lower() == new.suffix.lower()
            and (old.stem == new.stem or re.fullmatch(re.escape(old.stem) + r'_(?:[0-9]+|[a-zA-Z][0-9]+)', new.stem)))


class FragmentCleaner:
    def __init__(self, library):
        self.lib = library
        self.lock = threading.RLock()
        self.active = set()
        library.execute('''CREATE TABLE IF NOT EXISTS fragments (
            path TEXT PRIMARY KEY, name TEXT NOT NULL, identity TEXT NOT NULL,
            sha TEXT NOT NULL, bytes INTEGER NOT NULL, status TEXT DEFAULT 'pending',
            archive_id TEXT DEFAULT '', cleaned_at TEXT DEFAULT '')''')

    def relative(self, path):
        # Do not resolve symlinks: the descriptor walk below explicitly refuses them.
        rel = Path(path).relative_to(self.lib.root / 'inbox')
        parts = rel.parts
        if (len(parts) != 3 or not re.fullmatch(r'[0-9a-f]{32}', parts[0])
                or not re.fullmatch(r'transfer-[0-9a-f]{32}', parts[1])
                or parts[2] in ('', '.', '..')):
            raise ValueError('Not an isolated FTP transfer path')
        return rel

    @contextmanager
    def open_fragment(self, rel):
        parts = rel.parts
        fds = []
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        try:
            fds.append(os.open(self.lib.root / 'inbox', flags))
            for part in parts[:-1]:
                fds.append(os.open(part, flags, dir_fd=fds[-1]))
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fds[-1])
            with os.fdopen(fd, 'rb') as f:
                s = os.fstat(f.fileno())
                if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
                    raise ValueError('Fragment must be a regular, unshared file')
                yield f, fds[-1]
        finally:
            for fd in reversed(fds):
                os.close(fd)

    def begin(self, path):
        with self.lock:
            self.active.add(str(self.relative(path)))

    def finish(self, path, incomplete=False):
        with self.lock:
            self.active.discard(str(self.relative(path)))
            if incomplete:
                self.register_closed(path)

    def register_closed(self, path):
        """Only called for the receiver's closed/incomplete callback or audited migration."""
        rel = self.relative(path)
        with self.lock:
            if str(rel) in self.active:
                raise ValueError('Upload still active')
            with self.open_fragment(rel) as (f, _):
                before = identity(os.fstat(f.fileno()))
                # A closed STOR can have received no bytes before interruption.
                # Register its exact identity too; never sweep arbitrary empty
                # files. Cleanup still requires an unchanged, unshared file and
                # exactly one fully verified archive, protecting all asset paths.
                sha = stream_hash(f)
                if before != identity(os.fstat(f.fileno())):
                    raise ValueError('Fragment changed while registering')
            # Never refresh an old registration to a replaced file's identity.
            self.lib.execute('''INSERT OR IGNORE INTO fragments(path,name,identity,sha,bytes)
                                VALUES(?,?,?,?,?)''',
                             (str(rel), rel.name, json.dumps(before), sha, before[2]))

    def cleanup(self):
        cleaned = []
        with self.lock:
            for row in self.lib.rows("SELECT * FROM fragments WHERE status='pending'"):
                if row['path'] in self.active:
                    continue
                try:
                    result = self._clean_one(row)
                    if result:
                        cleaned.append(result)
                except (OSError, ValueError, KeyError, TypeError):
                    # Retain on missing/offline/replaced/unsafe files; retry later.
                    continue
        return cleaned

    def _clean_one(self, row):
        path = self.lib.root / 'inbox' / row['path']
        rel = self.relative(path)
        expected = json.loads(row['identity'])
        # Check ALL asset paths: never remove a file referenced as an original.
        assets = self.lib.rows('SELECT id,name,path,sha,bytes FROM assets')
        if any(Path(a['path']).resolve() == path.resolve() for a in assets):
            return
        candidates = [a for a in assets if retry_name(row['name'], a['name']) and a['bytes'] > row['bytes']]
        if not candidates:
            return
        with self.open_fragment(rel) as (fragment, parent_fd):
            if identity(os.fstat(fragment.fileno())) != expected or stream_hash(fragment) != row['sha']:
                return
            matched = []
            for asset in candidates:
                source = Path(asset['path'])
                # No pending/spool/inbox object can be used as the full archive.
                if any(self.lib.root / p in source.resolve().parents for p in ('inbox', 'spool')):
                    continue
                fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, 'rb') as original:
                    s = os.fstat(original.fileno())
                    stamp = identity(s)
                    if not stat.S_ISREG(s.st_mode) or s.st_size != asset['bytes'] or (s.st_dev, s.st_ino) == tuple(expected[:2]):
                        continue
                    if stream_hash(original) != asset['sha']:
                        continue
                    original.seek(0); fragment.seek(0)
                    equal = True
                    for block in iter(lambda: fragment.read(1024 * 1024), b''):
                        if block != original.read(len(block)):
                            equal = False
                            break
                    if equal and stamp == identity(os.fstat(original.fileno())):
                        matched.append((asset, stamp))
            # Prefix shared by multiple same-name originals is ambiguous.
            if len(matched) != 1:
                return
            asset, stamp = matched[0]
            if identity(os.stat(asset['path'], follow_symlinks=False)) != stamp:
                return
            if identity(os.fstat(fragment.fileno())) != expected:
                return
            if identity(os.stat(rel.name, dir_fd=parent_fd, follow_symlinks=False)) != expected:
                return
            # A durable intent is written BEFORE removal. DB failure leaves bytes intact.
            self.lib.execute("UPDATE fragments SET archive_id=? WHERE path=?", (asset['id'], str(rel)))
            if identity(os.stat(asset['path'], follow_symlinks=False)) != stamp:
                return
            if identity(os.stat(rel.name, dir_fd=parent_fd, follow_symlinks=False)) != expected:
                return
            os.unlink(rel.name, dir_fd=parent_fd)
            self.lib.execute("UPDATE fragments SET status='cleaned',cleaned_at=datetime('now') WHERE path=?", (str(rel),))
            self.lib.event('已安全清理断传片段：' + row['name'] + '（' + str(row['bytes']) + ' 字节，完整原片已校验）')
            return {'name': row['name'], 'bytes': row['bytes'], 'archive_id': asset['id']}
