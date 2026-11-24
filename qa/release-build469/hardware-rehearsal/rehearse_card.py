"""Exercise the frozen package with an actual read-only mount of generated media."""
import argparse
import base64
from contextlib import contextmanager
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import sqlite3
import subprocess
import tempfile
import threading
import time
from urllib.request import Request, urlopen
from uuid import uuid4

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
VIDEO = ROOT/'qa/v0563-release-opencv/generated-four-frames.mp4'
TODAY = dt.date.today().isoformat()


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def snapshot(directory):
    return {p.relative_to(directory).as_posix(): (p.stat().st_size, digest(p))
            for p in directory.rglob('*') if p.is_file() and not p.is_symlink()}


def command(*args):
    return subprocess.run(args, check=True, capture_output=True, timeout=120).stdout


@contextmanager
def mounted(image):
    info = plistlib.loads(command('/usr/bin/hdiutil', 'attach', '-readonly', '-nobrowse', '-plist', str(image)))
    points = [row['mount-point'] for row in info['system-entities'] if 'mount-point' in row]
    try:
        assert len(points) == 1, points
        yield Path(points[0])
    finally:
        for point in points:
            command('/usr/bin/hdiutil', 'detach', point)


def disk_uuid(path):
    info = plistlib.loads(command('/usr/sbin/diskutil', 'info', '-plist', str(path)))
    assert info['MountPoint'] == str(path) and os.statvfs(path).f_flag & os.ST_RDONLY
    return info['VolumeUUID']


def jpeg(path, index, day):
    exif = Image.Exif()
    if day:
        exif[34665] = {36867: day.replace('-', ':') + ' 12:13:14'}
    pixels = np.random.default_rng(index).integers(0, 256, size=(240, 320, 3), dtype=np.uint8)
    Image.fromarray(pixels).save(path, 'JPEG', quality=91, exif=exif)


def wait(callback, timeout=300):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = callback()
        if result:
            return result
        time.sleep(.18)
    raise TimeoutError('Timed out waiting for import state')


class Api:
    def __init__(self, port):
        self.base = f'http://127.0.0.1:{port}'
        with urlopen(self.base, timeout=5) as stream:
            self.token = re.search(r'<meta name="photodock-token" content="([^"]+)"',
                                   stream.read().decode())[1]

    def __call__(self, path, body=None):
        url = self.base + '/api/' + path
        if body is not None:
            url = Request(url, data=json.dumps(body).encode(),
                          headers={'Content-Type': 'application/json', 'X-PhotoDock-Token': self.token})
        with urlopen(url, timeout=8) as stream:
            return json.load(stream)

    def find(self, group, key, identifier):
        return next(row for row in self('imports/state')[group] if row[key] == identifier)


def measure_rss(pid, stop, samples):
    while not stop.is_set():
        rows = [tuple(map(int, line.split())) for line in
                command('/bin/ps', '-axo', 'pid=,ppid=,rss=').decode().splitlines()]
        owned = {pid}
        while True:
            new = owned | {p for p, parent, _ in rows if parent in owned}
            if new == owned:
                break
            owned = new
        samples.append(sum(rss for p, _, rss in rows if p in owned))
        stop.wait(.5)


def state_when(api, tid, status):
    task = api.find('tasks', 'id', tid)
    if task['status'] == status and not task['worker_active']:
        return task
    if task['status'] == 'paused' and status != 'paused' and not task['worker_active']:
        raise RuntimeError(task['error'])


def backup_image(source, volume, path):
    command('/usr/bin/hdiutil', 'create', '-srcfolder', str(source), '-volname', volume,
            '-fs', 'APFS', '-format', 'UDRO', str(path))


