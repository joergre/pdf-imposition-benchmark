import sys, json
from pathlib import Path
import pytest, numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "verifier"))
import verify_pdf_split as v

def pred(**kw):
    base = {"run_id":"r1","family":"f","split":"dev","werk_id":"W1","source_page_idx":0,"abstained":False,"latency_ms":10.0,"cost_usd":0.01,"tokens_in":1,"tokens_out":2,"predicted_cuts":[{"order_idx":0,"bbox_norm":[0.0,0.0,1.0,1.0],"rotation_deg":0}]}
    base.update(kw); return base

def gt(**kw):
    base = {"work_id":"W1","class":"1->1","source_page":1,"targets":[{"box":[0.0,0.0,1.0,1.0],"rotation":0,"target_page":1}]}
    base.update(kw); return base

def test_box_iou_identical_and_disjoint():
    assert v.box_iou([0,0,1,1],[0,0,1,1]) == 1.0
    assert v.box_iou([0,0,.5,.5],[.5,.5,1,1]) == 0.0

def test_match_threshold_025():
    pairs, up, ug = v.match_cuts([{"bbox_norm":[0,0,.5,1],"rotation_deg":0}], [{"bbox_norm":[0,0,1,1],"rotation_deg":0,"target_page":1}])
    # IoU = .5 -> matched
    assert pairs and not up
    pairs, up, ug = v.match_cuts([{"bbox_norm":[0,0,.2,.2],"rotation_deg":0}], [{"bbox_norm":[0.9,0.9,1,1],"rotation_deg":0,"target_page":1}])
    assert not pairs and up == [0] and ug == [0]

def test_em_split_requires_k_equal_iou_rotation():
    s = v.evaluate_sheet(gt(), pred(), {}, "off", False, Path("/nonexistent"))
    assert s["em_split"] == 1.0 and s["sheet_verified_pass"] == 1
    s2 = v.evaluate_sheet(gt(), pred(predicted_cuts=[{"order_idx":0,"bbox_norm":[0,0,1,1],"rotation_deg":90}]), {}, "off", False, Path("/nonexistent"))
    assert s2["em_split"] == 0.0 and s2["sheet_verified_pass"] == 0

def test_em_split_iou_below_050_fails():
    s = v.evaluate_sheet(gt(), pred(predicted_cuts=[{"order_idx":0,"bbox_norm":[0,0,0.4,1],"rotation_deg":0}]), {}, "off", False, Path("/nonexistent"))
    assert s["em_split"] == 0.0

def test_kendall_tau_reversed():
    assert v.kendall_tau_from_orders([3,2,1],[1,2,3]) == -1.0
    assert v.kendall_tau_from_orders([1,2,3],[1,2,3]) == 1.0
    assert v.kendall_tau_from_orders([1],[1]) is None

def test_em_order_and_tau_sheet():
    g = gt(targets=[{"box":[0,0,.5,1],"rotation":0,"target_page":1},{"box":[.5,0,1,1],"rotation":0,"target_page":2}])
    p = pred(predicted_cuts=[{"order_idx":0,"bbox_norm":[.5,0,1,1],"rotation_deg":0},{"order_idx":1,"bbox_norm":[0,0,.5,1],"rotation_deg":0}])
    s = v.evaluate_sheet(g, p, {}, "off", False, Path("/nonexistent"))
    assert s["kendall_tau"] == -1.0 and s["em_order"] == 0

def test_missing_sheet_counts_as_failure():
    s = v.evaluate_sheet(gt(), None, {}, "off", False, Path("/nonexistent"))
    assert s["missing_prediction_sheet"] is True and s["sheet_verified_pass"] == 0 and s["em_split"] == 0.0

def test_blank_targets_excluded():
    g = gt(targets=[{"box":[0,0,1,1],"rotation":0,"target_page":1},{"box":[0,0,.5,.5],"rotation":0,"target_page":2,"is_blank_target":True}])
    assert len(v.expected_cuts(g)) == 1

def test_schema_missing_field_and_bad_bbox():
    with pytest.raises(ValueError): v.validate_prediction({k: val for k, val in pred().items() if k != "cost_usd"})
    with pytest.raises(ValueError): v.validate_prediction(pred(predicted_cuts=[{"order_idx":0,"bbox_norm":[0,0,2,1],"rotation_deg":0}]))

def test_ink_mask_and_metrics_fallback():
    img = np.full((200,200), 255, np.uint8); img[50:150, 50:150] = 0  # large ink block
    ink = v.ink_mask(img); assert ink.sum() > 1000
    r = v.ink_metrics_for_cut(ink, [0.2,0.2,0.8,0.8], [0.2,0.2,0.8,0.8])
    assert r["ink_inclusion_recall"] == 1.0 and r["overcrop_flag"] is False
    # small ink (<50 after margin) -> core fallback path, still returns dict
    img2 = np.full((200,200), 255, np.uint8); img2[90:95, 90:95] = 0
    r2 = v.ink_metrics_for_cut(v.ink_mask(img2), [0,0,1,1], [0,0,1,1]); assert "ink_inclusion_recall" in r2

def test_overcrop_when_pred_shrinks():
    img = np.full((200,200), 255, np.uint8); img[20:180, 20:180] = 0
    r = v.ink_metrics_for_cut(v.ink_mask(img), [0,0,1,1], [0.4,0.4,0.6,0.6])
    assert r["ink_inclusion_recall"] < 0.995 and r["overcrop_flag"] is True

def test_false_split_flag_unmatched_with_ink():
    img = np.full((200,200), 255, np.uint8); img[10:100, 10:100] = 0
    assert v.false_split_flag(v.ink_mask(img), [0,0,0.5,0.5], unmatched=True) is True
    assert v.false_split_flag(v.ink_mask(img), [0,0,0.5,0.5], unmatched=False) is False

def test_anchor_and_deletion_rate():
    assert v.anchor_of_line("Hello world") == "Helloworld"  # len 10 -> whole
    assert v.anchor_of_line("abcdefghijkl") == "abcdehijkl"
    assert v.levenshtein_deletions("ABC","ABC") == 0
    assert v.levenshtein_deletions("ABC","AC") == 1
    assert v.deletion_rate("Hello world", "Hello world") == 0.0

def test_ocr_mode_off_sets_nulls():
    s = v.evaluate_sheet(gt(), pred(), {}, "off", False, Path("/nonexistent"))
    assert s["details"][0]["bclr_vs_gt_ocr"] is None and s["details"][0]["bclr_vs_md"] is None

def test_summary_hashes_and_missing(tmp_path, monkeypatch):
    gt_f, pred_f = tmp_path/"gt.jsonl", tmp_path/"pred.jsonl"
    gt_f.write_text(json.dumps(gt())+"\n"); pred_f.write_text("")  # missing sheet
    out_r, out_s = tmp_path/"rep.json", tmp_path/"sheets.jsonl"
    assert v.main(["--ground-truth",str(gt_f),"--predictions",str(pred_f),"--corpus-dir",str(tmp_path),"--gt-ocr-cache",str(tmp_path/"cache"),"--output-report",str(out_r),"--output-per-sheet",str(out_s),"--ocr-mode","off"]) == 0
    rep = json.loads(out_r.read_text())
    assert rep["missing_sheets"] == 1 and rep["sheet_verified_pass_rate"] == 0.0
    assert len(rep["ground_truth_sha256"]) == 64 and len(rep["verifier_sha256"]) == 64
