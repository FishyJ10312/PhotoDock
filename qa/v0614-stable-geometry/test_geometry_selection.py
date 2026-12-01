"""Regression contracts for a selector, not object-detection accuracy tests."""
import copy
import unittest
from pathlib import Path
import sys
sys.path[:0] = [str(Path(__file__).resolve().parent.parent / 'v0613-shared-surfaces')]
import cv2
import numpy as np
from geometry_selection import select_geometry as choose, evidence_digest


def select_geometry(m, f, shape, *, expected_digest=None):
    return choose(m, f, shape, expected_digest=evidence_digest(m, f, shape) if expected_digest is None else expected_digest)


def fixture(original_shift=0., correction=None):
    y, x = np.mgrid[12:245:24, 12:245:24]
    ref = np.column_stack((x.ravel(), y.ravel())).astype(np.float32)
    src = ref + np.array([original_shift, 0], np.float32)
    m = dict(src=src, ref=ref, reverse_src=src.copy(), reverse_ref=ref.copy(),
             reference_indices=np.arange(len(ref), dtype=np.int32), cycles=np.zeros(len(ref), np.float32))
    train = np.flatnonzero(((np.floor(ref[:, 0] / 64) + np.floor(ref[:, 1] / 64)) % 2) == 0)
    held = np.flatnonzero(~np.isin(np.arange(len(ref)), train))
    hull = cv2.convexHull(ref[train])[:, 0]
    assigned = np.array([i for i in held if cv2.pointPolygonTest(hull, tuple(float(v) for v in ref[i]), False) >= 0])
    shift = -original_shift if correction is None else correction
    candidate = np.array([[1, 0, shift], [0, 1, 0]], float)
    reverse = np.array([[1, 0, -shift], [0, 1, 0]], float)
    model = dict(matrix=candidate.tolist(), reverse=reverse.tolist(), discovery_indices=train.tolist(),
                 discovery_reference_ids=train.tolist(), holdout_indices=assigned.tolist(), accepted=False)
    fields = dict(models=[model], training_points=ref[train].tolist(), training_labels=[0] * len(train),
                  hulls=[hull.tolist()], source_measurements=len(ref))
    return m, fields


class GeometrySelection(unittest.TestCase):
    def test_worse_new_fit_cannot_discard_good_original(self):
        m, f = fixture(0, .75); original = copy.deepcopy(f); points = {k: v.copy() for k, v in m.items()}
        out = select_geometry(m, f, (256, 256)); plane = out['models'][0]
        self.assertEqual(plane['selection'], 'original')
        np.testing.assert_array_equal(plane['matrix'], np.eye(3))
        self.assertTrue(plane['accepted'])
        self.assertFalse(plane['comparison']['candidate']['accepted'])
        self.assertEqual(out['hulls'], f['hulls']); self.assertEqual(out['training_labels'], f['training_labels'])
        self.assertEqual(f, original)
        for k in m:
            np.testing.assert_array_equal(m[k], points[k])

    def test_qualified_original_wins_even_if_new_error_is_lower(self):
        m, f = fixture(.125)
        out = select_geometry(m, f, (256, 256))['models'][0]
        self.assertTrue(out['comparison']['candidate']['accepted'])
        self.assertEqual(out['selection'], 'original')

    def test_invalid_candidate_cannot_abort_or_discard_valid_original(self):
        m, f = fixture(); f['models'][0]['matrix'][0][0] = float('nan')
        out = select_geometry(m, f, (256, 256))['models'][0]
        self.assertEqual(out['selection'], 'original')
        self.assertEqual(out['comparison']['candidate']['reason'], 'invalid_residual_geometry')

    def test_only_qualified_new_geometry_can_replace_unqualified_original(self):
        m, f = fixture(.8)
        out = select_geometry(m, f, (256, 256))['models'][0]
        self.assertEqual(out['selection'], 'candidate')
        self.assertFalse(out['comparison']['original']['accepted'])
        self.assertTrue(out['comparison']['candidate']['accepted'])

    def test_both_bad_rejects_sampling_without_changing_foreground(self):
        m, f = fixture(.8, -.2)
        out = select_geometry(m, f, (256, 256))
        self.assertEqual(out['models'][0]['selection'], 'none')
        self.assertFalse(out['accepted'])
        self.assertFalse(out['foreground_classification_changed'])
        self.assertNotIn('excluded', out)

    def test_measured_cycle_cannot_be_replaced_by_inverse_identity(self):
        m, f = fixture(); m['cycles'][:] = .301
        out = select_geometry(m, f, (256, 256))
        self.assertFalse(out['accepted'])
        self.assertEqual(out['models'][0]['comparison']['original']['reason'], 'observed_cycle_exceeds_point_three')

    def test_one_omitted_hard_holdout_point_rejects_the_evidence_contract(self):
        m, f = fixture(); frozen = evidence_digest(m, f, (256, 256))
        f['models'][0]['holdout_indices'] = f['models'][0]['holdout_indices'][:-1]
        with self.assertRaisesRegex(ValueError, 'complete spatial holdout'):
            select_geometry(m, f, (256, 256), expected_digest=frozen)

    def test_original_at_exact_half_pixel_does_not_need_new_fit(self):
        m, f = fixture(.5)
        out = select_geometry(m, f, (256, 256))['models'][0]
        self.assertEqual(out['selection'], 'original')
        self.assertLessEqual(out['comparison']['original']['maximum_holdout_px'], .5)

    def test_single_bad_discovery_or_holdout_cannot_hide_in_rmse(self):
        for role in ['discovery_indices', 'holdout_indices']:
            with self.subTest(role=role):
                m, f = fixture(); index = f['models'][0][role][0]
                m['src'][index, 0] += .7; m['reverse_src'][index, 0] += .7
                out = select_geometry(m, f, (256, 256))
                self.assertFalse(out['accepted'])

    def test_missing_two_dimensional_holdout_blocks_both(self):
        m, f = fixture()
        # Keep all spatially assigned points, but use a one-row layout.
        m['src'][:, 1] = 100; m['ref'][:, 1] = 100
        m['reverse_src'][:, 1] = 100; m['reverse_ref'][:, 1] = 100
        ref = m['reverse_ref']; train = np.flatnonzero(((np.floor(ref[:, 0] / 64) + np.floor(ref[:, 1] / 64)) % 2) == 0)
        held = np.flatnonzero(~np.isin(np.arange(len(ref)), train))
        hull = cv2.convexHull(ref[train])[:, 0]
        f.update(training_points=ref[train].tolist(), training_labels=[0] * len(train), hulls=[hull.tolist()])
        assigned = [int(i) for i in held if cv2.pointPolygonTest(hull, tuple(float(v) for v in ref[i]), False) >= 0]
        f['models'][0].update(discovery_indices=train.tolist(), discovery_reference_ids=train.tolist(), holdout_indices=assigned)
        out = select_geometry(m, f, (256, 256))
        self.assertFalse(out['accepted'])


if __name__ == '__main__':
    unittest.main()
