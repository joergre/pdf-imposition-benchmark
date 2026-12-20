#!/usr/bin/env python3
"""Build v2.3 ground truth from read-only PDF inputs.

Required environment variables:
  BENCHMARK_CORPUS_DIR  root containing one directory per work
  BENCHMARK_REF_DIR     isolated reference-page cache
  BENCHMARK_OUT_DIR     writable JSONL destination
  BENCHMARK_INVENTORY   baseline audit inventory JSON
Optional: BENCHMARK_REPORT_DIR (defaults to BENCHMARK_OUT_DIR).

The three-stage cascade verifies blank pairs, accepts multiscale NCC >= 0.92,
then falls back to full-sheet SIFT/AKAZE + RANSAC and subpixel affine warping.
Stage 4 retries only needs_review pages at 200 DPI with identical geometry and
sibling gates. The v2.3 radiometric extension accepts only strong SIFT geometry
plus Sobel-magnitude or CLAHE NCC >= 0.85. No input PDF is modified; no local
path is emitted into benchmark artifacts.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import copy
import datetime as dt
import hashlib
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
FALLBACK_DPI = 200
RADIOMETRIC_NCC_MIN = 0.85
RADIOMETRIC_MIN_INLIERS = 1000
RADIOMETRIC_MIN_INLIER_RATIO = 0.80
RADIOMETRIC_MAX_RMS_PX = 0.30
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


def render_gray(page: pymupdf.Page, dpi: int = DPI) -> np.ndarray:
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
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


def box_iou(first: list[float], second: list[float]) -> float:
    """Intersection over union for two normalized axis-aligned boxes."""
    intersection = (max(0.0, min(first[2], second[2]) - max(first[0], second[0])) *
                    max(0.0, min(first[3], second[3]) - max(first[1], second[1])))
    first_area = max(0.0, first[2] - first[0]) * max(0.0, first[3] - first[1])
    second_area = max(0.0, second[2] - second[0]) * max(0.0, second[3] - second[1])
    union = first_area + second_area - intersection
    return intersection / union if union > 0 else 0.0


def sibling_boxes_clear(box: list[float], siblings: list[list[float]]) -> bool:
    return all(box_iou(box, sibling) < 0.25 for sibling in siblings)


def geometry_sanity(matrix: np.ndarray, target_shape: tuple[int, int],
                    source_shape: tuple[int, int]) -> dict:
    """Check the v2.1 affine gates and return the clipped projected box."""
    linear = np.asarray(matrix, dtype=np.float64)[:, :2]
    determinant = float(np.linalg.det(linear))
    sx = float(np.linalg.norm(linear[:, 0]))
    sy = float(np.linalg.norm(linear[:, 1]))
    angle = float(math.degrees(math.atan2(linear[1, 0], linear[0, 0])))
    reasons = []
    if not math.isfinite(determinant) or determinant <= 0:
        reasons.append("reflection_or_singular")
    if sx <= 0 or sy <= 0 or abs(math.log(sx / sy)) >= 0.08:
        reasons.append("anisotropic_scale")
    if abs(angle) > 4.0:
        reasons.append("residual_deskew")
    th, tw = target_shape
    corners = np.float32([[[0.0, 0.0]], [[tw, 0.0]], [[tw, th]], [[0.0, th]]])
    projected = cv2.transform(corners, np.asarray(matrix, dtype=np.float64)).reshape(-1, 2)
    sh, sw = source_shape
    normalized = [float(projected[:, 0].min() / sw), float(projected[:, 1].min() / sh),
                  float(projected[:, 0].max() / sw), float(projected[:, 1].max() / sh)]
    if any(not math.isfinite(value) for value in normalized):
        reasons.append("nonfinite_box")
    if normalized[0] < -0.03 or normalized[1] < -0.03 or normalized[2] > 1.03 or normalized[3] > 1.03:
        reasons.append("projected_box_outside_tolerance")
    box = [min(1.0, max(0.0, value)) for value in normalized]
    if not (box[0] < box[2] and box[1] < box[3]):
        reasons.append("empty_box")
    return {"valid": not reasons, "reasons": reasons, "box": box,
            "scale_xy": [sx, sy], "residual_deskew_degrees": angle,
            "determinant": determinant}


def normalized_ncc(first: np.ndarray, second: np.ndarray, mask: np.ndarray | None = None) -> float:
    if first.shape != second.shape or min(first.shape) < 2:
        return -1.0
    a = first.astype(np.float64)
    b = second.astype(np.float64)
    if mask is not None:
        valid = mask > 0
        if int(valid.sum()) < 2:
            return -1.0
        a, b = a[valid], b[valid]
    else:
        a, b = a.ravel(), b.ravel()
    a -= a.mean()
    b -= b.mean()
    denominator = float(np.sqrt(np.dot(a, a) * np.dot(b, b)))
    return float(np.dot(a, b) / denominator) if denominator > 1e-12 else -1.0


def radiometric_ncc(source: np.ndarray, warped: np.ndarray, valid: np.ndarray) -> dict:
    """Compare aligned images by Sobel magnitude and locally equalized intensity."""
    if source.shape != warped.shape or source.shape != valid.shape or min(source.shape) < 2:
        return {"gradient_ncc": -1.0, "clahe_ncc": -1.0}
    source_x = cv2.Sobel(source, cv2.CV_64F, 1, 0, ksize=3)
    source_y = cv2.Sobel(source, cv2.CV_64F, 0, 1, ksize=3)
    warped_x = cv2.Sobel(warped, cv2.CV_64F, 1, 0, ksize=3)
    warped_y = cv2.Sobel(warped, cv2.CV_64F, 0, 1, ksize=3)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    return {"gradient_ncc": normalized_ncc(cv2.magnitude(source_x, source_y),
                                           cv2.magnitude(warped_x, warped_y), valid),
            "clahe_ncc": normalized_ncc(clahe.apply(source), clahe.apply(warped), valid)}


def sift_acceptance_method(result: dict) -> str | None:
    """Apply the two disjoint v2.1 acceptance paths exactly at their boundaries."""
    inliers = result.get("inliers", 0)
    rms = result.get("rms_px")
    ratio = result.get("inlier_ratio", 0.0)
    ncc = result.get("ncc_warped", -1.0)
    if rms is None:
        return None
    if inliers >= 40 and rms < 1.5 and ncc >= NCC_MIN:
        return "sift_ransac_warped_ncc"
    if 0.85 <= ncc < NCC_MIN and inliers >= 80 and ratio >= 0.50 and rms < 0.80:
        return "sift_ransac_sparse_page"
    return None


def sift_ransac_radiometric_method(result: dict) -> str | None:
    """Accept radiometric evidence only after the strict SIFT geometry gates."""
    rms = result.get("rms_px")
    scores = [result.get("gradient_ncc"), result.get("clahe_ncc")]
    radiometric_ok = any(isinstance(score, (int, float)) and math.isfinite(score) and
                         score >= RADIOMETRIC_NCC_MIN for score in scores)
    if (result.get("feature_detector") == "SIFT" and result.get("valid") is True and
            "sibling_collision" not in result.get("reasons", []) and
            result.get("inliers", 0) >= RADIOMETRIC_MIN_INLIERS and
            result.get("inlier_ratio", 0.0) >= RADIOMETRIC_MIN_INLIER_RATIO and
            rms is not None and rms < RADIOMETRIC_MAX_RMS_PX and radiometric_ok):
        return "sift_ransac_radiometric"
    return None


def _full_resolution_matrix(matrix: np.ndarray, source_factor: float, target_factor: float) -> np.ndarray:
    full = np.asarray(matrix, dtype=np.float64).copy()
    full[:, :2] *= source_factor / target_factor
    full[:, 2] *= source_factor
    return full


def sift_ransac_full_sheet(source: np.ndarray, target: np.ndarray, *, rotations: tuple[int, ...],
                           sibling_boxes: list[list[float]] | None = None,
                           feature_cache: dict | None = None, match_only: bool = False,
                           allow_radiometric: bool = False) -> dict | None:
    """Match a target against a full sheet and validate a subpixel affine warp.

    SIFT is tried over every requested orthogonal orientation. AKAZE is a fallback
    for low-contrast pages where SIFT cannot produce an accepted candidate. The
    radiometric extension is opt-in for the 200-DPI review retry only.
    """
    if np.std(source) < 1e-6 or np.std(target) < 1e-6:
        return None
    source_small, source_factor = _feature_images(source, max_side=2000)
    detector_specs = [("SIFT", cv2.NORM_L2)]
    if hasattr(cv2, "AKAZE_create"):
        detector_specs.append(("AKAZE", cv2.NORM_HAMMING))
    best = None
    siblings = sibling_boxes or []
    for detector_name, norm in detector_specs:
        if detector_name == "SIFT":
            if not hasattr(cv2, "SIFT_create"):
                continue
            detector = cv2.SIFT_create(nfeatures=10000, contrastThreshold=0.001)
        else:
            detector = cv2.AKAZE_create(threshold=0.0005)
        source_key = ("source", id(source), detector_name)
        cached_source = feature_cache.get(source_key) if feature_cache is not None else None
        if cached_source is None:
            kp_source, des_source = detector.detectAndCompute(source_small, None)
            if feature_cache is not None:
                feature_cache[source_key] = (kp_source, des_source)
        else:
            kp_source, des_source = cached_source
        if des_source is None or len(kp_source) < 8:
            continue
        detector_best = None
        for rotation in rotations:
            rotated = rotate_image(target, rotation)
            target_small, target_factor = _feature_images(rotated, max_side=2000)
            target_key = ("target", id(target), rotation, detector_name)
            cached_target = feature_cache.get(target_key) if feature_cache is not None else None
            if cached_target is None:
                kp_target, des_target = detector.detectAndCompute(target_small, None)
                if feature_cache is not None:
                    feature_cache[target_key] = (kp_target, des_target)
            else:
                kp_target, des_target = cached_target
            if des_target is None or len(kp_target) < 8:
                continue
            pairs = cv2.BFMatcher(norm).knnMatch(des_target, des_source, k=2)
            good = [pair[0] for pair in pairs if len(pair) == 2 and pair[0].distance < 0.75 * pair[1].distance]
            if len(good) < 8:
                continue
            if match_only:
                candidate = {"matches": len(good), "rotation": rotation, "feature_detector": detector_name,
                             "ncc_score": -1.0, "ncc_warped": -1.0, "inliers": 0, "needs_review": True}
                if detector_best is None or candidate["matches"] > detector_best["matches"]:
                    detector_best = candidate
                continue
            src_small = np.float32([kp_target[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
            dst_small = np.float32([kp_source[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
            matrix, inlier_mask = cv2.estimateAffinePartial2D(
                src_small, dst_small, method=cv2.RANSAC, ransacReprojThreshold=2.0,
                maxIters=5000, confidence=0.995, refineIters=10)
            if matrix is None or inlier_mask is None:
                continue
            full_matrix = _full_resolution_matrix(matrix, source_factor, target_factor)
            src = src_small * target_factor
            dst = dst_small * source_factor
            projected = cv2.transform(src, full_matrix)
            mask = inlier_mask.ravel().astype(bool)
            errors = np.linalg.norm(projected - dst, axis=2).ravel()[mask]
            inliers = int(mask.sum())
            rms = float(np.sqrt(np.mean(errors ** 2))) if errors.size else None
            sanity = geometry_sanity(full_matrix, rotated.shape, source.shape)
            collision_clear = sanity["valid"] and sibling_boxes_clear(sanity["box"], siblings)
            sh, sw = source.shape
            warped = cv2.warpAffine(rotated, full_matrix, (sw, sh), flags=cv2.INTER_LINEAR,
                                    borderMode=cv2.BORDER_CONSTANT, borderValue=255)
            ones = np.full(rotated.shape, 255, dtype=np.uint8)
            valid = cv2.warpAffine(ones, full_matrix, (sw, sh), flags=cv2.INTER_NEAREST,
                                   borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            valid = cv2.erode(valid, np.ones((3, 3), dtype=np.uint8))
            x0 = max(0, int(math.floor(sanity["box"][0] * sw)))
            y0 = max(0, int(math.floor(sanity["box"][1] * sh)))
            x1 = min(sw, int(math.ceil(sanity["box"][2] * sw)))
            y1 = min(sh, int(math.ceil(sanity["box"][3] * sh)))
            ncc = normalized_ncc(source[y0:y1, x0:x1], warped[y0:y1, x0:x1],
                                 valid[y0:y1, x0:x1]) if sanity["valid"] else -1.0
            candidate = {"ncc_score": ncc, "ncc_warped": ncc, "rotation": rotation,
                         "cut_rotation": (-rotation) % 360, "inliers": inliers,
                         "matches": len(good), "inlier_ratio": inliers / len(good), "rms_px": rms,
                         "feature_detector": detector_name, "affine_target_to_source": full_matrix.tolist(),
                         **sanity}
            candidate["needs_review"] = not collision_clear
            if not collision_clear:
                candidate["reasons"] = candidate["reasons"] + ["sibling_collision"]
            method = sift_acceptance_method(candidate) if collision_clear else None
            if (method is None and allow_radiometric and collision_clear and detector_name == "SIFT" and
                    inliers >= RADIOMETRIC_MIN_INLIERS and
                    candidate["inlier_ratio"] >= RADIOMETRIC_MIN_INLIER_RATIO and
                    rms is not None and rms < RADIOMETRIC_MAX_RMS_PX):
                candidate.update(radiometric_ncc(source[y0:y1, x0:x1], warped[y0:y1, x0:x1],
                                                 valid[y0:y1, x0:x1]))
                method = sift_ransac_radiometric_method(candidate)
            candidate["match_method"] = method or "sift_ransac_full_sheet"
            candidate["needs_review"] = method is None
            if detector_best is None or (not candidate["needs_review"], ncc, inliers) > (
                    not detector_best["needs_review"], detector_best["ncc_warped"], detector_best["inliers"]):
                detector_best = candidate
            if method:
                return candidate
        if best is None or (detector_best is not None and
                            (not detector_best["needs_review"], detector_best["ncc_warped"], detector_best["inliers"]) >
                            (not best["needs_review"], best["ncc_warped"], best["inliers"])):
            best = detector_best
    return best


def _offset_for_box(label: str, box: list[float], source: np.ndarray, rotated: np.ndarray) -> int:
    cols, rows = layout_for(source, rotated, label)
    center = [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2]
    return min(range(cols * rows), key=lambda offset: (
        (normalized_grid_box(label, offset, source, rotated)[0] +
         normalized_grid_box(label, offset, source, rotated)[2]) / 2 - center[0]) ** 2 +
        ((normalized_grid_box(label, offset, source, rotated)[1] +
          normalized_grid_box(label, offset, source, rotated)[3]) / 2 - center[1]) ** 2)


def match_multiscale(source: np.ndarray, target: np.ndarray, label: str, refine: bool = True,
                     prior: dict | None = None, offset: int | None = None) -> dict:
    """Coarse geometry/rotation search followed by feature and fine-scale NCC.

    ``prior`` carries the cached real scale and dominant rotation of the work. It is
    tried first inside a narrow window around the expected sheet position; a miss
    falls back to the unrestricted search, so the cache never changes acceptance.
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
    candidates = []
    geometry_by_rotation = {}
    grid_points = 0
    for rotation in rotations_for(label):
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
    for seed_index, seed in enumerate(seeds):
        for fx in FINE_GRID:
            for fy in FINE_GRID:
                scale = (seed[0] * fx, seed[1] * fy)
                result = match_at_scale(source, rotated, scale)
                grid_points += 1
                result.update({"rotation": best_rotation, "cut_rotation": (-best_rotation) % 360})
                if result["ncc_score"] > best["ncc_score"]:
                    best = result
                    winning_seed = "feature_ransac" if seed_index else "page_geometry"
    best.update({"match_method": winning_seed + "_multiscale_ncc",
                 "geometry_scale_xy": list(geometry_by_rotation[best_rotation]),
                 "grid_points": grid_points, "feature_inliers": feature["inliers"] if feature else 0,
                 "feature_matches": feature["matches"] if feature else 0})
    return best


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
        if best["ncc_score"] >= NCC_MIN:
            best["multiscale_detail"] = best["match_method"]
            best["match_method"] = "multiscale_ncc"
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


