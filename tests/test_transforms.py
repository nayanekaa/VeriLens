import unittest
import torch
from PIL import Image
from src.transforms import (
    compute_fft_spectrum,
    extract_forensic_metadata,
    apply_jpeg_compression,
    SocialMediaLaundering,
)


class TestTransforms(unittest.TestCase):
    def setUp(self):
        self.test_img = Image.new("RGB", (256, 256), color=(128, 64, 200))

    def test_fft_spectrum_shape_and_bounds(self):
        fft_tensor = compute_fft_spectrum(self.test_img, size=(256, 256))
        self.assertEqual(fft_tensor.shape, (1, 256, 256))
        self.assertTrue(torch.is_tensor(fft_tensor))
        self.assertGreaterEqual(fft_tensor.min().item(), 0.0)
        self.assertLessEqual(fft_tensor.max().item(), 1.0)

    def test_forensic_metadata_extraction(self):
        vec, info = extract_forensic_metadata(self.test_img, ela_quality=90)
        self.assertEqual(vec.shape, (6,))
        self.assertIn("ela_mean", info)
        self.assertIn("ela_std", info)
        self.assertIn("has_exif", info)
        self.assertIsInstance(info["has_exif"], bool)

    def test_jpeg_compression(self):
        compressed = apply_jpeg_compression(self.test_img, quality=50)
        self.assertEqual(compressed.size, self.test_img.size)
        self.assertEqual(compressed.mode, "RGB")

    def test_social_media_laundering(self):
        pipeline = SocialMediaLaundering(
            jpeg_prob=1.0,
            jpeg_quality_range=(50, 70),
            blur_prob=1.0,
            resize_prob=1.0,
        )
        laundered = pipeline(self.test_img)
        self.assertEqual(laundered.size, self.test_img.size)
        self.assertEqual(laundered.mode, "RGB")


if __name__ == "__main__":
    unittest.main()
