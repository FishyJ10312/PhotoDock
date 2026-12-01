from pathlib import Path
import subprocess
import unittest


class ImportSelectionUITests(unittest.TestCase):
    def test_full_scan_selection_pagination_and_reconnection_controls(self):
        result = subprocess.run(
            ['node', str(Path(__file__).with_name('import_selection_ui.cjs'))],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Import selection UI passed', result.stdout)
