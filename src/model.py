import torch
import torch.nn as nn
import torch.nn.functional as F
import torchvision.models as models
from src.srm_filters import SRMConv2d


class LightweightBranchCNN(nn.Module):
    """Compact CNN for extracting representations from SRM noise or 2D FFT spectra."""

    def __init__(self, in_channels: int, out_dim: int = 128):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(in_channels, 32, kernel_size=3, stride=2, padding=1),
            nn.BatchNorm2d(32),
            nn.ReLU(inplace=True),
            nn.Conv2d(32, 64, kernel_size=3, stride=2, padding=1),
            nn.BatchNorm2d(64),
            nn.ReLU(inplace=True),
            nn.Conv2d(64, 128, kernel_size=3, stride=2, padding=1),
            nn.BatchNorm2d(128),
            nn.ReLU(inplace=True),
        )
        self.pool = nn.AdaptiveAvgPool2d((1, 1))
        self.fc = nn.Sequential(
            nn.Flatten(),
            nn.Linear(128, out_dim),
            nn.ReLU(inplace=True),
        )

    def forward(self, x: torch.Tensor):
        fmap = self.features(x)
        emb = self.fc(self.pool(fmap))
        return emb, fmap


class ForgeryMaskDecoder(nn.Module):
    """Lightweight upsampling decoder producing a pixel-level forgery probability map."""

    def __init__(self, in_channels: int):
        super().__init__()
        self.decoder = nn.Sequential(
            nn.Conv2d(in_channels, 128, kernel_size=3, padding=1),
            nn.BatchNorm2d(128),
            nn.ReLU(inplace=True),
            nn.Upsample(scale_factor=2, mode="bilinear", align_corners=False),
            nn.Conv2d(128, 64, kernel_size=3, padding=1),
            nn.BatchNorm2d(64),
            nn.ReLU(inplace=True),
            nn.Upsample(scale_factor=2, mode="bilinear", align_corners=False),
            nn.Conv2d(64, 32, kernel_size=3, padding=1),
            nn.BatchNorm2d(32),
            nn.ReLU(inplace=True),
            nn.Upsample(scale_factor=2, mode="bilinear", align_corners=False),
            nn.Conv2d(32, 1, kernel_size=1),
        )

    def forward(self, x: torch.Tensor, target_size=(256, 256)) -> torch.Tensor:
        logits = self.decoder(x)
        if logits.shape[-2:] != target_size:
            logits = F.interpolate(logits, size=target_size, mode="bilinear", align_corners=False)
        return logits


class VeriLensNet(nn.Module):
    """
    Physics-Guided Tri-Modal Image Forensics Network.
    Supports ablation modes: 'rgb_only', 'rgb_fft', 'full'.
    """

    def __init__(
        self,
        meta_dim: int = 6,
        pretrained: bool = True,
        dropout: float = 0.35,
        ablation: str = "full",
    ):
        super().__init__()
        self.ablation = ablation

        # 1. Spatial RGB Branch (EfficientNet-B0)
        weights = models.EfficientNet_B0_Weights.DEFAULT if pretrained else None
        effnet = models.efficientnet_b0(weights=weights)
        self.spatial_features = effnet.features  # Outputs (B, 1280, H/32, W/32)
        self.spatial_pool = nn.AdaptiveAvgPool2d((1, 1))
        self.spatial_proj = nn.Sequential(
            nn.Flatten(),
            nn.Linear(1280, 256),
            nn.ReLU(inplace=True),
        )

        # 2. Sensor Physics Branch (SRM High-Pass + CNN)
        self.srm_layer = SRMConv2d(in_channels=3)
        self.srm_branch = LightweightBranchCNN(in_channels=3, out_dim=128)

        # 3. Frequency Spectrum Branch (2D FFT + CNN)
        self.fft_branch = LightweightBranchCNN(in_channels=1, out_dim=128)

        # 4. Forensic Metadata Branch (EXIF + ELA)
        self.meta_branch = nn.Sequential(
            nn.Linear(meta_dim, 32),
            nn.LayerNorm(32),
            nn.ReLU(inplace=True),
            nn.Linear(32, 64),
            nn.ReLU(inplace=True),
        )

        # 5. Gated Multimodal Attention Fusion
        self.fused_dim = 256 + 128 + 128 + 64  # 576
        self.modality_gate = nn.Sequential(
            nn.Linear(self.fused_dim, 4),
            nn.Softmax(dim=1),
        )

        # 6. Classification Head
        self.classifier = nn.Sequential(
            nn.Dropout(dropout),
            nn.Linear(self.fused_dim, 128),
            nn.ReLU(inplace=True),
            nn.Dropout(dropout * 0.5),
            nn.Linear(128, 2),
        )

        # 7. Localization Decoder Head (fuses spatial + SRM feature maps)
        self.mask_decoder = ForgeryMaskDecoder(in_channels=1280 + 128)

    def forward(self, rgb: torch.Tensor, fft: torch.Tensor, meta: torch.Tensor):
        target_hw = (rgb.shape[2], rgb.shape[3])

        # Spatial RGB
        s_fmap = self.spatial_features(rgb)
        f_rgb = self.spatial_proj(self.spatial_pool(s_fmap))

        # Sensor Noise (SRM)
        srm_residual = self.srm_layer(rgb)
        f_srm, srm_fmap = self.srm_branch(srm_residual)

        # Frequency (FFT)
        f_fft, _ = self.fft_branch(fft)

        # Metadata (EXIF + ELA)
        f_meta = self.meta_branch(meta)

        # Apply ablation masking if requested
        if self.ablation == "rgb_only":
            f_srm = torch.zeros_like(f_srm)
            f_fft = torch.zeros_like(f_fft)
            f_meta = torch.zeros_like(f_meta)
        elif self.ablation == "rgb_fft":
            f_srm = torch.zeros_like(f_srm)
            f_meta = torch.zeros_like(f_meta)

        concat_feat = torch.cat([f_rgb, f_srm, f_fft, f_meta], dim=1)
        mod_weights = self.modality_gate(concat_feat)  # (B, 4): [RGB, SRM, FFT, Meta]

        # Weight each modality embedding by its learned attention gate
        weighted_feat = torch.cat([
            f_rgb * mod_weights[:, 0:1],
            f_srm * mod_weights[:, 1:2],
            f_fft * mod_weights[:, 2:3],
            f_meta * mod_weights[:, 3:4],
        ], dim=1)

        cls_logits = self.classifier(weighted_feat)

        # Localization mask fusion
        s_fmap_up = F.interpolate(s_fmap, size=srm_fmap.shape[-2:], mode="bilinear", align_corners=False)
        loc_input = torch.cat([s_fmap_up, srm_fmap], dim=1)
        mask_logits = self.mask_decoder(loc_input, target_size=target_hw)

        return {
            "cls_logits": cls_logits,
            "mask_logits": mask_logits,
            "modality_weights": mod_weights,
            "srm_residual": srm_residual,
        }
