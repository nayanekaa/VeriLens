import io
import random
import numpy as np
import torch
from PIL import Image, ImageChops, ImageFilter
from PIL.ExifTags import TAGS


class SocialMediaLaundering:
    """
    Simulates real-world social media degradation (WhatsApp / Instagram):
    JPEG re-compression, mild Gaussian blur, and downscale-upscale resampling.
    """

    def __init__(
        self,
        jpeg_prob: float = 0.5,
        jpeg_quality_range=(40, 90),
        blur_prob: float = 0.25,
        resize_prob: float = 0.25,
    ):
        self.jpeg_prob = jpeg_prob
        self.jpeg_quality_range = jpeg_quality_range
        self.blur_prob = blur_prob
        self.resize_prob = resize_prob

    def __call__(self, pil_image: Image.Image) -> Image.Image:
        img = pil_image.convert("RGB")

        if random.random() < self.resize_prob:
            w, h = img.size
            scale = random.uniform(0.6, 0.9)
            small = img.resize((max(32, int(w * scale)), max(32, int(h * scale))), Image.BILINEAR)
            img = small.resize((w, h), Image.BILINEAR)

        if random.random() < self.blur_prob:
            img = img.filter(ImageFilter.GaussianBlur(radius=random.uniform(0.4, 1.2)))

        if random.random() < self.jpeg_prob:
            quality = random.randint(self.jpeg_quality_range[0], self.jpeg_quality_range[1])
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality)
            buf.seek(0)
            img = Image.open(buf).convert("RGB")

        return img


def apply_jpeg_compression(pil_image: Image.Image, quality: int) -> Image.Image:
    """Deterministic JPEG compression for robustness stress-testing."""
    if quality >= 100:
        return pil_image.convert("RGB")
    buf = io.BytesIO()
    pil_image.convert("RGB").save(buf, format="JPEG", quality=quality)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def compute_fft_spectrum(pil_image: Image.Image, size=(256, 256)) -> torch.Tensor:
    """Computes normalized 2D log-magnitude FFT spectrum tensor of shape (1, H, W)."""
    gray = pil_image.convert("L").resize(size, Image.BILINEAR)
    img_np = np.array(gray, dtype=np.float32)

    f_transform = np.fft.fft2(img_np)
    f_shift = np.fft.fftshift(f_transform)
    magnitude = 20.0 * np.log(np.abs(f_shift) + 1e-8)

    min_val, max_val = magnitude.min(), magnitude.max()
    norm_mag = (magnitude - min_val) / (max_val - min_val + 1e-8)
    return torch.tensor(norm_mag, dtype=torch.float32).unsqueeze(0)


def extract_forensic_metadata(pil_image: Image.Image, ela_quality: int = 90) -> tuple[torch.Tensor, dict]:
    """
    Extracts 6 forensic features (ELA mean/std/max + EXIF presence/camera/software flags).
    Returns both the PyTorch feature tensor and a human-readable dictionary.
    """
    rgb = pil_image.convert("RGB")
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=ela_quality)
    buf.seek(0)
    resaved = Image.open(buf).convert("RGB")

    ela_diff = ImageChops.difference(rgb, resaved)
    ela_np = np.array(ela_diff, dtype=np.float32)
    ela_mean = float(np.mean(ela_np) / 255.0)
    ela_std = float(np.std(ela_np) / 255.0)
    ela_max = float(np.max(ela_np) / 255.0)

    exif_data = pil_image.getexif() if hasattr(pil_image, "getexif") else {}
    has_exif = 1.0 if exif_data and len(exif_data) > 0 else 0.0
    has_camera_make = 0.0
    has_software_tag = 0.0
    software_name = "None"
    camera_model = "Unknown"

    if exif_data:
        for tag_id, value in exif_data.items():
            tag = TAGS.get(tag_id, tag_id)
            if tag in ("Make", "Model"):
                has_camera_make = 1.0
                camera_model = str(value)
            elif tag == "Software":
                has_software_tag = 1.0
                software_name = str(value)

    vec = torch.tensor(
        [ela_mean, ela_std, ela_max, has_exif, has_camera_make, has_software_tag],
        dtype=torch.float32,
    )
    info = {
        "ela_mean": round(ela_mean, 4),
        "ela_std": round(ela_std, 4),
        "ela_max": round(ela_max, 4),
        "has_exif": bool(has_exif),
        "camera_model": camera_model,
        "software_tag": software_name,
    }
    return vec, info
