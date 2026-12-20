import copy
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import pymupdf

MODULE_PATH = Path(__file__).parents[1] / "scripts" / "build_ground_truth.py"
spec = importlib.util.spec_from_file_location("build_ground_truth_v22", MODULE_PATH)
gt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gt)


class Sift200DpiFallbackTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        root = Path(self.tempdir.name)
        self.reference = root / "reference"
        self.reference.mkdir()
        self.source = root / "source.pdf"
        with pymupdf.open() as doc:
            page = doc.new_page(width=72, height=72)
            page.draw_rect(pymupdf.Rect(10, 10, 60, 60), color=(0, 0, 0), fill=(0, 0, 0))
            doc.save(self.source)
        self.target = self.reference / "seite_002.pdf"
        with pymupdf.open() as doc:
            page = doc.new_page(width=72, height=72)
            page.draw_rect(pymupdf.Rect(12, 12, 58, 58), color=(0, 0, 0), fill=(0, 0, 0))
            doc.save(self.target)
        self.accepted = {
            "target_page": 1, "target_file": "seite_001.pdf", "ncc_score": 0.99,
            "match_method": "multiscale_ncc", "needs_review": False, "rotation": 0,
            "box": [0.0, 0.0, 0.5, 1.0],
        }
        self.review = {
            "target_page": 2, "target_file": "seite_002.pdf", "ncc_score": 0.83,
            "match_method": "sift_ransac_full_sheet", "needs_review": True, "rotation": 90,
            "box": [0.5, 0.0, 1.0, 1.0], "source_slot_skipped": 0,
        }
        self.row = {"id": "synthetic", "class": "2->1 (90°)", "M": 1, "N": 2,
                    "quell_pdf_sha256": "0" * 64}
        self.previous = {**self.row, "records": [{"work_id": "synthetic", "class": "2->1 (90°)",
                         "source_page": 1, "quell_pdf_sha256": "0" * 64,
                         "targets": [copy.deepcopy(self.accepted), copy.deepcopy(self.review)]}],
                         "scores": [0.99, 0.83], "needs_review": [{"target_page": 2}], "errors": [],
                         "blank_pages": 0, "complete": False, "seconds": 12.0}
        self.fallback_hit = {
            "ncc_score": 0.95, "ncc_warped": 0.95, "match_method": "sift_ransac_warped_ncc",
            "needs_review": False, "rotation": 90, "cut_rotation": 270, "inliers": 80,
            "matches": 100, "inlier_ratio": 0.8, "rms_px": 0.4, "box": [0.5, 0.0, 1.0, 1.0],
        }

    def tearDown(self):
        self.tempdir.cleanup()

    def test_render_gray_honours_explicit_200_dpi(self):
        with pymupdf.open(self.source) as doc:
            self.assertEqual(gt.render_gray(doc[0], dpi=200).shape, (200, 200))
            self.assertEqual(gt.render_gray(doc[0], dpi=100).shape, (100, 100))

    def test_fallback_touches_only_review_page_and_preserves_accepted_page(self):
        original_render = gt.render_gray
        rendered_dpis = []

        def tracking_render(page, dpi=gt.DPI):
            rendered_dpis.append(dpi)
            return original_render(page, dpi=dpi)

        with mock.patch.object(gt, "render_gray", side_effect=tracking_render), \
                mock.patch.object(gt, "sift_ransac_full_sheet", return_value=copy.deepcopy(self.fallback_hit)) as sift:
            result = gt.retry_needs_review_200dpi(self.row, self.previous, str(self.source), str(self.reference))

        self.assertEqual(result["records"][0]["targets"][0], self.accepted)
        retried = result["records"][0]["targets"][1]
        self.assertFalse(retried["needs_review"])
        self.assertEqual(retried["fallback_dpi"], 200)
        self.assertEqual(retried["fallback_stage"], 4)
        self.assertEqual(retried["target_page"], 2)
        self.assertTrue(result["complete"])
        self.assertEqual(result["needs_review"], [])
        self.assertEqual(rendered_dpis, [200, 200])
        self.assertEqual(sift.call_count, 1)

    def test_failed_fallback_leaves_review_record_unchanged(self):
        rejected = {**self.fallback_hit, "ncc_score": 0.83, "ncc_warped": 0.83,
                    "match_method": "sift_ransac_full_sheet", "needs_review": True}
        with mock.patch.object(gt, "sift_ransac_full_sheet", return_value=rejected):
            result = gt.retry_needs_review_200dpi(self.row, self.previous, str(self.source), str(self.reference))
        self.assertEqual(result["records"][0]["targets"][0], self.accepted)
        self.assertEqual(result["records"][0]["targets"][1], self.review)
        self.assertFalse(result["complete"])

    def test_merge_replaces_only_refreshed_works(self):
        other = {"id": "other", "records": [{"sentinel": True}]}
        merged = gt.merge_updated_results([self.previous, other], [{**self.previous, "complete": True}])
        self.assertTrue(merged[0]["complete"])
        self.assertEqual(merged[1], other)


if __name__ == "__main__":
    unittest.main()
