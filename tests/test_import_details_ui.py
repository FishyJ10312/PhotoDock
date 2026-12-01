from pathlib import Path
import subprocess
import unittest


class ImportDetailsUITests(unittest.TestCase):
    def test_explicit_ledger_pagination_stale_requests_and_focus(self):
        result = subprocess.run(
            ['node', str(Path(__file__).with_name('import_details_ui.cjs'))],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Import task details UI passed', result.stdout)
