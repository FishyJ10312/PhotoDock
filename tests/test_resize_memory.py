"""Output compatibility of earlier release when eagerly freeing decoded images."""
import hashlib
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms
from imaging import read_rgb
from tests.baselines.resize_baseline_v041 import read_rgb as previous_read_rgb


class ResizeMemoryTests(unittest.TestCase):
    def assert_matches_previous(self, path):
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        for side in (1, 37, 124, 249, 4000):
            with self.subTest(file=path.name, max_side=side):
                expected = previous_read_rgb(path, side)
                actual = read_rgb(path, side)
                np.testing.assert_array_equal(actual, expected)
                self.assertTrue(actual.flags.owndata)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)

    def test_rgb_alpha_palette_gray_and_16bit_equal_previous_at_all_scales(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = np.random.default_rng(211).integers(0, 256, (173, 249, 3), dtype=np.uint8)
            rgb = Image.fromarray(a)
            modes = [('RGB', rgb), ('RGBA', rgb.convert('RGBA')), ('P', rgb.convert('P')),
                     ('L', rgb.convert('L')), ('I16', Image.fromarray(a[:, :, 0].astype(np.uint16)*257))]
            for name, image in modes:
                path = Path(tmp)/(name+'.png'); image.save(path)
                self.assert_matches_previous(path)
            path = Path(tmp)/'rgb.jpg'; rgb.save(path, quality=95)
            self.assert_matches_previous(path)

    def test_all_exif_orientations_and_lab_profile_equal_previous(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = np.random.default_rng(212).integers(0, 256, (173, 249, 3), dtype=np.uint8)
            rgb = Image.fromarray(a)
            for orientation in range(1, 9):
                exif = Image.Exif(); exif[274] = orientation
                path = Path(tmp)/f'orientation-{orientation}.png'; rgb.save(path, exif=exif)
                self.assert_matches_previous(path)
            srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB'))
            lab = ImageCms.ImageCmsProfile(ImageCms.createProfile('LAB'))
            image = ImageCms.profileToProfile(rgb, srgb, lab, outputMode='LAB')
            path = Path(tmp)/'lab.tif'; image.save(path, icc_profile=lab.tobytes())
            self.assert_matches_previous(path)

    def test_multiframe_tiff_returns_independent_first_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'frames.tif'
            Image.new('RGB', (249, 173), (75, 130, 240)).save(path, save_all=True,
                append_images=[Image.new('RGB', (249, 173), 'black')])
            self.assert_matches_previous(path)
            result = read_rgb(path)
            # Output remains usable without the input file or Pillow objects.
            path.unlink()
            np.testing.assert_array_equal(result, np.broadcast_to([75, 130, 240], result.shape))


if __name__ == '__main__':
    unittest.main()
