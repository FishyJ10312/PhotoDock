import subprocess,unittest
from pathlib import Path

class AlignmentFailuresUITests(unittest.TestCase):
 def check(self,name):
  result=subprocess.run(['node',str(Path(__file__).with_name('alignment_failures_ui.cjs')),name],capture_output=True,text=True,timeout=10)
  self.assertEqual(result.returncode,0,result.stdout+result.stderr)
 def test_exclude_removes_only_failed_frames_and_asks_to_recompute(self):self.check('exclude')
 def test_review_opens_failed_frame_beside_main_image(self):self.check('review')
 def test_changed_selection_hides_exclusion(self):self.check('changed_selection')
 def test_too_few_frames_offers_review_only(self):self.check('not_excludable')
 def test_file_names_are_escaped(self):self.check('escaped')

if __name__=='__main__':unittest.main()
