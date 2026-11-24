from pathlib import Path
import hashlib, tempfile, unittest
from verified_inputs import verify_file


class InputIdentity(unittest.TestCase):
    def test_same_size_changed_input_is_rejected_without_rewriting_it(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / 'public-mask-copy'; p.write_bytes(b'original')
            expected = hashlib.sha256(p.read_bytes()).hexdigest()
            self.assertEqual(verify_file(p, expected), expected)
            p.write_bytes(b'changed!'); current = p.read_bytes()
            with self.assertRaisesRegex(ValueError, 'frozen research input changed'):
                verify_file(p, expected)
            self.assertEqual(p.read_bytes(), current)


if __name__ == '__main__':
    unittest.main()
