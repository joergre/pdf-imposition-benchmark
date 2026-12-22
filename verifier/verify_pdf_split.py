#!/usr/bin/env python3
"""Verify PDF-split predictions against ground truth.

Implements the formal verifier metrics: bipartite IoU matching,
em_split / kendall_tau / em_order, ink-aware asymmetric geometry at
150 DPI, and OCR-based BCLR (first/last 5 non-whitespace characters
per line, Levenshtein deletions). See verifier/README.md.
Conventions: GT ``source_page`` is 1-based; prediction
``source_page_idx`` is 0-based, i.e. ``source_page_idx == source_page - 1``.
GT ``rotation`` is compared against prediction ``rotation_deg`` (mod 360).
"""
from __future__ import annotations

import argparse, hashlib, json, math, shutil, subprocess, sys
import numpy as np
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

REQUIRED_PRED_FIELDS = {"run_id","family","split","werk_id","source_page_idx","abstained","latency_ms","cost_usd","tokens_in","tokens_out","predicted_cuts"}
REQUIRED_CUT_FIELDS = {"order_idx","bbox_norm","rotation_deg"}
CLASSES = ["1->1", "2->1", "2->1 (90°)", "4->1"]

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1<<20), b""):
            h.update(chunk)
    return h.hexdigest()

def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if line.strip():
                try: rows.append(json.loads(line))
                except json.JSONDecodeError as e: raise ValueError(f"{path}:{i}: invalid JSON: {e}") from e
    return rows

def box_iou(a, b) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1]); x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x1-x0) * max(0.0, y1-y0)
    if inter == 0: return 0.0
    area_a = max(0.0, a[2]-a[0]) * max(0.0, a[3]-a[1]); area_b = max(0.0, b[2]-b[0]) * max(0.0, b[3]-b[1])
    return inter / (area_a + area_b - inter) if area_a + area_b - inter > 0 else 0.0

def validate_prediction(row: Any) -> dict[str, Any]:
    if not isinstance(row, dict): raise ValueError("prediction row must be a JSON object")
    missing = REQUIRED_PRED_FIELDS - set(row)
    if missing: raise ValueError(f"prediction missing fields: {sorted(missing)}")
    if not isinstance(row["predicted_cuts"], list): raise ValueError("predicted_cuts must be a list")
    seen = set()
    for cut in row["predicted_cuts"]:
        if not isinstance(cut, dict) or REQUIRED_CUT_FIELDS - set(cut): raise ValueError(f"cut missing fields: {cut!r}")
        if not isinstance(cut["order_idx"], int) or isinstance(cut["order_idx"], bool): raise ValueError("order_idx must be int")
        if cut["order_idx"] in seen: raise ValueError("duplicate order_idx")
        seen.add(cut["order_idx"])
        bb = cut["bbox_norm"]
        if not (isinstance(bb, list) and len(bb) == 4 and all(isinstance(v,(int,float)) and not isinstance(v,bool) for v in bb)): raise ValueError("bbox_norm must be [x0,y0,x1,y1] numbers")
        if not (0 <= bb[0] < bb[2] <= 1 and 0 <= bb[1] < bb[3] <= 1): raise ValueError(f"bbox_norm out of range/order: {bb}")
        if not isinstance(cut["rotation_deg"], int) or isinstance(cut["rotation_deg"], bool): raise ValueError("rotation_deg must be int")
    for k in ("latency_ms","cost_usd","tokens_in","tokens_out"):
        if not isinstance(row[k], (int,float)) or isinstance(row[k], bool): raise ValueError(f"{k} must be numeric")
    if not isinstance(row["source_page_idx"], int) or isinstance(row["source_page_idx"], bool): raise ValueError("source_page_idx must be int")
    if not isinstance(row["abstained"], bool): raise ValueError("abstained must be bool")
    for k in ("run_id","family","split","werk_id"):
        if not isinstance(row[k], str) or not row[k]: raise ValueError(f"{k} must be a non-empty string")
    return row

