import numpy as np
import torch
import torch.nn as nn


class SRMConv2d(nn.Module):
    """
    Non-trainable Spatial Rich Model (SRM) high-pass filter bank.
    Suppresses semantic image content and isolates microscopic camera sensor
    noise residuals (PRNU) and tampering discontinuities.
    """

    def __init__(self, in_channels: int = 3):
        super().__init__()
        self.in_channels = in_channels
        self.conv = nn.Conv2d(
            in_channels, 3, kernel_size=5, stride=1, padding=2, bias=False
        )
        self._init_srm_weights()
        for param in self.conv.parameters():
            param.requires_grad = False

    def _init_srm_weights(self):
        # 3 classic SRM high-pass kernels (normalized to 5x5)
        f1 = np.array([
            [0, 0, 0, 0, 0],
            [0, -1, 2, -1, 0],
            [0, 2, -4, 2, 0],
            [0, -1, 2, -1, 0],
            [0, 0, 0, 0, 0],
        ], dtype=np.float32) / 4.0

        f2 = np.array([
            [-1, 2, -2, 2, -1],
            [2, -6, 8, -6, 2],
            [-2, 8, -12, 8, -2],
            [2, -6, 8, -6, 2],
            [-1, 2, -2, 2, -1],
        ], dtype=np.float32) / 12.0

        f3 = np.array([
            [0, 0, 0, 0, 0],
            [0, 0, 0, 0, 0],
            [0, 1, -2, 1, 0],
            [0, 0, 0, 0, 0],
            [0, 0, 0, 0, 0],
        ], dtype=np.float32) / 2.0

        kernels = np.stack([f1, f2, f3], axis=0)  # (3, 5, 5)
        # Repeat across input RGB channels: (3, in_channels, 5, 5)
        weights = np.repeat(kernels[:, np.newaxis, :, :], self.in_channels, axis=1)
        weights = weights / float(self.in_channels)

        with torch.no_grad():
            self.conv.weight.copy_(torch.from_numpy(weights))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # Clamp noise residual to prevent extreme outlier spikes
        residual = self.conv(x)
        return torch.clamp(residual, -3.0, 3.0)
