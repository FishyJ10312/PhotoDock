from pathlib import Path
import sys, unittest
Q = Path(__file__).resolve().parent; W = Q.parents[1]
sys.path[:0] = [str(W), str(Q.parent / 'v0613-shared-surfaces')]
import numpy as np
from imaging import linear
from native_context import observe_context


class NativeContext(unittest.TestCase):
    def test_outside_observation_does_not_expand_output_or_mutate_source(self):
        rgb = np.random.default_rng(615).integers(25, 220, (192, 256, 3), dtype=np.uint8)
        fg = np.zeros((192, 256), bool); fg[70:120, 90:130] = True
        unknown = np.zeros_like(fg); unknown[130:160, 150:180] = True
        before = rgb.copy(); mask = fg.copy(); allowed = np.ones((60, 80), bool); allowed[20:25, 20:25] = False
        result = observe_context(rgb, fg, None, unknown, allowed, [80, 60, 160, 120])
        np.testing.assert_array_equal(result['pixels'], linear(rgb))
        np.testing.assert_array_equal(rgb, before); np.testing.assert_array_equal(fg, mask)
        self.assertTrue(result['candidate_visible'][10, 10])
        self.assertFalse(result['candidate_visible'][80, 100])
        self.assertFalse(result['candidate_visible'][140, 160])
        self.assertFalse(result['candidate_visible'][82, 102])
        self.assertFalse(result['source_foreground_classification_changed'])
        self.assertTrue(result['new_context_not_certified_clean_colour'])


if __name__ == '__main__':
    unittest.main()
