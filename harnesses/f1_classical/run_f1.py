#!/usr/bin/env python3
"""F1 classical baselines (dev split only, no deep learning).

Methods
-------
``f1_pdfcropmargins``        pdfCropMargins 2.2.1 wrapper; one cut per sheet
                             (K=1) from the computed CropBox, ``rotation_deg: 0``.
``f1_unpaper_blind``         unpaper 7.0.0 on a 150-DPI render; ``--layout``
                             single/double by sheet aspect ratio; effective page
                             boxes from ink projections of the rendered sheet.
``f1_unpaper_osd``           as blind, plus Tesseract OSD (``--psm 0``) on the
                             150-DPI render, mapping ``Rotate: 90`` ->
                             ``--pre-rotate 90`` and ``Rotate: 270`` ->
                             ``--pre-rotate -90``.
``f1_unpaper_oracle_ablation`` as blind, but the known class orientation is
                             used (``--pre-rotate 90``, ``rotation_deg: 90`` for
                             ``2->1 (90°)``). Marked ``is_oracle_ablation: true``
                             on every record.
``f1_opencv_proj``           pure signal processing: central projection /
                             fold-shadow profiles for 0/90-degree orientation
                             and 1->1 vs 2->1 vs 4->1 (2x2), with an ink-variance
                             check that drops empty halves.

External tools are located by PATH / the documented absolute paths and are
never installed by this harness. ``OMP_THREAD_LIMIT=1`` is set for every
Tesseract call.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from harnesses.common import cut, find_source_pdf, make_record, read_jsonl, select_rows, write_jsonl

METHODS = ("f1_pdfcropmargins", "f1_unpaper_blind", "f1_unpaper_osd",
           "f1_unpaper_oracle_ablation", "f1_opencv_proj")
PDFCROPMARGINS = "/opt/f1-benchmark-venv/bin/pdfcropmargins"
UNPAPER = "/usr/bin/unpaper"
TESSERACT = "/usr/bin/tesseract"


# --------------------------------------------------------------------------- helpers
def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["OMP_THREAD_LIMIT"] = "1"
    return env


def _run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, env=_env(), **kwargs)


def render_gray(page: Any, dpi: int) -> Any:
    import fitz
    import numpy as np

    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)


def _ink_mask(image: Any) -> Any:
    import cv2
    import numpy as np

    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return mask


def _ink_bbox(mask: Any, region: tuple[slice, slice]) -> tuple[float, float, float, float] | None:
    import numpy as np

    sub = mask[region]
    rows = np.where(sub.any(axis=1))[0]
    cols = np.where(sub.any(axis=0))[0]
    if not len(rows) or not len(cols):
        return None
    x0 = region[1].start or 0
    y0 = region[0].start or 0
    return (x0 + int(cols[0]), y0 + int(rows[0]),
            x0 + int(cols[-1]) + 1, y0 + int(rows[-1]) + 1)


def _gutter(mask: Any, axis: str) -> float | None:
    """Centre of the widest near-empty band in the central 30-70% of `axis`."""
    import numpy as np

    profile = (mask.mean(axis=0) if axis == "vertical" else mask.mean(axis=1)) / 255.0
    start, stop = int(len(profile) * 0.30), int(len(profile) * 0.70)
    best_start, best_len = start, 0
    run_start = None
    for i in range(start, stop + 1):
        empty = i < stop and profile[i] < 0.002
        if empty and run_start is None:
            run_start = i
        elif not empty and run_start is not None:
            if i - run_start > best_len:
                best_start, best_len = run_start, i - run_start
            run_start = None
    if best_len < max(3, int(len(profile) * 0.01)):
        return None
    return (best_start + best_len / 2.0) / len(profile)


def _expand(box: tuple[float, float, float, float], width: int, height: int, frac: float = 0.02) -> list[float]:
    x0, y0, x1, y1 = box
    return [max(0.0, (x0 - frac * width) / width), max(0.0, (y0 - frac * height) / height),
            min(1.0, (x1 + frac * width) / width), min(1.0, (y1 + frac * height) / height)]


def _cuts_from_mask(mask: Any, layout: str) -> list[list[float]] | None:
    """Ink boxes in the (possibly pre-rotated) effective frame."""
    height, width = mask.shape
    if layout == "double":
        vertical = _gutter(mask, "vertical")
        if vertical is not None:
            cut_x = int(round(vertical * width))
            left = _ink_bbox(mask, (slice(None), slice(0, cut_x)))
            right = _ink_bbox(mask, (slice(None), slice(cut_x, None)))
            if left and right:
                return [_expand(left, width, height), _expand(right, width, height)]
        horizontal = _gutter(mask, "horizontal")
        if horizontal is not None:
            cut_y = int(round(horizontal * height))
            top = _ink_bbox(mask, (slice(0, cut_y), slice(None)))
            bottom = _ink_bbox(mask, (slice(cut_y, None), slice(None)))
            if top and bottom:
                return [_expand(top, width, height), _expand(bottom, width, height)]
        return None
    box = _ink_bbox(mask, (slice(None), slice(None)))
    return [_expand(box, width, height)] if box else None


def _map_box_back(box: list[float], pre_rotate: int) -> list[float]:
    """Map a box in the pre-rotated frame back to source coordinates."""
    if pre_rotate == 90:  # image rotated clockwise: x_orig = 1 - y_rot, y_orig = x_rot
        return [1.0 - box[3], box[0], 1.0 - box[1], box[2]]
    if pre_rotate == -90:  # counter-clockwise
        return [box[1], 1.0 - box[2], box[3], 1.0 - box[0]]
    return list(box)


# --------------------------------------------------------------------------- pdfcropmargins
def _pdfcropmargins_cuts(source: Path, source_page: int, run_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import fitz

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "cropped.pdf"
        proc = _run([PDFCROPMARGINS, str(source), "-o", str(out), "-g", str(source_page)])
        if proc.returncode != 0 or not out.is_file():
            return [cut(0, [0.0, 0.0, 1.0, 1.0], 0)], {"tool": "pdfcropmargins", "returncode": proc.returncode, "fallback": True}
        with fitz.open(out) as doc:
            page = doc[source_page - 1]
            mb, cb = page.mediabox, page.cropbox
        box = [max(0.0, (cb.x0 - mb.x0) / mb.width), max(0.0, (cb.y0 - mb.y0) / mb.height),
               min(1.0, (cb.x1 - mb.x0) / mb.width), min(1.0, (cb.y1 - mb.y0) / mb.height)]
        if box[2] <= box[0] or box[3] <= box[1]:
            return [cut(0, [0.0, 0.0, 1.0, 1.0], 0)], {"tool": "pdfcropmargins", "fallback": True}
    return [cut(0, [round(v, 6) for v in box], 0)], {"tool": "pdfcropmargins", "version": "2.2.1"}


# --------------------------------------------------------------------------- unpaper family
def _osd_pre_rotate(png: Path) -> int:
    proc = _run([TESSERACT, str(png), "stdout", "--psm", "0"])
    match = re.search(r"^Rotate:\s*(-?\d+)", proc.stdout, flags=re.MULTILINE)
    if not match:
        return 0
    value = int(match.group(1)) % 360
    return 90 if value == 90 else -90 if value == 270 else 0


def _unpaper_cuts(row: dict[str, Any], page: Any, method: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import cv2
    import numpy as np

    image = render_gray(page, dpi=150)
    pre_rotate = 0
    if method == "f1_unpaper_osd":
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            cv2.imwrite(handle.name, image)
            pre_rotate = _osd_pre_rotate(Path(handle.name))
            os.unlink(handle.name)
    elif method == "f1_unpaper_oracle_ablation" and row["class"] == "2->1 (90°)":
        pre_rotate = 90
    effective = image
    if pre_rotate == 90:
        effective = np.rot90(image, k=-1)  # clockwise
    elif pre_rotate == -90:
        effective = np.rot90(image, k=1)
    layout = "double" if effective.shape[1] >= effective.shape[0] else "single"
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "sheet.png"
        dst = Path(tmp) / "out%%03d.png"
        cv2.imwrite(str(src), effective)
        cmd = [UNPAPER, "--layout", layout]
        if pre_rotate:
            cmd += ["--pre-rotate", str(pre_rotate)]
        cmd += [str(src), str(dst)]
        proc = _run(cmd)
        unpaper_ok = proc.returncode == 0 and any(Path(tmp).glob("out*.png"))
    if not unpaper_ok:
        return [cut(0, [0.0, 0.0, 1.0, 1.0], 0)], {"tool": "unpaper", "layout": layout, "pre_rotate": pre_rotate, "fallback": True}
    boxes = _cuts_from_mask(_ink_mask(effective), layout)
    if not boxes:
        return [cut(0, [0.0, 0.0, 1.0, 1.0], 0)], {"tool": "unpaper", "layout": layout, "pre_rotate": pre_rotate, "fallback": True}
    rotation = 90 if pre_rotate == 90 else 270 if pre_rotate == -90 else 0
    return ([cut(i, [round(v, 6) for v in _map_box_back(box, pre_rotate)], rotation) for i, box in enumerate(boxes)],
            {"tool": "unpaper", "version": "7.0.0", "layout": layout, "pre_rotate": pre_rotate})


# --------------------------------------------------------------------------- opencv projection
_PROJECTION = {"central_band": (0.30, 0.70), "smoothing": 15, "fold_peak_min": 0.035,
               "fold_prominence_min": 0.008, "second_axis_ratio_min": 1.20, "empty_half_ink_max": 0.005}


def _projection(mask: Any, axis: str) -> Any:
    import cv2
    import numpy as np

    profile = (mask.mean(axis=0) if axis == "vertical" else mask.mean(axis=1)).astype(np.float32) / 255.0
    width = min(_PROJECTION["smoothing"], max(1, len(profile) // 4))
    if width % 2 == 0:
        width += 1
    return cv2.GaussianBlur(profile.reshape(1, -1), (width, 1), 0).ravel() if width > 1 else profile


def _fold_evidence(mask: Any, axis: str) -> dict[str, Any]:
    import numpy as np

    profile = _projection(mask, axis)
    low, high = _PROJECTION["central_band"]
    start, stop = int(len(profile) * low), int(len(profile) * high)
    central = profile[start:stop]
    index = int(np.argmax(central)) + start if len(central) else start
    peak = float(central.max()) if len(central) else 0.0
    return {"cut": round((index + 0.5) / len(profile), 6), "peak": peak,
            "prominence": peak - float(np.median(profile))}


def _half_ink(mask: Any, axis: str, cut: float) -> tuple[float, float]:
    import numpy as np

    idx = int(round(cut * (mask.shape[1] if axis == "vertical" else mask.shape[0])))
    first = mask[:, :idx] if axis == "vertical" else mask[:idx, :]
    second = mask[:, idx:] if axis == "vertical" else mask[idx:, :]
    return float((first > 0).mean()), float((second > 0).mean())


def _opencv_cuts(page: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import numpy as np

    mask = _ink_mask(render_gray(page, dpi=100))
    vertical, horizontal = _fold_evidence(mask, "vertical"), _fold_evidence(mask, "horizontal")
    v_hit = vertical["peak"] >= _PROJECTION["fold_peak_min"] and vertical["prominence"] >= _PROJECTION["fold_prominence_min"]
    h_hit = horizontal["peak"] >= _PROJECTION["fold_peak_min"] and horizontal["prominence"] >= _PROJECTION["fold_prominence_min"]
    if v_hit and h_hit:
        weaker = min(vertical["prominence"], horizontal["prominence"])
        stronger = max(vertical["prominence"], horizontal["prominence"])
        if weaker * _PROJECTION["second_axis_ratio_min"] >= stronger:
            cuts = [cut(0, [0, 0, vertical["cut"], horizontal["cut"]], 0),
                    cut(1, [vertical["cut"], 0, 1, horizontal["cut"]], 0),
                    cut(2, [0, horizontal["cut"], vertical["cut"], 1], 0),
                    cut(3, [vertical["cut"], horizontal["cut"], 1, 1], 0)]
            return cuts, {"detector": "opencv_central_projection", "detected_class": "4->1",
                          "evidence": {"vertical": vertical, "horizontal": horizontal}}
    if v_hit:
        first, second = _half_ink(mask, "vertical", vertical["cut"])
        if first < _PROJECTION["empty_half_ink_max"] or second < _PROJECTION["empty_half_ink_max"]:
            return [cut(0, [0.0, 0.0, 1.0, 1.0], 0)], {"detector": "opencv_central_projection",
                                                     "detected_class": "1->1 (empty half dropped)"}
        return ([cut(0, [0, 0, vertical["cut"], 1], 0), cut(1, [vertical["cut"], 0, 1, 1], 0)],
                {"detector": "opencv_central_projection", "detected_class": "2->1"})
    if h_hit:
        first, second = _half_ink(mask, "horizontal", horizontal["cut"])
        if first < _PROJECTION["empty_half_ink_max"] or second < _PROJECTION["empty_half_ink_max"]:
            return [cut(0, [0.0, 0.0, 1.0, 1.0], 0)], {"detector": "opencv_central_projection",
                                                     "detected_class": "1->1 (empty half dropped)"}
        return ([cut(0, [0, 0, 1, horizontal["cut"]], 90), cut(1, [0, horizontal["cut"], 1, 1], 90)],
                {"detector": "opencv_central_projection", "detected_class": "2->1 (90°)"})
    return [cut(0, [0.0, 0.0, 1.0, 1.0], 0)], {"detector": "opencv_central_projection", "detected_class": "1->1"}


# --------------------------------------------------------------------------- runner
def run_one(row: dict[str, Any], method: str, corpus_dir: Path, run_id: str) -> dict[str, Any]:
    started = time.perf_counter()
    extra: dict[str, Any] = {"method": method}
    if method == "f1_pdfcropmargins":
        cuts, info = _pdfcropmargins_cuts(find_source_pdf(corpus_dir, row["work_id"]), int(row["source_page"]), run_id)
    else:
        import fitz

        with fitz.open(find_source_pdf(corpus_dir, row["work_id"])) as doc:
            page = doc[int(row["source_page"]) - 1]
            if method == "f1_opencv_proj":
                cuts, info = _opencv_cuts(page)
            else:
                cuts, info = _unpaper_cuts(row, page, method)
    extra.update(info)
    if method == "f1_unpaper_oracle_ablation":
        extra["is_oracle_ablation"] = True
    return make_record(row, run_id, "F1", cuts, started, **extra)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", required=True, choices=["dev"])
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--method", required=True, choices=METHODS)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--max-per-work", type=int, default=None)
    args = parser.parse_args(argv)
    for tool, path in (("pdfcropmargins", PDFCROPMARGINS), ("unpaper", UNPAPER), ("tesseract", TESSERACT)):
        if args.method.startswith("f1_unpaper") or args.method == "f1_pdfcropmargins":
            if not Path(path).is_file() and shutil.which(path) is None:
                print(f"WARNING: {tool} not found at {path}", file=sys.stderr)
    rows = select_rows(read_jsonl(args.ground_truth), args.max_per_work)
    run_id = args.run_id or args.method
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as executor:
        records = list(executor.map(lambda r: run_one(r, args.method, args.corpus_dir, run_id), rows))
    records.sort(key=lambda r: (r["werk_id"], r["source_page_idx"]))
    write_jsonl(records, args.output)
    print(f"WROTE {args.method} rows={len(records)} -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
