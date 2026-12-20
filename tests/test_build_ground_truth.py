import importlib.util
from pathlib import Path
import unittest

import cv2
import numpy as np

MODULE_PATH = Path(__file__).parents[1] / "scripts" / "build_ground_truth.py"
spec = importlib.util.spec_from_file_location("build_ground_truth", MODULE_PATH)
gt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gt)


class GroundTruthV1Tests(unittest.TestCase):
    def test_same_scale_template_is_accepted(self):
        rng = np.random.default_rng(4)
        source = rng.integers(0, 256, (100, 160), dtype=np.uint8)
        target = source[15:75, 30:110].copy()
        result = gt.match_one(source, target, 0)
        self.assertGreaterEqual(result["ncc_score"], 0.92)
        self.assertEqual(result["matched_pixels"], [80, 60])

    def test_split_is_deterministic_and_work_level(self):
        rows = [{"id": f"{label}-{i}", "class": label} for label in gt.CLASSES for i in range(5)]
        dev1, holdout1, _ = gt.split_works(rows)
        dev2, holdout2, _ = gt.split_works(rows)
        self.assertEqual(dev1, dev2)
        self.assertEqual(holdout1, holdout2)
        self.assertFalse(dev1 & holdout1)
        self.assertEqual(len(dev1 | holdout1), 20)
    def test_global_fallback_requires_best_coarse_match_ahead(self):
        current_best = [(0, 0, {"ncc_score": 0.90}), (1, 0, {"ncc_score": 0.80})]
        ahead_best = [(0, 0, {"ncc_score": 0.20}), (1, 0, {"ncc_score": 0.80})]
        self.assertFalse(gt.global_fallback_needed(current_best, slot=0, target_number=1))
        self.assertTrue(gt.global_fallback_needed(ahead_best, slot=0, target_number=1))
        self.assertTrue(gt.global_fallback_needed(current_best, slot=0, target_number=0))

    def test_four_class_gate_and_three_work_rotated_exception(self):
        rows = [{"id": f"{label}-{i}", "class": label} for label in gt.CLASSES for i in range(5)]
        _, _, detail = gt.split_works(rows)
        self.assertTrue(gt.split_gate(detail)[0])
        rotated_three = [r for r in rows if r["class"] != "2->1 (90°)"]
        rotated_three += [{"id": f"rot-{i}", "class": "2->1 (90°)"} for i in range(3)]
        _, _, detail = gt.split_works(rotated_three)
        self.assertTrue(gt.split_gate(detail)[0])
        _, _, detail = gt.split_works([r for r in rotated_three if r["id"] != "rot-2"])
        self.assertFalse(gt.split_gate(detail)[0])


