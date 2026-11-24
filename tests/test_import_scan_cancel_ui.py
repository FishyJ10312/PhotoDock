from pathlib import Path
import subprocess
import unittest


class ImportScanCancelUITests(unittest.TestCase):
    def test_read_only_scan_can_be_stopped_without_reviving_stale_preview(self):
        result = subprocess.run(
            ['node', str(Path(__file__).with_name('import_scan_cancel_ui.cjs'))],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Read-only scan cancellation UI passed', result.stdout)
