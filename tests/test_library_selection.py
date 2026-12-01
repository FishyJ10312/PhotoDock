from pathlib import Path
import subprocess
import unittest


class LibrarySelectionTests(unittest.TestCase):
    def test_selection_refresh_keeps_focus_reference_and_region(self):
        result = subprocess.run(['node', str(Path(__file__).with_name('library_selection.cjs'))],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Library selection contracts passed', result.stdout)
