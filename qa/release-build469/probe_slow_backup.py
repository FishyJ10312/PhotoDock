"""Local release audit. Run with the PhotoDock Python; all media are generated."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from core import Library


def paced_worker(progress):
    import backup

    def copy_with_pacing(source, target, length):
        started = time.monotonic()
        with progress.open('w', buffering=1) as report:
            while block := source.read(length):
                target.write(block)
                target.flush()
                report.write(f'{time.monotonic() - started:.4f} {target.tell()}\n')
                time.sleep(1)

    # Only the transfer rate of the copy child is controlled.
    backup.shutil.copyfileobj = copy_with_pacing
    backup.main()


def audit():
    with tempfile.TemporaryDirectory(prefix='photodock-release-audit-') as scratch:
        root = Path(scratch)
        lib = Library(root / 'isolated-library')
        try:
            lib.stop.set()
            lib.backup_wake.set()
            lib.thread.join()
            lib.backup_thread.join()
            target = root / 'local-target'
            target.mkdir()
            lib.settings({'nas': str(target)})
            source = lib.root / 'inbox' / 'GENERATED.MP4'
            # Media payload is synthetic; this checks byte copying, not decoding.
            fixture = bytes(range(256)) * 4096
            with source.open('wb') as f:
                for _ in range(20):
                    f.write(fixture)
            size = source.stat().st_size
            expected = hashlib.sha256(fixture * 20).hexdigest()
            receipt = lib.enqueue(source, source.name, 'release-audit')
            lib._ingest(receipt)
            progress = root / 'progress.txt'
            real_copy = lib._copy_process

            def paced_command(command, request, timeout, lease):
                worker = [sys.executable, str(Path(__file__).resolve()), '--paced-worker', str(progress)]
                return real_copy(worker, request, timeout, lease)

            start = time.monotonic()
            with patch.object(lib, '_copy_process', side_effect=paced_command):
                lib.backup_pending()
            seconds = time.monotonic() - start
            asset, = lib.rows('SELECT * FROM assets')
            ticks = [line.split() for line in progress.read_text().splitlines()]
            source_ok = hashlib.sha256(Path(asset['path']).read_bytes()).hexdigest() == expected
            visible = [p for p in target.rglob('*') if p.is_file() and not p.name.startswith('.')]
            lib.backup_pending()
            retry, = lib.rows('SELECT * FROM assets')
            checked = (retry['backup'] == 'done' and
                       hashlib.sha256(Path(retry['backup_path']).read_bytes()).hexdigest() == expected)
            return dict(input_bytes=size, timeout_s=lib.backup_timeout,
                        paced_attempt_seconds=round(seconds, 2),
                        progress_writes=len(ticks), last_progress_seconds=float(ticks[-1][0]),
                        last_progress_bytes=int(ticks[-1][1]), paced_status=asset['backup'],
                        message=asset['error'], published_copies_at_timeout=len(visible),
                        local_original_sha256_matches=source_ok, final_copy_verified=checked)
        finally:
            lib.close()


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--paced-worker':
        paced_worker(Path(sys.argv[2]))
    else:
        print(json.dumps(audit(), ensure_ascii=False, indent=2))
