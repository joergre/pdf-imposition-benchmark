import importlib.util
from pathlib import Path
import unittest

import cv2
import numpy as np

MODULE_PATH = Path(__file__).parents[1] / "scripts" / "build_ground_truth.py"
spec = importlib.util.spec_from_file_location("build_ground_truth_v21", MODULE_PATH)
gt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gt)


class SiftAcceptanceGateTests(unittest.TestCase):
    def test_warped_ncc_path_requires_all_three_conditions(self):
        base = {"inliers": 40, "rms_px": 1.49, "inlier_ratio": 0.40, "ncc_warped": 0.92}
        self.assertEqual(gt.sift_acceptance_method(base), "sift_ransac_warped_ncc")
        for key, value in (("inliers", 39), ("rms_px", 1.50), ("ncc_warped", 0.9199)):
            self.assertIsNone(gt.sift_acceptance_method({**base, key: value}))

    def test_sparse_page_path_is_narrower_and_stricter(self):
        base = {"inliers": 80, "rms_px": 0.79, "inlier_ratio": 0.50, "ncc_warped": 0.85}
        self.assertEqual(gt.sift_acceptance_method(base), "sift_ransac_sparse_page")
        for key, value in (("inliers", 79), ("rms_px", 0.80),
                           ("inlier_ratio", 0.4999), ("ncc_warped", 0.8499)):
            self.assertIsNone(gt.sift_acceptance_method({**base, key: value}))


class GeometrySanityTests(unittest.TestCase):
    def test_reflection_anisotropy_deskew_and_bounds_fail_closed(self):
        shape = (100, 80)
        valid = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float64)
        checked = gt.geometry_sanity(valid, shape, shape)
        self.assertTrue(checked["valid"])
        reflected = valid.copy()
        reflected[0, 0] = -1.0
        self.assertFalse(gt.geometry_sanity(reflected, shape, shape)["valid"])
        anisotropic = valid.copy()
        anisotropic[0, 0] = 1.10
        self.assertFalse(gt.geometry_sanity(anisotropic, shape, shape)["valid"])
        angle = np.deg2rad(5.0)
        rotated = np.array([[np.cos(angle), -np.sin(angle), 0.0],
                            [np.sin(angle), np.cos(angle), 0.0]])
        self.assertFalse(gt.geometry_sanity(rotated, shape, shape)["valid"])
        outside = valid.copy()
        outside[0, 2] = 81.0
        self.assertFalse(gt.geometry_sanity(outside, shape, shape)["valid"])

    def test_near_edge_box_is_clipped_after_tolerance_check(self):
        matrix = np.array([[1.0, 0.0, -0.02 * 80], [0.0, 1.0, 0.0]])
        checked = gt.geometry_sanity(matrix, (100, 80), (100, 80))
        self.assertTrue(checked["valid"])
        self.assertEqual(checked["box"][:2], [0.0, 0.0])
        self.assertAlmostEqual(checked["box"][2], 0.98)
        self.assertEqual(checked["box"][3], 1.0)


class SiblingCollisionTests(unittest.TestCase):
    def test_iou_threshold_is_strict(self):
        first = [0.0, 0.0, 0.5, 1.0]
        disjoint = [0.5, 0.0, 1.0, 1.0]
        overlapping = [0.3, 0.0, 0.8, 1.0]
        self.assertEqual(gt.box_iou(first, disjoint), 0.0)
        self.assertAlmostEqual(gt.box_iou(first, overlapping), 1.0 / 4.0)
        self.assertFalse(gt.sibling_boxes_clear(first, [overlapping]))
        self.assertTrue(gt.sibling_boxes_clear(first, [disjoint]))


class SiftFullSheetIntegrationTests(unittest.TestCase):
    def test_subpixel_affine_warp_recovers_scaled_deskewed_page(self):
        rng = np.random.default_rng(20261218)
        target = np.full((240, 170), 255, dtype=np.uint8)
        for _ in range(90):
            x0, y0 = rng.integers([0, 0], [160, 230])
            x1, y1 = rng.integers([0, 0], [160, 230])
            cv2.line(target, (int(x0), int(y0)), (int(x1), int(y1)), 0, 1)
        for _ in range(30):
            center = tuple(int(v) for v in rng.integers([5, 5], [160, 230]))
            cv2.circle(target, center, int(rng.integers(2, 7)), 0, 1)
        scaled = cv2.resize(target, (255, 360), interpolation=cv2.INTER_LINEAR)
        matrix = cv2.getRotationMatrix2D((255 / 2, 360 / 2), 1.25, 1.0)
        placed = cv2.warpAffine(scaled, matrix, (255, 360), flags=cv2.INTER_LINEAR,
                                borderMode=cv2.BORDER_CONSTANT, borderValue=255)
        source = np.full((430, 330), 255, dtype=np.uint8)
        source[30:390, 30:285] = placed
        result = gt.sift_ransac_full_sheet(source, target, rotations=(0,))
        self.assertIsNotNone(result)
        self.assertGreaterEqual(result["inliers"], 40)
        self.assertLess(result["rms_px"], 1.5)
        self.assertGreaterEqual(result["ncc_warped"], 0.92, result)
        self.assertEqual(result["match_method"], "sift_ransac_warped_ncc")
        self.assertFalse(result["needs_review"])

    def test_match_only_prefilter_reuses_feature_cache(self):
        rng = np.random.default_rng(20261219)
        target = rng.integers(0, 256, (120, 90), dtype=np.uint8)
        source = np.full((180, 150), 255, dtype=np.uint8)
        source[20:140, 30:120] = cv2.resize(target, (90, 120), interpolation=cv2.INTER_LINEAR)
        cache = {}
        prefilter = gt.sift_ransac_full_sheet(source, target, rotations=(0,), feature_cache=cache,
                                              match_only=True)
        self.assertGreaterEqual(prefilter["matches"], 8)
        self.assertNotIn("rms_px", prefilter)
        self.assertTrue(cache)
        result = gt.sift_ransac_full_sheet(source, target, rotations=(0,), feature_cache=cache)
        self.assertGreaterEqual(result["inliers"], 8)

    def test_blank_input_fails_closed(self):
        blank = np.full((100, 100), 255, dtype=np.uint8)
        self.assertIsNone(gt.sift_ransac_full_sheet(blank, blank, rotations=(0,)))


if __name__ == "__main__":
    unittest.main()
