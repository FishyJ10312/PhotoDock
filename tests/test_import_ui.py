from pathlib import Path
import subprocess
import unittest


class ImportUITests(unittest.TestCase):
    def test_explicit_import_and_async_connection_controls(self):
        result = subprocess.run(
            ['node', str(Path(__file__).with_name('imports_ui.cjs'))],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Import UI contracts passed', result.stdout)
