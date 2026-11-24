import unittest
import numpy as np
from conditional_sampler import joint_gate


class ConditionalSampler(unittest.TestCase):
    def fixture(self):
        y, x = np.indices((16, 18))
        base = np.repeat((.15 + x[..., None] / 100 + y[..., None] / 200), 3, axis=-1).astype(np.float32)
        p = np.repeat(base[None], 3, axis=0)
        e = np.ones(p.shape[:-1], bool)
        d = np.zeros(base.shape[:2], bool); d[3:12, 3:13] = True
        return p, e, d, base

    def test_whole_domain_join_error_is_rejected_including_external_boundary(self):
        p, e, d, base = self.fixture()
        self.assertTrue(joint_gate(p, e, d, base)['accepted'])
        bad = base.copy(); bad[d] += .05
        r = joint_gate(p, e, d, bad)
        self.assertFalse(r['accepted'])
        self.assertGreater(r['maximum_join_codes'], 2)
        self.assertEqual(r['missing_three_view_edges'], 0)

    def test_missing_source_at_one_internal_or_external_edge_is_not_skipped(self):
        p, e, d, base = self.fixture()
        for y, x in [(6, 7), (2, 3)]:
            with self.subTest(position=(y, x)):
                actual = e.copy(); actual[2, y, x] = False
                r = joint_gate(p, actual, d, base)
                self.assertFalse(r['accepted'])
                self.assertGreater(r['missing_three_view_edges'], 0)
                self.assertEqual(r['reason'], 'joint_lacks_three_actual_views')


if __name__ == '__main__':
    unittest.main()