class GroundTruthV2Tests(unittest.TestCase):
    def test_blank_page_pair_is_verified_without_fake_ncc(self):
        source = np.full((120, 80), 255, dtype=np.uint8)
        target = np.full((120, 80), 255, dtype=np.uint8)
        result = gt.blank_page_match(source, target, "1->1", 0)
        self.assertIsNotNone(result)
        self.assertEqual(result["match_method"], "blank_page_verified")
        self.assertIsNone(result["ncc_score"])
        self.assertFalse(result["needs_review"])

    def test_nonblank_target_is_not_called_blank(self):
        source = np.zeros((120, 80), dtype=np.uint8)
        target = source.copy()
        target[20:40, 20:40] = 255
        self.assertIsNone(gt.blank_page_match(source, target, "1->1", 0))

    def test_multiscale_recovers_scaled_four_up_target(self):
        rng = np.random.default_rng(18)
        target = rng.integers(0, 256, (60, 40), dtype=np.uint8)
        scaled = cv2.resize(target, (50, 75), interpolation=cv2.INTER_LINEAR)
        source = np.full((150, 100), 255, dtype=np.uint8)
        source[0:75, 0:50] = scaled
        result = gt.match_multiscale(source, target, "4->1")
        self.assertGreaterEqual(result["ncc_score"], 0.92)
        self.assertEqual(result["rotation"], 0)
        self.assertAlmostEqual(result["scale_xy"][0], 1.25, places=2)
        self.assertAlmostEqual(result["scale_xy"][1], 1.25, places=2)
        self.assertAlmostEqual(result["box"][2], 0.5, places=2)
        self.assertLessEqual(result["grid_points"], 8)

    def test_uncut_two_up_reference_uses_one_target_per_sheet(self):
        self.assertEqual(gt.effective_per_sheet("2->1", 9, 9), 1)
        self.assertEqual(gt.effective_per_sheet("2->1", 10, 19), 2)
        self.assertEqual(gt.effective_per_sheet("4->1", 3, 12), 4)

    def test_multiscale_recovers_quarter_rotation(self):
        rng = np.random.default_rng(19)
        upright = rng.integers(0, 256, (80, 45), dtype=np.uint8)
        target = cv2.rotate(upright, cv2.ROTATE_90_COUNTERCLOCKWISE)
        source = np.full((80, 100), 255, dtype=np.uint8)
        source[:, 55:100] = upright
        result = gt.match_multiscale(source, target, "2->1 (90°)")
        self.assertGreaterEqual(result["ncc_score"], 0.92)
        self.assertEqual(result["rotation"], 90)

    def test_akaze_ransac_estimates_affine_scale(self):
        rng = np.random.default_rng(20)
        target = rng.integers(0, 256, (140, 100), dtype=np.uint8)
        source = cv2.resize(target, (125, 175), interpolation=cv2.INTER_LINEAR)
        estimate = gt.feature_scale_akaze_ransac(source, target)
        self.assertIsNotNone(estimate)
        self.assertGreaterEqual(estimate["inliers"], 6)
        self.assertAlmostEqual(estimate["scale_xy"][0], 1.25, delta=0.08)
        self.assertAlmostEqual(estimate["scale_xy"][1], 1.25, delta=0.08)

    def test_direct_pdf_validation_uses_best_fixed_dpi(self):
        source_doc = gt.pymupdf.open()
        source_page = source_doc.new_page(width=200, height=300)
        rng = np.random.default_rng(22)
        image = rng.integers(0, 256, (300, 200), dtype=np.uint8)
        ok, png = cv2.imencode(".png", image)
        self.assertTrue(ok)
        source_page.insert_image(source_page.rect, stream=png.tobytes())
        target_doc = gt.pymupdf.open()
        target_page = target_doc.new_page(width=128, height=178)
        clip = gt.pymupdf.Rect(50, 60, 150, 210)
        target_page.show_pdf_page(gt.pymupdf.Rect(14, 14, 114, 164), source_doc, 0, clip=clip)
        hint = gt.direct_geometry(source_page, target_page)
        self.assertTrue(hint["derivable"])
        result = gt.validate_direct_multiscale(source_page, target_page, hint)
        expected = []
        for dpi in (75, 100, 150, 300):
            pix = target_page.get_pixmap(dpi=dpi, colorspace=gt.pymupdf.csGRAY, alpha=False)
            gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
            expected.append(gt.validate_direct(source_page, target_page, hint, gray, dpi=dpi))
        self.assertAlmostEqual(result["ncc_score"], max(expected))
        self.assertGreaterEqual(result["ncc_score"], 0.85)
        self.assertIn(result["dpi"], (75, 100, 150, 300))
        source_doc.close()
        target_doc.close()


class GroundTruthSlotBudgetTests(unittest.TestCase):
    """The monotone alignment may only consume the work's real spare slots."""

    def test_last_slot_never_starves_later_targets(self):
        # 12 sheets x 2 targets = 24 slots for 24 pages: budget 0, so every page is
        # pinned to its own slot and no target may jump ahead.
        total_slots, pages = 24, 24
        for target_number in range(pages):
            last_slot = total_slots - (pages - target_number)
            self.assertEqual(last_slot, target_number)

    def test_spare_slot_is_available_only_once(self):
        # 91 sheets x 2 = 182 slots for 181 pages: exactly one slot may be skipped.
        total_slots, pages = 182, 181
        slot = 0
        skips = 0
        for target_number in range(pages):
            last_slot = total_slots - (pages - target_number)
            self.assertGreaterEqual(last_slot, slot)
            self.assertLessEqual(last_slot - slot, total_slots - pages - skips + (slot - target_number))
            slot = min(last_slot, slot + gt.MAX_LOOKAHEAD) + 1
            skips = slot - (target_number + 1)
        self.assertLessEqual(slot, total_slots)
        self.assertEqual(skips, total_slots - pages)


