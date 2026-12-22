"""Unit tests for the F0/F1 harnesses (no external tools required)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harnesses.common import make_record
from harnesses.f0_naive.run_f0 import identity_cuts, legacy_dir, naive_5050_cuts
from harnesses.f1_classical.run_f1 import _cuts_from_mask, _gutter, _map_box_back

ROW = {"work_id": "W1", "source_page": 3, "class": "2->1"}


def test_identity_cuts():
    assert identity_cuts() == [{"order_idx": 0, "bbox_norm": [0.0, 0.0, 1.0, 1.0], "rotation_deg": 0}]


def test_naive_5050_landscape_and_portrait():
    assert naive_5050_cuts(1000, 500)[0]["bbox_norm"] == [0.0, 0.0, 0.5, 1.0]
    assert naive_5050_cuts(500, 1000)[0]["bbox_norm"] == [0.0, 0.0, 1.0, 0.5]
    assert naive_5050_cuts(500, 500)[0]["bbox_norm"] == [0.0, 0.0, 0.5, 1.0]  # width >= height


def test_make_record_zero_based_and_free():
    rec = make_record(ROW, "f0_identity_1up", "F0", identity_cuts(), started=0.0)
    assert rec["source_page_idx"] == 2 and rec["cost_usd"] == 0.0
    assert rec["tokens_in"] == 0 and rec["tokens_out"] == 0 and rec["split"] == "dev"


def test_legacy_dir_missing(tmp_path):
    assert legacy_dir(tmp_path, "nope") is None


def test_map_box_back_roundtrip():
    assert _map_box_back([0.1, 0.2, 0.3, 0.4], 0) == [0.1, 0.2, 0.3, 0.4]
    assert _map_box_back([0.1, 0.2, 0.3, 0.4], 90) == pytest.approx([0.6, 0.1, 0.8, 0.3])
    assert _map_box_back([0.1, 0.2, 0.3, 0.4], -90) == pytest.approx([0.2, 0.7, 0.4, 0.9])


def test_gutter_and_single_cut():
    import numpy as np

    mask = np.zeros((100, 100), dtype=np.uint8)
    mask[20:80, 20:40] = 255
    mask[20:80, 60:80] = 255
    assert _gutter(mask, "vertical") is not None and abs(_gutter(mask, "vertical") - 0.5) < 0.03
    boxes = _cuts_from_mask(mask, "double")
    assert boxes is not None and len(boxes) == 2
    assert boxes[0][2] < 0.5 < boxes[1][0]
    single = _cuts_from_mask(mask, "single")
    assert single is not None and len(single) == 1
