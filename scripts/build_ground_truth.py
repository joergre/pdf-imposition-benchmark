#!/usr/bin/env python3
"""Build v2 multi-scale ground truth from read-only PDF inputs.

Required environment variables:
  BENCHMARK_CORPUS_DIR  root containing one directory per work
  BENCHMARK_REF_DIR     isolated reference-page cache
  BENCHMARK_OUT_DIR     writable JSONL destination
  BENCHMARK_INVENTORY   baseline audit inventory JSON
Optional: BENCHMARK_REPORT_DIR (defaults to BENCHMARK_OUT_DIR).

The matcher uses page geometry, AKAZE + RANSAC affine estimation and a fine
anisotropic multi-scale grid. Acceptance remains TM_CCOEFF_NORMED >= 0.92.
Verified blank pairs carry no fabricated NCC and are marked blank_page_verified.
No input PDF is modified; no local path is emitted into benchmark artifacts.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import math
import os
from pathlib import Path
import random
import re
import statistics
import time

import cv2
import numpy as np
import pymupdf

SEED = 20261218
NCC_MIN = 0.92
DPI = 100
CLASSES = ("1->1", "2->1", "2->1 (90°)", "4->1")
PER_SHEET = {"1->1": 1, "2->1": 2, "2->1 (90°)": 2, "4->1": 4}
FINE_GRID = (0.96, 0.98, 1.0, 1.02, 1.04)
# Geometry cache: after this many confident hits the real target->source scale and the
# dominant rotation of a work are reused, and the template search is restricted to a
# window around the expected sheet position. The cache only narrows where we look;
# acceptance stays at NCC_MIN and every miss falls back to the unrestricted search.
CACHE_MIN_HITS = 3
WINDOW_MARGIN = 0.25
MAX_LOOKAHEAD = 8


def natural(name: str):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", name)]


def render_gray(page: pymupdf.Page) -> np.ndarray:
    pix = page.get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)


def rotations_for(label: str) -> tuple[int, ...]:
    return (90, 270, 0, 180) if label in ("2->1 (90°)", "4->1") else (0, 90, 180, 270)


def rotate_image(image: np.ndarray, rotation: int) -> np.ndarray:
    if rotation == 0:
        return image
    if rotation == 90:
        return cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
    if rotation == 180:
        return cv2.rotate(image, cv2.ROTATE_180)
    return cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)


def layout_for(source: np.ndarray, target: np.ndarray, label: str) -> tuple[int, int]:
    if label == "1->1":
        return 1, 1
    if label == "4->1":
        return 2, 2
    source_aspect = source.shape[1] / source.shape[0]
    target_aspect = target.shape[1] / target.shape[0]
    options = ((2, 1), (1, 2))
    return min(options, key=lambda c: abs(math.log(source_aspect / (c[0] * target_aspect / c[1]))))


def normalized_grid_box(label: str, offset: int, source: np.ndarray, target: np.ndarray) -> list[float]:
    cols, rows = layout_for(source, target, label)
    position = offset % (cols * rows)
    col, row = position % cols, position // cols
    return [col / cols, row / rows, (col + 1) / cols, (row + 1) / rows]


def image_stats(image: np.ndarray) -> dict:
    edges = cv2.Canny(image, 50, 150)
    return {"variance": float(np.var(image)), "std": float(np.std(image)),
            "edge_fraction": float(np.mean(edges > 0))}


def is_blank(image: np.ndarray, *, source_region: bool = False) -> bool:
    stats = image_stats(image)
    std_limit = 4.0 if source_region else 2.0
    edge_limit = 0.0015 if source_region else 0.001
    return stats["std"] <= std_limit and stats["edge_fraction"] <= edge_limit


def crop_normalized(image: np.ndarray, box: list[float]) -> np.ndarray:
    height, width = image.shape
    x0, y0 = int(round(box[0] * width)), int(round(box[1] * height))
    x1, y1 = int(round(box[2] * width)), int(round(box[3] * height))
    return image[y0:y1, x0:x1]


def blank_page_match(source: np.ndarray, target: np.ndarray, label: str, offset: int) -> dict | None:
    """Accept only when both target and its class/position-specific source region are blank."""
    if not is_blank(target):
        return None
    # Rotation cannot change blankness; evaluate both possible two-up orientations.
    orientations = [target]
    if label != "1->1":
        orientations.append(rotate_image(target, 90))
    for oriented in orientations:
        box = normalized_grid_box(label, offset, source, oriented)
        region = crop_normalized(source, box)
        if region.size and is_blank(region, source_region=True):
            th, tw = target.shape
            rh, rw = region.shape
            return {"ncc_score": None, "match_method": "blank_page_verified", "needs_review": False,
                    "rotation": 0, "cut_rotation": 0, "box": box, "scale_xy": [rw / tw, rh / th],
                    "matched_pixels": [rw, rh], "source_pixels": [source.shape[1], source.shape[0]],
                    "target_blank": image_stats(target), "source_region_blank": image_stats(region)}
    return None


def expected_window(box: list[float], margin: float = WINDOW_MARGIN) -> list[float] | None:
    """Expand a normalized box into a search window, clamped to the sheet."""
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    if width <= 0 or height <= 0:
        return None
    return [max(0.0, x0 - margin * width), max(0.0, y0 - margin * height),
            min(1.0, x1 + margin * width), min(1.0, y1 + margin * height)]


def match_at_scale(source: np.ndarray, rotated_target: np.ndarray, scale_xy: tuple[float, float],
                   window: list[float] | None = None) -> dict:
    sx, sy = scale_xy
    th, tw = rotated_target.shape
    width, height = max(1, int(round(tw * sx))), max(1, int(round(th * sy)))
    sh, sw = source.shape
    if width > sw or height > sh or min(width, height) < 2:
        return {"ncc_score": -1.0, "scale_xy": [float(sx), float(sy)]}
    interpolation = cv2.INTER_AREA if sx < 1.0 or sy < 1.0 else cv2.INTER_LINEAR
    templ = cv2.resize(rotated_target, (width, height), interpolation=interpolation)
    if np.std(templ) < 1e-6:
        return {"ncc_score": -1.0, "scale_xy": [float(sx), float(sy)]}
    if window is None:
        region, offset_x, offset_y = source, 0, 0
    else:
        offset_x = max(0, int(math.floor(window[0] * sw)))
        offset_y = max(0, int(math.floor(window[1] * sh)))
        end_x = min(sw, int(math.ceil(window[2] * sw)))
        end_y = min(sh, int(math.ceil(window[3] * sh)))
        region = source[offset_y:end_y, offset_x:end_x]
        if region.shape[0] < height or region.shape[1] < width:
            return {"ncc_score": -1.0, "scale_xy": [float(sx), float(sy)]}
    result = cv2.matchTemplate(region, templ, cv2.TM_CCOEFF_NORMED)
    _, score, _, location = cv2.minMaxLoc(result)
    x, y = location[0] + offset_x, location[1] + offset_y
    return {"ncc_score": float(score), "scale_xy": [float(sx), float(sy)],
            "box": [x / sw, y / sh, (x + width) / sw, (y + height) / sh],
            "matched_pixels": [width, height], "source_pixels": [sw, sh]}


def match_one(source: np.ndarray, target: np.ndarray, rotation: int) -> dict:
    """Retained v1-compatible fixed-scale helper for regression tests."""
    result = match_at_scale(source, rotate_image(target, rotation), (1.0, 1.0))
    result.update({"rotation": rotation, "cut_rotation": (-rotation) % 360})
    return result


def _feature_images(image: np.ndarray, max_side: int = 700) -> tuple[np.ndarray, float]:
    factor = max(1.0, max(image.shape) / max_side)
    if factor == 1.0:
        return image, factor
    small = cv2.resize(image, (int(image.shape[1] / factor), int(image.shape[0] / factor)),
                       interpolation=cv2.INTER_AREA)
    return small, factor


def feature_scale_akaze_ransac(source: np.ndarray, target: np.ndarray) -> dict | None:
    """Estimate target->source affine scale using AKAZE or SIFT plus RANSAC."""
    source_small, source_factor = _feature_images(source)
    target_small, target_factor = _feature_images(target)
    if hasattr(cv2, "AKAZE_create"):
        detector = cv2.AKAZE_create(threshold=0.0005)
        norm, ratio_threshold, detector_name = cv2.NORM_HAMMING, 0.75, "AKAZE"
    else:
        detector = cv2.SIFT_create(nfeatures=4000)
        norm, ratio_threshold, detector_name = cv2.NORM_L2, 0.75, "SIFT"
    kp_source, des_source = detector.detectAndCompute(source_small, None)
    kp_target, des_target = detector.detectAndCompute(target_small, None)
    if des_source is None or des_target is None or len(kp_source) < 8 or len(kp_target) < 8:
        return None
    pairs = cv2.BFMatcher(norm).knnMatch(des_target, des_source, k=2)
    good = [m for m, n in pairs if m.distance < ratio_threshold * n.distance]
    if len(good) < 8:
        return None
    src = np.float32([kp_target[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst = np.float32([kp_source[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    matrix, inlier_mask = cv2.estimateAffine2D(src, dst, method=cv2.RANSAC,
                                                ransacReprojThreshold=3.0, maxIters=2000,
                                                confidence=0.995)
    if matrix is None or inlier_mask is None:
        return None
    inliers = int(inlier_mask.sum())
    if inliers < 6:
        return None
    ratio = source_factor / target_factor
    sx = float(math.hypot(matrix[0, 0], matrix[1, 0]) * ratio)
    sy = float(math.hypot(matrix[0, 1], matrix[1, 1]) * ratio)
    if not (0.15 <= sx <= 6.0 and 0.15 <= sy <= 6.0):
        return None
    full_matrix = matrix.copy()
    full_matrix[:, :2] *= ratio
    full_matrix[:, 2] *= source_factor
    return {"scale_xy": [sx, sy], "inliers": inliers, "matches": len(good),
            "feature_detector": detector_name, "affine_target_to_source": full_matrix.tolist()}


def _sweep_rotations(source: np.ndarray, target: np.ndarray, label: str, rotations: tuple[int, ...],
                     refine: bool) -> dict:
    """Coarse geometry/rotation sweep followed by feature and fine-scale NCC."""
    candidates = []
    geometry_by_rotation = {}
    grid_points = 0
    for rotation in rotations:
        rotated = rotate_image(target, rotation)
        cols, rows = layout_for(source, rotated, label)
        geometry = (source.shape[1] / (cols * rotated.shape[1]),
                    source.shape[0] / (rows * rotated.shape[0]))
        geometry_by_rotation[rotation] = geometry
        for scale in ((1.0, 1.0), geometry):
            result = match_at_scale(source, rotated, scale)
            grid_points += 1
            result.update({"rotation": rotation, "cut_rotation": (-rotation) % 360})
            candidates.append(result)
    best = max(candidates, key=lambda x: x["ncc_score"])
    best_rotation = best["rotation"]
    if not refine or best["ncc_score"] >= 0.995:
        best.update({"match_method": "page_geometry_multiscale_ncc",
                     "geometry_scale_xy": list(geometry_by_rotation[best_rotation]),
                     "grid_points": grid_points, "feature_inliers": 0, "feature_matches": 0})
        return best
    rotated = rotate_image(target, best_rotation)
    feature = feature_scale_akaze_ransac(source, rotated) if best["ncc_score"] < 0.995 else None
    seeds = [tuple(best["scale_xy"])]
    if feature:
        seeds.append(tuple(feature["scale_xy"]))
    winning_seed = "page_geometry"
    # The fine grid only varies scale around the coarse location, so it is restricted to
    # a window around the coarse winner instead of rescanning the whole sheet. A window
    # that cannot hold the template simply yields -1 and cannot promote a wrong match.
    fine_window = expected_window(best["box"]) if "box" in best else None
    for seed_index, seed in enumerate(seeds):
        for fx in FINE_GRID:
            for fy in FINE_GRID:
                scale = (seed[0] * fx, seed[1] * fy)
                result = match_at_scale(source, rotated, scale, fine_window)
                grid_points += 1
                result.update({"rotation": best_rotation, "cut_rotation": (-best_rotation) % 360})
                if result["ncc_score"] > best["ncc_score"]:
                    best = result
                    winning_seed = "feature_ransac" if seed_index else "page_geometry"
                    if "box" in result:
                        fine_window = expected_window(result["box"])
    best.update({"match_method": winning_seed + "_multiscale_ncc",
                 "geometry_scale_xy": list(geometry_by_rotation[best_rotation]),
                 "grid_points": grid_points, "feature_inliers": feature["inliers"] if feature else 0,
                 "feature_matches": feature["matches"] if feature else 0})
    return best


def match_multiscale(source: np.ndarray, target: np.ndarray, label: str, refine: bool = True,
                     prior: dict | None = None, offset: int | None = None) -> dict:
    """Coarse geometry/rotation search followed by feature and fine-scale NCC.

    ``prior`` carries the cached real scale and dominant rotation of the work. It is
    tried first inside a narrow window around the expected sheet position. If that
    misses, the coarse sweep is restricted to the cached rotation; if that also stays
    below the gate, the full rotation sweep runs. The cache therefore only narrows
    where we look and can never turn a miss into an accept.
    """
    if prior is not None:
        rotation = prior["rotation"]
        rotated = rotate_image(target, rotation)
        window = None
        if offset is not None:
            window = expected_window(normalized_grid_box(label, offset, source, rotated))
        result = match_at_scale(source, rotated, tuple(prior["scale_xy"]), window)
        if result["ncc_score"] >= NCC_MIN:
            cols, rows = layout_for(source, rotated, label)
            result.update({"rotation": rotation, "cut_rotation": (-rotation) % 360,
                           "match_method": "cached_geometry_window_ncc", "grid_points": 1,
                           "geometry_scale_xy": [source.shape[1] / (cols * rotated.shape[1]),
                                                 source.shape[0] / (rows * rotated.shape[0])],
                           "feature_inliers": 0, "feature_matches": 0})
            return result
        narrow = _sweep_rotations(source, target, label, (rotation,), refine)
        if narrow["ncc_score"] >= NCC_MIN:
            return narrow
    return _sweep_rotations(source, target, label, rotations_for(label), refine)


def direct_geometry(source_page: pymupdf.Page, target_page: pymupdf.Page) -> dict:
    source_infos = source_page.get_image_info(hashes=True, xrefs=True)
    target_infos = target_page.get_image_info(hashes=True, xrefs=True)
    same = any(s.get("digest") == t.get("digest") and s.get("width") == t.get("width")
               and s.get("height") == t.get("height") for s in source_infos for t in target_infos)
    result = {"same_embedded_image": same, "derivable": False}
    xobjects = target_page.get_xobjects()
    xobjects = [x for x in xobjects if x[1].startswith(("EmbeddedPdfPage", "fzFrm-"))]
    if len(xobjects) != 1:
        return result
    xref = xobjects[0][0]
    obj = target_page.parent.xref_object(xref)
    bbox_match = re.search(r"/BBox\s*\[\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s*\]", obj)
    matrix_match = re.search(r"/Matrix\s*\[\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s*\]", obj)
    if not bbox_match or not matrix_match:
        return result
    bx0, by0, bx1, by1 = map(float, bbox_match.groups())
    matrix = list(map(float, matrix_match.groups()))
    if matrix[:4] != [1.0, 0.0, 0.0, 1.0] or not (bx0 < bx1 and by0 < by1):
        return result
    width, height = source_page.rect.width, source_page.rect.height
    if not (0 <= bx0 < bx1 <= width + 0.01 and 0 <= by0 < by1 <= height + 0.01):
        return result
    clip = pymupdf.Rect(bx0, height - by1, bx1, height - by0)
    result.update({"derivable": True, "bbox_pdf": [bx0, by0, bx1, by1], "matrix": matrix,
                   "clip": list(clip), "box": [bx0 / width, (height - by1) / height,
                                                bx1 / width, (height - by0) / height]})
    return result


def validate_direct(source_page: pymupdf.Page, target_page: pymupdf.Page,
                    hint: dict, target_gray: np.ndarray, dpi: int = DPI) -> float:
    xobj = target_page.get_xobjects()[0]
    content = target_page.read_contents().decode("latin1")
    translations = re.findall(r"(?:^|\n)\s*1\s+0\s+0\s+1\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+cm", content)
    if not translations:
        tx, ty = 0.0, 0.0
    else:
        tx, ty = map(float, translations[0])
    ox0, oy0, ox1, oy1 = xobj[3]
    scale = dpi / 72.0
    left = max(0, int(round((tx + ox0) * scale)))
    top = max(0, int(round((ty + oy0) * scale)))
    right = min(target_gray.shape[1], int(round((tx + ox1) * scale)))
    bottom = min(target_gray.shape[0], int(round((ty + oy1) * scale)))
    target_content = target_gray[top:bottom, left:right]
    if min(target_content.shape) < 2 or np.std(target_content) < 1e-6:
        return -1.0
    pix = source_page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False,
                                 clip=pymupdf.Rect(hint["clip"]))
    source_content = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    if source_content.shape != target_content.shape:
        source_content = cv2.resize(source_content, (target_content.shape[1], target_content.shape[0]),
                                    interpolation=cv2.INTER_AREA)
    return float(cv2.matchTemplate(source_content, target_content, cv2.TM_CCOEFF_NORMED)[0][0])


def validate_direct_multiscale(source_page: pymupdf.Page, target_page: pymupdf.Page,
                               hint: dict) -> dict:
    """Validate identical PDF geometry at fixed DPIs to avoid raster-phase bias."""
    best = {"ncc_score": -1.0, "dpi": 100}
    for dpi in (100, 75, 150, 300):
        pix = target_page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
        target_gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
        score = validate_direct(source_page, target_page, hint, target_gray, dpi=dpi)
        if score > best["ncc_score"]:
            best = {"ncc_score": score, "dpi": dpi}
    return best


def page_facts(source_page: pymupdf.Page, target_page: pymupdf.Page) -> dict:
    images = target_page.get_image_info()
    image_dpi = []
    for info in images[:4]:
        x0, y0, x1, y1 = info["bbox"]
        image_dpi.append({"pixels": [info["width"], info["height"]],
                          "dpi_x": round(info["width"] * 72 / (x1 - x0), 3) if x1 > x0 else None,
                          "dpi_y": round(info["height"] * 72 / (y1 - y0), 3) if y1 > y0 else None})
    return {"source_mediabox": list(source_page.mediabox), "source_cropbox": list(source_page.cropbox),
            "target_mediabox": list(target_page.mediabox), "target_cropbox": list(target_page.cropbox),
            "target_pdf_rotation": target_page.rotation, "target_embedded_images": image_dpi}


def choose_source(directory: Path) -> Path:
    pdfs = sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.casefold() == ".pdf")
    exact = [p for p in pdfs if p.stem in (directory.name, directory.name.removesuffix("_OCR"))]
    if len(exact) == 1:
        return exact[0]
    if len(pdfs) == 1:
        return pdfs[0]
    raise ValueError(f"No unambiguous source PDF for {directory.name}")


def reference_dir(corpus: Path, cache: Path, work_id: str, expected: int) -> Path:
    for candidate in (cache / work_id / "tmp", corpus / work_id / "tmp"):
        if len(list(candidate.glob("seite_*.pdf"))) == expected:
            return candidate
    raise ValueError(f"Reference pages missing for {work_id}: expected {expected}")


def effective_per_sheet(label: str, source_pages: int, target_pages: int) -> int:
    """N=M denotes an uncut reference series even when the source class is two-up."""
    if label in ("2->1", "2->1 (90°)") and source_pages == target_pages:
        return 1
    return PER_SHEET[label]


def evaluate_target_slot(source_page: pymupdf.Page, source_gray: np.ndarray,
                         target_path: Path, label: str, offset: int, refine: bool = True,
                         prior: dict | None = None) -> dict:
    with pymupdf.open(target_path) as target_doc:
        target_page = target_doc[0]
        target_gray = render_gray(target_page)
        facts = page_facts(source_page, target_page)
        hint = direct_geometry(source_page, target_page)
        direct = (validate_direct_multiscale(source_page, target_page, hint)
                  if hint.get("derivable") and hint.get("same_embedded_image") else None)
        direct_score = direct["ncc_score"] if direct else None
    best = blank_page_match(source_gray, target_gray, label, offset)
    if best is None and direct_score is not None and direct_score >= NCC_MIN:
        best = {"ncc_score": direct_score, "rotation": 0, "cut_rotation": 0,
                "box": hint["box"], "match_method": "direct_pdf_bbox_verified", "scale_xy": None,
                "validation_dpi": direct["dpi"]}
    if best is None:
        best = match_multiscale(source_gray, target_gray, label, refine=refine, prior=prior,
                                offset=offset)
    best.update({"target_file": target_path.name,
                 "needs_review": best["ncc_score"] is not None and best["ncc_score"] < NCC_MIN, **facts})
    if hint.get("derivable"):
        best["direct_pdf_bbox"] = hint["bbox_pdf"]
        best["direct_pdf_ncc"] = direct_score
        best["direct_pdf_dpi"] = direct["dpi"] if direct else None
    return best


def update_prior(prior: dict | None, result: dict) -> dict | None:
    """Learn the real scale and dominant rotation from confident numeric hits only."""
    score = result.get("ncc_score")
    if score is None or score < NCC_MIN or result.get("needs_review"):
        return prior
    scale = result.get("scale_xy")
    if not scale:
        return prior
    rotation = result["rotation"]
    if prior is None:
        return {"rotation": rotation, "scale_xy": [float(scale[0]), float(scale[1])], "hits": 1}
    hits = prior["hits"] + 1
    if rotation != prior["rotation"]:
        # Keep the dominant rotation; a single outlier must not flip the cached search.
        return prior if hits < CACHE_MIN_HITS else {**prior, "hits": hits}
    prior["scale_xy"] = [float((prior["scale_xy"][0] * prior["hits"] + scale[0]) / hits),
                         float((prior["scale_xy"][1] * prior["hits"] + scale[1]) / hits)]
    prior["hits"] = hits
    return prior


def reconstruct_work(row: dict, source: str, reference: str) -> dict:
    cv2.setNumThreads(1)
    started = time.monotonic()
    targets = sorted(Path(reference).glob("seite_*.pdf"), key=lambda p: natural(p.name))
    errors = []
    with pymupdf.open(source) as source_doc:
        per_sheet = effective_per_sheet(row["class"], len(source_doc), len(targets))
        match_class = "1->1" if per_sheet == 1 else row["class"]
        records = [{"work_id": row["id"], "class": row["class"], "source_page": i + 1,
                    "quell_pdf_sha256": row["quell_pdf_sha256"], "targets": []}
                   for i in range(len(source_doc))]
        gray_cache: dict[int, np.ndarray] = {}
        slot = 0
        total_slots = len(source_doc) * per_sheet
        # Global skip budget: only ``total_slots - len(targets)`` source slots may stay
        # unassigned over the whole work. Bounding every lookahead by the remaining
        # budget keeps the monotone alignment feasible, so no target can run out of
        # slots. Works with budget 0 are aligned strictly one target per slot.
        budget = total_slots - len(targets)
        if budget < 0:
            errors.append(f"Source slots {total_slots} below target pages {len(targets)}")
        prior: dict | None = None
        for target_number, target_path in enumerate(targets):
            if slot >= total_slots:
                errors.append(f"No source slot remains for target {target_number + 1}")
                break
            # Last admissible slot: after it, one slot must remain per remaining target.
            last_slot = total_slots - (len(targets) - target_number)
            attempts = []
            usable_prior = prior if prior and prior["hits"] >= CACHE_MIN_HITS else None
            for candidate_slot in range(slot, min(last_slot, slot + MAX_LOOKAHEAD) + 1):
                source_index, offset = divmod(candidate_slot, per_sheet)
                if source_index not in gray_cache:
                    gray_cache[source_index] = render_gray(source_doc[source_index])
                try:
                    result = evaluate_target_slot(source_doc[source_index], gray_cache[source_index],
                                                  target_path, match_class, offset, refine=False,
                                                  prior=usable_prior)
                except Exception as exc:
                    errors.append(f"source {source_index + 1}/target {target_number + 1}: "
                                  f"{type(exc).__name__}: {exc}")
                    continue
                result["source_slot_skipped"] = candidate_slot - slot
                attempts.append((candidate_slot, source_index, result))
                if not result["needs_review"]:
                    break
            if not attempts:
                continue
            accepted = next((x for x in attempts if not x[2]["needs_review"]), None)
            if accepted is None:
                # Only the strongest coarse candidate triggers SIFT/RANSAC and the 5x5
                # fine grid. This bounds work when a source slot was omitted.
                strongest = sorted(attempts, key=lambda x: x[2]["ncc_score"], reverse=True)[:1]
                for candidate_slot, source_index, coarse in strongest:
                    result = evaluate_target_slot(source_doc[source_index], gray_cache[source_index],
                                                  target_path, match_class, candidate_slot % per_sheet,
                                                  refine=True, prior=usable_prior)
                    result["source_slot_skipped"] = candidate_slot - slot
                    attempts.append((candidate_slot, source_index, result))
                accepted = next((x for x in attempts if not x[2]["needs_review"]), None)
            chosen = accepted or max(attempts, key=lambda x: x[2]["ncc_score"])
            candidate_slot, source_index, result = chosen
            result["target_page"] = target_number + 1
            records[source_index]["targets"].append(result)
            prior = update_prior(prior, result)
            slot = candidate_slot + 1
    numeric_scores = [t["ncc_score"] for r in records for t in r["targets"] if t["ncc_score"] is not None]
    review = [{"source_page": r["source_page"], "target_page": t["target_page"], "ncc_score": t["ncc_score"],
               "match_method": t["match_method"]} for r in records for t in r["targets"] if t.get("needs_review")]
    assigned = sum(len(r["targets"]) for r in records)
    if assigned != len(targets):
        errors.append(f"Assigned {assigned}/{len(targets)} target pages")
    blanks = sum(t["match_method"] == "blank_page_verified" for r in records for t in r["targets"])
    return {**row, "records": records, "scores": numeric_scores, "needs_review": review, "errors": errors,
            "blank_pages": blanks, "complete": not review and not errors and len(records) == row["M"],
            "seconds": round(time.monotonic() - started, 2)}


def split_works(complete: list[dict]) -> tuple[set[str], set[str], dict]:
    dev, holdout, detail = set(), set(), {}
    for class_index, label in enumerate(CLASSES):
        ids = sorted(r["id"] for r in complete if r["class"] == label)
        rng = random.Random(SEED + class_index)
        rng.shuffle(ids)
        n_dev = int(len(ids) * 0.60 + 0.5) if ids else 0
        dev.update(ids[:n_dev]); holdout.update(ids[n_dev:])
        detail[label] = {"total": len(ids), "dev": n_dev, "holdout": len(ids) - n_dev,
                         "dev_ids": ids[:n_dev], "holdout_ids": ids[n_dev:]}
    return dev, holdout, detail


def write_jsonl(path: Path, results: list[dict], ids: set[str]) -> int:
    count = 0
    with path.open("w", encoding="utf-8") as handle:
        for result in sorted(results, key=lambda x: x["id"]):
            if result["id"] in ids:
                for record in result["records"]:
                    handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
                    count += 1
    return count


def markdown_table(headers: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    lines += ["| " + " | ".join("—" if x is None else str(x).replace("|", "\\|") for x in row) + " |" for row in rows]
    return "\n".join(lines)


def v1_class_stats(inventory: dict) -> dict:
    result = {}
    for label in CLASSES:
        rows = [r for r in inventory["results"] if r["class"] == label]
        result[label] = {"works": len(rows), "complete": sum(r["complete"] for r in rows),
                         "accepted": sum(s >= NCC_MIN for r in rows for s in r["scores"]),
                         "pages": sum(len(r["scores"]) for r in rows)}
    return result


def write_report(path: Path, results: list[dict], split: dict, counts: dict,
                 inventory: dict, wall_seconds: float) -> None:
    v1 = v1_class_stats(inventory)
    comparison = []
    for label in CLASSES:
        rows = [r for r in results if r["class"] == label]
        pages = sum(r["N"] for r in rows)
        accepted = sum(s >= NCC_MIN for r in rows for s in r["scores"])
        blanks = sum(r["blank_pages"] for r in rows)
        comparison.append([label, f"{v1[label]['complete']}/{v1[label]['works']}",
                           f"{sum(r['complete'] for r in rows)}/{len(rows)}",
                           v1[label]["accepted"], accepted, blanks, sum(len(r["needs_review"]) for r in rows)])
    all_scores = [s for r in results for s in r["scores"]]
    review_rows = [[r["id"], x["source_page"], x["target_page"], x["match_method"], x["ncc_score"]]
                   for r in results for x in r["needs_review"]]
    complete = [r for r in results if r["complete"]]
    status = "fertig" if len(results) == 80 and all(split[c]["total"] for c in CLASSES) else "fehler"
    lines = [f"STATUS: {status}", "", "# Ground truth v2 — multi-scale, features and blank pages", "",
             f"Generated: {dt.datetime.now().astimezone().isoformat(timespec='seconds')}", "",
             f"Seed `{SEED}`; fixed numeric gate `TM_CCOEFF_NORMED >= {NCC_MIN}`; base rendering {DPI} DPI; "
             "direct PDF BBox validation at 75/100/150/300 DPI; "
             f"four worker processes; wall time {wall_seconds:.2f} s.", "",
             "Blank pages are accepted only when both the target and its class/position-specific source region "
             "meet fixed variance/std and edge-fraction limits. They have `ncc_score: null`, not a fabricated score.", "",
             "## v1 / v2 comparison", "",
             markdown_table(["Class", "v1 complete works", "v2 complete works", "v1 NCC accepted",
                             "v2 NCC accepted", "v2 verified blanks", "v2 needs_review"], comparison), "",
             f"Total: {len(results)} works, {sum(r['N'] for r in results)} target pages, {len(complete)} complete works, "
             f"{sum(len(r['needs_review']) for r in results)} needs_review, {sum(r['blank_pages'] for r in results)} verified blanks.", "",
             (f"Numeric NCC min/median/max: {min(all_scores):.6f} / {statistics.median(all_scores):.6f} / "
              f"{max(all_scores):.6f}." if all_scores else "No numeric NCC scores."), "",
             "## Work-level dev/holdout split", "",
             markdown_table(["Class", "Works", "Dev works", "Holdout works", "Dev sheets", "Holdout sheets"],
                            [[c, split[c]["total"], split[c]["dev"], split[c]["holdout"],
                              counts[c]["dev"], counts[c]["holdout"]] for c in CLASSES]), "",
             "## Result by work", "",
             markdown_table(["Work ID", "Class", "M", "N", "min NCC", "median NCC", "blank", "review",
                             "complete", "seconds"],
                            [[r["id"], r["class"], r["M"], r["N"],
                              f"{min(r['scores']):.5f}" if r["scores"] else None,
                              f"{statistics.median(r['scores']):.5f}" if r["scores"] else None,
                              r["blank_pages"], len(r["needs_review"]), r["complete"], r["seconds"]]
                             for r in sorted(results, key=lambda x: x["id"])]), "",
             "## needs_review", "",
             markdown_table(["Work ID", "Source sheet", "Target page", "Method", "NCC"], review_rows)
             if review_rows else "None.", "",
             "All input PDFs remained read-only. Output records contain no machine-specific paths."]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def verify_outputs(dev_path: Path, holdout_path: Path) -> None:
    seen = set()
    for path in (dev_path, holdout_path):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            key = (row["work_id"], row["source_page"])
            assert key not in seen, f"Duplicate sheet: {key}"
            seen.add(key)
            assert row["class"] in CLASSES and re.fullmatch(r"[0-9a-f]{64}", row["quell_pdf_sha256"])
            assert "/home/" not in line
            for target in row["targets"]:
                assert not target["needs_review"]
                assert target["match_method"] == "blank_page_verified" or target["ncc_score"] >= NCC_MIN
                assert target["rotation"] in (0, 90, 180, 270)
                box = target["box"]
                assert len(box) == 4 and 0 <= box[0] < box[2] <= 1.000001 and 0 <= box[1] < box[3] <= 1.000001
    print("V2_VERIFY_OK " + json.dumps({p.name: len(p.read_text().splitlines()) for p in (dev_path, holdout_path)}))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--works", nargs="*", help="Smoke-test selected eligible work IDs")
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    args = parser.parse_args()
    if not 1 <= args.jobs <= 4:
        raise ValueError("Use 1..4 worker processes")
    wall_started = time.monotonic()
    corpus = Path(os.environ["BENCHMARK_CORPUS_DIR"])
    cache = Path(os.environ["BENCHMARK_REF_DIR"])
    out = Path(os.environ["BENCHMARK_OUT_DIR"])
    report_dir = Path(os.environ.get("BENCHMARK_REPORT_DIR", out))
    inventory = json.loads(Path(os.environ["BENCHMARK_INVENTORY"]).read_text(encoding="utf-8"))
    manifest_path = Path(__file__).parents[1] / "ground_truth" / "corpus_manifest.jsonl"
    hashes = {r["werk_id"]: r["quell_pdf_sha256"] for r in
              map(json.loads, manifest_path.read_text(encoding="utf-8").splitlines())}
    rows = [{**r, "quell_pdf_sha256": hashes[r["id"]]} for r in inventory["eligible"]]
    smoke = bool(args.works)
    if smoke:
        selected = set(args.works)
        rows = [r for r in rows if r["id"] in selected]
        if {r["id"] for r in rows} != selected:
            raise ValueError("Requested work is not eligible")
    out.mkdir(parents=True, exist_ok=True); report_dir.mkdir(parents=True, exist_ok=True)
    results = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futures = {}
        for row in rows:
            source = choose_source(corpus / row["id"])
            reference = reference_dir(corpus, cache, row["id"], row["N"])
            futures[pool.submit(reconstruct_work, row, str(source), str(reference))] = row["id"]
        for future in concurrent.futures.as_completed(futures):
            wid = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                row = next(r for r in rows if r["id"] == wid)
                result = {**row, "records": [], "scores": [], "needs_review": [], "blank_pages": 0,
                          "errors": [f"{type(exc).__name__}: {exc}"], "complete": False, "seconds": 0.0}
            results.append(result)
            print("V2_MATCH " + json.dumps({"id": wid, "complete": result["complete"],
                  "pages": result["N"], "numeric_scores": len(result["scores"]), "blank": result["blank_pages"],
                  "review": len(result["needs_review"]), "errors": result["errors"],
                  "seconds": result["seconds"]}, ensure_ascii=False), flush=True)
    complete = [r for r in results if r["complete"]]
    dev, holdout, split = split_works(complete)
    counts = {c: {"dev": 0, "holdout": 0} for c in CLASSES}
    for result in complete:
        side = "dev" if result["id"] in dev else "holdout"
        counts[result["class"]][side] += len(result["records"])
    suffix = "_smoke" if smoke else ""
    dev_path = out / f"ground_truth_dev{suffix}.jsonl"
    holdout_path = out / f"ground_truth_holdout{suffix}.jsonl"
    n_dev = write_jsonl(dev_path, results, dev)
    n_holdout = write_jsonl(holdout_path, results, holdout)
    wall_seconds = time.monotonic() - wall_started
    report_path = report_dir / ("ground_truth_report_v2_smoke.md" if smoke else "2026-12-18_ground_truth_report_v2.md")
    write_report(report_path, results, split, counts, inventory, wall_seconds)
    verify_outputs(dev_path, holdout_path)
    summary = {"seed": SEED, "ncc_min": NCC_MIN, "jobs": args.jobs, "wall_seconds": round(wall_seconds, 2),
               "works": len(results), "complete_works": len(complete), "target_pages": sum(r["N"] for r in results),
               "numeric_accepted": sum(s >= NCC_MIN for r in results for s in r["scores"]),
               "blank_pages": sum(r["blank_pages"] for r in results),
               "needs_review": sum(len(r["needs_review"]) for r in results),
               "dev_rows": n_dev, "holdout_rows": n_holdout, "split": split}
    (out / f"run_summary{suffix}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print("V2_SUMMARY " + json.dumps({k: v for k, v in summary.items() if k != "split"}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
