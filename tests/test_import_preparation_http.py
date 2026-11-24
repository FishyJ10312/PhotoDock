"""Read-only HTTP projection of preparation, separate from media completion."""
import json
import urllib.request
import unittest
from tests import test_import_ledger_http as fixture


class ImportPreparationHTTPTests(unittest.TestCase):
    setUp = fixture.ImportLedgerHTTPTests.setUp
    tearDown = fixture.ImportLedgerHTTPTests.tearDown
    records = fixture.ImportLedgerHTTPTests.records
    assert_unchanged = fixture.ImportLedgerHTTPTests.assert_unchanged
    post = fixture.ImportLedgerHTTPTests.post

    def get(self):
        with urllib.request.urlopen(self.url + '/api/imports/state') as response:
            return json.load(response)

    def history(self):
        request = urllib.request.Request(self.url + '/api/imports/task_history', b'{}',
            headers={'Content-Type': 'application/json', 'X-PhotoDock-Token': self.token}, method='POST')
        with urllib.request.urlopen(request) as response:
            return json.load(response)

    def seed_progress(self, stage, checked, total):
        token = self.service._phase(self.tid, 'preparing')
        with self.service.progress_lock:
            self.service.progress[self.tid]['preparation'] = {
                'stage': stage, 'checked': checked, 'total': total,
                'progress': checked/max(1, total), 'measurement': 'ledger_entries_checked'}
        return token

    def test_entry_preparation_projects_consistently_without_media_completion_or_writes(self):
        self.seed_progress('entries', 4, 4)
        detail = self.post({'id': self.tid})
        state = self.get()['tasks'][0]
        history = self.history()['tasks'][0]
        for task in (detail['task'], state, history):
            self.assertEqual(task['phase'], 'preparing')
            self.assertIsNone(task['current_file'])
            self.assertEqual(task['preparation'], {'stage': 'entries', 'checked': 4, 'total': 4,
                'progress': 1.0, 'measurement': 'ledger_entries_checked'})
            self.assertEqual((task['done'], task['duplicates'], task['total']), (1, 0, 4))
            self.assertEqual(task['selection_mode'], 'fixed')
        self.assertEqual(detail['summary']['completed'], 1)
        self.assert_unchanged()

    def test_stage_switch_and_task_pause_do_not_preserve_previous_percentage(self):
        self.seed_progress('entries', 4, 4)
        self.seed_progress('scope', 0, 4)
        task = self.get()['tasks'][0]
        self.assertEqual(task['preparation']['stage'], 'scope')
        self.assertEqual((task['preparation']['checked'], task['preparation']['progress']), (0, 0))
        self.service.control({'id': self.tid, 'action': 'pause'})
        self.assertIsNone(self.get()['tasks'][0].get('preparation'))
        self.service._phase(self.tid, 'rescanning')
        task = self.post({'id': self.tid})['task']
        self.assertEqual(task['phase'], 'rescanning')
        self.assertIsNone(task.get('preparation'))
        self.assertEqual((task['done'], task['total']), (1, 4))
        self.assert_unchanged()


if __name__ == '__main__':
    unittest.main()
