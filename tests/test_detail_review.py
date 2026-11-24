import subprocess
import unittest
from pathlib import Path


class DetailReviewTests(unittest.TestCase):
    def test_full_coverage_navigation_and_honest_clean_review(self):
        result = subprocess.run(['node', str(Path(__file__).with_name('detail_review.cjs'))],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('zero-fallback warning', result.stdout)
