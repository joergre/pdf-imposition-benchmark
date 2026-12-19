#!/usr/bin/env python3
"""Summarize v2 splits and run selected read-only rejection forensics.

The script never changes the v2 acceptance gate. SIFT/RANSAC is reported as a
separate v2.1 candidate measurement, not retroactively applied to v2 JSONL.
All runtime locations are command-line arguments; emitted JSON contains no paths.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re
from typing import Any

import cv2
import numpy as np

CLASSES = ("1->1", "2->1", "2->1 (90°)", "4->1")
FORENSIC_CLASSES = ("2->1", "2->1 (90°)", "4->1")


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError(f"Cannot load module: {path.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def split_summary(paths: dict[str, Path]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for split, path in paths.items():
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        by_class = {}
        for label in CLASSES:
            selected = [row for row in rows if row["class"] == label]
            targets = [target for row in selected for target in row["targets"]]
            by_class[label] = {
                "works": len({row["work_id"] for row in selected}),
                "sheets": len(selected),
                "target_pages": len(targets),
                "numeric_accepts": sum(t["ncc_score"] is not None for t in targets),
                "verified_blanks": sum(t["match_method"] == "blank_page_verified" for t in targets),
                "work_ids": sorted({row["work_id"] for row in selected}),
            }
        result[split] = {"sheets": len(rows), "works": len({r["work_id"] for r in rows}),
                         "target_pages": sum(len(r["targets"]) for r in rows), "by_class": by_class}
    return result


def parse_report(path: Path) -> tuple[dict[str, str], list[dict[str, Any]]]:
    classes: dict[str, str] = {}
    reviews: list[dict[str, Any]] = []
    in_review = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line == "## needs_review":
            in_review = True
            continue
        if not line.startswith("| Meder_"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if in_review and len(cells) == 5:
            try:
                reviews.append({"work_id": cells[0], "source_page": int(cells[1]),
                                "target_page": int(cells[2]), "match_method": cells[3],
                                "ncc_score": float(cells[4])})
            except ValueError:
                continue
        elif not in_review and len(cells) == 10:
            classes[cells[0]] = cells[1]
    return classes, reviews


def select_cases(classes: dict[str, str], reviews: list[dict[str, Any]], per_class: int = 2) -> list[dict[str, Any]]:
    selected = []
    for label in FORENSIC_CLASSES:
        candidates = [dict(row, match_class=label) for row in reviews
                      if classes.get(row["work_id"]) == label]
        candidates.sort(key=lambda row: (-row["ncc_score"], row["work_id"], row["target_page"]))
        selected.extend(candidates[:per_class])
    return selected


def normalized_ncc(source: np.ndarray, target: np.ndarray, mask: np.ndarray | None = None) -> float:
    if source.shape != target.shape or min(source.shape) < 2:
        return -1.0
    a = source.astype(np.float64)
    b = target.astype(np.float64)
    if mask is not None:
        valid = mask > 0
        if valid.sum() < 2:
            return -1.0
        a, b = a[valid], b[valid]
    else:
        a, b = a.ravel(), b.ravel()
    a -= a.mean()
    b -= b.mean()
    denominator = float(np.sqrt(np.dot(a, a) * np.dot(b, b)))
    return float(np.dot(a, b) / denominator) if denominator > 1e-12 else -1.0


def resized_crop(source: np.ndarray, box: list[float], target_shape: tuple[int, int]) -> np.ndarray:
    height, width = source.shape
    x0, y0 = int(round(box[0] * width)), int(round(box[1] * height))
    x1, y1 = int(round(box[2] * width)), int(round(box[3] * height))
    crop = source[y0:y1, x0:x1]
    if crop.size == 0:
        raise ValueError("Empty source crop")
    th, tw = target_shape
    interpolation = cv2.INTER_AREA if crop.shape[0] > th or crop.shape[1] > tw else cv2.INTER_LINEAR
    return cv2.resize(crop, (tw, th), interpolation=interpolation)


def rotate_bound(image: np.ndarray, angle: float) -> np.ndarray:
    height, width = image.shape
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), angle, 1.0)
    return cv2.warpAffine(image, matrix, (width, height), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=255)


def percentile_stretch(image: np.ndarray) -> np.ndarray:
    low, high = np.percentile(image, (1.0, 99.0))
    if high <= low:
        return image.copy()
    return np.clip((image.astype(np.float32) - low) * 255.0 / (high - low), 0, 255).astype(np.uint8)


def radiometric_metrics(source: np.ndarray, target: np.ndarray, box: list[float]) -> dict[str, Any]:
    crop = resized_crop(source, box, target.shape)
    raw = normalized_ncc(crop, target)
    _, source_binary = cv2.threshold(crop, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    _, target_binary = cv2.threshold(target, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    otsu = normalized_ncc(source_binary, target_binary)
    stretched = normalized_ncc(percentile_stretch(crop), percentile_stretch(target))
    deskew = []
    for quarter_degree in range(-12, 13):
        angle = quarter_degree / 4.0
        deskew.append({"angle_degrees": angle,
                       "ncc": normalized_ncc(crop, rotate_bound(target, angle))})
    best = max(deskew, key=lambda row: row["ncc"])
    return {"raw_ncc": raw, "otsu_binary_ncc": otsu, "percentile_stretch_ncc": stretched,
            "deskew_best": best, "deskew_delta": best["ncc"] - raw,
            "source_unique_gray_levels": int(np.unique(crop).size),
            "target_unique_gray_levels": int(np.unique(target).size),
            "source_exact_binary_fraction": float(np.mean((crop == 0) | (crop == 255))),
            "target_exact_binary_fraction": float(np.mean((target == 0) | (target == 255)))}


def sift_ransac_proof(source_crop: np.ndarray, target: np.ndarray) -> dict[str, Any]:
    detector = cv2.SIFT_create(nfeatures=8000, contrastThreshold=0.005)
    kp_source, des_source = detector.detectAndCompute(source_crop, None)
    kp_target, des_target = detector.detectAndCompute(target, None)
    base = {"source_keypoints": len(kp_source), "target_keypoints": len(kp_target)}
    if des_source is None or des_target is None or len(kp_source) < 8 or len(kp_target) < 8:
        return {**base, "inliers": 0, "passes_v21_candidate_gate": False}
    pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(des_target, des_source, k=2)
    good = [m for m, n in pairs if m.distance < 0.75 * n.distance]
    if len(good) < 8:
        return {**base, "matches": len(good), "inliers": 0, "passes_v21_candidate_gate": False}
    src = np.float32([kp_target[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst = np.float32([kp_source[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    matrix, inlier_mask = cv2.estimateAffine2D(src, dst, method=cv2.RANSAC,
                                                ransacReprojThreshold=1.5, maxIters=10000,
                                                confidence=0.999, refineIters=20)
    if matrix is None or inlier_mask is None:
        return {**base, "matches": len(good), "inliers": 0, "passes_v21_candidate_gate": False}
    inlier_mask = inlier_mask.ravel().astype(bool)
    projected = cv2.transform(src, matrix)
    errors = np.linalg.norm(projected - dst, axis=2).ravel()[inlier_mask]
    inliers = int(inlier_mask.sum())
    rms = float(np.sqrt(np.mean(errors ** 2))) if errors.size else None
    median = float(np.median(errors)) if errors.size else None
    p90 = float(np.percentile(errors, 90)) if errors.size else None
    angle = math.degrees(math.atan2(float(matrix[1, 0]), float(matrix[0, 0])))
    height, width = source_crop.shape
    warped = cv2.warpAffine(target, matrix, (width, height), flags=cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_CONSTANT, borderValue=255)
    ones = np.full(target.shape, 255, dtype=np.uint8)
    valid = cv2.warpAffine(ones, matrix, (width, height), flags=cv2.INTER_NEAREST,
                           borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    valid = cv2.erode(valid, np.ones((3, 3), dtype=np.uint8))
    warped_ncc = normalized_ncc(source_crop, warped, valid)
    return {**base, "matches": len(good), "inliers": inliers,
            "reprojection_rms_px": rms, "reprojection_median_px": median,
            "reprojection_p90_px": p90, "affine_angle_degrees": angle,
            "affine_target_to_source_crop": matrix.tolist(), "warped_ncc": warped_ncc,
            "passes_v21_candidate_gate": bool(inliers >= 40 and rms is not None and rms < 1.5)}


def image_metadata(page: Any) -> list[dict[str, Any]]:
    result = []
    for info in page.get_image_info()[:8]:
        result.append({key: info.get(key) for key in ("width", "height", "colorspace", "bpc", "size")})
    return result


def analyze_case(case: dict[str, Any], worker_root: Path, matcher_path: Path) -> dict[str, Any]:
    gt = load_module(matcher_path, "executed_matcher_" + re.sub(r"\W", "_", case["work_id"]))
    corpus = worker_root / "data" / "corpus"
    cache = worker_root / "data" / "vps-ref"
    inventory = json.loads((worker_root / "data" / "inventory.json").read_text(encoding="utf-8"))
    row = next(item for item in inventory["eligible"] if item["id"] == case["work_id"])
    manifest_path = worker_root / "repo" / "ground_truth" / "corpus_manifest.jsonl"
    hashes = {item["werk_id"]: item["quell_pdf_sha256"] for item in
              map(json.loads, manifest_path.read_text(encoding="utf-8").splitlines())}
    row = {**row, "quell_pdf_sha256": hashes[row["id"]]}
    source = gt.choose_source(corpus / row["id"])
    reference = gt.reference_dir(corpus, cache, row["id"], row["N"])
    work = gt.reconstruct_work(row, str(source), str(reference))
    record = next(r for r in work["records"] if r["source_page"] == case["source_page"])
    target = next(t for t in record["targets"] if t["target_page"] == case["target_page"])
    target_path = sorted(reference.glob("seite_*.pdf"), key=lambda p: gt.natural(p.name))[case["target_page"] - 1]
    with gt.pymupdf.open(source) as source_doc, gt.pymupdf.open(target_path) as target_doc:
        source_page = source_doc[case["source_page"] - 1]
        target_page = target_doc[0]
        source_gray = gt.render_gray(source_page)
        target_gray = gt.render_gray(target_page)
        metadata = {"source_images": image_metadata(source_page), "target_images": image_metadata(target_page)}
    rotated = gt.rotate_image(target_gray, target["rotation"])
    radiometry = radiometric_metrics(source_gray, rotated, target["box"])
    height, width = source_gray.shape
    crop = source_gray[int(round(target["box"][1] * height)):int(round(target["box"][3] * height)),
                       int(round(target["box"][0] * width)):int(round(target["box"][2] * width))]
    proof = sift_ransac_proof(crop, rotated)
    if proof["passes_v21_candidate_gate"]:
        interpretation = "Feature geometry corroborated; raw-NCC rejection is not by itself evidence of a wrong box."
    else:
        interpretation = "Feature gate not met; neither geometric correctness nor a radiometric-only cause is established."
    return {"selection": case, "reconstructed": {key: target.get(key) for key in
            ("ncc_score", "rotation", "box", "scale_xy", "matched_pixels", "match_method",
             "direct_pdf_ncc", "direct_pdf_dpi")}, "metadata": metadata,
            "radiometry": radiometry, "sift_ransac": proof, "interpretation": interpretation,
            "matcher_sha256": sha256(matcher_path)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker-root", type=Path, required=True)
    parser.add_argument("--matcher", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--summary-only", action="store_true")
    args = parser.parse_args(argv)
    if not 1 <= args.jobs <= 12:
        parser.error("--jobs must be in 1..12")
    root = args.worker_root
    summary = split_summary({"dev": root / "out" / "ground_truth_dev.jsonl",
                             "holdout": root / "out" / "ground_truth_holdout.jsonl"})
    classes, reviews = parse_report(root / "out" / "2026-12-18_ground_truth_report_v2.md")
    cases = select_cases(classes, reviews)
    output: dict[str, Any] = {"split_summary": summary, "needs_review_total": len(reviews),
                              "selected_cases": cases, "forensics": []}
    if not args.summary_only:
        cv2.setNumThreads(1)
        with concurrent.futures.ProcessPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(analyze_case, case, root, args.matcher) for case in cases]
            for future in concurrent.futures.as_completed(futures):
                result = future.result()
                output["forensics"].append(result)
                print("FORENSIC_CASE " + json.dumps({
                    "work_id": result["selection"]["work_id"],
                    "target_page": result["selection"]["target_page"],
                    "reported_ncc": result["selection"]["ncc_score"],
                    "reconstructed_ncc": result["reconstructed"]["ncc_score"],
                    "inliers": result["sift_ransac"]["inliers"],
                    "reprojection_rms_px": result["sift_ransac"].get("reprojection_rms_px"),
                    "candidate_gate": result["sift_ransac"]["passes_v21_candidate_gate"]},
                    ensure_ascii=False), flush=True)
        output["forensics"].sort(key=lambda row: (FORENSIC_CLASSES.index(row["selection"]["match_class"]),
                                                   row["selection"]["work_id"], row["selection"]["target_page"]))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("V2_FORENSICS_OK " + json.dumps({"cases": len(output["forensics"]), "jobs": args.jobs,
          "dev_sheets": summary["dev"]["sheets"], "holdout_sheets": summary["holdout"]["sheets"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