def global_fallback_needed(attempts: list[tuple[int, int, dict]], slot: int, target_number: int) -> bool:
    """Global search is needed at work start or when the best coarse hit is ahead."""
    if target_number == 0:
        return True
    if not attempts:
        return False
    best = max(attempts, key=lambda item: item[2]["ncc_score"] if item[2]["ncc_score"] is not None else -1.0)
    return best[0] > slot and (best[2]["ncc_score"] or -1.0) >= 0.10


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
        feature_cache: dict = {}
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
        last_matched_sheet: int | None = None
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
                # Only the two strongest coarse candidates trigger SIFT/RANSAC and
                # the 5x5 fine grid. This bounds work when a source slot was omitted.
                strongest = sorted(attempts, key=lambda x: x[2]["ncc_score"], reverse=True)[:2]
                for candidate_slot, source_index, coarse in strongest:
                    result = evaluate_target_slot(source_doc[source_index], gray_cache[source_index],
                                                  target_path, match_class, candidate_slot % per_sheet,
                                                  refine=True)
                    result["source_slot_skipped"] = candidate_slot - slot
                    attempts.append((candidate_slot, source_index, result))
                accepted = next((x for x in attempts if not x[2]["needs_review"]), None)
            global_needed = global_fallback_needed(attempts, slot, target_number)
            if accepted is None:
                # Stage 3: dynamic full-sheet search from the last verified sheet
                # through +3 sheets. A global fallback is needed only when local
                # feature geometry cannot corroborate any candidate sheet.
                start_sheet = last_matched_sheet if last_matched_sheet is not None else slot // per_sheet
                local_indices = list(range(start_sheet, min(len(source_doc), start_sheet + 4)))
                sift_results = []

                def run_sift_indices(indices, required_rotation=None):
                    nonlocal accepted
                    for source_index in indices:
                        if source_index * per_sheet > last_slot:
                            continue
                        if source_index not in gray_cache:
                            gray_cache[source_index] = render_gray(source_doc[source_index])
                        siblings = [t["box"] for t in records[source_index]["targets"] if t.get("box")]
                        rotations = ((required_rotation,) if required_rotation is not None
                                     else rotations_for(match_class))
                        result = sift_ransac_full_sheet(
                            gray_cache[source_index], target_gray, rotations=rotations,
                            sibling_boxes=siblings, feature_cache=feature_cache)
                        if result is None:
                            continue
                        rotated = rotate_image(target_gray, result["rotation"])
                        offset = _offset_for_box(match_class, result["box"], gray_cache[source_index], rotated)
                        candidate_slot = max(slot, source_index * per_sheet + offset)
                        if candidate_slot > last_slot:
                            continue
                        facts = page_facts(source_doc[source_index], target_page)
                        result.update({"target_file": target_path.name,
                                       "source_slot_skipped": candidate_slot - slot, **facts})
                        attempts.append((candidate_slot, source_index, result))
                        sift_results.append(result)
                        if not result["needs_review"]:
                            accepted = (candidate_slot, source_index, result)
                            break

                with pymupdf.open(target_path) as target_doc:
                    target_page = target_doc[0]
                    target_gray = render_gray(target_page)
                    run_sift_indices(local_indices)
                    corroborated = any(r.get("inliers", 0) >= 40 and r.get("valid") for r in sift_results)
                    if accepted is None and not corroborated and global_needed and np.std(target_gray) >= 1.0:
                        remaining = [i for i in range(len(source_doc)) if i not in set(local_indices)]
                        ranked = []
                        for source_index in remaining:
                            if source_index * per_sheet > last_slot:
                                continue
                            if source_index not in gray_cache:
                                gray_cache[source_index] = render_gray(source_doc[source_index])
                            prefilter = sift_ransac_full_sheet(
                                gray_cache[source_index], target_gray, rotations=rotations_for(match_class),
                                feature_cache=feature_cache, match_only=True)
                            if prefilter is not None:
                                ranked.append((prefilter["matches"], source_index, prefilter["rotation"]))
                        # Every remaining sheet/orientation participates in Lowe-ratio
                        # prefiltering; only the twelve strongest global candidates
                        # need the expensive RANSAC/warp validation.
                        for _, source_index, rotation in sorted(ranked, reverse=True)[:12]:
                            run_sift_indices([source_index], required_rotation=rotation)
                            if accepted is not None:
                                break
            chosen = accepted or max(attempts, key=lambda x: x[2]["ncc_score"] if x[2]["ncc_score"] is not None else -1.0)
            candidate_slot, source_index, result = chosen
            result["target_page"] = target_number + 1
            records[source_index]["targets"].append(result)
            prior = update_prior(prior, result)
            if accepted is not None:
                last_matched_sheet = source_index
            slot = candidate_slot + 1
    numeric_scores = [t["ncc_score"] for r in records for t in r["targets"] if t["ncc_score"] is not None]
    review = [{"source_page": r["source_page"], "target_page": t["target_page"], "ncc_score": t["ncc_score"],
               "match_method": t["match_method"], "reasons": t.get("reasons", []),
               "inliers": t.get("inliers"), "rms_px": t.get("rms_px")}
              for r in records for t in r["targets"] if t.get("needs_review")]
    assigned = sum(len(r["targets"]) for r in records)
    if assigned != len(targets):
        errors.append(f"Assigned {assigned}/{len(targets)} target pages")
    blanks = sum(t["match_method"] == "blank_page_verified" for r in records for t in r["targets"])
    return {**row, "records": records, "scores": numeric_scores, "needs_review": review, "errors": errors,
            "blank_pages": blanks, "complete": not review and not errors and len(records) == row["M"],
            "seconds": round(time.monotonic() - started, 2)}


