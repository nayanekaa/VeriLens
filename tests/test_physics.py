import io
import unittest
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, PngImagePlugin
from src.physics_analyzer import PhysicsForensicAnalyzer
from src.transforms import extract_forensic_metadata


class TestPhysicsAnalyzer(unittest.TestCase):
    def setUp(self):
        self.analyzer = PhysicsForensicAnalyzer()
        rng = np.random.default_rng(123)
        h, w = 512, 512
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        base = np.zeros((h, w, 3), dtype=np.float32)
        base[:, :, 0] = 110 + 50 * np.sin(x / 80.0)
        base[:, :, 1] = 120 + 50 * np.cos(y / 70.0)
        base[:, :, 2] = 100 + 40 * np.sin((x + y) / 90.0)
        img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
        draw = ImageDraw.Draw(img)
        draw.rectangle([90, 90, 220, 220], fill=(175, 130, 85))
        noisy = np.array(img, dtype=np.float32) + rng.normal(0, 5.0, (h, w, 3))
        self.auth_img = Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8))

    def test_authentic_jpeg_not_flagged(self):
        buf = io.BytesIO()
        self.auth_img.save(buf, format="JPEG", quality=80)
        buf.seek(0)
        jpg_img = Image.open(buf).convert("RGB")
        _, meta = extract_forensic_metadata(jpg_img)
        res = self.analyzer.analyze(jpg_img, meta)
        self.assertLess(res["physics_prob"], 0.40)

    def test_spliced_compression_mismatch_detected(self):
        buf = io.BytesIO()
        self.auth_img.save(buf, format="JPEG", quality=60)
        buf.seek(0)
        base_j60 = Image.open(buf).convert("RGB")

        donor = Image.new("RGB", (140, 140), color=(40, 200, 90))
        rng = np.random.default_rng(9)
        donor_arr = np.array(donor, dtype=np.float32) + rng.normal(0, 15.0, (140, 140, 3))
        donor = Image.fromarray(np.clip(donor_arr, 0, 255).astype(np.uint8))
        base_j60.paste(donor, (260, 260))

        buf2 = io.BytesIO()
        base_j60.save(buf2, format="JPEG", quality=92)
        buf2.seek(0)
        spliced = Image.open(buf2).convert("RGB")

        _, meta = extract_forensic_metadata(spliced)
        res = self.analyzer.analyze(spliced, meta)
        self.assertGreaterEqual(res["physics_prob"], 0.45)
        self.assertGreater((res["physics_mask"] > 0.4).sum(), 0)

    def test_editing_software_metadata_detected(self):
        png_info = PngImagePlugin.PngInfo()
        png_info.add_text("Software", "Adobe Photoshop 25.0")
        buf = io.BytesIO()
        self.auth_img.save(buf, format="PNG", pnginfo=png_info)
        buf.seek(0)
        ps_img = Image.open(buf)

        _, meta = extract_forensic_metadata(ps_img)
        res = self.analyzer.analyze(ps_img, meta)
        self.assertGreaterEqual(res["physics_prob"], 0.85)
        self.assertTrue(len(res["evidence"]) > 0)

    def test_bokeh_portrait_symmetries_not_flagged(self):
        rng = np.random.default_rng(1)
        bg = Image.fromarray(np.clip(rng.normal(130, 35, (512, 512, 3)), 0, 255).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(radius=6)
        )
        d = ImageDraw.Draw(bg)
        d.ellipse([160, 120, 350, 380], fill=(195, 150, 120))
        d.ellipse([210, 200, 235, 225], fill=(40, 30, 25))
        d.ellipse([275, 200, 300, 225], fill=(40, 30, 25))
        arr = np.array(bg, dtype=np.float32) + rng.normal(0, 3.5, (512, 512, 3))
        buf = io.BytesIO()
        Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).save(buf, format="JPEG", quality=88)
        buf.seek(0)
        bokeh = Image.open(buf).convert("RGB")
        _, meta = extract_forensic_metadata(bokeh)
        res = self.analyzer.analyze(bokeh, meta)
        self.assertLess(res["physics_prob"], 0.40)


if __name__ == "__main__":
    unittest.main()
