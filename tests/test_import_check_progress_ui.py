from pathlib import Path
import subprocess
import unittest


class ImportCheckProgressUITests(unittest.TestCase):
    def test_reading_progress_is_stage_bound_and_not_confirmation(self):
        result = subprocess.run(
            ['node', str(Path(__file__).with_name('import_check_progress_ui.cjs'))],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Existing-file read progress UI passed', result.stdout)
