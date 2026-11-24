"""Reopen the disposable library with build468 then build469."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import time
from urllib.error import URLError
from urllib.request import urlopen

QA = Path(__file__).resolve().parent
ROOT = QA.parents[1]
ARTIFACTS = ROOT/'dist'


def snapshot(root):
    db_path = root/'data/library.sqlite3'
    assert not db_path.with_name('library.sqlite3-wal').exists()
    with closing(sqlite3.connect(f'{db_path.as_uri()}?mode=ro&immutable=1', uri=True)) as db:
        tables = {
            name: db.execute(f'SELECT * FROM {name} ORDER BY 1').fetchall()
            for name in ('assets', 'asset_notes', 'studio_drafts')
        }
    files = sorted((root/'data/originals').rglob('*.png'))
    return dict(tables=tables, files={str(p): sha256(p.read_bytes()).hexdigest() for p in files},
                settings=sha256((root/'data/settings.json').read_bytes()).hexdigest())


def reopen(app, root, version):
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0))
        port = server.getsockname()[1]
    log = root/('reopen-' + version)
    command = [str(app/'Contents/MacOS/PhotoDock'), '--data-root', str(root/'data'),
               '--log-root', str(log), '--port', str(port), '--no-open', '--no-receive',
               '--exit-after', '5']
    with subprocess.Popen(command) as child:
        started = False
        end = time.monotonic() + 12
        try:
            while time.monotonic() < end and child.poll() is None:
                try:
                    with urlopen(f'http://127.0.0.1:{port}/api/desktop/status', timeout=1) as result:
                        identity = json.load(result)
                    assert identity['version'] == version and not identity['status']['receiver_running']
                    started = True
                    break
                except URLError:
                    time.sleep(.1)
            assert child.wait(timeout=10) == 0
        finally:
            if child.poll() is None:
                child.terminate()
    assert started, log
    assert 'Backend ready' in (log/'desktop.log').read_text()
    return dict(version=version, backend_ready=True, normal_exit=True)


if __name__ == '__main__':
    root = Path((QA/'native-run/scratch-path.txt').read_text().strip())
    assert not (root/'data/library.sqlite3-wal').exists(), 'Wait for the first host to exit normally'
    before = snapshot(root)
    assert len(before['files']) == 5 and len(before['tables']['studio_drafts']) >= 1
    old = ARTIFACTS/'PhotoDock-0.4.61-build468-base-AppleSilicon/PhotoDock.app'
    new = Path('/Volumes/PhotoDock 0.4.62 build469/PhotoDock.app')
    rollback = reopen(old, root, '0.4.61')
    assert snapshot(root) == before
    upgrade = reopen(new, root, '0.4.62')
    assert snapshot(root) == before
    print(json.dumps(dict(rollback=rollback, upgrade=upgrade, settings_unchanged=True,
                          original_sha_matches=5, rating_and_draft_rows_unchanged=True), indent=2))
