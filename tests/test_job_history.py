import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from tests.loopback_http import urlopen
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from app import make_server
from core import Library
from receiver import Receiver


class JobHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Library(Path(self.tmp.name) / 'data')
        self.server = make_server(self.lib, Receiver(self.lib), 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:' + str(self.server.server_port)

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
        self.lib.close(); self.tmp.cleanup()

    def seed(self, count=25):
        for i in range(1, count + 1):
            jid = format(i, '032x')
            status = 'error' if i % 5 == 0 else 'done'
            # Same timestamp intentionally exercises a stable tie-breaker.
            options = {'preview': i != 1, 'version': '0.4.13'}
            output = self.lib.root / 'exports' / (jid + '.png')
            if status == 'done':
                Image.new('RGB', (6, 4), (i, 10, 20)).save(output)
                output.with_suffix('.json').write_text(json.dumps({'id': jid, 'fixture': True}))
            self.lib.execute('INSERT INTO jobs(id,mode,status,params,output,created,error) VALUES(?,?,?,?,?,?,?)',
                             (jid, 'portrait', status, json.dumps(options), str(output) if status == 'done' else '',
                              '2026-01-01T01:00:00', 'generated failure' if status == 'error' else ''))

    def page(self, cursor=None):
        suffix = '' if cursor is None else '?before=' + cursor
        with urlopen(self.url + '/api/jobs' + suffix) as response:
            return json.load(response)

    def test_25_mixed_jobs_have_no_missing_or_duplicate_entries_and_oldest_downloads(self):
        self.seed()
        first = self.page()
        self.assertEqual(len(first['jobs']), 20)
        second = self.page(first['next_cursor'])
        self.assertEqual(len(second['jobs']), 5)
        self.assertIsNone(second['next_cursor'])
        rows = first['jobs'] + second['jobs']
        self.assertEqual([r['id'] for r in rows], [format(i, '032x') for i in range(25, 0, -1)])
        earliest = rows[-1]
        self.assertFalse(earliest['preview']); self.assertEqual(earliest['status'], 'done')
        self.assertNotIn('params', earliest); self.assertNotIn('output', earliest)
        with urlopen(self.url + '/export/' + earliest['id']) as response:
            self.assertEqual(response.headers.get_content_type(), 'image/png')
            with Image.open(io.BytesIO(response.read())) as image:
                self.assertEqual(image.getpixel((0, 0)), (1, 10, 20))
        with urlopen(self.url + '/export/' + earliest['id'] + '?file=recipe') as response:
            self.assertEqual(json.load(response)['id'], earliest['id'])

    def test_insert_after_first_page_does_not_shift_older_page(self):
        self.seed()
        first = self.page()
        self.lib.execute('INSERT INTO jobs(id,mode,status,params,created) VALUES(?,?,?,?,?)',
                         ('f' * 32, 'long', 'queued', '{}', '2026-01-01T01:00:00'))
        second = self.page(first['next_cursor'])
        combined = [r['id'] for r in first['jobs'] + second['jobs']]
        self.assertEqual(len(combined), 25); self.assertEqual(len(set(combined)), 25)
        self.assertNotIn('f' * 32, combined)
        self.assertEqual(self.page()['jobs'][0]['id'], 'f' * 32)

    def test_cursor_validation_is_bounded_and_empty_database_is_clear(self):
        self.assertEqual(self.page(), {'jobs': [], 'next_cursor': None})
        for cursor in ('', '0', '-1', 'abc', '9223372036854775808', '1%20OR%201=1'):
            with self.subTest(cursor=cursor):
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urlopen(self.url + '/api/jobs?before=' + cursor)
                self.assertEqual(error.exception.code, 400)

    def test_history_entry_and_local_host_policy(self):
        with urlopen(self.url + '/') as response:
            html = response.read().decode()
        self.assertIn('id="job-history-open"', html)
        self.assertIn('id="job-history-dialog"', html)
        request = urllib.request.Request(self.url + '/api/jobs', headers={'Host': 'example.com'})
        with self.assertRaises(urllib.error.HTTPError) as error:
            urlopen(request)
        self.assertEqual(error.exception.code, 403)
