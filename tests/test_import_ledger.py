"""Read-only ledger regressions; synthetic rows, no camera/card/NAS access."""
import json
import sqlite3
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Library, digest
from import_service import ImportService, ENTRY_FIELDS


class NoCamera:
    def available(self):
        return {'available': False}
    def scan(self, *args):
        raise AssertionError('ledger must not scan a camera')
    def download(self, *args):
        raise AssertionError('ledger must not download a file')


def no_card(*args, **kwargs):
    raise AssertionError('ledger must not read a card or hash media')


class ImportLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.lib = Library(self.root / 'data')
        self.service = ImportService(self.lib, NoCamera(), no_card)
        self.tid = uuid.uuid4().hex
        self.task(self.tid)

    def tearDown(self):
        self.service.close()
        self.lib.close()
        self.temp.cleanup()

    def task(self, tid, backend='card', selection=None):
        filters = {'scope': 'today', 'day': '2020-07-08', 'media': 'all',
                   'min_rating': 0, 'protected_only': False}
        manifest = {'identity': {'password': 'PRIVATE_IDENTITY'},
                    'selection': selection or {'mode': 'all', 'excluded_count': 0}}
        self.lib.execute('INSERT INTO import_tasks VALUES (?,?,?,?,?,?,?,?,?,?)',
                         (tid, backend, '/generated/card', json.dumps(filters),
                          '/generated/archive', json.dumps(manifest), 'paused',
                          1, '2020-07-08T12:00:00', ''))

    def item(self, key, status='queued', size=100, receipt='', sha='', tid=None, **changes):
        entry = {'source_key': key, 'name': 'SAME.JPG', 'kind': 'photo', 'bytes': size,
                 'captured': '2020-07-08T12:00:00', 'rating': 4, 'protected': True,
                 'slot': 1, 'locator': {'handle': 'PRIVATE_HANDLE'},
                 'source_identity': {'password': 'PRIVATE_IDENTITY'}}
        entry.update(changes)
        self.lib.execute('INSERT INTO import_items VALUES (?,?,?,?,?,?,?)',
                         (tid or self.tid, key, json.dumps(entry), status, receipt, sha, ''))
        return entry

    def receipt(self, status, error=''):
        rid = uuid.uuid4().hex
        self.lib.execute('INSERT INTO receipts(id,name,stage,source,status,error,created) VALUES (?,?,?,?,?,?,?)',
                         (rid, 'SAME.JPG', '/generated/private-stage', 'generated', status, error, '2020-07-08'))
        return rid

    def asset(self, sha='a' * 64, size=100):
        aid = uuid.uuid4().hex
        self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,source,kind) VALUES (?,?,?,?,?,?,?,?)',
                         (aid, sha, 'RECORDED.JPG', '/generated/archive/RECORDED.JPG',
                          size, '2020-07-08', 'generated', 'photo'))
        return aid

    def entries(self, **changes):
        body = {'id': self.tid, 'page': 0, 'page_size': 100, 'filter': 'all'}
        body.update(changes)
        return self.service.task_entries(body)

    def test_summary_statuses_and_receipt_error_are_not_premature_completion(self):
        aid = self.asset()
        self.item('done', 'done', sha='a' * 64)
        self.item('duplicate', 'duplicate', sha='a' * 64)
        self.item('error', 'error', sha='a' * 64)
        self.item('queued')
        self.item('receipt-error', 'archiving', receipt=self.receipt('error', 'generated archive failure'))
        self.item('receipt-done', 'archiving', receipt=self.receipt('done'))
        self.item('excluded', 'excluded')
        result = self.entries()
        self.assertEqual(result['summary'], {
            'row_total': 7, 'selected_total': 6, 'total': 6, 'done': 1,
            'duplicates': 1, 'completed': 2, 'unfinished': 4, 'failed': 1,
            'error_count': 2, 'bytes_done': 200,
            'statuses': {'queued': 1, 'archiving': 2, 'done': 1, 'duplicate': 1,
                         'error': 1, 'excluded': 1, 'other': 0}})
        rows = {row['source_key']: row for row in result['entries']}
        self.assertEqual(rows['done']['archive_id'], aid)
        self.assertEqual(rows['duplicate']['archive_path'], '/generated/archive/RECORDED.JPG')
        self.assertIsNone(rows['error']['archive_id'])
        self.assertIsNone(rows['receipt-done']['archive_id'])
        self.assertEqual(rows['receipt-error']['status'], 'archiving')
        self.assertEqual(rows['receipt-error']['receipt_status'], 'error')
        self.assertEqual(rows['receipt-error']['error'], 'generated archive failure')
        self.assertEqual(self.entries(filter='error')['total'], 2)
        self.assertEqual(self.entries(filter='completed')['total'], 2)
        self.assertEqual(self.entries(filter='unfinished')['total'], 4)
        state = self.service.state()['tasks'][0]
        self.assertEqual((state['total'], state['failed'], state['error_count']), (6, 1, 2))

    def test_paging_is_bounded_stable_and_preserves_two_slots_with_same_name(self):
        for index in range(211):
            self.item('generated-key-%03d' % index, slot=1 if index % 2 == 0 else 2,
                      captured=None if index == 1 else '2020-07-08T12:00:00')
        pages = [self.entries(page=page) for page in range(3)]
        self.assertEqual([len(page['entries']) for page in pages], [100, 100, 11])
        self.assertEqual([page['total_pages'] for page in pages], [3, 3, 3])
        rows = [row for page in pages for row in page['entries']]
        self.assertEqual([row['source_key'] for row in rows], ['generated-key-%03d' % i for i in range(211)])
        self.assertEqual(len(set(row['row_id'] for row in rows)), 211)
        self.assertEqual(rows[0]['name'], rows[1]['name'])
        self.assertEqual((rows[0]['slot'], rows[1]['slot']), (1, 2))
        self.assertIsNone(rows[1]['captured'])
        with self.assertRaises(ValueError):
            self.entries(page=3)

    def test_bad_requests_empty_task_and_unknown_identifier(self):
        self.assertEqual(self.entries()['total'], 0)
        self.assertEqual(self.entries()['total_pages'], 1)
        for changes in ({'page': True}, {'page': -1}, {'page': 1.0}, {'page': '0'},
                        {'page_size': True}, {'page_size': 0}, {'page_size': 101},
                        {'filter': 'queued'}, {'filter': []}, {'id': 'bad'},
                        {'id': uuid.uuid4().hex}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.entries(**changes)
        with self.assertRaises(ValueError):
            self.service.task_entries([])

    def test_private_manifest_entry_and_auth_never_enter_public_projection(self):
        self.service.auth[self.tid] = {'password': 'PRIVATE_AUTH'}
        self.item('public-key')
        result = self.entries()
        permitted = set(ENTRY_FIELDS) | {'row_id', 'status', 'error', 'receipt_status',
            'receipt_error', 'archive_id', 'archive_name', 'archive_path'}
        self.assertEqual(set(result['entries'][0]), permitted)
        serialized = json.dumps(result) + json.dumps(self.service.state())
        for private in ('PRIVATE_AUTH', 'PRIVATE_IDENTITY', 'PRIVATE_HANDLE', 'locator', 'manifest', 'filters'):
            self.assertNotIn(private, serialized)

    def test_eof_read_progress_does_not_complete_a_queued_item(self):
        entry = self.item('still-queued', size=100)
        token = self.service._phase(self.tid, 'checking_existing', entry)
        self.service._observe_read(self.tid, token, {'stage': 'archive', 'bytes_read': 100, 'bytes_total': 100})
        result = self.entries(filter='unfinished')
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['task']['current_file']['read_progress'], 1)
        self.assertEqual((result['summary']['completed'], result['summary']['bytes_done']), (0, 0))
        self.assertEqual(result['entries'][0]['status'], 'queued')
        self.assertIsNone(result['entries'][0]['archive_path'])

    def test_archive_record_requires_completed_valid_sha_and_matching_integer_size(self):
        self.asset()
        self.item('valid', 'done', sha='a' * 64)
        self.item('invalid-sha', 'done', sha='A' * 64)
        self.item('wrong-size', 'done', size=101, sha='a' * 64)
        self.item('string-size', 'done', size='100', sha='a' * 64)
        self.item('boolean-size', 'done', size=True, sha='a' * 64)
        self.item('error', 'error', sha='a' * 64)
        self.item('queued', sha='a' * 64)
        rows = self.entries()['entries']
        self.assertIsNotNone(rows[0]['archive_id'])
        self.assertTrue(all(row['archive_id'] is None for row in rows[1:]))
        # Raw done statuses stay recorded; malformed bytes add no byte credit.
        self.assertEqual(self.entries()['summary']['bytes_done'], 301)

    def test_invalid_legacy_json_is_safe_and_not_credited_as_archive(self):
        self.item('invalid-entry', 'done', sha='a' * 64)
        self.lib.execute("UPDATE import_items SET entry='{bad' WHERE task_id=?", (self.tid,))
        self.lib.execute("UPDATE import_tasks SET filters='{bad',manifest='{bad' WHERE id=?", (self.tid,))
        result = self.entries()
        self.assertEqual(result['task']['selection_mode'], 'all')
        self.assertIsNone(result['entries'][0]['name'])
        self.assertIsNone(result['entries'][0]['archive_id'])
        self.assertEqual(result['summary']['bytes_done'], 0)
        self.assertEqual(self.service.state()['tasks'][0]['total'], 1)

    def test_readonly_sql_keeps_rows_settings_source_and_archive_bytes_unchanged(self):
        source = self.root / 'generated-card.bin'
        archived = self.root / 'generated-archive.bin'
        source.write_bytes(b'GENERATED CARD BYTES')
        archived.write_bytes(b'GENERATED ARCHIVE BYTES')
        self.item('done', 'done', sha='a' * 64)
        self.asset()
        before_rows = {table: self.lib.rows('SELECT * FROM ' + table)
                       for table in ('import_tasks', 'import_items', 'assets', 'receipts')}
        before_files = {path: (digest(path), path.stat().st_mtime_ns)
                        for path in (source, archived, self.lib.config_path)}
        denied = {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
                  sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_CREATE_TABLE,
                  sqlite3.SQLITE_DROP_INDEX, sqlite3.SQLITE_DROP_TABLE}
        # Serialize the connection while installing its test-only authorizer;
        # Library's normal maintenance writes are outside the query under test.
        with self.lib.lock:
            self.lib.db.set_authorizer(lambda action, *args: sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK)
            try:
                with patch.object(self.service, '_reconcile', no_card), patch('import_service.digest', no_card), \
                     patch('import_service.proof_current', no_card), patch('import_service.json.loads', no_card):
                    for filter_name in ('all', 'unfinished', 'completed', 'error'):
                        self.entries(filter=filter_name)
                    self.service.state()
            finally:
                # Python 3.9's wrapper does not support clearing with None;
                # leave a permissive callback on this disposable connection.
                self.lib.db.set_authorizer(lambda *args: sqlite3.SQLITE_OK)
        self.assertEqual(before_rows, {table: self.lib.rows('SELECT * FROM ' + table) for table in before_rows})
        self.assertEqual(before_files, {path: (digest(path), path.stat().st_mtime_ns) for path in before_files})

    def test_second_wal_writer_cannot_split_summary_count_and_page_snapshot(self):
        self.item('queued')
        external = sqlite3.connect(self.lib.root / 'library.sqlite3')
        original_rows = self.lib.rows
        changed = []
        def rows(sql, params=()):
            result = original_rows(sql, params)
            if 'AS row_total' in sql and not changed:
                external.execute("UPDATE import_items SET status='done' WHERE task_id=?", (self.tid,))
                external.commit()
                changed.append(True)
            return result
        try:
            with patch.object(self.lib, 'rows', rows):
                result = self.entries(filter='unfinished')
            self.assertEqual(result['summary']['unfinished'], 1)
            self.assertEqual(result['total'], 1)
            self.assertEqual(result['entries'][0]['status'], 'queued')
            self.assertEqual(self.entries(filter='unfinished')['total'], 0)
        finally:
            external.close()

    def test_snapshot_does_not_commit_callers_outer_transaction(self):
        self.item('queued')
        with self.lib.lock:
            self.lib.db.execute('BEGIN')
            self.lib.db.execute("UPDATE import_items SET status='error' WHERE task_id=?", (self.tid,))
            self.assertEqual(self.entries()['summary']['failed'], 1)
            self.assertTrue(self.lib.db.in_transaction)
            self.lib.db.rollback()
        self.assertEqual(self.entries()['summary']['failed'], 0)

    def test_restart_reads_persistent_tasks_without_auth_or_source_activity(self):
        self.item('old-item')
        self.service.close()
        self.service = ImportService(self.lib, NoCamera(), no_card)
        result = self.entries()
        self.assertEqual(result['entries'][0]['source_key'], 'old-item')
        self.assertEqual(result['task']['day'], '2020-07-08')
        self.assertTrue(result['task']['can_resume'])
        self.assertEqual(self.service.state()['activity'], {'scans': 0, 'tasks': 0})

    def test_large_fixed_manifest_is_projected_without_python_decode(self):
        selection = {'mode': 'fixed', 'excluded_count': 17,
                     'keys': ['generated-very-long-key-%010d' % i for i in range(10000)]}
        self.lib.execute('UPDATE import_tasks SET manifest=? WHERE id=?',
                         (json.dumps({'selection': selection}), self.tid))
        with self.lib.lock:
            self.lib.db.executemany('INSERT INTO import_items VALUES (?,?,?,?,?,?,?)',
                [(self.tid, str(i), json.dumps({'name': 'FILE.JPG', 'bytes': 11}),
                  'done' if i % 2 == 0 else 'queued', '', '', '') for i in range(10000)])
            self.lib.db.commit()
        projected_sizes = []
        rows = self.lib.rows
        def observe(sql, params=()):
            result = rows(sql, params)
            projected_sizes.append(len(json.dumps(result)))
            return result
        with patch.object(self.lib, 'rows', observe), patch('import_service.json.loads', no_card):
            state = self.service.state()['tasks'][0]
            result = self.entries(page=99)
        self.assertEqual((state['selection_mode'], state['excluded_count']), ('fixed', 17))
        self.assertEqual((state['total'], state['done'], state['bytes_done']), (10000, 5000, 55000))
        self.assertEqual(len(result['entries']), 100)
        self.assertLess(max(projected_sizes), 100000)

    def test_byte_totals_preserve_integer_precision_above_float_exact_range(self):
        self.item('large-recorded-video', 'done', size=9007199254740993)
        self.item('other-recorded-video', 'duplicate', size=100)
        expected = 9007199254741093
        self.assertEqual(self.entries()['summary']['bytes_done'], expected)
        self.assertEqual(self.service.state()['tasks'][0]['bytes_done'], expected)

    def test_byte_total_overflow_is_explicit_instead_of_float_rounding(self):
        self.item('large-record', 'done', size=9223372036854775807)
        self.item('second-record', 'duplicate', size=1)
        with self.assertRaisesRegex(ValueError, '总字节数'):
            self.entries()


if __name__ == '__main__':
    unittest.main()
