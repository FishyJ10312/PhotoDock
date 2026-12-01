from pathlib import Path
import subprocess
import unittest


class ImportPreparationUITests(unittest.TestCase):
    def test_preparation_is_not_media_completion_and_remains_cancellable(self):
        result = subprocess.run(
            ['node', str(Path(__file__).with_name('import_preparation_ui.cjs'))],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Import preparation UI passed', result.stdout)
