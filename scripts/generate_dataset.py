"""
Generate a realistic, labeled forensic dataset under data/authentic/,
data/manipulated/, and data/masks/ covering:
  - Authentic scenes: landscapes, architectural scenes, bokeh portraits,
    night/high-contrast shots, and multi-scale natural textures with realistic
    camera sensor noise and EXIF headers.
  - Manipulated scenes:
      1) Splicing (compression & sensor-noise mismatch)
      2) Copy-Move cloning (displaced textured regions)
      3) Local Inpainting / Blur (localized noise void)
      4) Generative AI / Upsampling periodic 2D FFT grid artifacts
      5) Editing Software Metadata + localized edit (Photoshop / GIMP)
"""

import argparse
import io
import os
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, PngImagePlugin

CAMERA_PROFILES = [
    ("Canon", "Canon EOS R5"),
    ("SONY", "ILCE-7M4"),
    ("NIKON CORPORATION", "NIKON Z 6_2"),
    ("Apple", "iPhone 15 Pro"),
]


def _make_exif_bytes(make: str, model: str) -> bytes:
    exif = Image.Exif()
    exif[271] = make   # Make
    exif[272] = model  # Model
    exif[305] = "Camera Firmware 1.4.0"  # Software (benign camera firmware)
    return exif.tobytes()


