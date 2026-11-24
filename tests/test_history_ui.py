from pathlib import Path
import subprocess
import unittest


class HistoryUITests(unittest.TestCase):
    def test_history_navigation_and_stale_responses(self):
        result = subprocess.run(['node', str(Path(__file__).with_name('history_ui.cjs'))],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('History UI contracts passed', result.stdout)
