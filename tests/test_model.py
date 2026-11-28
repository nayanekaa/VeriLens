import unittest
import torch
from src.model import VeriLensNet
from src.losses import VeriLensJointLoss


class TestModelArchitecture(unittest.TestCase):
    def setUp(self):
        self.batch_size = 2
        self.rgb = torch.randn(self.batch_size, 3, 256, 256)
        self.fft = torch.randn(self.batch_size, 1, 256, 256)
        self.meta = torch.randn(self.batch_size, 6)

    def test_full_model_forward(self):
        model = VeriLensNet(pretrained=False, ablation="full")
        model.eval()
        with torch.no_grad():
            out = model(self.rgb, self.fft, self.meta)

        self.assertIn("cls_logits", out)
        self.assertIn("mask_logits", out)
        self.assertIn("modality_weights", out)
        self.assertIn("srm_residual", out)

        self.assertEqual(out["cls_logits"].shape, (self.batch_size, 2))
        self.assertEqual(out["mask_logits"].shape, (self.batch_size, 1, 256, 256))
        self.assertEqual(out["modality_weights"].shape, (self.batch_size, 4))
        self.assertEqual(out["srm_residual"].shape, (self.batch_size, 3, 256, 256))

        # Check modality weights sum to 1.0 (softmax)
        weight_sums = out["modality_weights"].sum(dim=1)
        torch.testing.assert_close(weight_sums, torch.ones_like(weight_sums), rtol=1e-4, atol=1e-4)

    def test_ablation_modes(self):
        for mode in ["rgb_only", "rgb_fft", "full"]:
            model = VeriLensNet(pretrained=False, ablation=mode)
            model.eval()
            with torch.no_grad():
                out = model(self.rgb, self.fft, self.meta)
            self.assertEqual(out["cls_logits"].shape, (self.batch_size, 2))

    def test_joint_loss(self):
        criterion = VeriLensJointLoss(mask_weight=0.5)
        cls_logits = torch.randn(self.batch_size, 2)
        mask_logits = torch.randn(self.batch_size, 1, 256, 256)
        labels = torch.tensor([0, 1], dtype=torch.long)
        masks = torch.zeros(self.batch_size, 1, 256, 256)

        total_loss, cls_l, mask_l = criterion(cls_logits, mask_logits, labels, masks)
        self.assertTrue(torch.is_tensor(total_loss))
        self.assertGreater(total_loss.item(), 0.0)


if __name__ == "__main__":
    unittest.main()
