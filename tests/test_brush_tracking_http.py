"""Loopback-only protocol checks; generated inputs, no camera discovery."""
import io
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import app
from core import Library, digest
from receiver import Receiver


class TrackingHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='photodock-track-http-generated-')
        self.lib = Library(Path(self.temp.name) / 'data')
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        rng = np.random.default_rng(15)
        background = rng.integers(100, 180, (80, 120, 3), np.uint8)
        moving = rng.integers(0, 100, (20, 20, 3), np.uint8)
        for i in range(5):
            rgb = background.copy(); rgb[30:50, 30 + i * 4:50 + i * 4] = moving
            p = self.lib.root / 'inbox' / ('generated-http-%d.png' % i)
            Image.fromarray(rgb).save(p)
            self.lib.enqueue(p, p.name, 'generated tracking HTTP')
        self.lib.pending.join()
        self.ids = [a['id'] for a in self.lib.rows('SELECT id FROM assets ORDER BY rowid')]
        self.server = app.make_server(self.lib, Receiver(self.lib), 0, desktop_control=True)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:' + str(self.server.server_port)
        with self.opener.open(self.url) as response:
            self.token = response.read().decode().split('name="photodock-token" content="')[1].split('"')[0]
        self.settings = digest(self.lib.config_path)
        self.seed = {'version': 1, 'confirmed': True, 'reference_id': self.ids[0],
                     'selection_ids': self.ids[:], 'frames': [{'id': self.ids[0],
                     'strokes': [{'mode': 'add', 'radius': .1, 'points': [[1 / 3, .5]]}]}]}

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=5)
        self.lib.close()
        self.assertEqual(digest(self.lib.config_path), self.settings)
        self.temp.cleanup()

    def request(self, path, body=None, headers=None):
        headers = dict(headers or {})
        if body is not None:
            headers.setdefault('X-PhotoDock-Token', self.token)
        request = urllib.request.Request(self.url + path,
            None if body is None else json.dumps(body).encode(), headers=headers,
            method='GET' if body is None else 'POST')
        return self.opener.open(request, timeout=10)

    def json_request(self, path, body=None):
        with self.request(path, body) as response: return json.load(response)

    def start(self):
        return self.json_request('/api/brush-tracks', {'ids': self.ids, 'remove_brush': self.seed})

    def done(self, state):
        until = time.monotonic() + 15
        while time.monotonic() < until:
            state = self.json_request('/api/brush-tracks/' + state['id'])
            if state['status'] in ('done', 'error', 'cancelled'): break
            time.sleep(.02)
        self.assertEqual(state['status'], 'done', state['error'])
        return state

    def test_source_bound_done_record_and_transparent_review_masks(self):
        state = self.done(self.start())
        self.assertEqual(state['selection_ids'], self.ids)
        self.assertNotIn('inputs', state)
        for frame in state['frames']:
            self.assertIn(frame['id'], self.ids)
            for key in ('mask_url', 'uncertain_url'):
                with self.request(frame[key]) as response:
                    self.assertEqual(response.headers.get_content_type(), 'image/png')
                    self.assertEqual(response.headers['Cache-Control'], 'no-store')
                    with Image.open(io.BytesIO(response.read())) as image:
                        self.assertEqual(image.mode, 'RGBA')
                        self.assertEqual(image.size, (120, 80))
        self.assertFalse(self.lib.rows('SELECT id FROM jobs'))

    def test_mask_route_rejects_path_traversal_unrelated_source_and_host(self):
        state = self.done(self.start())
        paths = ['/api/brush-tracks/../../settings.json',
                 '/brush-track-mask/' + state['id'] + '/' + 'a' * 32 + '/mask',
                 '/brush-track-mask/' + state['id'] + '/' + self.ids[0] + '/other']
        for path in paths:
            with self.assertRaises(urllib.error.HTTPError) as raised: self.request(path)
            self.assertEqual(raised.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.request('/api/brush-tracks/' + state['id'], headers={'Host': 'malicious.test'})
        self.assertEqual(raised.exception.code, 403)

    def test_track_post_requires_existing_local_csrf_token(self):
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.request('/api/brush-tracks', {'ids': self.ids, 'remove_brush': self.seed},
                         headers={'X-PhotoDock-Token': 'not-the-session-token'})
        self.assertEqual(raised.exception.code, 403)
        self.assertFalse(self.server.composer.tracker.root.exists())

    def test_cancellation_is_registered_and_no_partial_masks_are_exposed(self):
        entered, release = threading.Event(), threading.Event()
        from brush_tracking import propagate_pair
        def block(*args):
            entered.set(); release.wait(5)
            return propagate_pair(*args)
        with patch('brush_tracking.propagate_pair', side_effect=block):
            state = self.start()
            self.assertTrue(entered.wait(5))
            status = self.json_request('/api/desktop/status')['status']
            self.assertGreaterEqual(status['other_workers'], 1)
            self.assertFalse(status['can_stop'])
            with self.assertRaises(urllib.error.HTTPError) as raised:
                self.request('/brush-track-mask/' + state['id'] + '/' + self.ids[0] + '/mask')
            self.assertEqual(raised.exception.code, 400)
            self.json_request('/api/brush-tracks/' + state['id'] + '/cancel', {})
            release.set()
        until = time.monotonic() + 10
        while time.monotonic() < until:
            result = self.json_request('/api/brush-tracks/' + state['id'])
            if result['status'] == 'cancelled': break
            time.sleep(.01)
        self.assertEqual(result['status'], 'cancelled')

    def test_tracking_reference_composes_with_no_correction_strokes(self):
        state = self.done(self.start())
        brush = {'version': 1, 'confirmed': True, 'reference_id': self.ids[0],
                 'selection_ids': self.ids[:], 'frames': [],
                 'tracking': {'id': state['id'], 'seed_sha256': state['seed_sha256']}}
        job = self.json_request('/api/compose', {'ids': self.ids, 'mode': 'long', 'fusion': 'clean',
                    'align': False, 'preserve_motion': True, 'format': 'png', 'remove_brush': brush})
        until = time.monotonic() + 15
        while time.monotonic() < until:
            row = self.lib.rows('SELECT * FROM jobs WHERE id=?', (job['id'],))[0]
            if row['status'] in ('done', 'error'): break
            time.sleep(.02)
        self.assertEqual(row['status'], 'done', row['error'])
        recipe = self.json_request('/export/' + job['id'] + '?file=recipe')
        self.assertEqual(recipe['remove_brush'], brush)
        self.assertFalse(recipe['fusion_report']['manual_brush']['tracking_review']['uncertain_used_for_removal'])


if __name__ == '__main__': unittest.main()