def expected_cuts(gt_row: dict[str, Any]) -> list[dict[str, Any]]:
    cuts = [t for t in gt_row.get("targets", []) if not t.get("is_blank_target")]
    cuts.sort(key=lambda t: int(t["target_page"]))
    return [{"target_page": int(t["target_page"]), "bbox_norm": list(map(float, t["box"])), "rotation_deg": int(t["rotation"])} for t in cuts]

def match_cuts(predicted, expected):
    """Return (pairs, unmatched_pred_idx, unmatched_gt_idx). IoU >= 0.25."""
    import numpy as np
    from scipy.optimize import linear_sum_assignment
    if not predicted or not expected: return [], list(range(len(predicted))), list(range(len(expected)))
    iou = np.array([[box_iou(p["bbox_norm"], g["bbox_norm"]) for g in expected] for p in predicted], dtype=float)
    r, c = linear_sum_assignment(-iou)
    pairs, up, ug = [], set(range(len(predicted))), set(range(len(expected)))
    for pi, gi in zip(r, c):
        if iou[pi, gi] >= 0.25:
            pairs.append((int(pi), int(gi), float(iou[pi, gi]))); up.discard(int(pi)); ug.discard(int(gi))
    return pairs, sorted(up), sorted(ug)

def kendall_tau_from_orders(pred_order, gt_order):
    """pred_order/gt_order: sequences of comparable keys in respective order. Returns None if <2 shared."""
    shared = [v for v in pred_order if v in set(gt_order)]
    if len(shared) < 2: return None
    rank = {v: i for i, v in enumerate(gt_order)}; pos = {v: i for i, v in enumerate(pred_order)}
    conc = disc = ties = 0
    for i in range(len(shared)):
        for j in range(i+1, len(shared)):
            prod = (pos[shared[i]]-pos[shared[j]]) * (rank[shared[i]]-rank[shared[j]])
            if prod > 0: conc += 1
            elif prod < 0: disc += 1
            else: ties += 1
    denom = math.sqrt((conc+disc) * (conc+disc+ties))
    return (conc-disc)/denom if denom else None

def anchor_of_line(line: str) -> str:
    chars = [c for c in line if not c.isspace()]
    if len(chars) <= 10: return "".join(chars)
    return "".join(chars[:5] + chars[-5:])

def levenshtein_deletions(ref: str, hyp: str) -> int:
    """Deletions in an optimal unit-cost alignment (substitutions/insertions cost 1)."""
    # dp[i][j]: cost aligning ref[:i] with hyp[:j]
    prev = list(range(len(hyp)+1)); cur = [0]*(len(hyp)+1)
    for i, rc in enumerate(ref, 1):
        cur[0] = i
        for j, hc in enumerate(hyp, 1):
            cur[j] = min(prev[j]+1, cur[j-1]+1, prev[j-1]+(rc != hc))
        prev, cur = cur, prev
    # Traceback counting deletions (ref char consumed, hyp char not)
    dp = [[0]*(len(hyp)+1) for _ in range(len(ref)+1)]
    for i in range(len(ref)+1): dp[i][0] = i
    for j in range(len(hyp)+1): dp[0][j] = j
    for i, rc in enumerate(ref, 1):
        for j, hc in enumerate(hyp, 1):
            dp[i][j] = min(dp[i-1][j]+1, dp[i][j-1]+1, dp[i-1][j-1]+(rc != hc))
    i, j, deletions = len(ref), len(hyp), 0
    while i > 0 or j > 0:
        if i > 0 and j > 0 and dp[i][j] == dp[i-1][j-1] + (ref[i-1] != hyp[j-1]): i -= 1; j -= 1
        elif i > 0 and dp[i][j] == dp[i-1][j] + 1: deletions += 1; i -= 1
        elif j > 0: j -= 1
        else: i -= 1
    return deletions

def deletion_rate(ref_text: str, hyp_text: str) -> float | None:
    total, deletions = 0, 0
    for line in ref_text.splitlines():
        anchor = anchor_of_line(line)
        if not anchor: continue
        deletions += levenshtein_deletions(anchor, hyp_text)  # hyp searched in whole OCR text per line anchor
        total += len(anchor)
    return deletions/total if total else None

