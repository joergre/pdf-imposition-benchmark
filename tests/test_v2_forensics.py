import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

import cv2
import numpy as np

MODULE_PATH = Path(__file__).parents[1] / "scripts" / "v2_forensics.py"
spec = importlib.util.spec_from_file_location("v2_forensics", MODULE_PATH)
forensics = importlib.util.module_from_spec(spec)
spec.loader.exec_module(forensics)


class ForensicSelectionTests(unittest.TestCase):
    def test_two_highest_scoring_rejections_per_requested_class(self):
        classes = {f"work-{label}-{i}": label for label in forensics.FORENSIC_CLASSES for i in range(3)}
        reviews = []
        for label in forensics.FORENSIC_CLASSES:
            for i, score in enumerate((0.4, 0.91, 0.8)):
                reviews.append({"work_id": f"work-{label}-{i}", "source_page": 1,
                                "target_page": i + 1, "match_method": "test", "ncc_score": score})
        selected = forensics.select_cases(classes, reviews)
        self.assertEqual(len(selected), 6)
        for label in forensics.FORENSIC_CLASSES:
            rows = [r for r in selected if r["match_class"] == label]
            self.assertEqual([r["ncc_score"] for r in rows], [0.91, 0.8])

    def test_split_counts_works_sheets_and_targets(self):
        row = {"work_id": "a", "class": "2->1", "targets": [
            {"ncc_score": 0.99, "match_method": "ncc"},
            {"ncc_score": None, "match_method": "blank_page_verified"}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "dev.jsonl"
            path.write_text(json.dumps(row) + "\n", encoding="utf-8")
            summary = forensics.split_summary({"dev": path})["dev"]
        self.assertEqual(summary["works"], 1)
        self.assertEqual(summary["sheets"], 1)
        self.assertEqual(summary["target_pages"], 2)
        self.assertEqual(summary["by_class"]["2->1"]["numeric_accepts"], 1)
        self.assertEqual(summary["by_class"]["2->1"]["verified_blanks"], 1)


class SiftProofTests(unittest.TestCase):
    def test_affine_proof_accepts_scaled_deskewed_random_texture(self):
        rng = np.random.default_rng(42)
        target = rng.integers(0, 256, (180, 130), dtype=np.uint8)
        scaled = cv2.resize(target, (195, 270), interpolation=cv2.INTER_LINEAR)
        matrix = cv2.getRotationMatrix2D((195 / 2, 270 / 2), 1.25, 1.0)
        source = cv2.warpAffine(scaled, matrix, (195, 270), flags=cv2.INTER_LINEAR,
                                borderMode=cv2.BORDER_CONSTANT, borderValue=255)
        proof = forensics.sift_ransac_proof(source, target)
        self.assertGreaterEqual(proof["inliers"], 40)
        self.assertLess(proof["reprojection_rms_px"], 1.5)
        self.assertTrue(proof["passes_v21_candidate_gate"])

    def test_blank_input_fails_closed(self):
        blank = np.full((100, 100), 255, dtype=np.uint8)
        proof = forensics.sift_ransac_proof(blank, blank)
        self.assertEqual(proof["inliers"], 0)
        self.assertFalse(proof["passes_v21_candidate_gate"])

    def test_deskew_probe_reports_bounded_angles(self):
        rng = np.random.default_rng(43)
        target = rng.integers(0, 256, (80, 60), dtype=np.uint8)
        source = np.full((100, 80), 255, dtype=np.uint8)
        source[10:90, 10:70] = target
        result = forensics.radiometric_metrics(source, target, [10 / 80, 10 / 100, 70 / 80, 90 / 100])
        self.assertGreaterEqual(result["deskew_best"]["angle_degrees"], -3.0)
        self.assertLessEqual(result["deskew_best"]["angle_degrees"], 3.0)
        self.assertAlmostEqual(result["raw_ncc"], 1.0, places=5)


if __name__ == "__main__":
    unittest.main()
