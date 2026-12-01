from pathlib import Path
import subprocess
import unittest


class LibraryUITests(unittest.TestCase):
    def test_single_ack_after_close_keeps_newer_filter(self):
        result=subprocess.run(['node',str(Path(__file__).with_name('single_rating_races.cjs')),'filter'],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_single_ack_after_close_keeps_page_and_rejects_stale_notes(self):
        result=subprocess.run(['node',str(Path(__file__).with_name('single_rating_races.cjs')),'page'],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_batch_ack_keeps_newer_filter_and_consistent_counts(self):
        result=subprocess.run(['node',str(Path(__file__).with_name('batch_filter_race.cjs'))],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_batch_ack_keeps_pending_page_and_rejects_stale_notes(self):
        result=subprocess.run(['node',str(Path(__file__).with_name('batch_pending_page.cjs'))],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_paging_filter_races_and_cross_page_selection(self):
        result=subprocess.run(['node',str(Path(__file__).with_name('library_ui.cjs'))],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('Library UI passed',result.stdout)
