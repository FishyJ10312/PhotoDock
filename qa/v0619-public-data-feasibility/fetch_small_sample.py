"""Bounded, official public benchmark sample; no full ZIP, models or private media."""
from pathlib import Path
import collections
import datetime
import hashlib
import io
import json
import re
import time
import urllib.request
import zipfile

Q = Path(__file__).resolve().parent
PROTOCOL = Q / 'protocol-before-source-images.json'
RULE = json.loads(PROTOCOL.read_text())
URL = 'https://changedetection.net/static/dataset/shadow/busStation.zip'
START = time.monotonic()
DEST = Q / 'sample'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save_json(path, value):
    assert not path.exists(), f'First evidence must not be overwritten: {path}'
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


class LimitedZip(io.RawIOBase):
    """HTTP byte ranges with byte/time caps; reject full-body fallback."""
    block_size = 262144

    def __init__(self):
        self.position = 0
        self.transferred = 0
        self.records = []
        self.cache = collections.OrderedDict()
        self.size = None
        self.etag = None
        self.fetch(0, 0)

    def fetch(self, first, last):
        length = last - first + 1
        assert self.transferred + length <= RULE['media_network_budget_bytes'], 'Network byte cap'
        remaining = RULE['max_wall_seconds_download'] - (time.monotonic() - START)
        assert remaining > 0, 'Download wall-time cap'
        req = urllib.request.Request(URL, headers={
            'Range': f'bytes={first}-{last}', 'Accept-Encoding': 'identity',
            'User-Agent': 'PhotoDock-local-benchmark/QA0619'})
        with urllib.request.urlopen(req, timeout=min(20, remaining)) as r:
            assert r.status == 206, 'Range unavailable; do not download full archive'
            match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', r.headers.get('Content-Range', ''))
            assert match and (int(match[1]), int(match[2])) == (first, last)
            total = int(match[3])
            if self.size is None:
                self.size = total
                self.etag = r.headers.get('ETag')
            assert self.size == total and self.etag == r.headers.get('ETag'), 'Archive changed'
            if r.headers.get('Content-Length') is not None:
                assert int(r.headers['Content-Length']) == length
            data = r.read(length + 1)
            assert len(data) == length, 'Range truncated or oversized'
            self.records.append({'first': first, 'last': last, 'bytes': length,
                                 'url': r.geturl(), 'ETag': self.etag,
                                 'last_modified': r.headers.get('Last-Modified')})
        self.transferred += len(data)
        return data

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        target = offset if whence == 0 else self.position + offset if whence == 1 else self.size + offset
        assert 0 <= target <= self.size
        self.position = target
        return target

    def read(self, size=-1):
        size = self.size - self.position if size < 0 else min(size, self.size - self.position)
        assert size <= 2 * 1024**2, 'Oversized ZIP metadata/entry read'
        pieces, remaining = [], size
        while remaining:
            block_start = self.position // self.block_size * self.block_size
            if block_start not in self.cache:
                self.cache[block_start] = self.fetch(block_start, min(self.size, block_start + self.block_size) - 1)
                while len(self.cache) > 32:
                    self.cache.popitem(last=False)
            block = self.cache.pop(block_start)
            self.cache[block_start] = block
            offset = self.position - block_start
            take = min(remaining, len(block) - offset)
            assert take > 0
            pieces.append(block[offset:offset + take])
            self.position += take
            remaining -= take
        return b''.join(pieces)


def snapshot_pages():
    folder = Q / 'primary-sources'
    folder.mkdir(exist_ok=False)
    records = []
    for name, url in [('cdnet-home.html', 'https://changedetection.net/'),
                      ('cdnet-dataset2014.html', 'https://changedetection.net/dataset2014/')]:
        with urllib.request.urlopen(url, timeout=20) as r:
            data = r.read(512 * 1024 + 1)
            assert len(data) <= 512 * 1024
            record = {'url': url, 'final_url': r.geturl(), 'bytes': len(data), 'SHA256': sha(data),
                      'path': str((folder / name).relative_to(Q))}
        (folder / name).write_bytes(data)
        records.append(record)
    home = (folder / 'cdnet-home.html').read_text(errors='replace')
    page = (folder / 'cdnet-dataset2014.html').read_text(errors='replace')
    assert 'academia and industry' in home and 'test their change' in home
    assert 'busStation.zip' in page
    save_json(folder / 'source-records.json', {
        'observed_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'records': records,
        'scope': 'Official invitation covers local academic/industry benchmarking intent; broad dataset licensing and redistribution rights not established',
        'new_terms_accepted_authentication_upload_training_or_redistribution': False})


