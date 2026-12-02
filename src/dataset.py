import os
import glob
import numpy as np
import torch
from torch.utils.data import Dataset
from torchvision import transforms
from PIL import Image, ImageDraw, ImageFilter
import io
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
        if max(pil_img.size) > 512:
            pil_img.thumbnail((512, 512), Image.BILINEAR)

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
    In-memory synthetic forensic dataset simulating natural multi-frequency scenes
    with authentic camera sensor noise vs. realistic tampering attacks:
    splicing (noise/JPEG mismatch), local blurring/inpainting, copy-move, and
    periodic generative upsampling artifacts.
    """

    def __init__(self, num_samples: int = 32, image_size: int = 256, laundering=None):
        self.num_samples = num_samples
        self.image_size = image_size
        self.laundering = laundering
        self.rgb_transform = get_rgb_transform(image_size)

    def __len__(self):
        return self.num_samples

    def _generate_scene(self, rng: np.random.Generator, noise_std: float) -> Image.Image:
        h = w = self.image_size
        y = np.linspace(0, 1, h, dtype=np.float32)[:, None]
        x = np.linspace(0, 1, w, dtype=np.float32)[None, :]

        freq1 = float(rng.uniform(3.0, 12.0))
        freq2 = float(rng.uniform(3.0, 12.0))
        phase1 = float(rng.uniform(0, 6.28))
        phase2 = float(rng.uniform(0, 6.28))

        c0 = 115.0 + 55.0 * np.sin(freq1 * x + phase1) * np.cos(freq2 * y + phase2)
        c1 = 120.0 + 50.0 * np.cos(freq2 * x + phase2) + 25.0 * y
        c2 = 110.0 + 50.0 * np.sin(freq1 * (x - y) + phase1)

        base = np.stack([np.broadcast_to(c0, (h, w)), np.broadcast_to(c1, (h, w)), np.broadcast_to(c2, (h, w))], axis=-1).copy()
        img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), mode="RGB")
        draw = ImageDraw.Draw(img)

        # Add natural-like geometric structures
        for _ in range(int(rng.integers(2, 5))):
            x0, y0 = int(rng.integers(0, w - 40)), int(rng.integers(0, h - 40))
            x1, y1 = min(w, x0 + int(rng.integers(25, 95))), min(h, y0 + int(rng.integers(25, 95)))
            col = tuple(int(c) for c in rng.integers(30, 225, size=3))
            if rng.random() < 0.5:
                draw.ellipse([x0, y0, x1, y1], fill=col)
            else:
                draw.rectangle([x0, y0, x1, y1], fill=col)

        noisy = np.array(img, dtype=np.float32) + rng.normal(0.0, noise_std, (h, w, 3))
        return Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8), mode="RGB")

    def __getitem__(self, idx):
        rng = np.random.default_rng(idx + 100)
        label = idx % 2
        h = w = self.image_size

        base_noise = float(rng.uniform(3.5, 8.5))
        pil_img = self._generate_scene(rng, noise_std=base_noise)
        mask_np = np.zeros((h, w), dtype=np.float32)

        if label == 1:
            attack_type = (idx // 2) % 4
            x0, y0 = int(rng.integers(24, w // 2)), int(rng.integers(24, h // 2))
            pw, ph = int(rng.integers(48, 96)), int(rng.integers(48, 96))
            x1, y1 = min(w - 16, x0 + pw), min(h - 16, y0 + ph)

            if attack_type == 0:
                # Splicing with different noise level + JPEG history mismatch
                buf = io.BytesIO()
                pil_img.save(buf, format="JPEG", quality=int(rng.integers(50, 75)))
                buf.seek(0)
                pil_img = Image.open(buf).convert("RGB")
                donor = self._generate_scene(rng, noise_std=float(rng.uniform(0.5, 2.0)))
                patch = donor.crop((x0, y0, x1, y1))
                pil_img.paste(patch, (x0, y0))
                mask_np[y0:y1, x0:x1] = 1.0
            elif attack_type == 1:
                # Local blur / inpainting (noise void)
                patch = pil_img.crop((x0, y0, x1, y1)).filter(ImageFilter.GaussianBlur(radius=float(rng.uniform(2.0, 4.0))))
                pil_img.paste(patch, (x0, y0))
                mask_np[y0:y1, x0:x1] = 1.0
            elif attack_type == 2:
                # Copy-move cloning within same image
                sx0, sy0 = int(rng.integers(16, w // 2 - 16)), int(rng.integers(16, h // 2 - 16))
                dx0, dy0 = min(w - (x1 - x0) - 8, sx0 + int(rng.integers(64, 110))), min(h - (y1 - y0) - 8, sy0 + int(rng.integers(40, 90)))
                cw, ch = x1 - x0, y1 - y0
                patch = pil_img.crop((sx0, sy0, sx0 + cw, sy0 + ch))
                pil_img.paste(patch, (dx0, dy0))
                mask_np[dy0 : dy0 + ch, dx0 : dx0 + cw] = 1.0
            else:
                # Generative upsampling periodic artifact (full-frame or regional)
                arr = np.array(pil_img, dtype=np.float32)
                yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
                period = float(rng.choice([2.0, 4.0]))
                arr = arr + 8.0 * (np.sin(2.0 * np.pi * xx / period) * np.sin(2.0 * np.pi * yy / period))[:, :, None]
                pil_img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB")
                mask_np[:, :] = 1.0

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
