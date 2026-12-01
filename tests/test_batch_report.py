"""Shooting-batch reconciliation report: generated files in isolated libraries only."""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image

import app
import batch_report
from core import Library, digest
from import_service import ImportService
from receiver import Receiver
from tests.loopback_http import urlopen


def jpeg(color, size=(24, 16)):
    stream = io.BytesIO()
    Image.new('RGB', size, color).save(stream, 'JPEG')
    return stream.getvalue()


class ReportFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.lib = Library(self.root / 'data')
        self.n = 0

    def tearDown(self):
        self.lib.close()
        self.temp.cleanup()

    def receive(self, name, body, source='FTP'):
        self.n += 1
        path = self.root / ('incoming-%d.part' % self.n)
        path.write_bytes(body)
        return self.lib.enqueue(path, name, source)

    def settle(self):
        for _ in range(300):
            states = [r['status'] for r in self.lib.rows('SELECT status FROM receipts')]
            if all(s in ('done', 'duplicate', 'error') for s in states):
                return
            time.sleep(.05)
        self.fail('receipts did not settle')

    def day(self):
        return self.lib.rows('SELECT created FROM receipts ORDER BY rowid LIMIT 1')[0]['created'][:10]

    def originals(self):
        return {a['path']: digest(Path(a['path'])) for a in self.lib.rows('SELECT path FROM assets')
                if Path(a['path']).exists()}


