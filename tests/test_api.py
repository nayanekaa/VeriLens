import io
import unittest
from PIL import Image
from fastapi.testclient import TestClient
from backend.api import app


class TestBackendAPI(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_root_serves_html(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers.get("content-type", ""))
        self.assertIn("VeriLens", response.text)

    def test_analyze_endpoint_with_valid_image(self):
        img = Image.new("RGB", (128, 128), color=(200, 50, 50))
        buf = io.BytesIO()
        img.save(buf, format="JPEG")
        buf.seek(0)

        response = self.client.post(
            "/api/analyze",
            files={"file": ("test.jpg", buf, "image/jpeg")},
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertIn("report", data)
        self.assertIn("modality_weights", data)
        self.assertIn("visuals", data)
        self.assertIn("original", data["visuals"])
        self.assertIn("srm_noise", data["visuals"])
        self.assertIn("fft_spectrum", data["visuals"])
        self.assertIn("forgery_overlay", data["visuals"])

    def test_analyze_endpoint_with_invalid_file(self):
        response = self.client.post(
            "/api/analyze",
            files={"file": ("test.txt", io.BytesIO(b"not an image"), "text/plain")},
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
