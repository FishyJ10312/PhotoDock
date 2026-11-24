import subprocess
import unittest
from pathlib import Path


class StudioUIV04Tests(unittest.TestCase):
    def check_contract(self, case):
        script = Path(__file__).with_name('studio_ui_v04.cjs')
        result = subprocess.run(['node', str(script), case], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Studio UI contract passed: ' + case, result.stdout)

    def test_main_image_out_of_order_load_keeps_selected_main(self):
        self.check_contract('out_of_order')

    def test_clear_selection_invalidates_pending_load(self):
        self.check_contract('clear_callback')

    def test_pending_image_blocks_roi_and_failed_load_can_retry(self):
        self.check_contract('pending_controls')