# ---- ink geometry (pure numpy/cv2, testable on arrays) ----
def ink_mask(gray) -> Any:
    """Otsu dark pixels, 2x2 opening. Returns boolean mask."""
    import cv2, numpy as np
    arr = np.asarray(gray)
    if arr.ndim != 2: raise ValueError("grayscale 2D array required")
    _, bw = cv2.threshold(arr, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
    opened = cv2.morphologyEx(bw, cv2.MORPH_OPEN, kernel)
    return opened > 0

def _box_mask(shape, box_norm, shrink_frac):
    h, w = shape
    x0 = int(round((box_norm[0] + shrink_frac*(box_norm[2]-box_norm[0])) * w))
    y0 = int(round((box_norm[1] + shrink_frac*(box_norm[3]-box_norm[1])) * h))
    x1 = int(round((box_norm[2] - shrink_frac*(box_norm[2]-box_norm[0])) * w))
    y1 = int(round((box_norm[3] - shrink_frac*(box_norm[3]-box_norm[1])) * h))
    mask = np.zeros((h, w), dtype=bool)
    if x1 > x0 and y1 > y0: mask[max(0,y0):max(0,y1), max(0,x0):max(0,x1)] = True
    return mask

def ink_metrics_for_cut(ink, gt_box, pred_box_or_none):
    """IIR/NBR for one GT cut. pred_box_or_none: predicted bbox_norm or None."""
    import numpy as np
    import numpy as np
    g_edge = _box_mask(ink.shape, gt_box, 0.015)  # 1.5% edge margin excluded
    m = ink & g_edge
    if int(m.sum()) < 50:  # fallback inner 90% core (5% shrink)
        m = ink & _box_mask(ink.shape, gt_box, 0.05)
    if pred_box_or_none is None:
        return {"ink_inclusion_recall": 0.0, "overcrop_flag": True, "neighbor_bleed_rate": None, "ink_pixels": int(m.sum()), "fallback_core": True}
    p = _box_mask(ink.shape, pred_box_or_none, 0.0)
    iir = float((m & p).sum() / m.sum()) if m.sum() else 1.0
    in_p = ink & p
    nbr = float((in_p & ~_box_mask(ink.shape, gt_box, 0.0)).sum() / in_p.sum()) if in_p.sum() else 0.0
    return {"ink_inclusion_recall": iir, "overcrop_flag": bool(iir < 0.995), "neighbor_bleed_rate": nbr, "ink_pixels": int(m.sum()), "fallback_core": False}

def false_split_flag(ink, pred_box, unmatched: bool) -> bool:
    if not unmatched: return False
    return bool(int((ink & _box_mask(ink.shape, pred_box, 0.0)).sum()) >= 50)

# ---- PDF / OCR helpers ----
def find_corpus_pdf(corpus_dir: Path, work_id: str) -> Path | None:
    d = corpus_dir / work_id
    if not d.is_dir(): return None
    cands = sorted(p for p in d.glob("*.pdf") if not p.name.startswith("tmp") and "tmp" not in p.parts[-1].lower() and ".tmp" not in p.name)
    # exclude tmp/ subdirectories: glob *.pdf only top level, fine
    return cands[0] if cands else None

def render_cut_text(pdf_path: Path, source_page: int, bbox_norm, rotation_deg, dpi=300) -> str:
    import pymupdf
    doc = pymupdf.open(pdf_path)
    try:
        page = doc[source_page - 1]
        rect = page.rect
        clip = pymupdf.Rect(bbox_norm[0]*rect.width, bbox_norm[1]*rect.height, bbox_norm[2]*rect.width, bbox_norm[3]*rect.height)
        page.set_cropbox(clip)
        page.set_rotation(int(rotation_deg) % 360)
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
        import subprocess, tempfile, os
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            pix.save(tf.name); tmp = tf.name
        try:
            out = subprocess.run(["tesseract", tmp, "stdout", "-l", "deu", "--psm", "6"], capture_output=True, text=True, timeout=120, check=True)
            return out.stdout
        finally: os.unlink(tmp)
    finally: doc.close()

def load_gt_cache(cache_dir: Path | None) -> dict[tuple, dict]:
    if not cache_dir or not (cache_dir / "cache.jsonl").is_file(): return {}
    out = {}
    for row in read_jsonl(cache_dir / "cache.jsonl"):
        out[(row["werk_id"], int(row["source_page"]), int(row["target_page"]))] = row
    return out

def evaluate_sheet(gt_row, pred, cache, ocr_mode, tesseract_ok, corpus_dir):
    expected = expected_cuts(gt_row)
    predicted = sorted(pred["predicted_cuts"], key=lambda c: c["order_idx"]) if pred else []
    pairs, up, ug = match_cuts(predicted, expected)
    pair_by_gt = {gi: (pi, iou) for pi, gi, iou in pairs}; pair_by_pred = {pi: (gi, iou) for pi, gi, iou in pairs}
    k_equal = len(predicted) == len(expected)
    details = []
    # ink render (once per sheet)
    ink = None; pdf_path = find_corpus_pdf(corpus_dir, gt_row["work_id"]) if corpus_dir else None
    if pdf_path:
        try:
            import pymupdf
            doc = pymupdf.open(pdf_path); pix = doc[int(gt_row["source_page"])-1].get_pixmap(dpi=150, colorspace=pymupdf.csGRAY, alpha=False); doc.close()
            import numpy as np
            ink = ink_mask(np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width))
        except Exception: ink = None
    for gi, g in enumerate(expected):
        pred_box = predicted[pair_by_gt[gi][0]]["bbox_norm"] if gi in pair_by_gt else None
        iou = pair_by_gt[gi][1] if gi in pair_by_gt else 0.0
        rot_ok = bool(gi in pair_by_gt and predicted[pair_by_gt[gi][0]]["rotation_deg"] % 360 == g["rotation_deg"] % 360)
        em = int(k_equal and gi in pair_by_gt and iou >= 0.50 and rot_ok)
        d = {"target_page": g["target_page"], "bbox_norm_gt": g["bbox_norm"], "bbox_norm_pred": pred_box,
             "rotation_deg_gt": g["rotation_deg"], "rotation_deg_pred": (predicted[pair_by_gt[gi][0]]["rotation_deg"] if gi in pair_by_gt else None),
             "iou": iou, "matched": gi in pair_by_gt, "rotation_exact": rot_ok, "em_split": em, "missing_prediction": gi not in pair_by_gt}
        if ink is not None:
            d.update(ink_metrics_for_cut(ink, g["bbox_norm"], pred_box))
        else:
            d.update({"ink_inclusion_recall": None, "overcrop_flag": None, "neighbor_bleed_rate": None, "ink_pixels": None, "fallback_core": None})
        if ocr_mode != "off" and tesseract_ok and pdf_path:
            if gi in pair_by_gt:
                try:
                    pred_text = render_cut_text(pdf_path, int(gt_row["source_page"]), pred_box, predicted[pair_by_gt[gi][0]]["rotation_deg"])
                    gt_entry = cache.get((gt_row["work_id"], int(gt_row["source_page"]), g["target_page"]))
                    d["bclr_vs_gt_ocr"] = deletion_rate(gt_entry["text"], pred_text) if gt_entry else None
                except Exception: d["bclr_vs_gt_ocr"] = None
            else: d["bclr_vs_gt_ocr"] = None
            md_path = corpus_dir / gt_row["work_id"] / "md" / f"seite_{g['target_page']:03d}.md" if corpus_dir else None
            if md_path and md_path.is_file():
                try:
                    md_text = md_path.read_text(encoding="utf-8", errors="replace")
                    d["bclr_vs_md"] = deletion_rate(md_text, pred_text) if gi in pair_by_gt and "pred_text" in locals() else None
                except Exception: d["bclr_vs_md"] = None
            else: d["bclr_vs_md"] = None
        else:
            d.update({"bclr_vs_gt_ocr": None, "bclr_vs_md": None})
        details.append(d)
    # false_split per predicted cut (unmatched with >=50 ink pixels)
    pred_flags = []
    for pi, p in enumerate(predicted):
        fs = bool(false_split_flag(ink, p["bbox_norm"], pi in set(up))) if ink is not None else False
        pred_flags.append({"order_idx": p["order_idx"], "unmatched": pi in set(up), "false_split_flag": fs})
    tau = None; em_order = None
    if len(expected) >= 2:
        pred_keys = [expected[gi]["target_page"] for pi, gi, _ in sorted(pairs, key=lambda x: predicted[x[0]]["order_idx"])]
        gt_keys = [g["target_page"] for g in expected]
        tau = kendall_tau_from_orders(pred_keys, gt_keys)
        em_order = int(k_equal and len(pairs) == len(expected) and pred_keys == gt_keys)
    em_sheet = int(k_equal and all(d["em_split"] for d in details)) if details else int(k_equal)
    # sheet_verified_pass
    ink_ok = all(d.get("overcrop_flag") is not True for d in details) and not any(f["false_split_flag"] for f in pred_flags)
    ocr_ok = all((d.get("bclr_vs_gt_ocr") in (None, 0.0)) for d in details)
    passed = int(bool(em_sheet and ink_ok and ocr_ok))
    _pred = pred or {}
    return {
        "run_id": _pred.get("run_id"), "family": _pred.get("family"), "split": _pred.get("split"),
        "werk_id": gt_row["work_id"], "class": gt_row["class"], "source_page": int(gt_row["source_page"]),
        "source_page_idx": int(gt_row["source_page"]) - 1, "abstained": bool(_pred.get("abstained")) if pred else True,
        "missing_prediction_sheet": pred is None, "latency_ms": _pred.get("latency_ms"), "cost_usd": _pred.get("cost_usd"),
        "tokens_in": _pred.get("tokens_in"), "tokens_out": _pred.get("tokens_out"),
        "k_gt": len(expected), "k_pred": len(predicted), "k_equal": k_equal, "em_split_sheet": em_sheet,
        "em_split": float(np_mean([d["em_split"] for d in details])) if details else 0.0,
        "kendall_tau": tau, "em_order": em_order, "sheet_verified_pass": passed,
        "ink_inclusion_recall_mean": float(np_mean([d["ink_inclusion_recall"] for d in details if d.get("ink_inclusion_recall") is not None])) if any(d.get("ink_inclusion_recall") is not None for d in details) else None,
        "overcrop_flag_any": bool(any(d.get("overcrop_flag") for d in details)),
        "false_split_any": bool(any(f["false_split_flag"] for f in pred_flags)),
        "bclr_vs_gt_ocr_mean": float(np_mean([d["bclr_vs_gt_ocr"] for d in details if d.get("bclr_vs_gt_ocr") is not None])) if any(d.get("bclr_vs_gt_ocr") is not None for d in details) else None,
        "bclr_vs_md_mean": float(np_mean([d["bclr_vs_md"] for d in details if d.get("bclr_vs_md") is not None])) if any(d.get("bclr_vs_md") is not None for d in details) else None,
        "details": details, "predicted_cuts_flags": pred_flags,
    }

