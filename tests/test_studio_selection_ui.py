from pathlib import Path
import subprocess
import unittest


class StudioSelectionUITests(unittest.TestCase):
    def test_real_strip_mutations_reference_cache_and_acknowledgement(self):
        result = subprocess.run(
            ['node', str(Path(__file__).with_name('studio_selection_ui.cjs'))],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Studio selection UI passed', result.stdout)