class ReceiptDayReportTests(ReportFixture):
    def setUp(self):
        super().setUp()
        self.red, self.blue = jpeg('red'), jpeg('blue')
        self.ids = [self.receive('DSC0001.JPG', self.red),
                    self.receive('DSC0001-copy.JPG', self.red),       # same content, new name
                    self.receive('DSC0001.JPG', self.blue),           # same name, other content
                    self.receive('=HYPERLINK("x")-@a.JPG', jpeg('green'))]
        self.settle()

    def test_rows_link_content_and_keep_received_and_captured_dates_apart(self):
        report = batch_report.build(self.lib, {'scope': 'receipt_day', 'day': self.day()})
        rows = report['rows']
        self.assertEqual([r['status'] for r in rows], ['archived', 'duplicate', 'archived', 'archived'])
        self.assertEqual(rows[0]['sha256'], hashlib.sha256(self.red).hexdigest())
        self.assertEqual(rows[1]['asset_id'], rows[0]['asset_id'])
        self.assertNotEqual(rows[2]['asset_id'], rows[0]['asset_id'])
        self.assertNotEqual(rows[2]['archive_name'], rows[0]['archive_name'])
        for row in rows:
            self.assertEqual(row['link_basis'], 'content')
            self.assertEqual(row['received_date'], self.day())
            self.assertEqual(row['captured_date'], '')       # generated JPEG has no EXIF date: never "today"
            self.assertEqual(row['archive_bytes'], Path(row['archive_path']).stat().st_size)
            self.assertEqual(row['classification'], 'match')
            self.assertEqual(row['nas_original'], 'disabled')
            self.assertEqual(row['xmp_backup'], 'unsupported')
        self.assertEqual(report['summary']['unique_assets'], 3)
        self.assertIn('不代表导出此刻', report['evidence'])

    def test_received_only_scope_never_claims_zero_missing(self):
        report = batch_report.build(self.lib, {'scope': 'receipt_day', 'day': self.day()})
        rec = report['reconciliation']
        self.assertEqual(rec['basis'], 'received_only')
        self.assertIsNone(rec['missing'])
        self.assertIsNone(rec['passed'])
        self.assertIn('不证明整张卡已收齐', rec['statement'])

    def test_csv_is_formula_safe_and_round_trips(self):
        report = batch_report.build(self.lib, {'scope': 'receipt_day', 'day': self.day()})
        text = batch_report.to_csv(report)
        self.assertTrue(text.startswith('﻿'))
        table = list(csv.reader(io.StringIO(text[1:])))
        self.assertEqual(table[0], [label for _, label in batch_report.COLUMNS])
        self.assertEqual(len(table), 5)
        name_column = batch_report.COLUMN_KEYS.index('original_name')
        self.assertEqual(table[4][name_column], "'=HYPERLINK(\"x\")-@a.JPG")
        for row in table[1:]:
            for cell in row:
                self.assertFalse(cell.startswith(('=', '+', '-', '@')), cell)
        for raw in ('=1+1', '+1', '-1', '@SUM(A1)', '\t=1', ' =1', '＝1', 'a\nb\r=c'):
            safe = batch_report.safe_cell(raw)
            self.assertNotRegex(safe, '[\r\n\t]')
            self.assertFalse(safe.lstrip().startswith(batch_report.FORMULA_START), raw)

    def test_json_is_machine_readable(self):
        content, mime, name = batch_report.export(self.lib, {'scope': 'receipt_day', 'day': self.day(), 'format': 'json'})
        data = json.loads(content)
        self.assertEqual(data['schema'], batch_report.SCHEMA)
        self.assertEqual([c['key'] for c in data['columns']], batch_report.COLUMN_KEYS)
        self.assertTrue(mime.startswith('application/json'))
        self.assertRegex(name, r'^PhotoDock-batch-report-received-\d{4}-\d{2}-\d{2}-[0-9T]+\.json$')

    def test_upper_freezes_scope_while_receiving_continues(self):
        first = batch_report.build(self.lib, {'scope': 'receipt_day', 'day': self.day()})
        self.receive('LATE.JPG', jpeg('yellow'))
        self.settle()
        again = batch_report.build(self.lib, {'scope': 'receipt_day', 'day': self.day(), 'upper': first['scope']['upper']})
        self.assertEqual([r['source_ref'] for r in again['rows']], [r['source_ref'] for r in first['rows']])
        live = batch_report.build(self.lib, {'scope': 'receipt_day', 'day': self.day()})
        self.assertEqual(len(live['rows']), 5)

    def test_legacy_receipts_without_fingerprint_are_labelled_inferences(self):
        self.lib.execute('DELETE FROM receipt_links')
        rows = batch_report.build(self.lib, {'scope': 'receipt_day', 'day': self.day()})['rows']
        # Two archives share the name DSC0001.JPG within the same second: ambiguous, so no link.
        self.assertEqual((rows[0]['link_basis'], rows[2]['link_basis']), ('none', 'none'))
        self.assertEqual(rows[3]['link_basis'], 'name_time')
        self.assertTrue(rows[3]['asset_id'])
        self.assertEqual(rows[1]['link_basis'], 'none')   # duplicate: no fabricated link
        self.assertEqual(rows[1]['asset_id'], '')
        self.assertIn('旧版本', rows[1]['next_step'])

    def test_failed_and_offline_backup_rows_give_next_steps(self):
        aid = batch_report.build(self.lib, {'scope': 'receipt_day', 'day': self.day()})['rows'][0]['asset_id']
        self.lib.execute("UPDATE assets SET backup='error',error='NAS 未挂载' WHERE id=?", (aid,))
        self.lib.execute("UPDATE receipts SET status='error',error='原片目录离线' WHERE id=?", (self.ids[2],))
        rows = batch_report.build(self.lib, {'scope': 'receipt_day', 'day': self.day()})['rows']
        self.assertEqual(rows[0]['nas_original_error'], 'NAS 未挂载')
        self.assertIn('NAS', rows[0]['next_step'])
        self.assertEqual(rows[2]['status'], 'failed')
        self.assertIn('重试', rows[2]['next_step'])

    def test_source_manifest_reconciles_missing_extra_duplicate_and_misplaced(self):
        report = batch_report.build(self.lib, {'scope': 'receipt_day', 'day': self.day()})
        day = self.day()
        red, blue = report['rows'][0], report['rows'][2]
        manifest = {'schema': 1, 'files': [
            {'source': 'DCIM/DSC0001.JPG', 'bytes': red['archive_bytes'], 'sha256': red['sha256'], 'group': None, 'day': day},
            {'source': 'DCIM/DSC0001-copy.JPG', 'bytes': red['archive_bytes'], 'sha256': red['sha256'], 'group': None, 'day': day},
            {'source': 'DCIM/BLUE.JPG', 'bytes': blue['archive_bytes'], 'sha256': blue['sha256'], 'group': 'Photos', 'day': day},
            {'source': 'DCIM/NEVER.JPG', 'bytes': 99, 'sha256': 'f' * 64, 'group': None, 'day': None},
        ]}
        rec = batch_report.build(self.lib, {'scope': 'receipt_day', 'day': day, 'manifest': manifest})['reconciliation']
        self.assertEqual(rec['basis'], 'source_manifest')
        self.assertEqual(rec['missing_files'], ['DCIM/NEVER.JPG'])
        self.assertEqual(rec['extra'], 1)                      # the green file is not on this card list
        self.assertEqual(rec['duplicate_source_files'], [['DCIM/DSC0001.JPG', 'DCIM/DSC0001-copy.JPG']])
        self.assertEqual(rec['misplaced_files'], [blue['archive_path']])   # archived without Photos group
        self.assertFalse(rec['passed'])

    def test_invalid_requests_are_rejected(self):
        for request in ({'scope': 'receipt_day', 'day': '2026-02-30'},
                        {'scope': 'receipt_day', 'day': self.day(), 'upper': '-1'},
                        {'scope': 'import_task', 'task_id': '../x'},
                        {'scope': 'assets', 'ids': ['a' * 32, 'a' * 32]},
                        {'scope': 'assets', 'ids': []},
                        {'scope': 'receipt_day', 'day': self.day(), 'path': '/etc'},
                        {'scope': 'receipt_day', 'day': self.day(), 'manifest': {'schema': 1, 'files': [{'source': 'a', 'bytes': 1, 'sha256': 'x'}]}}):
            with self.assertRaises(ValueError, msg=request):
                batch_report.build(self.lib, request)

    def test_report_is_read_only(self):
        tables = ('assets', 'receipts', 'receipt_links', 'events', 'asset_notes')
        before = {t: self.lib.rows('SELECT * FROM ' + t) for t in tables}
        originals, settings = self.originals(), digest(self.lib.config_path)
        batch_report.export(self.lib, {'scope': 'receipt_day', 'day': self.day(), 'format': 'csv'})
        batch_report.preview(self.lib, {'scope': 'receipt_day', 'day': self.day()})
        self.assertEqual({t: self.lib.rows('SELECT * FROM ' + t) for t in tables}, before)
        self.assertEqual(self.originals(), originals)
        self.assertEqual(digest(self.lib.config_path), settings)


