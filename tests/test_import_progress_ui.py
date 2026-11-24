from pathlib import Path
import subprocess
import unittest


class ImportProgressUITests(unittest.TestCase):
    def test_file_progress_is_separate_from_verified_archive_progress(self):
        result = subprocess.run(
            ['node', str(Path(__file__).with_name('import_progress_ui.cjs'))],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Import progress UI passed', result.stdout)
