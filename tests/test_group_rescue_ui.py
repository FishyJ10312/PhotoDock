import subprocess, unittest
from pathlib import Path


class GroupRescueUITests(unittest.TestCase):
    def check(self, name):
        result = subprocess.run(['node', str(Path(__file__).with_name('group_rescue_ui.cjs')), name],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_recommended_sources_become_replacements(self): self.check('recommend')
    def test_photographer_can_change_or_keep_each_person(self): self.check('choose')
    def test_reordering_frames_discards_stale_plan(self): self.check('selection_change')
    def test_manual_rectangles_with_their_own_source(self): self.check('manual')
    def test_manual_rectangle_warns_about_closed_or_turned_source_face(self): self.check('manual_source_warning')
    def test_more_than_ten_frames_is_refused(self): self.check('too_many_frames')
    def test_face_region_matches_backend(self): self.check('region')
    def test_rescue_choices_survive_a_saved_draft(self): self.check('draft_snapshot')


if __name__ == '__main__':
    unittest.main()
