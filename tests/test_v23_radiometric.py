import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import numpy as np
import pymupdf

MODULE_PATH = Path(__file__).parents[1] / "scripts" / "build_ground_truth.py"
spec = importlib.util.spec_from_file_location("build_ground_truth_v23", MODULE_PATH)
gt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gt)


class RadiometricMetricsTests(unittest.TestCase):
    def test_identical_images_score_one_and_unrelated_images_score_lower(self):
        rng = np.random.default_rng(20261220)
        source = rng.integers(0, 256, size=(80, 120), dtype=np.uint8)
        warped = source.copy()
        unrelated = rng.integers(0, 256, size=source.shape, dtype=np.uint8)
        valid = np.full(source.shape, 255, dtype=np.uint8)

        identical = gt.radiometric_ncc(source, warped, valid)
        different = gt.radiometric_ncc(source, unrelated, valid)

        self.assertAlmostEqual(identical["gradient_ncc"], 1.0)
        self.assertAlmostEqual(identical["clahe_ncc"], 1.0)
        self.assertLess(different["gradient_ncc"], 0.85)
        self.assertLess(different["clahe_ncc"], 0.85)


class RadiometricAcceptanceTests(unittest.TestCase):
    def candidate(self):
        return {"feature_detector": "SIFT", "inliers": 1000, "inlier_ratio": 0.80,
                "rms_px": 0.29, "valid": True, "reasons": [],
                "gradient_ncc": 0.85, "clahe_ncc": 0.20}

    def test_high_sift_geometry_and_either_radiometric_metric_accept(self):
        self.assertEqual(gt.sift_ransac_radiometric_method(self.candidate()),
                         "sift_ransac_radiometric")
        clahe_only = {**self.candidate(), "gradient_ncc": 0.20, "clahe_ncc": 0.85}
        self.assertEqual(gt.sift_ransac_radiometric_method(clahe_only),
                         "sift_ransac_radiometric")

    def test_weak_geometry_low_radiometry_and_sibling_collision_reject(self):
        rejected = {
            "too_few_inliers": {"inliers": 999},
            "low_inlier_ratio": {"inlier_ratio": 0.799},
            "rms_at_exclusive_limit": {"rms_px": 0.30},
            "invalid_geometry": {"valid": False},
            "low_radiometry": {"gradient_ncc": 0.849, "clahe_ncc": 0.849},
            "sibling_collision": {"reasons": ["sibling_collision"]},
            "not_sift": {"feature_detector": "AKAZE"},
        }
        for name, changes in rejected.items():
            with self.subTest(name=name):
                self.assertIsNone(gt.sift_ransac_radiometric_method({**self.candidate(), **changes}))


class RadiometricRetryIntegrationTests(unittest.TestCase):
    def test_200dpi_retry_enables_radiometrics_and_preserves_their_metrics(self):
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            reference = root / "reference"
            reference.mkdir()
            source = root / "source.pdf"
            target = reference / "seite_001.pdf"
            for path in (source, target):
                with pymupdf.open() as doc:
                    page = doc.new_page(width=72, height=72)
                    page.draw_rect(pymupdf.Rect(10, 10, 60, 60), color=(0, 0, 0), fill=(0, 0, 0))
                    doc.save(path)
            row = {"id": "synthetic", "class": "2->1 (90°)", "M": 1, "N": 1,
                   "quell_pdf_sha256": "0" * 64}
            review = {"target_page": 1, "target_file": target.name, "ncc_score": 0.47,
                      "match_method": "sift_ransac_full_sheet", "needs_review": True,
                      "rotation": 90, "box": [0.0, 0.0, 1.0, 1.0], "source_slot_skipped": 0}
            previous = {**row, "records": [{"work_id": row["id"], "class": row["class"],
                        "source_page": 1, "quell_pdf_sha256": row["quell_pdf_sha256"],
                        "targets": [review]}], "scores": [0.47], "needs_review": [{"target_page": 1}],
                        "errors": [], "blank_pages": 0, "complete": False, "seconds": 1.0}
            accepted = {**review, "needs_review": False, "match_method": "sift_ransac_radiometric",
                        "gradient_ncc": 0.91, "clahe_ncc": 0.88, "valid": True, "reasons": [],
                        "inliers": 1200, "inlier_ratio": 0.9, "rms_px": 0.2, "matches": 1300,
                        "feature_detector": "SIFT", "cut_rotation": 270}
            with mock.patch.object(gt, "sift_ransac_full_sheet", return_value=accepted) as sift:
                result = gt.retry_needs_review_200dpi(row, previous, str(source), str(reference))

            self.assertTrue(sift.call_args.kwargs["allow_radiometric"])
            stored = result["records"][0]["targets"][0]
            self.assertEqual(stored["match_method"], "sift_ransac_radiometric")
            self.assertEqual(stored["gradient_ncc"], 0.91)
            self.assertEqual(stored["clahe_ncc"], 0.88)
            self.assertTrue(result["complete"])


