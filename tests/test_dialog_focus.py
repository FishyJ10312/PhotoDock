from pathlib import Path
import subprocess
import unittest


class DialogFocusTests(unittest.TestCase):
    def run_contract(self, mode, expected):
        result = subprocess.run(['node', str(Path(__file__).with_name('dialog_focus.cjs')), mode],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(expected, result.stdout)

    def test_history_and_compare_tab_boundaries(self):
        self.run_contract('tabs', 'Dialog focus contracts passed')

    def test_history_paging_focus_does_not_steal_nested_or_cancelled_focus(self):
        self.run_contract('pagination', 'History paging focus contracts passed')
