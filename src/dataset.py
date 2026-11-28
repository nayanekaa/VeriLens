import os
import glob
import numpy as np
import torch
from torch.utils.data import Dataset
from torchvision import transforms
from PIL import Image, ImageDraw
from src.transforms import compute_fft_spectrum, extract_forensic_metadata, SocialMediaLaundering


def get_rgb_transform(image_size: int = 256):
    return transforms.Compose([
        transforms.Resize((image_size, image_size)),
        transforms.ToTensor(),
        transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
    ])


class ForensicImageDataset(Dataset):
    """
    Unified Multimodal Dataset for CASIA v2.0, CIFAKE, and GenImage.
    Returns: rgb_tensor, fft_tensor, meta_tensor, label, mask_tensor
    """

    def __init__(
        self,
        samples: list[tuple[str, int, str | None]],
        image_size: int = 256,
        laundering: SocialMediaLaundering | None = None,
    ):
        self.samples = samples
        self.image_size = image_size
        self.laundering = laundering
        self.rgb_transform = get_rgb_transform(image_size)

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, idx):
        img_path, label, mask_path = self.samples[idx]
        pil_img = Image.open(img_path).convert("RGB")

        if self.laundering is not None:
            pil_img = self.laundering(pil_img)

        rgb_tensor = self.rgb_transform(pil_img)
        fft_tensor = compute_fft_spectrum(pil_img, size=(self.image_size, self.image_size))
        meta_tensor, _ = extract_forensic_metadata(pil_img)

        if label == 0:
            mask_tensor = torch.zeros((1, self.image_size, self.image_size), dtype=torch.float32)
        elif mask_path and os.path.exists(mask_path):
            mask_img = Image.open(mask_path).convert("L").resize(
                (self.image_size, self.image_size), Image.NEAREST
            )
            mask_np = (np.array(mask_img, dtype=np.float32) > 127).astype(np.float32)
            mask_tensor = torch.from_numpy(mask_np).unsqueeze(0)
        else:
            # Pure AI-generated image: entire canvas is synthetic
            mask_tensor = torch.ones((1, self.image_size, self.image_size), dtype=torch.float32)

        return (
            rgb_tensor,
            fft_tensor,
            meta_tensor,
            torch.tensor(label, dtype=torch.long),
            mask_tensor,
        )


def collect_dataset_samples(authentic_dir: str, manipulated_dir: str, masks_dir: str | None = None):
    """Scans directories and pairs manipulated images with optional ground-truth masks."""
    exts = ("*.jpg", "*.jpeg", "*.png", "*.tif", "*.bmp", "*.webp")
    samples = []

    for ext in exts:
        for p in glob.glob(os.path.join(authentic_dir, ext)):
            samples.append((p, 0, None))

    for ext in exts:
        for p in glob.glob(os.path.join(manipulated_dir, ext)):
            mask_path = None
            if masks_dir and os.path.isdir(masks_dir):
                stem = os.path.splitext(os.path.basename(p))[0]
                for m_ext in (".png", ".jpg", "_gt.png"):
                    candidate = os.path.join(masks_dir, stem + m_ext)
                    if os.path.exists(candidate):
                        mask_path = candidate
                        break
            samples.append((p, 1, mask_path))

    return samples


class SyntheticDemoDataset(Dataset):
    """
    In-memory synthetic dataset for instant pipeline verification without downloading
    external datasets. Simulates authentic noise patterns vs. spliced periodic patches.
    """

    def __init__(self, num_samples: int = 32, image_size: int = 256, laundering=None):
        self.num_samples = num_samples
        self.image_size = image_size
        self.laundering = laundering
        self.rgb_transform = get_rgb_transform(image_size)

    def __len__(self):
        return self.num_samples

    def __getitem__(self, idx):
        rng = np.random.default_rng(idx + 100)
        label = idx % 2

        # Base natural-like smooth gradient + sensor noise
        x = np.linspace(0, 1, self.image_size)
        y = np.linspace(0, 1, self.image_size)
        xx, yy = np.meshgrid(x, y)
        base = np.stack([
            (xx * 180 + rng.normal(0, 8, (self.image_size, self.image_size))),
            (yy * 180 + rng.normal(0, 8, (self.image_size, self.image_size))),
            (((xx + yy) * 90) + rng.normal(0, 8, (self.image_size, self.image_size))),
        ], axis=-1)
        base = np.clip(base, 0, 255).astype(np.uint8)
        pil_img = Image.fromarray(base, mode="RGB")

        mask_np = np.zeros((self.image_size, self.image_size), dtype=np.float32)

        if label == 1:
            # Inject a synthetic spliced patch with periodic checkerboard artifact
            draw = ImageDraw.Draw(pil_img)
            x0, y0 = int(rng.integers(32, 128)), int(rng.integers(32, 128))
            x1, y1 = min(self.image_size - 16, x0 + 80), min(self.image_size - 16, y0 + 80)
            draw.rectangle([x0, y0, x1, y1], fill=(210, 60, 60))
            mask_np[y0:y1, x0:x1] = 1.0

        if self.laundering is not None:
            pil_img = self.laundering(pil_img)

        rgb_tensor = self.rgb_transform(pil_img)
        fft_tensor = compute_fft_spectrum(pil_img, size=(self.image_size, self.image_size))
        meta_tensor, _ = extract_forensic_metadata(pil_img)
        mask_tensor = torch.from_numpy(mask_np).unsqueeze(0)

        return (
            rgb_tensor,
            fft_tensor,
            meta_tensor,
            torch.tensor(label, dtype=torch.long),
            mask_tensor,
        )