def rehearsal(app, scratch, build, seed):
    backend = app/'Contents/Resources/backend'
    runtime = app/'Contents/Resources/runtime/bin/python3'
    manifest = json.loads((app/'Contents/Resources/build-manifest.json').read_text())
    assert (manifest['version'], manifest['build_number']) == ('0.4.62', str(build))
    data = scratch/'library'
    proc = subprocess.Popen([str(runtime), '-B', str(backend/'app.py'), '--data', str(data),
                             '--port', '0', '--desktop-control'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True, stderr=subprocess.DEVNULL)
    api = None
    stop = threading.Event()
    stats = []
    sampler = threading.Thread(target=measure_rss, args=(proc.pid, stop, stats), daemon=True)
    sampler.start()
    try:
        port = int(re.search(r'127\.0\.0\.1:(\d+)', proc.stdout.readline())[1])
        api = Api(port)
        identity = api('desktop/status')
        assert identity['pid'] == proc.pid and not identity['status']['receiver_running']
        settings = digest(data/'settings.json')
        result = run_batch(api, scratch, data)
        assert digest(data/'settings.json') == settings
        result.update(build=build, dmghash=seed, settings_match=True, rss_samples=len(stats),
                      sampled_tree_peak_mib=round(max(stats)/1024, 2))
        return result
    finally:
        stop.set()
        sampler.join(3)
        if api is not None:
            # Stop only the process and database created by this script.
            if 'result' not in locals():
                for task in api('imports/state')['tasks']:
                    if task['worker_active']:
                        api('imports/control', {'id': task['id'], 'action': 'pause'})
            wait(lambda: not api('desktop/status')['status']['busy'], timeout=20)
            api('desktop/stop', {'expected_instance_id': api('desktop/status')['instance_id']})
        elif proc.poll() is None:
            proc.terminate()
        assert proc.wait(timeout=20) == 0


def run_batch(api, scratch, data):
    card_files = scratch/'card-fixture'
    photos = card_files/'DCIM'/'100QA'
    videos = card_files/'PRIVATE'/'M4ROOT'/'CLIP'
    photos.mkdir(parents=True)
    videos.mkdir(parents=True)
    for index in range(1009):
        jpeg(photos/f'QA{index:04}.JPG', index, TODAY)
    jpeg(photos/'YESTERDAY.JPG', 1011, (dt.date.today()-dt.timedelta(days=1)).isoformat())
    jpeg(photos/'UNKNOWN.JPG', 1012, None)
    (videos/'C0001.MP4').write_bytes(VIDEO.read_bytes())
    (videos/'C0001M01.XML').write_text(
        '<NonRealTimeMeta xmlns="urn:schemas-professionalDisc:nonRealTimeMeta:ver.2.00">'
        '<CreationDate value="' + TODAY + 'T12:13:14+11:00"/></NonRealTimeMeta>')
    volume = 'PhotoDock QA ' + uuid4().hex[:6]
    image, wrong = scratch/'card.dmg', scratch/'different.dmg'
    backup_image(card_files, volume, image)
    wrong_root = scratch/'wrong-card'
    wrong_root.mkdir()
    jpeg(wrong_root/'WRONG.JPG', 1013, TODAY)
    backup_image(wrong_root, volume, wrong)

    started = time.monotonic()
    with mounted(image) as card:
        identity = disk_uuid(card)
        source = snapshot(card)
        scan_start = time.monotonic()
        sid = api('imports/scan', {'backend': 'card', 'source': str(card)})['scan_id']
        scan = wait(lambda: (row if not row['worker_active'] and row['status'] != 'scanning' else None)
                    if (row := api.find('scans', 'scan_id', sid)) else None, timeout=60)
        assert scan['status'] == 'ready', scan['error']
        scan_seconds = time.monotonic() - scan_start
        first = api('imports/entries', {'scan_id': sid, 'page': 0})
        entries = first['entries'][:]
        for page in range(1, first['total_pages']):
            entries.extend(api('imports/entries', {'scan_id': sid, 'page': page})['entries'])
        assert len(entries) == 1010 and len({e['name'] for e in entries}) == 1010, scan['summary']
        assert not any(e['name'] in ('YESTERDAY.JPG', 'UNKNOWN.JPG') for e in entries)
        chosen = {e['name'] for e in entries} - {f'QA{i:04}.JPG' for i in range(0, 1000, 100)}
        assert len(chosen) == 1000 and 'C0001.MP4' in chosen
        bits = bytearray((len(entries) + 7)//8)
        for i, entry in enumerate(entries):
            if entry['name'] in chosen:
                bits[i//8] |= 1 << (i%8)
        tid = api('imports/start', {'scan_id': sid, 'selection': {'mode': 'fixed', 'total': len(entries),
                        'bits': base64.b64encode(bits).decode()}})['id']
        processing_started = time.monotonic()
        first_progress = wait(lambda: (row if 25 <= row['done'] < 1000 and row['status'] == 'running' else None)
                              if (row := api.find('tasks', 'id', tid)) else None, timeout=90)
        first_archived_count = api('state')['counts']['total']
        assert first_progress['done'] <= first_archived_count < 1000
        api('imports/control', {'id': tid, 'action': 'pause'})
        partial = wait(lambda: state_when(api, tid, 'paused'))['done']
        wait(lambda: not api('desktop/status')['status']['busy'], timeout=12)
        archived_before_resume = api('state')['counts']['total']
        before_pause_seconds = time.monotonic() - processing_started
        assert 0 < partial < 1000
        mountpoint = card
        print(f'Scan {len(entries)}, paused after {partial} files', flush=True)

    api('imports/control', {'id': tid, 'action': 'resume'})
    offline = wait(lambda: state_when(api, tid, 'paused'), timeout=15)
    assert '离线' in offline['error']
    assert api('state')['counts']['total'] == archived_before_resume
    with mounted(wrong) as other:
        assert other == mountpoint and disk_uuid(other) != identity
        api('imports/control', {'id': tid, 'action': 'resume'})
        mismatch = wait(lambda: state_when(api, tid, 'paused'), timeout=15)
        assert '身份变化' in mismatch['error']
        assert api('state')['counts']['total'] == archived_before_resume

    with mounted(image) as card:
        assert card == mountpoint and disk_uuid(card) == identity
        resume_start = time.monotonic()
        api('imports/control', {'id': tid, 'action': 'resume'})
        final = wait(lambda: state_when(api, tid, 'done'), timeout=480)
        resume_seconds = time.monotonic() - resume_start
        assert (final['done'], final['duplicates'], final['failed'], final['total']) == (1000, 0, 0, 1000)
        assert snapshot(card) == source

    expected = {Path(rel).name: stamp for rel, stamp in source.items() if Path(rel).name in chosen}
    saved = snapshot(data/'originals')
    assert len(saved) == 1000
    for rel, stamp in saved.items():
        folder = Path(rel).parts
        assert folder[:3] == (TODAY[:4], TODAY, 'Videos' if rel.endswith('.MP4') else 'Photos')
    assert set(expected.values()) == set(saved.values())
    assert not list((data/'inbox').rglob('*.part')) and not list((data/'spool').iterdir())
    with sqlite3.connect(f'{(data/"library.sqlite3").as_uri()}?mode=ro', uri=True) as db:
        assert db.execute('SELECT count(*) FROM import_items WHERE task_id=? AND status="done"', (tid,)).fetchone()[0] == 1000
    return dict(task_id=tid, simulated_card=True, valid_media=1000, videos=1, eligible=len(entries),
                excluded_by_hand=10, excluded_by_date=2, done_before_pause=partial, final_done=1000,
                live_progress_done=first_progress['done'], live_archive_count=first_archived_count,
                offline_paused=True, wrong_volume_uuid_rejected=True,
                original_volume_uuid_accepted=True, source_count=len(source), source_sha_unchanged=True,
                archived_sum_bytes=sum(size for size, _ in saved.values()), archive_sha_size_match=1000,
                duplicates=0, missing=0, extra=0, fragment_files=0,
                scan_seconds=round(scan_seconds, 3), before_pause_seconds=round(before_pause_seconds, 3),
                resume_seconds=round(resume_seconds, 3), whole_seconds=round(time.monotonic()-started, 3))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=int)
    parser.add_argument('sha256')
    args = parser.parse_args()
    dmg = ROOT/'dist'/f'PhotoDock-0.4.62-build{args.build}-base-macOS-arm64.dmg'
    assert digest(dmg) == args.sha256
    with tempfile.TemporaryDirectory(prefix='photodock-card-qa-') as tmp, mounted(dmg) as package:
        verdict = rehearsal(package/'PhotoDock.app', Path(tmp), args.build, args.sha256)
    print(json.dumps(verdict, ensure_ascii=False, indent=2))
