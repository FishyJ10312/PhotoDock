"""Real local HTTP checks using generated media and isolated temporary libraries."""
import http.client
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import imaging
from core import Library, digest
from PIL import Image
from receiver import Receiver


class BrushHTTPTests(unittest.TestCase):
    def setUp(self):
        # This suite talks only to its ephemeral loopback server, never a host proxy.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.temp = tempfile.TemporaryDirectory(prefix='photodock-brush-http-')
        self.lib = Library(Path(self.temp.name) / 'data')
        self.receiver = Receiver(self.lib)
        self.server = app.make_server(self.lib, self.receiver, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:' + str(self.server.server_port)
        with self.opener.open(self.url, timeout=5) as response:
            self.token = response.read().decode().split('name="photodock-token" content="')[1].split('"')[0]
        self.settings_sha = digest(self.lib.config_path)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.lib.close()
        self.temp.cleanup()

    def seed(self, name='generated.png', size=(160, 80), *, orientation=None):
        path = self.lib.root / 'inbox' / name
        with Image.new('RGB', size, '#3691bf') as image:
            if orientation:
                exif = Image.Exif()
                exif[274] = orientation
                image.save(path, exif=exif)
            else:
                image.save(path)
        self.lib.enqueue(path, name, 'generated brush HTTP fixture')
        self.lib.pending.join()
        return self.lib.rows('SELECT * FROM assets ORDER BY rowid DESC LIMIT 1')[0]

    def get(self, path, **headers):
        request = urllib.request.Request(self.url + path, headers=headers)
        return self.opener.open(request, timeout=10)

    def rejected_get(self, path, status, **headers):
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.get(path, **headers)
        self.assertEqual(raised.exception.code, status)
        return json.load(raised.exception)

    def post_error(self, path, body):
        request = urllib.request.Request(self.url + path, json.dumps(body).encode(),
                                        headers={'X-PhotoDock-Token': self.token}, method='POST')
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.opener.open(request, timeout=5)
        self.assertEqual(raised.exception.code, 400)
        return json.load(raised.exception)['error']

    def test_preview_uses_oriented_rgb_pixels_and_writes_no_cache_or_original(self):
        asset = self.seed('oriented.jpg', (120, 80), orientation=6)
        source = Path(asset['path'])
        original = digest(source)
        cached = {p.name: digest(p) for p in (self.lib.root / 'previews').iterdir()}
        with patch('imaging.read_rgb', wraps=imaging.read_rgb) as decoder:
            with self.get('/brush-preview/' + asset['id']) as response:
                self.assertEqual(response.headers.get_content_type(), 'image/jpeg')
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
                payload = response.read()
            decoder.assert_called_once_with(source, 4000)
        with Image.open(io.BytesIO(payload)) as image:
            self.assertEqual(image.size, (80, 120))
            self.assertEqual(image.mode, 'RGB')
            self.assertIn(image.getexif().get(274), (None, 1))
            self.assertTrue(image.info.get('icc_profile'))
        self.assertEqual(original, digest(source))
        self.assertEqual(cached, {p.name: digest(p) for p in (self.lib.root / 'previews').iterdir()})
        self.assertEqual(self.settings_sha, digest(self.lib.config_path))
        self.assertFalse(self.receiver.running)

    def test_editing_preview_long_edge_is_bounded_and_query_cannot_override_it(self):
        asset = self.seed('wide.png', (5100, 51))
        with self.get('/brush-preview/' + asset['id'] + '?max_side=999999&path=/etc/passwd') as response:
            with Image.open(io.BytesIO(response.read())) as image:
                self.assertEqual(image.size, (4000, 40))

    def test_invalid_missing_id_and_foreign_host_do_not_decode_images(self):
        with patch('imaging.read_rgb') as decoder:
            for suffix in ('../x', 'a' * 31, 'A' * 32, 'a' * 32 + '/extra'):
                self.rejected_get('/brush-preview/' + suffix, 404)
            self.rejected_get('/brush-preview/' + 'f' * 32, 404)
            self.rejected_get('/brush-preview/' + 'a' * 32, 403, Host='foreign.invalid')
            decoder.assert_not_called()

    def test_brush_scripts_and_styles_are_served_by_explicit_routes(self):
        for path, marker, content_type in (('/brush.js', b'PhotoDockBrush', 'text/javascript'),
                                           ('/brush.css', b'brush', 'text/css')):
            with self.get(path) as response:
                self.assertEqual(response.headers.get_content_type(), content_type)
                self.assertIn(marker, response.read())
        self.rejected_get('/web/brush.js', 404)

    def test_symlink_original_is_rejected_without_decoding(self):
        asset = self.seed()
        source = Path(asset['path'])
        saved = source.with_name('generated-saved.png')
        source.rename(saved)
        try:
            source.symlink_to(saved)
            with patch('imaging.read_rgb') as decoder:
                reply = self.rejected_get('/brush-preview/' + asset['id'], 400)
                self.assertIn('普通原片文件', reply['error'])
                decoder.assert_not_called()
        finally:
            source.unlink()
            saved.rename(source)
        self.assertEqual(digest(source), asset['sha'])

    def test_failed_decode_is_reported_and_next_request_can_retry(self):
        asset = self.seed()
        with patch('imaging.read_rgb', side_effect=ValueError('generated unsupported profile')):
            reply = self.rejected_get('/brush-preview/' + asset['id'], 400)
        self.assertIn('unsupported profile', reply['error'])
        with self.get('/brush-preview/' + asset['id']) as response:
            self.assertEqual(response.status, 200)

    def test_raw_and_video_paths_are_rejected_without_decoding(self):
        # These are opaque transport fixtures, never successful media-decode claims.
        for extension in ('.ARW', '.MP4'):
            path = self.lib.root / 'inbox' / ('opaque' + extension)
            path.write_bytes(b'generated transport-only fixture ' + extension.encode())
            self.lib.enqueue(path, path.name, 'generated brush rejection fixture')
        self.lib.pending.join()
        assets = self.lib.rows('SELECT * FROM assets ORDER BY rowid')
        self.assertEqual(len(assets), 2)
        with patch('imaging.read_rgb') as decoder:
            for asset in assets:
                reply = self.rejected_get('/brush-preview/' + asset['id'], 400)
                self.assertIn('RAW', reply['error'])
            decoder.assert_not_called()

    def test_changed_original_is_rejected_before_decode_and_lock_is_released(self):
        asset = self.seed()
        source = Path(asset['path'])
        original = source.read_bytes()
        try:
            source.write_bytes(original + b'changed source')
            with patch('imaging.read_rgb') as decoder:
                reply = self.rejected_get('/brush-preview/' + asset['id'], 400)
                self.assertIn('原片内容已变化', reply['error'])
                decoder.assert_not_called()
        finally:
            source.write_bytes(original)
        with self.get('/brush-preview/' + asset['id']) as response:
            self.assertEqual(response.status, 200)

    def test_same_bytes_file_replacement_during_decode_is_rejected_by_identity(self):
        asset = self.seed()
        source = Path(asset['path'])
        original_digest = digest(source)
        real_decode = imaging.read_rgb

        def replace_after_decode(path, max_side):
            pixels = real_decode(path, max_side)
            replacement = source.with_name('replacement.png')
            replacement.write_bytes(source.read_bytes())
            replacement.replace(source)
            return pixels

        with patch('imaging.read_rgb', side_effect=replace_after_decode):
            reply = self.rejected_get('/brush-preview/' + asset['id'], 400)
        self.assertIn('加载期间已变化', reply['error'])
        self.assertEqual(original_digest, digest(source))

    def test_changed_bytes_during_decode_are_rejected_and_original_can_be_restored(self):
        asset = self.seed()
        source = Path(asset['path'])
        original = source.read_bytes()
        real_decode = imaging.read_rgb

        def change_after_decode(path, max_side):
            pixels = real_decode(path, max_side)
            source.write_bytes(original + b'changed during decode')
            return pixels

        try:
            with patch('imaging.read_rgb', side_effect=change_after_decode):
                reply = self.rejected_get('/brush-preview/' + asset['id'], 400)
            self.assertIn('加载期间已变化', reply['error'])
        finally:
            source.write_bytes(original)
        self.assertEqual(digest(source), asset['sha'])

    def test_concurrent_decode_returns_429_while_state_remains_available(self):
        asset = self.seed()
        entered, release = threading.Event(), threading.Event()
        real_decode = imaging.read_rgb
        result = []

        def slow_decode(path, max_side):
            entered.set()
            if not release.wait(8):
                raise RuntimeError('generated preview wait timed out')
            return real_decode(path, max_side)

        def first_request():
            try:
                with self.get('/brush-preview/' + asset['id']) as response:
                    result.append(response.status)
                    response.read()
            except Exception as error:
                result.append(error)

        with patch('imaging.read_rgb', side_effect=slow_decode) as decoder:
            worker = threading.Thread(target=first_request)
            worker.start()
            try:
                self.assertTrue(entered.wait(5))
                self.rejected_get('/brush-preview/' + asset['id'], 429)
                with self.get('/api/state') as response:
                    self.assertFalse(json.load(response)['running'])
                self.assertEqual(decoder.call_count, 1)
            finally:
                release.set()
                worker.join(timeout=10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result, [200])

    def test_compose_accepts_more_than_64k_but_other_posts_keep_original_budget(self):
        body = {'ids': [], 'padding': 'x' * (65 * 1024)}
        self.assertIn('选择 2–30', self.post_error('/api/compose', body))
        self.assertEqual(self.post_error('/api/settings', body), '请求过大')
        self.assertEqual(self.lib.rows('SELECT * FROM jobs'), [])
        self.assertEqual(self.settings_sha, digest(self.lib.config_path))

    def test_compose_over_1m_is_rejected_before_waiting_for_body(self):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            connection.putrequest('POST', '/api/compose')
            connection.putheader('X-PhotoDock-Token', self.token)
            connection.putheader('Content-Length', str(1024 * 1024 + 1))
            connection.endheaders()
            response = connection.getresponse()
            self.assertEqual(response.status, 400)
            self.assertEqual(json.loads(response.read())['error'], '请求过大')
        finally:
            connection.close()
        self.assertEqual(self.lib.rows('SELECT * FROM jobs'), [])


if __name__ == '__main__':
    unittest.main()