def _generate_natural_scene(
    rng: np.random.Generator, size: int = 512, style: int = 0, noise_std: float = 5.0
) -> Image.Image:
    h = w = size
    y = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    x = np.linspace(0, 1, w, dtype=np.float32)[None, :]

    if style % 4 == 0:
        # Multi-scale fractal natural landscape (smooth macro-textures; sensor noise added uniformly below)
        canvas = np.zeros((h, w, 3), dtype=np.float32) + 125.0
        for scale in (4, 8, 16, 32):
            grid = rng.normal(0.0, 26.0, (max(4, h // scale), max(4, w // scale), 3))
            up = (
                np.array(
                    Image.fromarray(np.clip(128 + grid, 0, 255).astype(np.uint8)).resize(
                        (w, h), Image.BILINEAR
                    ),
                    dtype=np.float32,
                )
                - 128.0
            )
            canvas += up / (scale ** 0.4)
        img = Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), mode="RGB")
        draw = ImageDraw.Draw(img)
        for _ in range(3):
            x0, y0 = int(rng.integers(20, w - 140)), int(rng.integers(20, h - 140))
            x1, y1 = x0 + int(rng.integers(60, 130)), y0 + int(rng.integers(60, 130))
            col = tuple(int(c) for c in rng.integers(40, 220, size=3))
            draw.ellipse([x0, y0, x1, y1], fill=col)

    elif style % 4 == 1:
        # Architectural scene with sky gradient & structured blocks
        arr = np.zeros((h, w, 3), dtype=np.float32)
        arr[: h // 2, :, 0] = 105 + 40 * y[: h // 2]
        arr[: h // 2, :, 1] = 155 + 45 * y[: h // 2]
        arr[: h // 2, :, 2] = 215 + 25 * y[: h // 2]
        arr[h // 2 :, :, 0] = 65 + 25 * np.sin(30 * x) * np.cos(25 * y[h // 2 :])
        arr[h // 2 :, :, 1] = 115 + 30 * np.sin(40 * x + 20 * y[h // 2 :])
        arr[h // 2 :, :, 2] = 55 + 20 * np.cos(25 * x)
        img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB")
        draw = ImageDraw.Draw(img)
        bx0 = int(rng.integers(40, 140))
        by0 = int(rng.integers(90, 170))
        draw.rectangle([bx0, by0, bx0 + 160, by0 + 220], fill=(160, 155, 148))
        draw.rectangle([bx0 + 25, by0 + 35, bx0 + 65, by0 + 85], fill=(40, 52, 72))
        draw.ellipse([bx0 + 85, by0 + 35, bx0 + 135, by0 + 85], fill=(195, 92, 62))

    elif style % 4 == 2:
        # Bokeh portrait scene
        bg = Image.fromarray(
            np.clip(rng.normal(130, 35, (h, w, 3)), 0, 255).astype(np.uint8)
        ).filter(ImageFilter.GaussianBlur(radius=6))
        draw = ImageDraw.Draw(bg)
        cx, cy = int(rng.integers(180, w - 180)), int(rng.integers(180, h - 180))
        draw.ellipse([cx - 95, cy - 125, cx + 95, cy + 125], fill=(196, 150, 122))
        draw.ellipse([cx - 42, cy - 25, cx - 18, cy - 1], fill=(38, 28, 24))
        draw.ellipse([cx + 18, cy - 25, cx + 42, cy - 1], fill=(38, 28, 24))
        img = bg

    else:
        # Night / high-contrast scene
        img = Image.new("RGB", (w, h), (14, 18, 26))
        draw = ImageDraw.Draw(img)
        lx, ly = int(rng.integers(120, w - 120)), int(rng.integers(70, 200))
        draw.ellipse([lx - 55, ly - 55, lx + 55, ly + 55], fill=(248, 240, 210))
        draw.rectangle([40, h - 190, w - 40, h - 30], fill=(48, 54, 66))
        draw.polygon([(90, h - 190), (220, h - 270), (350, h - 190)], fill=(88, 72, 64))

    noisy = np.array(img, dtype=np.float32) + rng.normal(0.0, noise_std, (h, w, 3))
    return Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8), mode="RGB")


def generate_dataset(
    output_dir: str = "data",
    num_per_class: int = 50,
    image_size: int = 512,
    seed: int = 42,
):
    auth_dir = os.path.join(output_dir, "authentic")
    manip_dir = os.path.join(output_dir, "manipulated")
    masks_dir = os.path.join(output_dir, "masks")
    os.makedirs(auth_dir, exist_ok=True)
    os.makedirs(manip_dir, exist_ok=True)
    os.makedirs(masks_dir, exist_ok=True)

    rng = np.random.default_rng(seed)

    # 1. Generate Authentic Images
    for i in range(num_per_class):
        noise_std = float(rng.uniform(3.5, 7.5))
        img = _generate_natural_scene(rng, size=image_size, style=i, noise_std=noise_std)
        make, model = CAMERA_PROFILES[i % len(CAMERA_PROFILES)]
        exif_bytes = _make_exif_bytes(make, model)

        if i % 5 == 0:
            out_path = os.path.join(auth_dir, f"auth_{i:03d}.png")
            img.save(out_path, format="PNG")
        else:
            q = int(rng.integers(75, 96))
            out_path = os.path.join(auth_dir, f"auth_{i:03d}.jpg")
            img.save(out_path, format="JPEG", quality=q, exif=exif_bytes)

    # 2. Generate Manipulated Images + Ground Truth Binary Masks
    attack_names = ["splice", "copymove", "inpaint", "gan", "metadata"]
    for i in range(num_per_class):
        attack = attack_names[i % len(attack_names)]
        noise_std = float(rng.uniform(4.5, 8.5))
        if attack == "copymove":
            style = 1
        elif attack == "inpaint":
            style = 0
            noise_std = float(rng.uniform(6.5, 9.0))
        else:
            style = i
        base_img = _generate_natural_scene(rng, size=image_size, style=style, noise_std=noise_std)
        mask = np.zeros((image_size, image_size), dtype=np.uint8)

        if attack == "splice":
            # Host saved at lower JPEG quality, donor spliced from higher noise/uncompressed source
            buf = io.BytesIO()
            base_img.save(buf, format="JPEG", quality=int(rng.integers(52, 68)))
            buf.seek(0)
            host = Image.open(buf).convert("RGB")

            donor = _generate_natural_scene(
                rng, size=image_size, style=i + 1, noise_std=float(rng.uniform(12.0, 18.0))
            )
            pw, ph = int(rng.integers(110, 170)), int(rng.integers(110, 170))
            x0 = int(rng.integers(40, image_size - pw - 40))
            y0 = int(rng.integers(40, image_size - ph - 40))
            patch = donor.crop((x0, y0, x0 + pw, y0 + ph))
            host.paste(patch, (x0, y0))
            mask[y0 : y0 + ph, x0 : x0 + pw] = 255

            stem = f"manip_{i:03d}_splice"
            host.save(os.path.join(manip_dir, f"{stem}.jpg"), format="JPEG", quality=92)
            Image.fromarray(mask, mode="L").save(os.path.join(masks_dir, f"{stem}.png"))

        elif attack == "copymove":
            # Draw a distinct textured foreground object and clone it elsewhere in the frame
            draw = ImageDraw.Draw(base_img)
            sx0, sy0, pw, ph = 50, 90, 150, 150
            draw.rectangle([sx0 + 10, sy0 + 10, sx0 + pw - 10, sy0 + ph - 10], fill=(165, 150, 138))
            draw.ellipse([sx0 + 25, sy0 + 25, sx0 + 85, sy0 + 85], fill=(205, 88, 62))
            draw.rectangle([sx0 + 85, sy0 + 45, sx0 + 128, sy0 + 128], fill=(42, 56, 82))
            dx0 = int(rng.integers(260, image_size - pw - 30))
            dy0 = int(rng.integers(240, image_size - ph - 30))
            patch = base_img.crop((sx0, sy0, sx0 + pw, sy0 + ph))
            base_img.paste(patch, (dx0, dy0))
            mask[dy0 : dy0 + ph, dx0 : dx0 + pw] = 255

            stem = f"manip_{i:03d}_copymove"
            base_img.save(os.path.join(manip_dir, f"{stem}.jpg"), format="JPEG", quality=86)
            Image.fromarray(mask, mode="L").save(os.path.join(masks_dir, f"{stem}.png"))

        elif attack == "inpaint":
            # Heavy localized Gaussian blur / inpainting creating a distinct sensor noise void
            pw, ph = int(rng.integers(140, 190)), int(rng.integers(140, 190))
            x0 = int(rng.integers(60, image_size - pw - 60))
            y0 = int(rng.integers(60, image_size - ph - 60))
            region = base_img.crop((x0, y0, x0 + pw, y0 + ph)).filter(
                ImageFilter.GaussianBlur(radius=5.0)
            )
            base_img.paste(region, (x0, y0))
            mask[y0 : y0 + ph, x0 : x0 + pw] = 255

            stem = f"manip_{i:03d}_inpaint"
            base_img.save(os.path.join(manip_dir, f"{stem}.jpg"), format="JPEG", quality=92)
            Image.fromarray(mask, mode="L").save(os.path.join(masks_dir, f"{stem}.png"))

        elif attack == "gan":
            # Full-frame periodic upsampling artifact (GAN/Diffusion grid signature)
            arr = np.array(base_img, dtype=np.float32)
            yy, xx = np.mgrid[0:image_size, 0:image_size].astype(np.float32)
            period = 4.0 if (i % 2 == 0) else 2.0
            arr = arr + 8.5 * (
                np.cos(2.0 * np.pi * xx / period) * np.cos(2.0 * np.pi * yy / period)
            )[:, :, None]
            gan_img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB")
            mask[:, :] = 255

            stem = f"manip_{i:03d}_gan"
            gan_img.save(os.path.join(manip_dir, f"{stem}.png"), format="PNG")
            Image.fromarray(mask, mode="L").save(os.path.join(masks_dir, f"{stem}.png"))

        else:
            # Edited image saved with explicit editing software metadata & spliced patch
            pw, ph = 120, 120
            x0, y0 = 260, 260
            donor = _generate_natural_scene(rng, size=image_size, style=i + 2, noise_std=10.0)
            base_img.paste(donor.crop((x0, y0, x0 + pw, y0 + ph)), (x0, y0))
            mask[y0 : y0 + ph, x0 : x0 + pw] = 255

            png_info = PngImagePlugin.PngInfo()
            tool = "Adobe Photoshop 25.0" if (i % 2 == 0) else "GIMP 2.10.36"
            png_info.add_text("Software", tool)

            stem = f"manip_{i:03d}_metadata"
            base_img.save(
                os.path.join(manip_dir, f"{stem}.png"), format="PNG", pnginfo=png_info
            )
            Image.fromarray(mask, mode="L").save(os.path.join(masks_dir, f"{stem}.png"))

    print(
        f"[Dataset] Generated {num_per_class} authentic images in '{auth_dir}', "
        f"{num_per_class} manipulated images in '{manip_dir}', and "
        f"{num_per_class} ground-truth masks in '{masks_dir}'."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate VeriLens authentic/manipulated dataset")
    parser.add_argument("--output-dir", type=str, default="data")
    parser.add_argument("--num-per-class", type=int, default=50)
    parser.add_argument("--size", type=int, default=512)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    generate_dataset(
        output_dir=args.output_dir,
        num_per_class=args.num_per_class,
        image_size=args.size,
        seed=args.seed,
    )
