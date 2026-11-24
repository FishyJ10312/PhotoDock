import tempfile
import unittest
from pathlib import Path
import numpy as np
from scoped_transport import store_transport


class ScopedTransport(unittest.TestCase):
    def test_changed_surface_cannot_reuse_geometry_cache_or_expose_native_only_pixels(self):
        rgb = np.arange(240, dtype=np.float32).reshape(8, 10, 3) / 240
        excluded = np.zeros((8, 10), bool)
        keep = excluded.copy()
        native = np.ones((8, 10), bool)
        first = excluded.copy(); first[2:5, 2:5] = True
        second = excluded.copy(); second[2:5, 5:8] = True
        binding = dict(source_id='s', source_sha256='fixed-source-sha', reference_id='r',
                       base_matrix=np.eye(3).tolist(), delta_matrix=np.eye(3).tolist(),
                       origin=[0, 0], geometry_method_sha256='fixed-method-sha')
        with tempfile.TemporaryDirectory() as temp:
            a, _ = store_transport(temp, rgb, excluded, keep, native, first, binding)
            before = {p.name: p.read_bytes() for p in a.iterdir()}
            b, _ = store_transport(temp, rgb, excluded, keep, native, second, binding)
            self.assertNotEqual(a, b)
            self.assertTrue(np.array_equal(np.load(a / 'valid.npy'), first))
            self.assertTrue(np.array_equal(np.load(b / 'valid.npy'), second))
            self.assertFalse(np.load(b / 'valid.npy')[0, 0])
            self.assertTrue(np.load(b / 'native-valid.npy')[0, 0])
            self.assertTrue(np.array_equal(np.load(b / 'rgb.npy'), rgb))
            self.assertEqual({p.name: p.read_bytes() for p in a.iterdir()}, before)
            retry, _ = store_transport(temp, rgb, excluded, keep, native, second, binding)
            self.assertEqual(retry, b)
            np.save(b / 'valid.npy', native)
            with self.assertRaisesRegex(ValueError, 'payload changed'):
                store_transport(temp, rgb, excluded, keep, native, second, binding)


if __name__ == '__main__':
    unittest.main()
