import unittest
from src.report_generator import generate_forensic_report


class TestReportGenerator(unittest.TestCase):
    def test_authentic_verdict(self):
        report = generate_forensic_report(
            prob_manipulated=0.15,
            modality_weights={
                "Spatial RGB": 0.40,
                "Sensor Noise (SRM)": 0.35,
                "Frequency (FFT)": 0.15,
                "Metadata (EXIF/ELA)": 0.10,
            },
            tampered_area_pct=0.0,
            meta_info={"has_exif": True, "software_tag": "None", "ela_std": 0.01},
            demo_mode=True,
        )

        self.assertEqual(report["verdict"], "AUTHENTIC")
        self.assertEqual(report["risk_tier"], "HIGH CONFIDENCE")
        self.assertEqual(report["dominant_modality"], "Spatial RGB")
        self.assertTrue(len(report["findings"]) > 0)

    def test_manipulated_verdict_high_confidence(self):
        report = generate_forensic_report(
            prob_manipulated=0.92,
            modality_weights={
                "Spatial RGB": 0.20,
                "Sensor Noise (SRM)": 0.50,
                "Frequency (FFT)": 0.20,
                "Metadata (EXIF/ELA)": 0.10,
            },
            tampered_area_pct=18.5,
            meta_info={"has_exif": True, "software_tag": "Adobe Photoshop", "ela_std": 0.06},
            demo_mode=False,
        )

        self.assertEqual(report["verdict"], "MANIPULATED")
        self.assertEqual(report["risk_tier"], "HIGH CONFIDENCE")
        self.assertEqual(report["dominant_modality"], "Sensor Noise (SRM)")
        self.assertTrue(any("Localized tampering" in f for f in report["findings"]))
        self.assertTrue(any("Adobe Photoshop" in f for f in report["findings"]))


if __name__ == "__main__":
    unittest.main()
