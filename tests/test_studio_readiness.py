import subprocess
import unittest
from pathlib import Path


class StudioReadinessTests(unittest.TestCase):
    def check(self, case):
        result=subprocess.run(['node',str(Path(__file__).with_name('studio_readiness.cjs')),case],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_mode_specific_selection_counts(self): self.check('counts')
    def test_unsupported_and_missing_assets(self): self.check('formats')
    def test_group_rescue_plan_drives_readiness_and_payload(self): self.check('group_rescue')
    def test_loading_failure_and_region_requirements(self): self.check('regions')
    def test_polling_busy_offline_and_version_state(self): self.check('poll_and_busy')
    def test_poll_cannot_unlock_pending_submit_or_create_duplicate(self): self.check('submit_race')

    def test_people_cleanup_scope_and_water_preservation_controls(self): self.check('people')
