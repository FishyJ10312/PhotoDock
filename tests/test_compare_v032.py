import subprocess
import unittest
from pathlib import Path


class CompareV032Tests(unittest.TestCase):
    def test_viewer_geometry_keyboard_refresh_and_release_contract(self):
        script=Path(__file__).with_name('compare_v032.cjs')
        result=subprocess.run(['node',str(script)],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('Comparison contracts passed',result.stdout)
