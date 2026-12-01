"""Session guarded history over isolated generated records; no device discovery."""
import json
import urllib.request
from tests.loopback_http import urlopen
import urllib.error
import unittest
from tests import test_import_ledger_http as fixture


class ImportHistoryHTTPTests(unittest.TestCase):
    setUp = fixture.ImportLedgerHTTPTests.setUp
    tearDown = fixture.ImportLedgerHTTPTests.tearDown
    records = fixture.ImportLedgerHTTPTests.records
    assert_unchanged = fixture.ImportLedgerHTTPTests.assert_unchanged

    def post(self, body, token=True, host=None, origin=None):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['X-PhotoDock-Token'] = self.token
        if host:
            headers['Host'] = host
        if origin:
            headers['Origin'] = origin
        request = urllib.request.Request(self.url + '/api/imports/task_history',
            json.dumps(body).encode(), headers=headers, method='POST')
        with urlopen(request) as response:
            return json.load(response)

    def test_old_task_remains_retrievable_after_twenty_completed_tasks(self):
        old = self.lib.rows('SELECT * FROM import_tasks WHERE id=?', (self.tid,))[0]
        for index in range(24):
            row = dict(old, id=f'{index:032x}', created='2026-10-14', status='done')
            self.lib.execute('INSERT INTO import_tasks VALUES(?,?,?,?,?,?,?,?,?,?)', tuple(row.values()))
        self.before = self.records()
        first = self.post({})
        self.assertEqual((first['total'], first['total_pages'], len(first['tasks'])), (25, 2, 20))
        second = self.post({'page': 1, 'revision': first['revision']})
        self.assertEqual(len(second['tasks']), 5)
        self.assertEqual(second['tasks'][-1]['id'], self.tid)
        self.assertEqual(second['tasks'][-1]['selection_mode'], 'fixed')
        self.assertEqual(second['tasks'][-1]['excluded_count'], 7)
        self.assertTrue(second['tasks'][-1]['needs_auth'])
        self.assertFalse(second['tasks'][-1]['can_resume'])
        self.assertNotIn('MUST_NOT_LEAK', json.dumps(first) + json.dumps(second))
        self.assertEqual(self.post({'filter': 'unfinished'})['total'], 1)
        self.assertEqual(self.post({'filter': 'completed'})['total'], 24)
        self.assertEqual(self.post({'filter': 'cancelled'})['total'], 0)
        self.assert_unchanged()

    def test_session_host_and_origin_guards_precede_history_access(self):
        for options in ({'token': False}, {'host': 'photodock.invalid'}, {'origin': 'https://photodock.invalid'}):
            with self.subTest(options=options), self.assertRaises(urllib.error.HTTPError) as error:
                self.post({}, **options)
            self.assertEqual(error.exception.code, 403)
        self.assert_unchanged()

    def test_equal_timestamp_insert_and_delete_require_explicit_reset_over_http(self):
        old = self.lib.rows('SELECT * FROM import_tasks WHERE id=?', (self.tid,))[0]
        timestamp = old['created']
        for index in range(44):
            row = dict(old, id=f'{index:032x}', created=timestamp, status='done')
            self.lib.execute('INSERT INTO import_tasks VALUES(?,?,?,?,?,?,?,?,?,?)', tuple(row.values()))
        first = self.post({})
        new_id = 'f' * 32
        row = dict(old, id=new_id, created=timestamp, status='done')
        self.lib.execute('INSERT INTO import_tasks VALUES(?,?,?,?,?,?,?,?,?,?)', tuple(row.values()))
        self.before = self.records()
        reset = self.post({'page': 1, 'revision': first['revision']})
        self.assertEqual((reset['page'], reset['total'], reset['page_requested']), (0, 46, 1))
        self.assertTrue(reset['page_reset'])
        self.assertEqual(reset['reset_reason'], 'catalog_changed')
        self.assertNotEqual(reset['revision'], first['revision'])
        self.assertEqual(reset['tasks'][0]['id'], new_id)
        pages = [reset] + [self.post({'page': page, 'revision': reset['revision']}) for page in (1, 2)]
        actual = [task['id'] for page in pages for task in page['tasks']]
        expected = [task['id'] for task in self.lib.rows('SELECT id FROM import_tasks ORDER BY created DESC,rowid DESC')]
        self.assertEqual(actual, expected)
        self.assertEqual(len(set(actual)), 46)
        self.assert_unchanged()
        self.lib.execute('DELETE FROM import_tasks WHERE id=?', (new_id,))
        self.before = self.records()
        deleted = self.post({'page': 1, 'revision': reset['revision']})
        self.assertEqual((deleted['page'], deleted['total'], deleted['reset_reason']), (0, 45, 'catalog_changed'))
        self.assertNotIn(new_id, {task['id'] for task in deleted['tasks']})
        self.assert_unchanged()

    def test_invalid_requests_and_explicit_page_reset_do_not_write(self):
        for body in ([], {'page': True}, {'page': -1}, {'page': '0'}, {'page_size': False},
                     {'page_size': 21}, {'page_size': 0}, {'filter': []}, {'filter': 'DROP TABLE assets'}):
            with self.subTest(body=body), self.assertRaises(urllib.error.HTTPError) as error:
                self.post(body)
            self.assertEqual(error.exception.code, 400)
        reset = self.post({'page': 999, 'page_size': 20})
        self.assertEqual(reset['page'], 0)
        self.assertEqual(reset['page_requested'], 999)
        self.assertTrue(reset['page_reset'])
        self.assertEqual(reset['total'], 1)
        self.assert_unchanged()

    def test_history_script_and_dialog_are_served_without_imports(self):
        with urlopen(self.url + '/import_history.js') as response:
            self.assertIn('PhotoDockImportHistory', response.read().decode())
        with urlopen(self.url) as response:
            self.assertIn('import-history-dialog', response.read().decode())
        self.assert_unchanged()


if __name__ == '__main__':
    unittest.main()
