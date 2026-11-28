import torch
import torch.nn as nn


class DiceBCELoss(nn.Module):
    """Combines Binary Cross-Entropy and Soft Dice Loss for sharp forgery masks."""

    def __init__(self, smooth: float = 1.0):
        super().__init__()
        self.bce = nn.BCEWithLogitsLoss()
        self.smooth = smooth

    def forward(self, logits: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
        bce_loss = self.bce(logits, targets)
        probs = torch.sigmoid(logits)
        probs_flat = probs.view(probs.size(0), -1)
        targets_flat = targets.view(targets.size(0), -1)

        intersection = (probs_flat * targets_flat).sum(dim=1)
        dice = (2.0 * intersection + self.smooth) / (
            probs_flat.sum(dim=1) + targets_flat.sum(dim=1) + self.smooth
        )
        dice_loss = 1.0 - dice.mean()
        return 0.5 * bce_loss + 0.5 * dice_loss


class VeriLensJointLoss(nn.Module):
    """Joint Classification + Pixel-Level Forgery Localization Loss."""

    def __init__(self, mask_weight: float = 0.5):
        super().__init__()
        self.cls_loss_fn = nn.CrossEntropyLoss()
        self.mask_loss_fn = DiceBCELoss()
        self.mask_weight = mask_weight

    def forward(self, cls_logits, mask_logits, labels, masks):
        loss_cls = self.cls_loss_fn(cls_logits, labels)
        loss_mask = self.mask_loss_fn(mask_logits, masks)
        total = loss_cls + self.mask_weight * loss_mask
        return total, loss_cls.item(), loss_mask.item()
