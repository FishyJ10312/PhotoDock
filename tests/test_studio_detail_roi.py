from pathlib import Path
import subprocess
import unittest


class StudioDetailROIUITests(unittest.TestCase):
    def check_contract(self, case):
        result = subprocess.run(
            ['node', str(Path(__file__).with_name('studio_detail_roi.cjs')), case],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Detail ROI UI contract passed: ' + case, result.stdout)

    def test_default_availability_and_legacy_dom(self):
        self.check_contract('eligibility')

    def test_purpose_switching_and_drag_release(self):
        self.check_contract('purpose')

    def test_real_canvas_area_and_invalid_roi_guards(self):
        self.check_contract('region_limits')

    def test_main_epoch_and_source_order_keep_the_right_roi(self):
        self.check_contract('main_and_order')

    def test_immutable_submission_and_old_preview_identity(self):
        self.check_contract('snapshot_preview')
