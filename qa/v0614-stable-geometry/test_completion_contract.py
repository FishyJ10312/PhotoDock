import copy, unittest
from completion_contract import validate_complete_transport


class CompletionContract(unittest.TestCase):
    def fixture(self):
        return dict(scene='b', only_source=None, input_contract_before_after_equal=True,
                    input_contract_fingerprint='fixed',
                    payload_files={name: '0' * 64 for name in ['pixels.npy', 'eligible.npy', 'required.npy']})

    def test_only_complete_full_scene_manifest_can_authorize_all_three_payloads(self):
        good = self.fixture(); before = copy.deepcopy(good)
        self.assertEqual(validate_complete_transport(good, 'b', 'fixed'), good['payload_files'])
        self.assertEqual(good, before)
        for override in [dict(payload_files={}), dict(payload_files={'pixels.npy': '0' * 64}),
                         dict(only_source=21), dict(scene='a'), dict(input_contract_before_after_equal='yes'),
                         dict(input_contract_fingerprint='stale')]:
            with self.subTest(override=override):
                bad = dict(good, **override)
                with self.assertRaisesRegex(ValueError, 'incomplete or wrong-kind'):
                    validate_complete_transport(bad, 'b', 'fixed')

    def test_additional_unverified_payload_cannot_change_the_manifest_kind(self):
        bad = self.fixture(); bad['payload_files']['unknown.npy'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'incomplete or wrong-kind'):
            validate_complete_transport(bad, 'b', 'fixed')


if __name__ == '__main__':
    unittest.main()