def np_mean(vals):
    import numpy as np; return float(np.mean(vals)) if vals else 0.0

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ground-truth", required=True); ap.add_argument("--predictions", required=True)
    ap.add_argument("--corpus-dir", required=True); ap.add_argument("--gt-ocr-cache", required=True)
    ap.add_argument("--output-report", required=True); ap.add_argument("--output-per-sheet", required=True)
    ap.add_argument("--ocr-mode", choices=["auto","full","off"], default="auto"); ap.add_argument("--jobs", type=int, default=12)
    args = ap.parse_args(argv)
    gt_path, pred_path, corpus_dir, cache_dir = Path(args.ground_truth), Path(args.predictions), Path(args.corpus_dir), Path(args.gt_ocr_cache)
    gt_rows = read_jsonl(gt_path)
    pred_rows = [validate_prediction(r) for r in read_jsonl(pred_path)]
    pred_by_key = {}
    for p in pred_rows: pred_by_key[(p["werk_id"], int(p["source_page_idx"]))] = p
    tesseract_ok = shutil.which("tesseract") is not None
    cache = load_gt_cache(cache_dir)
    if args.ocr_mode == "full" and (not cache or not tesseract_ok):
        print("OCR mode 'full' requires a GT OCR cache and tesseract", file=sys.stderr); return 2
    if args.ocr_mode == "auto" and (not cache or not tesseract_ok):
        print("warning: OCR unavailable (cache or tesseract missing); OCR metrics set to null", file=sys.stderr)
    def work(gt_row): return evaluate_sheet(gt_row, pred_by_key.get((gt_row["work_id"], int(gt_row["source_page"])-1)), cache, args.ocr_mode, tesseract_ok, corpus_dir)
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        sheets = list(ex.map(work, gt_rows))
    sheets.sort(key=lambda s: (s["werk_id"], s["source_page"]))
    Path(args.output_per_sheet).parent.mkdir(parents=True, exist_ok=True)
    with Path(args.output_per_sheet).open("w", encoding="utf-8") as f:
        for s in sheets: f.write(json.dumps(s, ensure_ascii=False, sort_keys=True) + "\n")
    def mean(key):
        vals = [float(s[key]) for s in sheets if isinstance(s.get(key), (int, float))]
        return float(sum(vals)/len(vals)) if vals else None
    by_class = {}
    for cls in CLASSES:
        sub = [s for s in sheets if s["class"] == cls]
        if sub: by_class[cls] = {"sheets": len(sub), "sheet_verified_pass_rate": mean("sheet_verified_pass") if sub else None,
            "em_split": float(sum(s["em_split"] for s in sub)/len(sub)), "kendall_tau_mean": (sum(s["kendall_tau"] for s in sub if s["kendall_tau"] is not None)/len([s for s in sub if s["kendall_tau"] is not None])) if any(s["kendall_tau"] is not None for s in sub) else None,
            "em_order_rate": (sum(s["em_order"] for s in sub if s["em_order"] is not None)/len([s for s in sub if s["em_order"] is not None])) if any(s["em_order"] is not None for s in sub) else None,
            "bclr_vs_gt_ocr_mean": (sum(s["bclr_vs_gt_ocr_mean"] for s in sub if s["bclr_vs_gt_ocr_mean"] is not None)/len([s for s in sub if s["bclr_vs_gt_ocr_mean"] is not None])) if any(s["bclr_vs_gt_ocr_mean"] is not None for s in sub) else None}
    report = {"ground_truth_sha256": sha256_file(gt_path), "predictions_sha256": sha256_file(pred_path),
              "verifier_sha256": sha256_file(Path(__file__).resolve()), "ocr_mode": args.ocr_mode,
              "ocr_status": "off" if args.ocr_mode == "off" else ("available" if (cache and tesseract_ok) else "unavailable"),
              "sheets": len(sheets), "missing_sheets": sum(s["missing_prediction_sheet"] for s in sheets),
              "sheet_verified_pass_rate": mean("sheet_verified_pass"), "em_split": mean("em_split"),
              "kendall_tau_mean": (sum(s["kendall_tau"] for s in sheets if s["kendall_tau"] is not None)/len([s for s in sheets if s["kendall_tau"] is not None])) if any(s["kendall_tau"] is not None for s in sheets) else None,
              "em_order_rate": (sum(s["em_order"] for s in sheets if s["em_order"] is not None)/len([s for s in sheets if s["em_order"] is not None])) if any(s["em_order"] is not None for s in sheets) else None,
              "overcrop_rate_sheets": mean("overcrop_flag_any"), "false_split_rate_sheets": mean("false_split_any"),
              "bclr_vs_gt_ocr_mean": mean("bclr_vs_gt_ocr_mean"), "bclr_vs_md_mean": mean("bclr_vs_md_mean"),
              "abstention_rate": mean("abstained"), "by_class": by_class, "per_sheet_file": str(args.output_per_sheet)}
    Path(args.output_report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output_report).write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"sheets": report["sheets"], "sheet_verified_pass_rate": report["sheet_verified_pass_rate"], "em_split": report["em_split"]}, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