def main():
    assert not DEST.exists()
    snapshot_pages()
    DEST.mkdir()
    remote = LimitedZip()
    members = []
    try:
        with zipfile.ZipFile(remote) as archive:
            infos = archive.infolist()
            metadata = [i for i in infos if i.filename == 'busStation/temporalROI.txt']
            assert len(metadata) == 1
            text = archive.read(metadata[0]).decode('ascii')
            first, last = map(int, text.split())
            (DEST / 'temporalROI.txt').write_text(text)
            groups = {'development': [first + v for v in RULE['development_frame_offsets_from_temporal_roi_start']],
                      'evaluation-only': [first + v for v in RULE['evaluation_only_frame_offsets_from_temporal_roi_start']]}
            assert max(v for values in groups.values() for v in values) <= last, 'Frozen span unavailable; stop'
            entries = []
            for role, frames in groups.items():
                for index, number in enumerate(frames):
                    for kind, prefix, ext in [('input', 'in', '.jpg'), ('groundtruth', 'gt', '.png')]:
                        name = f'busStation/{kind}/{prefix}{number:06d}{ext}'
                        info = archive.getinfo(name)
                        assert 0 < info.file_size <= 2 * 1024**2
                        entries.append({'role': role, 'index': index, 'frame': number, 'kind': kind,
                                        'entry': name, 'uncompressed_bytes': info.file_size,
                                        'compressed_bytes': info.compress_size, 'CRC32': f'{info.CRC:08x}'})
            save_json(DEST / 'metadata-before-images.json', {
                'archive_url': URL, 'archive_bytes': remote.size, 'archive_ETag': remote.etag,
                'temporal_roi': [first, last], 'all_archive_members': len(infos),
                'protocol_SHA256': sha(PROTOCOL.read_bytes()), 'downloader_SHA256': sha(Path(__file__).read_bytes()),
                'media_members_not_read_yet': True, 'selected_entries': entries,
                'network_bytes_so_far': remote.transferred})
            for entry in entries:
                data = archive.read(entry['entry'])
                assert len(data) == entry['uncompressed_bytes']
                ext = '.jpg' if entry['kind'] == 'input' else '.png'
                target = DEST / entry['role'] / entry['kind'] / f"{entry['index']:02d}{ext}"
                target.parent.mkdir(parents=True, exist_ok=True)
                assert not target.exists()
                target.write_bytes(data)
                members.append({**entry, 'path': str(target.relative_to(Q)), 'SHA256': sha(data)})
                print(entry['role'], entry['frame'], entry['kind'], len(data), flush=True)
        save_json(DEST / 'download-manifest.json', {
            'official_page': 'https://changedetection.net/dataset2014/', 'archive_url': URL,
            'archive_bytes': remote.size, 'transferred_bytes': remote.transferred,
            'requests': remote.records, 'elapsed_seconds': time.monotonic() - START,
            'protocol_SHA256': sha(PROTOCOL.read_bytes()), 'downloader_SHA256': sha(Path(__file__).read_bytes()),
            'records': members, 'pairs': len(members) // 2,
            'full_archive_downloaded': False, 'pixels_decoded': False,
            'no_originals_or_runtime_or_old_evidence_or_training_or_publishing_changes': True})
        print('COMPLETE', remote.transferred, 'bytes /', len(members) // 2, 'pairs', flush=True)
    except Exception as exc:
        save_json(DEST / 'first-download-failure.json', {
            'type': type(exc).__name__, 'message': str(exc), 'transferred_bytes': remote.transferred,
            'requests': remote.records, 'saved_members': members, 'elapsed_seconds': time.monotonic() - START,
            'no_full_archive_fallback_or_reselected_frames': True})
        raise


if __name__ == '__main__':
    main()