class ManualReviewTests(unittest.TestCase):
    def previous(self):
        targets = [
            {"target_page": 30, "target_file": "seite_030.pdf", "ncc_score": 0.881708,
             "match_method": "page_geometry_multiscale_ncc", "needs_review": True,
             "rotation": 90, "box": [0.1, 0.4, 0.9, 0.8]},
            {"target_page": 31, "target_file": "seite_031.pdf", "ncc_score": 0.5,
             "match_method": "page_geometry_multiscale_ncc", "needs_review": True,
             "rotation": 90, "box": [0.1, 0.4, 0.9, 0.8]},
        ]
        return {"id": "manual-work", "class": "2->1 (90°)", "M": 1, "N": 2,
                "records": [{"work_id": "manual-work", "class": "2->1 (90°)", "source_page": 16,
                             "quell_pdf_sha256": "0" * 64, "targets": targets}],
                "scores": [0.881708, 0.5], "needs_review": [{"target_page": 30}, {"target_page": 31}],
                "errors": [], "blank_pages": 0, "complete": False, "seconds": 1.0}

    def review(self, target_page=30):
        return {"work_id": "manual-work", "source_page": 16, "target_page": target_page,
                "box": [0.099083, 0.412143, 0.900701, 0.793476], "rotation": 90,
                "match_method": "manual_review_verified", "needs_review": False,
                "review_reason": "Sichtprüfung am Kontaktbogen: Rand-NCC-Artefakt.",
                "review_evidence": {"sift_inliers": 4407, "rms_px": 0.221320}}

    def test_only_explicitly_listed_unresolved_page_is_overridden(self):
        with tempfile.TemporaryDirectory() as tempdir:
            path = Path(tempdir) / "manual_reviews.jsonl"
            path.write_text(gt.json.dumps(self.review()) + "\n", encoding="utf-8")
            result = gt.apply_manual_reviews([self.previous()], path)[0]

        listed, unlisted = result["records"][0]["targets"]
        self.assertFalse(listed["needs_review"])
        self.assertEqual(listed["match_method"], "manual_review_verified")
        self.assertEqual(listed["box"], self.review()["box"])
        self.assertEqual(listed["review_evidence"]["sift_inliers"], 4407)
        self.assertTrue(unlisted["needs_review"])
        self.assertEqual(unlisted["match_method"], "page_geometry_multiscale_ncc")
        self.assertEqual(len(result["needs_review"]), 1)
        self.assertFalse(result["complete"])

    def test_manual_review_cannot_replace_an_accepted_page(self):
        previous = self.previous()
        previous["records"][0]["targets"][0]["needs_review"] = False
        with tempfile.TemporaryDirectory() as tempdir:
            path = Path(tempdir) / "manual_reviews.jsonl"
            path.write_text(gt.json.dumps(self.review()) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not needs_review"):
                gt.apply_manual_reviews([previous], path)


if __name__ == "__main__":
    unittest.main()
