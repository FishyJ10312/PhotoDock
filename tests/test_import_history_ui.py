from pathlib import Path
import subprocess
import unittest


class ImportHistoryUITests(unittest.TestCase):
    def test_history_pagination_controls_and_dialog_focus(self):
        result = subprocess.run(
            ['node', str(Path(__file__).with_name('import_history_ui.cjs'))],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Import task history UI passed', result.stdout)