def merge_updated_results(base_results: list[dict], updated_results: list[dict]) -> list[dict]:
    """Replace only explicitly refreshed works; retain every other v2.1 object verbatim."""
    updates = {result["id"]: result for result in updated_results}
    return [updates.get(result["id"], copy.deepcopy(result)) for result in base_results]


def apply_manual_reviews(results: list[dict], review_path: Path) -> list[dict]:
    """Apply only explicit, evidenced reviews to previously unresolved target pages."""
    updated = copy.deepcopy(results)
    targets = {(result["id"], record["source_page"], target["target_page"]): (result, target)
               for result in updated for record in result["records"] for target in record["targets"]}
    seen = set()
    for line_number, line in enumerate(review_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        review = json.loads(line)
        key = (review["work_id"], review["source_page"], review["target_page"])
        if key in seen:
            raise ValueError(f"Duplicate manual review at line {line_number}: {key}")
        seen.add(key)
        if key not in targets:
            raise ValueError(f"Manual review target not found at line {line_number}: {key}")
        result, target = targets[key]
        if target.get("needs_review") is not True:
            raise ValueError(f"Manual review target is not needs_review at line {line_number}: {key}")
        if (review.get("match_method") != "manual_review_verified" or
                review.get("needs_review") is not False or not review.get("review_reason") or
                not review.get("review_evidence")):
            raise ValueError(f"Incomplete manual review evidence at line {line_number}: {key}")
        box = review["box"]
        if (len(box) != 4 or not 0 <= box[0] < box[2] <= 1 or
                not 0 <= box[1] < box[3] <= 1 or review["rotation"] not in (0, 90, 180, 270)):
            raise ValueError(f"Invalid manual review geometry at line {line_number}: {key}")
        previous_method = target["match_method"]
        target.update({name: copy.deepcopy(review[name]) for name in
                       ("box", "rotation", "match_method", "needs_review", "review_reason", "review_evidence")})
        target["cut_rotation"] = (-review["rotation"]) % 360
        target["manual_review_previous"] = {"match_method": previous_method, "ncc_score": target["ncc_score"]}

    for result in {id(item[0]): item[0] for key, item in targets.items() if key in seen}.values():
        records = result["records"]
        result["scores"] = [target["ncc_score"] for record in records for target in record["targets"]
                            if target["ncc_score"] is not None]
        result["needs_review"] = [
            {"source_page": record["source_page"], "target_page": target["target_page"],
             "ncc_score": target["ncc_score"], "match_method": target["match_method"],
             "reasons": target.get("reasons", []), "inliers": target.get("inliers"),
             "rms_px": target.get("rms_px")}
            for record in records for target in record["targets"] if target.get("needs_review")]
        result["complete"] = not result["needs_review"] and not result["errors"] and len(records) == result["M"]
    return updated


def retry_needs_review_200dpi(row: dict, previous: dict, source: str, reference: str) -> dict:
    """Stage 4: retry only v2.2 review pages at 200 DPI, including v2.3 radiometrics.

    Accepted pages and unresolved review records are copied verbatim. No stage 1--3
    result is recomputed, so the fallback cannot perturb an already accepted page.
    """
    cv2.setNumThreads(1)
    started = time.monotonic()
    result = copy.deepcopy(previous)
    records = result["records"]
    target_paths = {path.name: path for path in Path(reference).glob("seite_*.pdf")}
    gray_cache: dict[int, np.ndarray] = {}
    feature_cache: dict = {}
    with pymupdf.open(source) as source_doc:
        per_sheet = effective_per_sheet(row["class"], len(source_doc), len(target_paths))
        match_class = "1->1" if per_sheet == 1 else row["class"]
        for record in records:
            source_index = record["source_page"] - 1
            for target in record["targets"]:
                if not target.get("needs_review"):
                    continue
                if source_index not in gray_cache:
                    gray_cache[source_index] = render_gray(source_doc[source_index], dpi=FALLBACK_DPI)
                target_path = target_paths[target["target_file"]]
                with pymupdf.open(target_path) as target_doc:
                    target_page = target_doc[0]
                    target_gray = render_gray(target_page, dpi=FALLBACK_DPI)
                    siblings = [other["box"] for other in record["targets"]
                                if other is not target and other.get("box")]
                    fallback = sift_ransac_full_sheet(
                        gray_cache[source_index], target_gray, rotations=rotations_for(match_class),
                        sibling_boxes=siblings, feature_cache=feature_cache, allow_radiometric=True)
                    if fallback is None or fallback["needs_review"]:
                        continue
                    facts = page_facts(source_doc[source_index], target_page)
                original_method = target["match_method"]
                fallback.update({"target_page": target["target_page"], "target_file": target["target_file"],
                                 "source_slot_skipped": target.get("source_slot_skipped", 0),
                                 "fallback_dpi": FALLBACK_DPI, "fallback_stage": 4,
                                 "fallback_from_method": original_method, **facts})
                target.clear()
                target.update(fallback)
    numeric_scores = [target["ncc_score"] for record in records for target in record["targets"]
                      if target["ncc_score"] is not None]
    review = [{"source_page": record["source_page"], "target_page": target["target_page"],
               "ncc_score": target["ncc_score"], "match_method": target["match_method"],
               "reasons": target.get("reasons", []), "inliers": target.get("inliers"),
               "rms_px": target.get("rms_px")}
              for record in records for target in record["targets"] if target.get("needs_review")]
    result.update({"scores": numeric_scores, "needs_review": review,
                   "complete": not review and not result["errors"] and len(records) == row["M"],
                   "seconds": round(time.monotonic() - started, 2)})
    return result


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


def split_gate(split: dict) -> tuple[bool, list[str]]:
    """Require complete-work coverage in both splits for every class."""
    failures = []
    for label in CLASSES:
        row = split[label]
        minimum_holdout = 1 if label == "2->1 (90°)" and row["total"] == 3 else 2
        if row["dev"] < 2 or row["holdout"] < minimum_holdout:
            failures.append(f"{label}: dev {row['dev']}/2, holdout {row['holdout']}/{minimum_holdout}")
    return not failures, failures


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


def v2_complete_stats() -> dict:
    """Read the immutable historical report rather than duplicating its counts."""
    report = Path(__file__).parents[1] / "reports" / "2026-12-18_ground_truth_report_v2.md"
    result = {}
    for line in report.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 7 and cells[0] in CLASSES:
            result[cells[0]] = cells[2]
    return result


def v21_complete_stats() -> dict:
    """Read the immutable v2.1 per-class complete-work counts."""
    report = Path(__file__).parents[1] / "reports" / "2026-12-19_ground_truth_report_v2_1.md"
    result = {}
    for line in report.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 8 and cells[0] in CLASSES:
            result[cells[0]] = cells[3]
    return result


def v22_complete_stats() -> dict:
    """Read the immutable v2.2 per-class complete-work counts."""
    report = Path(__file__).parents[1] / "reports" / "2026-12-20_ground_truth_report_v2_2.md"
    result = {}
    for line in report.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 10 and cells[0] in CLASSES:
            result[cells[0]] = cells[4]
    return result


def write_report(path: Path, results: list[dict], split: dict, counts: dict,
                 inventory: dict, wall_seconds: float, jobs: int) -> None:
    v1 = v1_class_stats(inventory)
    v2 = v2_complete_stats()
    v21 = v21_complete_stats()
    v22 = v22_complete_stats()
    comparison = []
    for label in CLASSES:
        rows = [r for r in results if r["class"] == label]
        accepted = sum(not t.get("needs_review") and t.get("ncc_score") is not None
                       for r in rows for record in r["records"] for t in record["targets"])
        sparse = sum(t.get("match_method") == "sift_ransac_sparse_page"
                     for r in rows for record in r["records"] for t in record["targets"])
        fallback = sum(t.get("fallback_dpi") == FALLBACK_DPI and not t.get("needs_review")
                       for r in rows for record in r["records"] for t in record["targets"])
        radiometric = sum(t.get("match_method") == "sift_ransac_radiometric"
                          for r in rows for record in r["records"] for t in record["targets"])
        manual = sum(t.get("match_method") == "manual_review_verified"
                     for r in rows for record in r["records"] for t in record["targets"])
        comparison.append([label, f"{v1[label]['complete']}/{v1[label]['works']}", v2.get(label, "missing"),
                           v21.get(label, "missing"), v22.get(label, "missing"),
                           f"{sum(r['complete'] for r in rows)}/{len(rows)}",
                           accepted, sparse, radiometric, manual, fallback, sum(r["blank_pages"] for r in rows),
                           sum(len(r["needs_review"]) for r in rows)])
    all_scores = [s for r in results for s in r["scores"]]
    complete = [r for r in results if r["complete"]]
    manual_reviews = [(r, record, target) for r in results for record in r["records"]
                      for target in record["targets"] if target.get("match_method") == "manual_review_verified"]
    gate_ok, gate_failures = split_gate(split)
    status = "ok" if len(results) == 80 and gate_ok and not any(r["errors"] for r in results) else "fehler"
    causes = []
    for result in sorted(results, key=lambda x: x["id"]):
        if not result["needs_review"] and not result["errors"]:
            continue
        methods = {}
        for item in result["needs_review"]:
            methods[item["match_method"]] = methods.get(item["match_method"], 0) + 1
        top = sorted(methods.items(), key=lambda item: (-item[1], item[0]))[:3]
        causes.append([result["id"], len(result["needs_review"]),
                       ", ".join(f"{name} ({count})" for name, count in top) or "—",
                       "; ".join(result["errors"]) or "—"])
    script_sha256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    lines = [f"STATUS: {status}", "", "# Ground truth v2.3 — SIFT radiometric verification", "",
             f"Generated: {dt.datetime.now().astimezone().isoformat(timespec='seconds')}", "",
             f"Seed `{SEED}`; base rendering {DPI} DPI; fallback {FALLBACK_DPI} DPI; {jobs} worker processes; wall time {wall_seconds:.2f} s.", "",
             f"Executed `scripts/build_ground_truth.py` SHA256: `{script_sha256}`.", "",
             "Stage 1 verifies blank pairs; stage 2 accepts multiscale NCC >= 0.92. Stage 3 uses Lowe ratio "
             "0.75, RANSAC reprojection threshold 2.0 px, geometry/sibling checks and subpixel affine warping. "
             "The sparse-page path additionally requires NCC >= 0.85, 80 inliers, ratio >= 0.50 and RMS < 0.80 px. "
             "Stage 4 retries only unresolved v2.2 pages at 200 DPI. The v2.3 radiometric path requires SIFT, "
             "valid geometry, no sibling collision, at least 1000 inliers, ratio >= 0.80, RMS < 0.30 px, and "
             "Sobel-magnitude NCC >= 0.85 or CLAHE NCC >= 0.85; accepted v2.2 pages and other works remain unchanged.", "",
             "## Explicit manual review evidence", "",
             (markdown_table(["Work ID", "Sheet", "Target", "Box", "Rotation", "Reason", "Evidence"],
                             [[r["id"], record["source_page"], target["target_page"], target["box"],
                               target["rotation"], target["review_reason"],
                               json.dumps(target["review_evidence"], ensure_ascii=False, sort_keys=True)]
                              for r, record, target in manual_reviews]) if manual_reviews else "None."), "",
             "## Four-class acceptance gate", "",
             ("PASS: every class meets the complete-work dev/holdout minimum." if gate_ok else
              "FAIL: " + "; ".join(gate_failures)), "",
             "## v1 / v2 / v2.1 / v2.2 / v2.3 evolution", "",
             markdown_table(["Class", "v1 complete", "v2 complete", "v2.1 complete", "v2.2 complete",
                             "v2.3 complete", "v2.3 numeric accepted", "v2.3 sparse", "v2.3 radiometric",
                             "v2.3 manual reviews", "v2.3 200-DPI fallback", "v2.3 blanks", "v2.3 needs_review"], comparison), "",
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
             "## Top causes for incomplete works", "",
             markdown_table(["Work ID", "Review pages", "Top methods", "Errors"], causes)
             if causes else "None.", "",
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
                method = target["match_method"]
                assert (method == "blank_page_verified" or
                        (method == "manual_review_verified" and target.get("review_reason") and
                         target.get("review_evidence")) or target["ncc_score"] >= NCC_MIN or
                        (method == "sift_ransac_sparse_page" and target["ncc_score"] >= 0.85 and
                         target.get("inliers", 0) >= 80 and target.get("inlier_ratio", 0) >= 0.50 and
                         target.get("rms_px") is not None and target["rms_px"] < 0.80) or
                        (method == "sift_ransac_radiometric" and
                         sift_ransac_radiometric_method(target) == method))
                assert target["rotation"] in (0, 90, 180, 270)
                box = target["box"]
                assert len(box) == 4 and 0 <= box[0] < box[2] <= 1.000001 and 0 <= box[1] < box[3] <= 1.000001
    print("V23_VERIFY_OK " + json.dumps({p.name: len(p.read_text().splitlines()) for p in (dev_path, holdout_path)}))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--works", nargs="*", help="Smoke-test or refresh selected eligible work IDs")
    parser.add_argument("--base-results", type=Path,
                        help="v2.2 all_results.json; with --works, retry only their review pages")
    parser.add_argument("--manual-reviews", type=Path,
                        default=Path(__file__).parents[1] / "ground_truth" / "manual_reviews.jsonl",
                        help="JSONL of explicit, evidenced manual page reviews")
    parser.add_argument("--jobs", type=int, default=min(12, os.cpu_count() or 1))
    args = parser.parse_args()
    if not 1 <= args.jobs <= 12:
        raise ValueError("Use 1..12 worker processes")
    if args.base_results is not None and not args.works:
        raise ValueError("--base-results requires an explicit --works list")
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
    base_results = None
    base_by_id = {}
    if args.base_results is not None:
        base_results = json.loads(args.base_results.read_text(encoding="utf-8"))
        base_by_id = {result["id"]: result for result in base_results}
    smoke = bool(args.works) and base_results is None
    if args.works:
        selected = set(args.works)
        rows = [r for r in rows if r["id"] in selected]
        if {r["id"] for r in rows} != selected:
            raise ValueError("Requested work is not eligible")
        if base_results is not None and not selected <= set(base_by_id):
            raise ValueError("Requested work is missing from --base-results")
    out.mkdir(parents=True, exist_ok=True); report_dir.mkdir(parents=True, exist_ok=True)
    results = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futures = {}
        for row in rows:
            source = choose_source(corpus / row["id"])
            reference = reference_dir(corpus, cache, row["id"], row["N"])
            if base_results is None:
                future = pool.submit(reconstruct_work, row, str(source), str(reference))
            else:
                future = pool.submit(retry_needs_review_200dpi, row, base_by_id[row["id"]],
                                     str(source), str(reference))
            futures[future] = row["id"]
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
    if base_results is not None:
        results = merge_updated_results(base_results, results)
    if args.manual_reviews.is_file():
        results = apply_manual_reviews(results, args.manual_reviews)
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
    report_path = report_dir / ("ground_truth_report_v2_3_smoke.md" if smoke else
                                "2026-12-20_ground_truth_report_v2_3.md")
    write_report(report_path, results, split, counts, inventory, wall_seconds, args.jobs)
    verify_outputs(dev_path, holdout_path)
    gate_ok, gate_failures = split_gate(split)
    summary = {"seed": SEED, "ncc_min": NCC_MIN, "jobs": args.jobs, "wall_seconds": round(wall_seconds, 2),
               "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               "four_class_gate": gate_ok, "four_class_gate_failures": gate_failures,
               "works": len(results), "complete_works": len(complete), "target_pages": sum(r["N"] for r in results),
               "numeric_accepted": sum(not t.get("needs_review") and t.get("ncc_score") is not None
                                       for r in results for record in r["records"] for t in record["targets"]),
               "blank_pages": sum(r["blank_pages"] for r in results),
               "radiometric_pages": sum(t.get("match_method") == "sift_ransac_radiometric"
                                        for r in results for record in r["records"] for t in record["targets"]),
               "manual_review_pages": sum(t.get("match_method") == "manual_review_verified"
                                          for r in results for record in r["records"] for t in record["targets"]),
               "radiometric_ncc_min": RADIOMETRIC_NCC_MIN,
               "fallback_pages": sum(t.get("fallback_dpi") == FALLBACK_DPI and not t.get("needs_review")
                                     for r in results for record in r["records"] for t in record["targets"]),
               "needs_review": sum(len(r["needs_review"]) for r in results),
               "dev_rows": n_dev, "holdout_rows": n_holdout, "split": split}
    (out / f"run_summary{suffix}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    (out / f"all_results{suffix}.json").write_text(json.dumps(results, ensure_ascii=False) + "\n")
    print("V23_SUMMARY " + json.dumps({k: v for k, v in summary.items() if k != "split"}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
