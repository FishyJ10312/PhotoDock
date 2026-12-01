import unittest
from control_fixtures import fixtures
from photometric_observations import track_native


class PhotometricCompletionTest(unittest.TestCase):
    def test_iteration_limit_is_unknown_not_a_completed_native_observation(self):
        case=fixtures()[3];p=case['reference']['points']
        _,valid,_=track_native(case['reference']['gray'],case['source']['gray'],p,p.copy(),max_iterations=1)
        self.assertFalse(valid.any())


if __name__=='__main__':unittest.main()
