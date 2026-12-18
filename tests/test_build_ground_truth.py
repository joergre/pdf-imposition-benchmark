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


if __name__ == "__main__":
    unittest.main()
