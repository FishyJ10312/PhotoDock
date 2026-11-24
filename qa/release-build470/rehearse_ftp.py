"""Mixed-media transfer and explicit socket interruption using the bundled receiver."""
import datetime as dt
import ftplib
import hashlib
import io
import json
from pathlib import Path
import socket
import struct
import sys
import tempfile
import time

from PIL import Image

APP = Path(sys.argv[1]).resolve()
BACKEND = APP/'Contents/Resources/backend'
assert Path(sys.executable).resolve().is_relative_to(APP)
sys.path.insert(0, str(BACKEND))
from core import Library, digest
from receiver import Receiver


def encoded(kind, date=None):
    image = Image.new('RGB', (580, 400), 'red' if kind == 'JPEG' else 'blue')
    metadata = Image.Exif()
    if date:
        metadata[34665] = {36867: date.replace('-', ':') + ' 14:15:00'}
    stream = io.BytesIO()
    image.save(stream, kind, exif=metadata.tobytes())
    return stream.getvalue()


def read_until(callback, duration=10):
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        if (result := callback()):
            return result
        time.sleep(.05)
    raise TimeoutError('FTP rehearsal did not reach the expected state')


def connect(receiver, library):
    client = ftplib.FTP()
    client.connect('127.0.0.1', receiver.server.socket.getsockname()[1], timeout=5)
    client.login(library.config['username'], library.config['password'])
    client.voidcmd('TYPE I')
    return client


def run():
    fixture_mp4 = Path(__file__).resolve().parents[1]/'v0563-release-opencv/generated-four-frames.mp4'
    day = dt.date.today().isoformat()
    previous = (dt.date.today()-dt.timedelta(days=1)).isoformat()
    batch = {
        'QA-JPEG.JPG': encoded('JPEG', previous),
        'QA-RAW.ARW': encoded('TIFF', previous),
        'QA-VIDEO.MP4': fixture_mp4.read_bytes(),
    }
    with tempfile.TemporaryDirectory(prefix='photodock-loopback-470-') as directory:
        library = Library(Path(directory)/'data')
        library.settings({'archive_layout': 'date_media'})
        library.config.update(passive_start=0, passive_end=0)
        receiver = Receiver(library)
        try:
            receiver.start('127.0.0.1', 0)
            with connect(receiver, library) as client:
                channel = client.transfercmd('STOR QA-RAW.ARW')
                channel.sendall(batch['QA-RAW.ARW'][:262144])
                read_until(lambda: any(p.stat().st_size >= 196608
                                       for p in (library.root/'inbox').rglob('QA-RAW.ARW')))
                channel.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                channel.close()
                try:
                    client.voidresp()
                except ftplib.error_temp as error:
                    code = str(error)[:3]
                    assert code == '426'
                else:
                    raise AssertionError('Interrupted data connection was marked complete')
            assert library.rows('SELECT count(*) n FROM receipts')[0]['n'] == 0
            assert library.rows('SELECT count(*) n FROM assets')[0]['n'] == 0
            unrelated = library.root/'inbox'/'unrelated-part.bin'
            unrelated.write_bytes(b'fixture that was never owned by the receiver')
            with connect(receiver, library) as client:
                for filename, data in batch.items():
                    assert client.storbinary('STOR ' + filename, io.BytesIO(data)).startswith('226')
                assert client.storbinary('STOR QA-RAW.ARW', io.BytesIO(batch['QA-RAW.ARW'])).startswith('226')
            library.pending.join()
            assets = library.rows('SELECT name,path,sha,bytes FROM assets')
            assert len(assets) == 3 and {r['name'] for r in assets} == set(batch)
            for row in assets:
                name, destination = row['name'], Path(row['path'])
                is_video = name.endswith('.MP4')
                expected_date = day if is_video else previous
                assert tuple(destination.parts[-4:-1]) == (expected_date[:4], expected_date,
                                                           'Videos' if is_video else 'Photos')
                assert destination.stat().st_size == row['bytes'] == len(batch[name])
                assert digest(destination) == row['sha'] == hashlib.sha256(batch[name]).hexdigest()
            receipts = sorted(r['status'] for r in library.rows('SELECT status FROM receipts'))
            assert receipts == ['done', 'done', 'done', 'duplicate']
            read_until(lambda: library.rows("SELECT count(*) n FROM fragments WHERE status='cleaned'")[0]['n'] == 1)
            assert not list((library.root/'inbox').rglob('QA-RAW.ARW'))
            assert unrelated.read_bytes() == b'fixture that was never owned by the receiver'
            assert all(digest(Path(row['path'])) == row['sha'] for row in assets)
        finally:
            receiver.stop()
            assert library.close()['closed']
    print(json.dumps(dict(transport='loopback FTP', interrupted_stor_reply=code,
                          interrupted_commits=0, archived_matches=3, deduplicated_receipts=1,
                          owned_fragment_removed=True, unrelated_file_preserved=True,
                          previous_capture_date_for_images=True, receipt_date_fallback_for_video=True,
                          raw_fixture='generated TIFF container'), indent=2))


if __name__ == '__main__':
    run()