class SelectionAndTaskTests(ReportFixture):
    def test_selected_assets_keep_order_and_flag_missing_records(self):
        self.receive('ONE.JPG', jpeg('red'))
        self.receive('TWO.JPG', jpeg('blue'))
        self.settle()
        ids = [a['id'] for a in self.lib.rows('SELECT id FROM assets ORDER BY rowid')]
        report = batch_report.build(self.lib, {'scope': 'assets', 'ids': [ids[1], 'e' * 32, ids[0]]})
        self.assertEqual([r['original_name'] for r in report['rows']], ['TWO.JPG', '', 'ONE.JPG'])
        self.assertEqual(report['rows'][1]['status'], 'missing_record')
        self.assertIsNone(report['reconciliation']['missing'])

    def test_import_task_reconciles_against_fixed_ledger(self):
        body = jpeg('purple')
        rid = self.receive('CARD.JPG', body, '拷卡导入')
        self.settle()
        sha = hashlib.sha256(body).hexdigest()
        ImportService(self.lib).close()   # creates the import ledger tables
        tid = 'c' * 32
        manifest = {'identity': {'private': 'MUST_NOT_LEAK'}, 'selection': {'mode': 'fixed', 'keys': [], 'excluded_count': 1}}
        self.lib.execute('INSERT INTO import_tasks VALUES(?,?,?,?,?,?,?,?,?,?)',
                         (tid, 'card', '/Volumes/GENERATED', json.dumps({'scope': 'date', 'day': '2020-07-08', 'media': 'all'}),
                          self.lib.config['library'], json.dumps(manifest), 'paused', 0, '2020-07-08T10:00:00', ''))
        items = [('k1', {'name': 'CARD.JPG', 'bytes': len(body), 'kind': 'photo', 'captured': '2020-07-08T09:00:00',
                         'auth': {'password': 'MUST_NOT_LEAK'}}, 'done', rid, sha, ''),
                 ('k2', {'name': 'SAME-AGAIN.JPG', 'bytes': len(body), 'kind': 'photo'}, 'duplicate', '', sha, ''),
                 ('k3', {'name': 'BROKEN.ARW', 'bytes': 30, 'kind': 'raw'}, 'error', '', '', '来源读取失败'),
                 ('k4', {'name': 'LATER.MP4', 'bytes': 40, 'kind': 'video'}, 'queued', '', '', ''),
                 ('k5', {'name': 'SKIPPED.JPG', 'bytes': 50, 'kind': 'photo'}, 'excluded', '', '', ''),
                 ('k6', {'name': 'WRONGSIZE.JPG', 'bytes': len(body) + 1, 'kind': 'photo'}, 'done', '', sha, '')]
        for key, entry, status, receipt, digest_value, error in items:
            self.lib.execute('INSERT INTO import_items(task_id,source_key,entry,status,receipt_id,sha,error) VALUES(?,?,?,?,?,?,?)',
                             (tid, key, json.dumps(entry), status, receipt, digest_value, error))
        report = batch_report.build(self.lib, {'scope': 'import_task', 'task_id': tid})
        rows = report['rows']
        self.assertEqual([r['status'] for r in rows], ['archived', 'duplicate', 'failed', 'pending', 'excluded', 'archived'])
        self.assertEqual(rows[0]['source_method'], '拷卡导入')
        self.assertEqual(rows[0]['received_date'], self.day())
        self.assertEqual(rows[0]['asset_id'], rows[1]['asset_id'])
        self.assertEqual(rows[5]['asset_id'], '')             # size disagreement never borrows a link
        self.assertEqual(rows[2]['error'], '来源读取失败')
        rec = report['reconciliation']
        self.assertEqual(rec['basis'], 'import_ledger')
        self.assertEqual((rec['selected_files'], rec['missing'], rec['failed'], rec['excluded']), (5, 2, 1, 1))
        self.assertEqual(rec['missing_files'], ['BROKEN.ARW', 'LATER.MP4'])
        self.assertEqual(rec['duplicate_source_files'][0][:2], ['CARD.JPG', 'SAME-AGAIN.JPG'])
        self.assertFalse(rec['passed'])
        self.assertNotIn('MUST_NOT_LEAK', batch_report.to_json(report))
        self.assertNotIn('MUST_NOT_LEAK', batch_report.to_csv(report))

    def test_large_scope_is_bounded(self):
        with unittest.mock.patch.object(batch_report, 'MAX_ROWS', 2):
            for name, color in (('A.JPG', 'red'), ('B.JPG', 'blue'), ('C.JPG', 'green')):
                self.receive(name, jpeg(color))
            self.settle()
            with self.assertRaisesRegex(ValueError, '超过'):
                batch_report.build(self.lib, {'scope': 'receipt_day', 'day': self.day()})