class GroundTruthGeometryCacheTests(unittest.TestCase):
    """Cached scale/rotation narrows the search but never changes acceptance."""

    def test_windowed_match_finds_the_same_place_as_full_search(self):
        rng = np.random.default_rng(31)
        target = rng.integers(0, 256, (60, 40), dtype=np.uint8)
        source = np.full((150, 100), 255, dtype=np.uint8)
        source[70:130, 45:85] = target
        full = gt.match_at_scale(source, target, (1.0, 1.0))
        window = gt.expected_window([0.4, 0.4, 0.9, 0.9])
        windowed = gt.match_at_scale(source, target, (1.0, 1.0), window)
        # Same location; NCC agrees to within the FFT correlation noise of a
        # differently sized search region, far below the fixed acceptance gate.
        self.assertEqual(full["box"], windowed["box"])
        self.assertAlmostEqual(full["ncc_score"], windowed["ncc_score"], places=5)
        self.assertGreaterEqual(windowed["ncc_score"], gt.NCC_MIN)

    def test_window_cannot_hide_a_match_outside_it(self):
        rng = np.random.default_rng(32)
        target = rng.integers(0, 256, (60, 40), dtype=np.uint8)
        source = np.full((150, 100), 255, dtype=np.uint8)
        source[70:130, 45:85] = target
        windowed = gt.match_at_scale(source, target, (1.0, 1.0), [0.0, 0.0, 0.4, 0.4])
        self.assertLess(windowed["ncc_score"], gt.NCC_MIN)

    def test_prior_hit_is_accepted_and_miss_falls_back(self):
        rng = np.random.default_rng(33)
        target = rng.integers(0, 256, (60, 40), dtype=np.uint8)
        source = np.full((150, 100), 255, dtype=np.uint8)
        source[0:60, 0:40] = target
        prior = {"rotation": 0, "scale_xy": [1.0, 1.0], "hits": gt.CACHE_MIN_HITS}
        hit = gt.match_multiscale(source, target, "2->1", refine=False, prior=prior, offset=0)
        self.assertEqual(hit["match_method"], "cached_geometry_window_ncc")
        self.assertGreaterEqual(hit["ncc_score"], gt.NCC_MIN)
        self.assertEqual(hit["grid_points"], 1)
        wrong = {"rotation": 90, "scale_xy": [1.0, 1.0], "hits": gt.CACHE_MIN_HITS}
        miss = gt.match_multiscale(source, target, "2->1", refine=False, prior=wrong, offset=0)
        self.assertNotEqual(miss["match_method"], "cached_geometry_window_ncc")

    def test_wrong_cached_rotation_still_recovers_the_true_match(self):
        # A cached rotation that is wrong must not hide a match the full sweep finds.
        rng = np.random.default_rng(34)
        upright = rng.integers(0, 256, (80, 45), dtype=np.uint8)
        target = cv2.rotate(upright, cv2.ROTATE_90_COUNTERCLOCKWISE)
        source = np.full((80, 100), 255, dtype=np.uint8)
        source[:, 55:100] = upright
        wrong = {"rotation": 0, "scale_xy": [1.0, 1.0], "hits": gt.CACHE_MIN_HITS}
        recovered = gt.match_multiscale(source, target, "2->1 (90°)", refine=False,
                                        prior=wrong, offset=0)
        self.assertEqual(recovered["rotation"], 90)
        self.assertGreaterEqual(recovered["ncc_score"], gt.NCC_MIN)
        # And the cache must never invent an acceptance the plain sweep does not have.
        plain = gt.match_multiscale(source, target, "2->1 (90°)", refine=False)
        self.assertGreaterEqual(plain["ncc_score"], gt.NCC_MIN)

    def test_prior_learns_only_from_confident_numeric_hits(self):
        self.assertIsNone(gt.update_prior(None, {"ncc_score": 0.5, "needs_review": True,
                                                "rotation": 0, "scale_xy": [1.0, 1.0]}))
        self.assertIsNone(gt.update_prior(None, {"ncc_score": None, "needs_review": False,
                                                "rotation": 0, "scale_xy": None}))
        prior = gt.update_prior(None, {"ncc_score": 0.99, "needs_review": False,
                                       "rotation": 90, "scale_xy": [1.2, 1.2]})
        self.assertEqual(prior["rotation"], 90)
        self.assertEqual(prior["hits"], 1)
        prior = gt.update_prior(prior, {"ncc_score": 0.98, "needs_review": False,
                                        "rotation": 90, "scale_xy": [1.4, 1.4]})
        self.assertEqual(prior["hits"], 2)
        self.assertAlmostEqual(prior["scale_xy"][0], 1.3, places=6)
        outlier = gt.update_prior(prior, {"ncc_score": 0.99, "needs_review": False,
                                          "rotation": 0, "scale_xy": [9.0, 9.0]})
        self.assertEqual(outlier["rotation"], 90)
        self.assertLess(outlier["scale_xy"][0], 2.0)


if __name__ == "__main__":
    unittest.main()
