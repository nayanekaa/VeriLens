import unittest
import torch
from src.srm_filters import SRMConv2d


class TestSRMFilters(unittest.TestCase):
    def setUp(self):
        self.srm = SRMConv2d(in_channels=3)

    def test_output_shape(self):
        x = torch.randn(2, 3, 256, 256)
        out = self.srm(x)
        self.assertEqual(out.shape, (2, 3, 256, 256))

    def test_parameters_frozen(self):
        for param in self.srm.parameters():
            self.assertFalse(param.requires_grad, "SRM filter weights must be frozen/non-trainable.")

    def test_clamping_bounds(self):
        x = torch.randn(2, 3, 64, 64) * 100.0
        out = self.srm(x)
        self.assertTrue((out >= -3.0).all().item())
        self.assertTrue((out <= 3.0).all().item())

    def test_single_channel_support(self):
        srm_1ch = SRMConv2d(in_channels=1)
        x = torch.randn(1, 1, 128, 128)
        out = srm_1ch(x)
        self.assertEqual(out.shape, (1, 3, 128, 128))


if __name__ == "__main__":
    unittest.main()