class SchemaCompatibilityTests(unittest.TestCase):
    def test_older_library_gains_tables_without_rewriting_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'data'
            lib = Library(root)
            lib.execute('INSERT INTO receipts(id,name,stage,source,status,created) VALUES(?,?,?,?,?,?)',
                        ('a' * 32, 'OLD.JPG', '/gone', 'FTP', 'done', '2024-01-02T03:04:05'))
            lib.close()
            db = sqlite3.connect(root / 'library.sqlite3')
            for table in ('receipt_links', 'batch_checks', 'batch_check_jobs'):
                db.execute('DROP TABLE ' + table)
            db.commit()
            before = db.execute('SELECT * FROM receipts').fetchall()
            db.close()
            lib = Library(root)
            try:
                self.assertEqual([tuple(r.values()) for r in lib.rows('SELECT * FROM receipts')], before)
                row = batch_report.build(lib, {'scope': 'receipt_day', 'day': '2024-01-02'})['rows'][0]
                self.assertEqual((row['status'], row['link_basis']), ('archived', 'none'))
            finally:
                lib.close()


class VerificationTests(ReportFixture):
    def setUp(self):
        super().setUp()
        for name, color in (('GOOD.JPG', 'red'), ('CHANGED.JPG', 'blue'), ('GONE.JPG', 'green')):
            self.receive(name, jpeg(color))
        self.settle()
        self.service = ImportService(self.lib)

    def tearDown(self):
        self.service.close()
        super().tearDown()

    def wait(self, verifier, job):
        for _ in range(400):
            state = verifier.status({'id': job})
            if state['status'] not in ('running', 'cancelling'):
                return state
            time.sleep(.05)
        self.fail('verification did not finish')

    def test_reverify_reads_originals_and_reports_each_outcome(self):
        assets = {a['name']: a for a in self.lib.rows('SELECT * FROM assets')}
        changed = Path(assets['CHANGED.JPG']['path'])
        data = bytearray(changed.read_bytes()); data[-3] ^= 0xFF; changed.write_bytes(bytes(data))   # same size, damaged
        gone = Path(assets['GONE.JPG']['path']); gone.rename(gone.with_name('moved-away'))
        before = self.lib.rows('SELECT * FROM assets')
        verifier = batch_report.BatchVerifier(self.lib, self.service.card_runner)
        job = verifier.start({'scope': 'receipt_day', 'day': self.day()})['id']
        state = self.wait(verifier, job)
        self.assertEqual(state['status'], 'done')
        self.assertEqual(state['counts'], {'verified': 1, 'content_mismatch': 1, 'unreadable': 1})
        self.assertEqual(self.lib.rows('SELECT * FROM assets'), before)
        self.assertEqual(Path(assets['CHANGED.JPG']['path']).read_bytes(), bytes(data))   # never repaired or touched
        rows = {r['original_name']: r for r in batch_report.build(
            self.lib, {'scope': 'receipt_day', 'day': self.day(), 'verification': job})['rows']}
        self.assertEqual(rows['GOOD.JPG']['reverify'], 'verified')
        self.assertEqual(rows['CHANGED.JPG']['reverify'], 'content_mismatch')
        self.assertIn('不要格式化', rows['CHANGED.JPG']['next_step'])
        self.assertEqual(rows['GONE.JPG']['reverify'], 'unreadable')
        self.assertTrue(rows['GOOD.JPG']['reverify_at'])

    def test_cancel_stops_job_and_receiving_is_not_blocked(self):
        gate, entered = threading.Event(), threading.Event()
        def slow(action, payload, cancel=None, timeout=None):
            entered.set()
            while not cancel.is_set():
                cancel.wait(.02)
            raise InterruptedError('已取消核对')
        verifier = batch_report.BatchVerifier(self.lib, slow)
        job = verifier.start({'scope': 'receipt_day', 'day': self.day()})['id']
        self.assertTrue(entered.wait(5))
        with self.assertRaisesRegex(ValueError, '已有核验任务'):
            verifier.start({'scope': 'receipt_day', 'day': self.day()})
        rid = self.receive('DURING.JPG', jpeg('orange'))
        self.settle()
        self.assertEqual(self.lib.rows('SELECT status FROM receipts WHERE id=?', (rid,))[0]['status'], 'done')
        verifier.cancel({'id': job})
        state = self.wait(verifier, job)
        self.assertEqual(state['status'], 'cancelled')
        self.assertLess(state['checked'], state['total'])
        gate.set()

    def test_restart_marks_running_job_interrupted(self):
        self.lib.execute("INSERT INTO batch_check_jobs(id,scope,status,total,created) VALUES(?,?,?,?,?)",
                         ('d' * 32, '{}', 'running', 3, '2026-01-01T00:00:00'))
        root = self.lib.root
        self.service.close(); self.lib.close()
        self.lib = Library(root); self.service = ImportService(self.lib)
        self.assertEqual(self.lib.rows('SELECT status FROM batch_check_jobs WHERE id=?', ('d' * 32,))[0]['status'], 'interrupted')


