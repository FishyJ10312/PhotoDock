"""Source-bound brush UI contracts using generated coordinates only."""
from pathlib import Path
import subprocess
import unittest


class BrushEditorTests(unittest.TestCase):
    def check(self, case):
        result = subprocess.run(['node', str(Path(__file__).with_name('brush_editor.cjs')), case],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Brush editor contracts passed: ' + case, result.stdout)

    def test_source_bound_immutable_confirmed_vectors_and_budgets(self):
        self.check('draft')

    def test_actual_editor_paint_erase_zoom_pan_confirmation_and_submit_lock(self):
        self.check('component')

    def test_late_image_callbacks_and_normalized_geometry(self):
        self.check('loading')