class ReportHTTPTests(ReportFixture):
    def setUp(self):
        super().setUp()
        self.receive('HTTP.JPG', jpeg('red'))
        self.settle()
        self.server = app.make_server(self.lib, Receiver(self.lib), 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:%d' % self.server.server_port
        with urlopen(self.url) as response:
            self.token = response.read().decode().split('name="photodock-token" content="')[1].split('"')[0]

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
        super().tearDown()

    def post(self, path, body, token=True):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['X-PhotoDock-Token'] = self.token
        request = urllib.request.Request(self.url + path, json.dumps(body).encode(), headers=headers, method='POST')
        return urlopen(request)

    def test_summary_export_and_session_guard(self):
        with self.post('/api/reports/summary', {'scope': 'receipt_day', 'day': self.day()}) as response:
            summary = json.load(response)
        self.assertEqual(summary['summary']['archived'], 1)
        self.assertNotIn('rows', summary)
        with self.post('/api/reports/export', {'scope': 'receipt_day', 'day': self.day(), 'format': 'csv'}) as response:
            self.assertIn('attachment; filename="PhotoDock-batch-report-received-', response.headers['Content-Disposition'])
            self.assertTrue(response.headers['Content-Type'].startswith('text/csv'))
            self.assertIn('HTTP.JPG', response.read().decode('utf-8-sig'))
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.post('/api/reports/export', {'scope': 'receipt_day', 'day': self.day(), 'format': 'csv'}, token=False)
        self.assertEqual(denied.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError) as invalid:
            self.post('/api/reports/export', {'scope': 'receipt_day', 'day': self.day(), 'format': 'xlsx'})
        self.assertEqual(invalid.exception.code, 400)

    def test_verify_endpoints(self):
        with self.post('/api/reports/verify/start', {'scope': 'receipt_day', 'day': self.day()}) as response:
            job = json.load(response)['id']
        for _ in range(200):
            with self.post('/api/reports/verify/status', {'id': job}) as response:
                state = json.load(response)
            if state['status'] != 'running':
                break
            time.sleep(.05)
        self.assertEqual(state['counts'], {'verified': 1})


if __name__ == '__main__':
    unittest.main()
