#!/usr/bin/env python3
"""Render publication-ready F4/F4b/F6 source-sheet figures without rulers.

``--mode f4_vs_f4b`` and ``--mode f4b_vs_f6`` compare predicted boxes on one
sheet per topology class. ``--mode f6_gutter_profile`` renders a 300-DPI
explanation panel for one non-rotated ``2->1`` sheet: the ruler-free 150-DPI
source scan with the F6 cut line, the rigid 0.50 midpoint and the ground-truth
cut, plus the one-dimensional Bundsteg profile computed by ``run_f6_cascade``
directly below, aligned to the same normalized ``x`` range. ``--mode
f6_failure_cases`` renders three measured failure cases of the 105-sheet subset:
a committed sheet with a real ink clip, a committed regression against F4b and
a sheet whose ink veto is verified to have prevented a clip.

Sheet selection accepts ``CLASS=WORK_ID`` and ``CLASS=WORK_ID:PAGE`` selectors
(``--works`` or the alias ``--sheets``). Without a pinned page the fallback
prefers printed inner sheets (``source_page >= 2``) over the first sheet.
"""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Callable, Sequence

import fitz
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from benchmark_common import find_source_pdf, read_jsonl

CLASS_ORDER = ("1->1", "2->1", "4->1")
COLORS = {"Ground truth": "#16803a", "F4 margin trimming": "#d62728", "F4b partitioning": "#1764c0",
          "F4b rigid midpoint": "#1764c0", "F6 adaptive fold cut": "#8e44ad"}
DEFAULT_F6_WORKS = {
    "1->1": "Meder_1982_DieResultatederUntersuchung",
    "2->1": "Meder_1986_TypologischeKlassifikation",
    "4->1": "Meder_1978_Gegenstandsbereich",
}
DEFAULT_OUTPUTS = {
    "f4_vs_f4b": Path("reports/2026-12-21_f4_vs_f4b_comparison.png"),
    "f4b_vs_f6": Path("reports/2026-12-21_f6_cascade_examples.png"),
    "f6_gutter_profile": Path("reports/2026-12-21_f6_gutter_profile.png"),
    "f6_failure_cases": Path("reports/2026-12-21_f6_failure_cases.png"),
}
COMPARISON_MODES = ("f4_vs_f4b", "f4b_vs_f6")
FAILURE_RUN_COLORS = {"F6 from Gemini topology": "#8e44ad", "F6 from F4b topology": "#c2185b"}
COLORS.update(FAILURE_RUN_COLORS)
FAILURE_TITLES = {
    "committed_ink_clip": "1 Committed sheet with real ink clip",
    "regression_vs_f4b": "2 Committed regression against F4b",
    "ink_veto_quarantine": "3 Ink veto quarantined sheet",
}
GUTTER_CLASS = "2->1"
RIGID_MIDPOINT = 0.5
SOURCE_DPI = 150
PANEL_DPI = 300
# Mirrors run_f6_cascade.MAX_CLEAN_ACTIVITY: a region at or below it carries no text transitions.
PRINTED_ACTIVITY_THRESHOLD = 0.01
ACTIVITY_COLOR = "#1b1b1b"
BRIGHTNESS_COLOR = "#4a4a4a"
CORRIDOR_FILL = "#eaf1fb"
RUN_FILL = "#f0e4f8"
THRESHOLD_COLOR = "#b3541e"


def _record_key(row: dict[str, Any]) -> tuple[str, int]:
    return str(row["work_id"]), int(row["source_page"])


def _class_group(class_name: str) -> str | None:
    if class_name == "1->1":
        return "1->1"
    if class_name.startswith("2->1"):
        return "2->1"
    if class_name == "4->1":
        return "4->1"
    return None


def _parse_selector(item: str) -> tuple[str, str, int | None]:
    """Parse one ``CLASS=WORK_ID[:PAGE]`` selector without repairing malformed input."""
    if "=" not in item:
        raise ValueError(f"Selector must be CLASS=WORK_ID[:PAGE]: {item}")
    class_name, target = item.split("=", 1)
    class_name = class_name.strip()
    group = _class_group(class_name)
    if group is None:
        raise ValueError(f"Unknown class in --works: {class_name}")
    target = target.strip()
    work_id, separator, page = target.rpartition(":")
    if not separator:
        if not target:
            raise ValueError(f"Missing work ID in selector: {item}")
        return group, target, None
    if not work_id:
        raise ValueError(f"Missing work ID in selector: {item}")
    try:
        page_number = int(page)
    except ValueError as exc:
        raise ValueError(f"Page must be a positive integer in selector: {item}") from exc
    if page_number < 1:
        raise ValueError(f"Page must be a positive integer in selector: {item}")
    return group, work_id, page_number


def _requested_groups(works: Sequence[str] | None) -> dict[str, tuple[str, int | None]]:
    """Map every requested class group to a pinned ``(work_id, source_page | None)``."""
    requested_groups: dict[str, tuple[str, int | None]] = {}
    ordered_works: list[str] = []
    for value in works or []:
        for item in value.split(","):
            item = item.strip()
            if not item:
                continue
            if "=" in item:
                group, work_id, page = _parse_selector(item)
                requested_groups[group] = (work_id, page)
            else:
                ordered_works.append(item)
    if ordered_works:
        if requested_groups or len(ordered_works) != len(CLASS_ORDER):
            raise ValueError("--works takes either three ordered work IDs or "
                             "CLASS=WORK_ID[:PAGE] entries")
        requested_groups = dict(zip(CLASS_ORDER, ((work, None) for work in ordered_works)))
    return requested_groups


def _sheet_sort_key(row: dict[str, Any]) -> tuple[str, int, int, int]:
    """Prefer printed inner sheets (``source_page >= 2``) over the often blank first sheet."""
    page = int(row["source_page"])
    targets = len(row.get("targets") or [])
    return (str(row["work_id"]), 0 if page >= 2 else 1, -targets, page)


def _filter_requested(candidates: Sequence[dict[str, Any]],
                      request: tuple[str, int | None]) -> list[dict[str, Any]]:
    work_id, page = request
    filtered = [row for row in candidates if str(row["work_id"]) == work_id]
    if page is not None:
        filtered = [row for row in filtered if int(row["source_page"]) == page]
    return filtered


def _describe_request(request: tuple[str, int | None]) -> str:
    work_id, page = request
    return work_id if page is None else f"{work_id}:{page}"


def _pick_sheet(candidates: Sequence[dict[str, Any]], request: tuple[str, int | None] | None,
                printed: Callable[[dict[str, Any]], bool] | None) -> dict[str, Any]:
    """Pick the deterministic sheet, preferring printed ones in the fallback.

    An explicitly pinned page is never filtered. Printedness is evaluated lazily in
    the deterministic order, so a large ground truth costs only a few renders.
    """
    ordered = sorted(candidates, key=_sheet_sort_key)
    if printed is None or (request is not None and request[1] is not None):
        return ordered[0]
    for row in ordered:
        if printed(row):
            return row
    return ordered[0]


def select_examples(ground_truth: Sequence[dict[str, Any]], f4_rows: Sequence[dict[str, Any]],
                    f4b_rows: Sequence[dict[str, Any]], works: Sequence[str] | None = None,
                    printed: Callable[[dict[str, Any]], bool] | None = None
                    ) -> list[dict[str, Any]]:
    """Pick one mutually predicted sheet per class, optionally pinned with --works."""
    f4_by_key = {_record_key(row): row for row in f4_rows}
    f4b_by_key = {_record_key(row): row for row in f4b_rows}
    requested_groups = _requested_groups(works)

    selected = []
    for group in CLASS_ORDER:
        candidates = [row for row in ground_truth
                      if _class_group(str(row["class"])) == group and
                      _record_key(row) in f4_by_key and _record_key(row) in f4b_by_key]
        request = requested_groups.get(group)
        if request is not None:
            candidates = _filter_requested(candidates, request)
        if not candidates:
            detail = "" if request is None else f" and selector {_describe_request(request)}"
            raise ValueError(f"No jointly predicted source sheet available for {group}{detail}")
        truth = _pick_sheet(candidates, request, printed)
        key = _record_key(truth)
        selected.append({"group": group, "truth": truth, "f4": f4_by_key[key], "f4b": f4b_by_key[key]})
    return selected


def select_f6_examples(ground_truth: Sequence[dict[str, Any]], f4b_rows: Sequence[dict[str, Any]],
                       f6_rows: Sequence[dict[str, Any]], works: Sequence[str] | None = None,
                       printed: Callable[[dict[str, Any]], bool] | None = None
                       ) -> list[dict[str, Any]]:
    """Pick the three pinned F4b/F6 examples, one per topology group."""
    f4b_by_key = {_record_key(row): row for row in f4b_rows}
    f6_by_key = {_record_key(row): row for row in f6_rows}
    requested_groups: dict[str, tuple[str, int | None]] = {
        group: (work_id, None) for group, work_id in DEFAULT_F6_WORKS.items()}
    requested_groups.update(_requested_groups(works))
    selected = []
    for group in CLASS_ORDER:
        request = requested_groups[group]
        candidates = [row for row in ground_truth
                      if _class_group(str(row["class"])) == group and
                      _record_key(row) in f4b_by_key and _record_key(row) in f6_by_key]
        candidates = _filter_requested(candidates, request)
        if not candidates:
            raise ValueError(f"No jointly predicted source sheet available for {group} "
                             f"and work {_describe_request(request)}")
        truth = _pick_sheet(candidates, request, printed)
        key = _record_key(truth)
        selected.append({"group": group, "truth": truth, "f4b": f4b_by_key[key], "f6": f6_by_key[key]})
    return selected


def select_gutter_sheet(ground_truth: Sequence[dict[str, Any]],
                        sheets: Sequence[str] | None = None,
                        printed: Callable[[dict[str, Any]], bool] | None = None) -> dict[str, Any]:
    """Pick one non-rotated ``2->1`` sheet for the F6 gutter-profile panel."""
    requested = _requested_groups(sheets)
    unsupported = sorted(set(requested) - {GUTTER_CLASS})
    if unsupported:
        raise ValueError("f6_gutter_profile accepts only 2->1 selectors, got: "
                         + ", ".join(unsupported))
    candidates = [row for row in ground_truth if str(row.get("class")) == GUTTER_CLASS]
    request = requested.get(GUTTER_CLASS)
    if request is not None:
        work_id, page = request
        rotated = [row for row in ground_truth
                   if str(row.get("class")) != GUTTER_CLASS and
                   _class_group(str(row.get("class"))) == GUTTER_CLASS and
                   str(row["work_id"]) == work_id and
                   (page is None or int(row["source_page"]) == page)]
        if rotated:
            raise ValueError("f6_gutter_profile requires a non-rotated 2->1 sheet; "
                             f"{_describe_request(request)} is rotated")
        candidates = _filter_requested(candidates, request)
    if not candidates:
        detail = "" if request is None else f" for {_describe_request(request)}"
        raise ValueError(f"No non-rotated 2->1 source sheet available{detail}")
    truth = _pick_sheet(candidates, request, printed)
    return {"group": GUTTER_CLASS, "truth": truth}


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.load_default(size=size)


def _render_source(truth: dict[str, Any], corpus_dir: Path) -> Image.Image:
    pdf = find_source_pdf(corpus_dir, str(truth["work_id"]), truth.get("quell_pdf_sha256"))
    with fitz.open(pdf) as document:
        pixmap = document[int(truth["source_page"]) - 1].get_pixmap(
            dpi=300, colorspace=fitz.csGRAY, alpha=False)
    return Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples).convert("RGB")


def _render_source_150(truth: dict[str, Any], corpus_dir: Path) -> Image.Image:
    """Render the ruler-free 150-DPI grayscale sheet exactly as the F6 cascade sees it."""
    import run_f6_cascade as f6

    pdf = find_source_pdf(corpus_dir, str(truth["work_id"]), truth.get("quell_pdf_sha256"))
    with fitz.open(pdf) as document:
        return f6.render_source_image(document[int(truth["source_page"]) - 1], dpi=SOURCE_DPI)


def gutter_profile(image: Image.Image | np.ndarray, axis: str = "x") -> dict[str, Any]:
    """Compute the 1D Bundsteg profile with the canonical ``run_f6_cascade`` code path.

    The private helpers are imported deliberately: duplicating the profile maths
    here would let the explanation panel drift away from the evaluated method.
    """
    import run_f6_cascade as f6

    gray = f6._gray_array(image)
    activity, brightness = f6._profiles(gray, axis)
    smoothed = f6._smooth(activity)
    size = int(smoothed.size)
    positions = (np.arange(size, dtype=np.float64) + 0.5) / size
    low = max(0, int(np.floor(f6.SEARCH_WINDOW[0] * size)))
    high = min(size, max(low + 1, int(np.ceil(f6.SEARCH_WINDOW[1] * size))))
    window = smoothed[low:high]
    minimum = float(window.min())
    threshold = max(f6.MAX_CLEAN_ACTIVITY, minimum + max(0.001, minimum * 0.1))
    bundsteg = f6.find_bundsteg(image, axis)
    return {"axis": axis, "size": size, "positions": positions, "activity": activity,
            "smoothed": smoothed, "brightness": brightness,
            "search_window": (float(f6.SEARCH_WINDOW[0]), float(f6.SEARCH_WINDOW[1])),
            "window_minimum": minimum, "threshold": float(threshold),
            "window_argmin": (low + int(np.argmin(window)) + 0.5) / size,
            "bundsteg": bundsteg}


def sheet_is_printed(truth: dict[str, Any], corpus_dir: Path,
                     threshold: float = PRINTED_ACTIVITY_THRESHOLD) -> bool:
    """True when both the left and the right inner region carry text transitions.

    A sheet with one blank slot therefore counts as unprinted, which keeps the
    automatic fallback on genuine body-text sheets. An unreadable source is
    reported as unprinted instead of raising, so selection never fails on it.
    """
    import run_f6_cascade as f6

    try:
        source = _render_source_150(truth, corpus_dir)
    except (FileNotFoundError, ValueError, IndexError, RuntimeError):
        return False
    activity, _brightness = f6._profiles(f6._gray_array(source), "x")
    smoothed = f6._smooth(activity)
    size = int(smoothed.size)
    if size < 4:
        return False
    left = float(np.mean(smoothed[int(0.05 * size):int(0.40 * size)]))
    right = float(np.mean(smoothed[int(0.60 * size):int(0.95 * size)]))
    return left > threshold and right > threshold


def _ground_truth_cut_x(truth: dict[str, Any]) -> float | None:
    """Derive the ground-truth vertical cut of a ``2->1`` sheet from its page boxes."""
    boxes = [[float(value) for value in target["box"]] for target in truth.get("targets") or []]
    if len(boxes) == 2:
        left, right = sorted(boxes, key=lambda box: box[0])
        if left[2] < 0.999 and left[2] <= right[0] + 0.2:
            return round((left[2] + right[0]) / 2, 6)
    edges = sorted({box[2] for box in boxes if box[2] < 0.999} |
                   {box[0] for box in boxes if box[0] > 0.001})
    if not edges:
        return None
    return round(min(edges, key=lambda value: abs(value - RIGID_MIDPOINT)), 6)


def _dashed_line(draw: ImageDraw.ImageDraw, start: tuple[float, float], end: tuple[float, float],
                 fill: str, width: int, pattern: tuple[int, int]) -> None:
    x0, y0 = start
    x1, y1 = end
    length = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
    if not length:
        return
    on, off = pattern
    position = 0.0
    while position < length:
        stop = min(position + on, length)
        draw.line((x0 + (x1 - x0) * position / length, y0 + (y1 - y0) * position / length,
                   x0 + (x1 - x0) * stop / length, y0 + (y1 - y0) * stop / length),
                  fill=fill, width=width)
        position += on + off


def _draw_box(draw: ImageDraw.ImageDraw, box: Sequence[float], origin: tuple[int, int],
              size: tuple[int, int], color: str, width: int,
              pattern: tuple[int, int] | None = None) -> None:
    left = origin[0] + float(box[0]) * size[0]
    top = origin[1] + float(box[1]) * size[1]
    right = origin[0] + float(box[2]) * size[0]
    bottom = origin[1] + float(box[3]) * size[1]
    corners = ((left, top), (right, top), (right, bottom), (left, bottom), (left, top))
    for start, end in zip(corners, corners[1:]):
        if pattern is None:
            draw.line((*start, *end), fill=color, width=width)
        else:
            _dashed_line(draw, start, end, color, width, pattern)


def _panel_x(value: float, left: int, width: int) -> float:
    return left + min(1.0, max(0.0, float(value))) * width


def _vertical_marker(draw: ImageDraw.ImageDraw, x: float, top: int, bottom: int, color: str,
                     width: int, pattern: tuple[int, int] | None) -> None:
    if pattern is None:
        draw.line((x, top, x, bottom), fill=color, width=width)
    else:
        _dashed_line(draw, (x, top), (x, bottom), color, width, pattern)


def _draw_curve_panel(draw: ImageDraw.ImageDraw, area: tuple[int, int, int, int],
                      positions: np.ndarray, values: np.ndarray, y_max: float, color: str,
                      markers: Sequence[tuple[float, str, tuple[int, int] | None, int, int]],
                      corridor: tuple[float, float], band: tuple[float, float] | None,
                      threshold: float | None, tick_font: Any, value_format: str) -> None:
    left, top, right, bottom = area
    width, height = right - left, bottom - top
    draw.rectangle(area, fill="white", outline="#777777", width=2)
    draw.rectangle((_panel_x(corridor[0], left, width), top + 2,
                    _panel_x(corridor[1], left, width), bottom - 2), fill=CORRIDOR_FILL)
    if band is not None:
        band_left, band_right = _panel_x(band[0], left, width), _panel_x(band[1], left, width)
        draw.rectangle((band_left, top + 2, band_right, top + max(8, int(height * 0.04))),
                       fill=RUN_FILL)
        draw.rectangle((band_left, top + 2, band_right, bottom - 2),
                       outline=COLORS["F6 adaptive fold cut"], width=2)
    for fraction in (0.25, 0.5, 0.75, 1.0):
        y = bottom - fraction * height
        draw.line((left, y, right, y), fill="#dddddd", width=1)
        draw.text((left - 8, y), value_format.format(y_max * fraction), fill="#333333",
                  font=tick_font, anchor="rm")
    if threshold is not None and y_max > 0:
        y = bottom - min(1.0, threshold / y_max) * height
        _dashed_line(draw, (left, y), (right, y), THRESHOLD_COLOR, 2, (10, 8))
    points = [(_panel_x(float(position), left, width),
               bottom - min(1.0, float(value) / y_max) * height if y_max > 0 else bottom)
              for position, value in zip(positions, values)]
    if len(points) > 1:
        draw.line(points, fill=color, width=3, joint="curve")
    for value, marker_color, pattern, _scan_width, panel_width in markers:
        _vertical_marker(draw, _panel_x(value, left, width), top, bottom, marker_color,
                         panel_width, pattern)


def gutter_panel(example: dict[str, Any], corpus_dir: Path) -> tuple[Image.Image, dict[str, Any]]:
    """Render the F6 Bundsteg panel and return it together with its computed metrics."""
    truth = example["truth"]
    source = _render_source_150(truth, corpus_dir)
    profile = gutter_profile(source, "x")
    bundsteg = profile["bundsteg"]
    x_f6 = float(bundsteg["position"])
    gt_x = _ground_truth_cut_x(truth)

    scan_width, scan_height = source.size
    scale = max(0.6, min(1.6, scan_width / 1240))
    title_font = _font(max(20, int(38 * scale)), bold=True)
    body_font = _font(max(16, int(26 * scale)))
    small_font = _font(max(13, int(21 * scale)))
    margin = 90

    legend: list[tuple[str, tuple[int, int] | None, str]] = [
        (COLORS["F6 adaptive fold cut"], None,
         f"F6 adaptive fold cut   x_F6 = {x_f6:.4f}   ({bundsteg['kind']}, "
         f"run width {float(bundsteg['run_width']):.4f})"),
        (COLORS["F4b rigid midpoint"], (22, 12),
         f"F4b rigid midpoint   x = {RIGID_MIDPOINT:.4f}"),
        (COLORS["Ground truth"], None,
         "Ground truth   x = " + ("not derivable" if gt_x is None else f"{gt_x:.4f}")),
    ]
    if gt_x is not None:
        legend.append((ACTIVITY_COLOR, None,
                       f"Delta F6 - ground truth = {x_f6 - gt_x:+.4f}   |   "
                       f"Delta midpoint - ground truth = {RIGID_MIDPOINT - gt_x:+.4f}"))

    header_height = 36 + int(52 * scale) + int(40 * scale) + len(legend) * int(36 * scale)
    scan_top = header_height + 20
    panel_a_top = scan_top + scan_height + int(120 * scale)
    panel_a_bottom = panel_a_top + int(430 * scale)
    panel_b_top = panel_a_bottom + int(140 * scale)
    panel_b_bottom = panel_b_top + int(330 * scale)
    canvas_width = max(scan_width + 2 * margin, 1500)
    canvas_height = panel_b_bottom + int(170 * scale)

    canvas = Image.new("RGB", (canvas_width, canvas_height), "white")
    draw = ImageDraw.Draw(canvas)
    draw.text((margin, 36), "F6 gutter profile: adaptive vs. rigid fold cut",
              fill="#111111", font=title_font)
    y = 36 + int(52 * scale)
    draw.text((margin, y), f"{truth['work_id']}  |  class {GUTTER_CLASS}  |  "
                           f"source sheet {int(truth['source_page'])}", fill="#333333", font=body_font)
    y += int(40 * scale)
    for color, pattern, text in legend:
        if pattern is None:
            draw.line((margin, y + int(14 * scale), margin + 90, y + int(14 * scale)),
                      fill=color, width=6)
        else:
            _dashed_line(draw, (margin, y + int(14 * scale)), (margin + 90, y + int(14 * scale)),
                         color, 6, pattern)
        draw.text((margin + 110, y), text, fill="#111111", font=small_font)
        y += int(36 * scale)

    canvas.paste(source.convert("RGB"), (margin, scan_top))
    draw.rectangle((margin, scan_top, margin + scan_width, scan_top + scan_height),
                   outline="#777777", width=2)

    markers: list[tuple[float, str, tuple[int, int] | None, int, int]] = []
    if gt_x is not None:
        markers.append((gt_x, COLORS["Ground truth"], None, 11, 6))
    markers.append((RIGID_MIDPOINT, COLORS["F4b rigid midpoint"], (22, 12), 5, 3))
    markers.append((x_f6, COLORS["F6 adaptive fold cut"], None, 5, 4))
    for value, color, pattern, marker_width, _panel_width in markers:
        _vertical_marker(draw, _panel_x(value, margin, scan_width), scan_top,
                         scan_top + scan_height, color, marker_width, pattern)

    plot_left, plot_width = margin, scan_width
    corridor = profile["search_window"]
    band = (float(bundsteg["run_start"]), float(bundsteg["run_end"]))
    activity_max = float(np.max(profile["smoothed"])) or 1.0

    draw.text((plot_left, panel_a_top - int(46 * scale)),
              "Transition density per column (smoothed) - minimum marks the gutter",
              fill="#111111", font=small_font)
    _draw_curve_panel(draw, (plot_left, panel_a_top, plot_left + plot_width, panel_a_bottom),
                      profile["positions"], profile["smoothed"], activity_max, ACTIVITY_COLOR,
                      markers, corridor, band, profile["threshold"], small_font, "{:.3f}")
    cut_index = min(profile["size"] - 1, max(0, int(round(x_f6 * profile["size"]))))
    cut_value = float(profile["smoothed"][cut_index])
    cut_x = _panel_x(x_f6, plot_left, plot_width)
    cut_y = panel_a_bottom - min(1.0, cut_value / activity_max) * (panel_a_bottom - panel_a_top)
    draw.ellipse((cut_x - 8, cut_y - 8, cut_x + 8, cut_y + 8),
                 fill=COLORS["F6 adaptive fold cut"])
    draw.text((cut_x + 14, max(panel_a_top + 6, cut_y - int(30 * scale))),
              f"x_F6 = {x_f6:.4f}", fill=COLORS["F6 adaptive fold cut"], font=small_font)
    draw.text((plot_left + 12, panel_a_top + 10),
              f"search corridor [{corridor[0]:.2f}, {corridor[1]:.2f}]   "
              f"run threshold {profile['threshold']:.4f}", fill="#333333", font=small_font)

    draw.text((plot_left, panel_b_top - int(46 * scale)),
              "Mean brightness per column (0-255) - detected gutter run outlined",
              fill="#111111", font=small_font)
    _draw_curve_panel(draw, (plot_left, panel_b_top, plot_left + plot_width, panel_b_bottom),
                      profile["positions"], profile["brightness"], 255.0, BRIGHTNESS_COLOR,
                      markers, corridor, band, None, small_font, "{:.0f}")

    for tick in (0.0, 0.25, 0.5, 0.75, 1.0):
        x = _panel_x(tick, plot_left, plot_width)
        draw.line((x, panel_b_bottom, x, panel_b_bottom + 10), fill="#333333", width=2)
        draw.text((x, panel_b_bottom + 14), f"{tick:.2f}", fill="#333333", font=small_font, anchor="ma")
    draw.text((plot_left + plot_width // 2, panel_b_bottom + int(52 * scale)),
              "normalized sheet position x", fill="#111111", font=small_font, anchor="ma")
    draw.text((margin, panel_b_bottom + int(96 * scale)),
              f"Ruler-free {SOURCE_DPI}-DPI grayscale source; panel saved at {PANEL_DPI} DPI. "
              "Both panels are aligned to x in [0.0, 1.0] of the sheet above.",
              fill="#444444", font=small_font)
    metrics = {"work_id": str(truth["work_id"]), "source_page": int(truth["source_page"]),
               "x_f6": x_f6, "ground_truth_x": gt_x, "rigid_midpoint": RIGID_MIDPOINT,
               "kind": str(bundsteg["kind"]), "run_width": float(bundsteg["run_width"]),
               "run_start": float(bundsteg["run_start"]), "run_end": float(bundsteg["run_end"]),
               "fallback": bool(bundsteg["fallback"]),
               "search_window": profile["search_window"],
               "window_minimum": profile["window_minimum"], "threshold": profile["threshold"],
               "window_argmin": profile["window_argmin"],
               "source_size": (scan_width, scan_height)}
    return canvas, metrics


def render_gutter_profile(example: dict[str, Any], corpus_dir: Path) -> Image.Image:
    """Render the 300-DPI F6 Bundsteg explanation panel for one ``2->1`` sheet."""
    canvas, _metrics = gutter_panel(example, corpus_dir)
    return canvas


def render_figure(examples: Sequence[dict[str, Any]], corpus_dir: Path,
                  mode: str = "f4_vs_f4b") -> Image.Image:
    if mode not in COMPARISON_MODES:
        raise ValueError(f"Unknown comparison mode: {mode}")
    if mode == "f4_vs_f4b":
        title = "F4 prompt ablation: margin trimming vs. physical sheet partitioning"
        runs = (("f4", "F4 margin trimming", (22, 12)),
                ("f4b", "F4b partitioning", (4, 10)))
    else:
        title = "F6 hybrid cascade: rigid midpoint vs. adaptive fold cut"
        runs = (("f4b", "F4b rigid midpoint", (4, 10)),
                ("f6", "F6 adaptive fold cut", (22, 12)))
    canvas = Image.new("RGB", (4500, 2200), "white")
    draw = ImageDraw.Draw(canvas)
    title_font = _font(64, bold=True)
    panel_font = _font(43, bold=True)
    body_font = _font(34)
    legend_font = _font(37)
    draw.text((75, 38), title, fill="#111111", font=title_font)
    panel_width, panel_gap, left_margin = 1400, 50, 75
    for index, example in enumerate(examples):
        truth = example["truth"]
        x = left_margin + index * (panel_width + panel_gap)
        draw.text((x, 145), f"{example['group']}  |  {truth['work_id']}", fill="#111111", font=panel_font)
        draw.text((x, 202), f"Source sheet {int(truth['source_page'])}", fill="#444444", font=body_font)
        source = _render_source(truth, corpus_dir)
        scale = min((panel_width - 30) / source.width, 1700 / source.height)
        displayed_size = (max(1, round(source.width * scale)), max(1, round(source.height * scale)))
        source = source.resize(displayed_size, Image.Resampling.LANCZOS)
        origin = (x + (panel_width - displayed_size[0]) // 2, 270)
        canvas.paste(source, origin)
        draw.rectangle((origin[0], origin[1], origin[0] + displayed_size[0], origin[1] + displayed_size[1]),
                       outline="#777777", width=2)
        for target in truth["targets"]:
            _draw_box(draw, target["box"], origin, displayed_size, COLORS["Ground truth"], 8)
        for run_key, label, pattern in runs:
            predictions = example[run_key].get("predictions") or []
            if not predictions:
                draw.text((x, 2020), f"{label}: no prediction", fill=COLORS[label], font=body_font)
            for target in predictions:
                _draw_box(draw, target["box"], origin, displayed_size, COLORS[label], 6, pattern)
    legend_y = 2090
    legend_x = 250
    for label, pattern in (("Ground truth", None),) + tuple((label, pattern) for _, label, pattern in runs):
        if pattern is None:
            draw.line((legend_x, legend_y + 20, legend_x + 115, legend_y + 20),
                      fill=COLORS[label], width=8)
        else:
            _dashed_line(draw, (legend_x, legend_y + 20), (legend_x + 115, legend_y + 20),
                         COLORS[label], 7, pattern)
        draw.text((legend_x + 140, legend_y), label, fill="#111111", font=legend_font)
        legend_x += 1320
    return canvas


def veto_geometry_boxes(split_class: str, split_axes: dict[str, Any]) -> list[list[float]]:
    """Rebuild the stage-2 partitions that the ink veto discarded for a sheet."""
    x = float(split_axes.get("x", 0.5))
    y = float(split_axes.get("y", 0.5))
    if split_class == "1->1":
        return [[0.0, 0.0, 1.0, 1.0]]
    if split_class == "2->1":
        return [[0.0, 0.0, x, 1.0], [x, 0.0, 1.0, 1.0]]
    if split_class == "2->1_rot90":
        return [[0.0, 0.0, 1.0, y], [0.0, y, 1.0, 1.0]]
    if split_class == "4->1":
        return [[0.0, 0.0, x, y], [x, 0.0, 1.0, y], [0.0, y, x, 1.0], [x, y, 1.0, 1.0]]
    return []


def _clip_index(ground_truth: Sequence[dict[str, Any]], rows: Sequence[dict[str, Any]],
                loader: Any) -> dict[tuple[str, int], dict[str, Any]]:
    """Aggregate the per-sheet real-ink-clip state of one run."""
    from analyze_margin_effect import analyze_run

    index: dict[tuple[str, int], dict[str, Any]] = {}
    for detail in analyze_run(ground_truth, rows, loader)["details"]:
        key = (str(detail["work_id"]), int(detail["source_page"]))
        entry = index.setdefault(key, {"clip": 0, "clipped_dark_pixels": 0, "details": []})
        entry["clip"] = max(entry["clip"], int(detail.get("real_ink_clip", 0)))
        entry["clipped_dark_pixels"] += int(detail.get("clipped_dark_pixels") or 0)
        entry["details"].append(detail)
    return index


def _best_key(candidates: Sequence[tuple[str, int]],
              index: dict[tuple[str, int], dict[str, Any]]) -> tuple[str, int]:
    """Deterministically pick the sheet with the most removed dark pixels."""
    return min(candidates, key=lambda key: (-int(index[key]["clipped_dark_pixels"]), key[0], key[1]))


def _axis_text(split_axes: dict[str, Any]) -> str:
    if not split_axes:
        return "split axes: none"
    return "split axes: " + ", ".join(f"{axis}={float(value):.4f}"
                                      for axis, value in sorted(split_axes.items()))


def select_failure_cases(ground_truth: Sequence[dict[str, Any]], f6_gemini_rows: Sequence[dict[str, Any]],
                         f4b_rows: Sequence[dict[str, Any]], f6_f4b_rows: Sequence[dict[str, Any]],
                         corpus_dir: Path, image_dir: Path | None = None) -> list[dict[str, Any]]:
    """Pick three verified failure cases of the 105-sheet subset.

    Case 1 is a committed sheet with a real ink clip under the Gemini-topology
    cascade, case 2 a committed sheet where the F4b-topology cascade loses ink
    that F4b kept, and case 3 a sheet whose ink veto is verified to have
    prevented a real clip. Every case is selected from measured data; when no
    candidate exists the selection fails instead of inventing a panel.
    """
    from analyze_margin_effect import SheetImageLoader, real_ink_clip
    from forensics_ink_clip import classify_sheet, topology_issues

    truth_by_key = {_record_key(row): row for row in ground_truth}
    gemini_by_key = {_record_key(row): row for row in f6_gemini_rows if _record_key(row) in truth_by_key}
    f4b_by_key = {_record_key(row): row for row in f4b_rows if _record_key(row) in truth_by_key}
    f6_f4b_by_key = {_record_key(row): row for row in f6_f4b_rows if _record_key(row) in truth_by_key}
    keys = sorted(set(gemini_by_key) & set(f4b_by_key) & set(f6_f4b_by_key))
    if not keys:
        raise ValueError("No source sheet is predicted by all three supplied runs")
    selected_truth = [truth_by_key[key] for key in keys]
    loader = SheetImageLoader(corpus_dir, image_dir)
    loader.ground_truth = {key: truth_by_key[key] for key in keys}
    gemini_index = _clip_index(selected_truth, [gemini_by_key[key] for key in keys], loader)
    f4b_index = _clip_index(selected_truth, [f4b_by_key[key] for key in keys], loader)
    f6_f4b_index = _clip_index(selected_truth, [f6_f4b_by_key[key] for key in keys], loader)

    cases: list[dict[str, Any]] = []

    committed_clip = [key for key in keys
                      if not bool(gemini_by_key[key].get("abstained")) and gemini_index[key]["clip"] == 1]
    if not committed_clip:
        raise ValueError("No committed sheet with a real ink clip under the Gemini-topology cascade")
    key = _best_key(committed_clip, gemini_index)
    sheet = classify_sheet(truth_by_key[key], gemini_by_key[key], gemini_index[key]["details"], loader)
    cases.append({
        "kind": "committed_ink_clip", "truth": truth_by_key[key],
        "rows": [("F6 from Gemini topology", gemini_by_key[key])],
        "veto_boxes": [], "veto_label": None,
        "captions": [
            f"committed sheet, {gemini_index[key]['clipped_dark_pixels']} dark pixels removed",
            f"cause: {sheet['cause']}; topology issues: {', '.join(sheet['topology_issues']) or 'none'}",
            f"split_class {gemini_by_key[key].get('split_class')}; {_axis_text(sheet['split_axes'])}",
            f"ink density max {gemini_by_key[key].get('ink_density_max')}",
        ],
        "metrics": {"key": key, "clipped_dark_pixels": gemini_index[key]["clipped_dark_pixels"],
                    "cause": sheet["cause"], "axis_deltas": sheet["axis_deltas"]},
    })

    regressions = [key for key in keys
                   if not bool(f4b_by_key[key].get("abstained")) and
                   not bool(f6_f4b_by_key[key].get("abstained")) and
                   f4b_index[key]["clip"] == 0 and f6_f4b_index[key]["clip"] == 1]
    if not regressions:
        raise ValueError("No committed sheet where the F4b-topology cascade loses ink against F4b")
    key = _best_key(regressions, f6_f4b_index)
    sheet = classify_sheet(truth_by_key[key], f6_f4b_by_key[key], f6_f4b_index[key]["details"], loader)
    issues = topology_issues(truth_by_key[key], f6_f4b_by_key[key])
    cases.append({
        "kind": "regression_vs_f4b", "truth": truth_by_key[key],
        "rows": [("F4b partitioning", f4b_by_key[key]),
                 ("F6 from F4b topology", f6_f4b_by_key[key])],
        "veto_boxes": [], "veto_label": None,
        "captions": [
            f"committed sheet, F4b clip 0 -> F6 clip 1 "
            f"({f6_f4b_index[key]['clipped_dark_pixels']} dark pixels removed)",
            f"cause: {sheet['cause']}; topology issues: {', '.join(issues) or 'none'}",
            f"split_class {f6_f4b_by_key[key].get('split_class')}; {_axis_text(sheet['split_axes'])}",
            "mechanism: " + ("stage-1 topology/rotation" if issues else "gutter misgrab"),
        ],
        "metrics": {"key": key, "clipped_dark_pixels": f6_f4b_index[key]["clipped_dark_pixels"],
                    "cause": sheet["cause"], "topology_issues": issues,
                    "axis_deltas": sheet["axis_deltas"]},
    })

    veto_candidates = []
    for label, rows_by_key in (("F6 from Gemini topology", gemini_by_key),
                               ("F6 from F4b topology", f6_f4b_by_key)):
        for key in keys:
            row = rows_by_key[key]
            if str(row.get("abstain_reason") or "") != "ink_collision_gate":
                continue
            boxes = veto_geometry_boxes(str(row.get("split_class") or ""), row.get("split_axes") or {})
            truth_targets = truth_by_key[key]["targets"]
            if not boxes or len(boxes) != len(truth_targets):
                continue
            removed = 0
            clipped_targets = 0
            image = loader(key)
            for target, box in zip(truth_targets, boxes):
                clipped, diagnostics = real_ink_clip(image, target["box"], box)
                clipped_targets += int(clipped)
                removed += int(diagnostics["clipped_dark_pixels"])
            if clipped_targets:
                veto_candidates.append((key, label, row, boxes, removed, clipped_targets))
    if not veto_candidates:
        raise ValueError("No quarantined sheet whose ink veto prevented a verified real ink clip")
    key, label, row, boxes, removed, clipped_targets = min(
        veto_candidates, key=lambda item: (item[0][0], item[0][1]))
    cases.append({
        "kind": "ink_veto_quarantine", "truth": truth_by_key[key],
        "rows": [], "veto_boxes": boxes, "veto_label": label,
        "captions": [
            "abstained=True, quarantined=True, abstain_reason=ink_collision_gate",
            f"vetoed cut would have removed {removed} dark pixels "
            f"on {clipped_targets} of {len(boxes)} targets",
            f"split_class {row.get('split_class')}; {_axis_text(row.get('split_axes') or {})}",
            f"ink density max {row.get('ink_density_max')} (gate threshold 0.02)",
        ],
        "metrics": {"key": key, "clipped_dark_pixels": removed, "clipped_targets": clipped_targets},
    })
    return cases


def _text_width(font: Any, text: str) -> int:
    if hasattr(font, "getlength"):
        return int(round(float(font.getlength(text))))
    box = font.getbbox(text)
    return int(box[2] - box[0])


def _legend_rows(labels: Sequence[str], font: Any, canvas_width: int, *,
                 swatch: int = 115, text_gap: int = 28, item_gap: int = 64,
                 margin: int = 48) -> list[list[tuple[str, int]]]:
    """Place legend items on one centered row, or two rows when one would clip.

    A single row is preferred. The gap shrinks only when neither one nor two
    rows fit. A label wider than the canvas itself stays at the left margin.
    """
    widths = [swatch + text_gap + _text_width(font, label) for label in labels]
    usable = max(1, canvas_width - 2 * margin)

    def span_width(start: int, stop: int, gap: int) -> int:
        count = stop - start
        if count <= 0:
            return 0
        return sum(widths[start:stop]) + gap * (count - 1)

    def fitting_spans(gap: int) -> list[tuple[int, int]] | None:
        if span_width(0, len(labels), gap) <= usable:
            return [(0, len(labels))]
        for index in range(1, len(labels)):
            if (span_width(0, index, gap) <= usable and
                    span_width(index, len(labels), gap) <= usable):
                return [(0, index), (index, len(labels))]
        return None

    if not labels:
        return []
    spans = None
    gap = item_gap
    for gap in (item_gap, 32, 16, 8):
        spans = fitting_spans(gap)
        if spans is not None:
            break
    if spans is None:
        gap = 8
        split = (len(labels) + 1) // 2
        spans = [(0, split), (split, len(labels))]
    rows: list[list[tuple[str, int]]] = []
    for start, stop in spans:
        total = span_width(start, stop, gap)
        x = margin if total > usable else max(margin, (canvas_width - total) // 2)
        row: list[tuple[str, int]] = []
        for index in range(start, stop):
            row.append((labels[index], x))
            x += widths[index] + gap
        rows.append(row)
    return rows


def render_failure_panel(cases: Sequence[dict[str, Any]], corpus_dir: Path) -> Image.Image:
    """Render the three failure cases on ruler-free 300-DPI source scans.

    Each scan is scaled to the same panel height so its caption always fits,
    independent of the source sheet's aspect ratio.
    """
    canvas = Image.new("RGB", (4500, 2300), "white")
    draw = ImageDraw.Draw(canvas)
    title_font = _font(60, bold=True)
    panel_font = _font(40, bold=True)
    body_font = _font(31)
    caption_font = _font(27)
    draw.text((75, 34), "F6 failure cases on the 105-sheet subset", fill="#111111", font=title_font)
    panel_width, panel_gap, left_margin = 1400, 50, 75
    caption_top = 1840
    scan_height = caption_top - 290 - 30
    labels: list[str] = []
    for index, case in enumerate(cases):
        truth = case["truth"]
        x = left_margin + index * (panel_width + panel_gap)
        draw.text((x, 130), FAILURE_TITLES[str(case["kind"])], fill="#111111", font=panel_font)
        draw.text((x, 185), str(truth["work_id"]), fill="#111111", font=body_font)
        draw.text((x, 228), f"class {truth['class']}  |  source sheet {int(truth['source_page'])}",
                  fill="#444444", font=body_font)
        source = _render_source(truth, corpus_dir)
        scale = min((panel_width - 30) / source.width, scan_height / source.height)
        displayed = (max(1, round(source.width * scale)), max(1, round(source.height * scale)))
        source = source.resize(displayed, Image.Resampling.LANCZOS)
        origin = (x + (panel_width - displayed[0]) // 2, 290)
        canvas.paste(source, origin)
        draw.rectangle((origin[0], origin[1], origin[0] + displayed[0], origin[1] + displayed[1]),
                       outline="#777777", width=2)
        for target in truth["targets"]:
            _draw_box(draw, target["box"], origin, displayed, COLORS["Ground truth"], 8)
        for label, row in case["rows"]:
            labels.append(label)
            for target in row.get("predictions") or []:
                _draw_box(draw, target["box"], origin, displayed, COLORS[label], 6, (22, 12))
        if case.get("veto_boxes"):
            veto_label = str(case["veto_label"])
            labels.append(veto_label + " (vetoed)")
            for box in case["veto_boxes"]:
                _draw_box(draw, box, origin, displayed, COLORS[veto_label], 6, (10, 8))
        y = caption_top
        for line in case["captions"]:
            draw.text((x, y), str(line), fill="#222222", font=caption_font)
            y += 42
    legend_labels = ["Ground truth"] + sorted(set(labels))
    legend_rows = _legend_rows(legend_labels, caption_font, canvas.width)
    legend_top = 2190 if len(legend_rows) == 1 else 2076
    for row_index, row in enumerate(legend_rows):
        legend_y = legend_top + row_index * 56
        for label, legend_x in row:
            color = COLORS.get(label.replace(" (vetoed)", ""), "#333333")
            _dashed_line(draw, (legend_x, legend_y + 16), (legend_x + 115, legend_y + 16),
                         color, 7, (22, 12))
            draw.text((legend_x + 143, legend_y), label, fill="#111111", font=caption_font)
    return canvas


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=tuple(DEFAULT_OUTPUTS), default="f4_vs_f4b")
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--f4-jsonl", type=Path)
    parser.add_argument("--f4b-jsonl", type=Path)
    parser.add_argument("--f6-jsonl", type=Path)
    parser.add_argument("--f6-gemini-jsonl", type=Path,
                        help="F6 cascade rows built from the Gemini topology (mode f6_failure_cases)")
    parser.add_argument("--f6-f4b-jsonl", type=Path,
                        help="F6 cascade rows built from the F4b topology (mode f6_failure_cases)")
    parser.add_argument("--image-dir", type=Path,
                        help="optional ruler-free 150-DPI PNGs named WORK_p0001.png")
    parser.add_argument("--output-png", type=Path)
    parser.add_argument("--works", nargs="+",
                        help="three ordered work IDs or CLASS=WORK_ID[:PAGE] selectors")
    parser.add_argument("--sheets", nargs="+",
                        help="alias for --works; CLASS=WORK_ID[:PAGE] selectors")
    parser.add_argument("--no-printed-filter", action="store_true",
                        help="disable the printed-sheet preference of the automatic fallback")
    args = parser.parse_args(argv)
    if args.works and args.sheets:
        parser.error("--works and --sheets are mutually exclusive")
    selectors = args.works or args.sheets
    if args.mode == "f4_vs_f4b" and (args.f4_jsonl is None or args.f4b_jsonl is None):
        parser.error("--f4-jsonl and --f4b-jsonl are required with --mode f4_vs_f4b")
    if args.mode == "f4b_vs_f6" and (args.f6_jsonl is None or args.f4b_jsonl is None):
        parser.error("--f4b-jsonl and --f6-jsonl are required with --mode f4b_vs_f6")
    if args.mode == "f6_failure_cases" and (args.f6_gemini_jsonl is None or args.f6_f4b_jsonl is None
                                            or args.f4b_jsonl is None):
        parser.error("--f4b-jsonl, --f6-gemini-jsonl and --f6-f4b-jsonl are required with "
                     "--mode f6_failure_cases")
    ground_truth = read_jsonl(args.ground_truth)
    printed: Callable[[dict[str, Any]], bool] | None = None
    if not args.no_printed_filter:
        printed = lambda row: sheet_is_printed(row, args.corpus_dir)  # noqa: E731

    if args.mode == "f4_vs_f4b":
        examples = select_examples(ground_truth, read_jsonl(args.f4_jsonl),
                                   read_jsonl(args.f4b_jsonl), selectors, printed)
        figure = render_figure(examples, args.corpus_dir, args.mode)
    elif args.mode == "f4b_vs_f6":
        examples = select_f6_examples(ground_truth, read_jsonl(args.f4b_jsonl),
                                      read_jsonl(args.f6_jsonl), selectors, printed)
        figure = render_figure(examples, args.corpus_dir, args.mode)
    elif args.mode == "f6_failure_cases":
        cases = select_failure_cases(ground_truth, read_jsonl(args.f6_gemini_jsonl),
                                     read_jsonl(args.f4b_jsonl), read_jsonl(args.f6_f4b_jsonl),
                                     args.corpus_dir, args.image_dir)
        figure = render_failure_panel(cases, args.corpus_dir)
        for case in cases:
            key = case["metrics"]["key"]
            print(f"F6_FAILURE_CASE {case['kind']} {key[0]} page={key[1]} "
                  f"clipped_dark_pixels={case['metrics']['clipped_dark_pixels']}", flush=True)
    else:
        example = select_gutter_sheet(ground_truth, selectors, printed)
        figure, metrics = gutter_panel(example, args.corpus_dir)
        truth = example["truth"]
        print(f"F6_GUTTER_PROFILE {truth['work_id']} page={int(truth['source_page'])} "
              f"x_F6={metrics['x_f6']:.6f} kind={metrics['kind']} "
              f"ground_truth_x={metrics['ground_truth_x']}", flush=True)
        if args.f6_jsonl is not None:
            recorded = next((row for row in read_jsonl(args.f6_jsonl)
                             if _record_key(row) == _record_key(truth)), None)
            if recorded is None:
                print("F6_AXIS_CHECK recorded=none", flush=True)
            else:
                recorded_x = (recorded.get("split_axes") or {}).get("x")
                delta = ("" if recorded_x is None
                         else f" delta={metrics['x_f6'] - float(recorded_x):+.6f}")
                print(f"F6_AXIS_CHECK recorded={recorded_x}{delta} "
                      f"abstained={recorded.get('abstained')}", flush=True)

    output = args.output_png or DEFAULT_OUTPUTS[args.mode]
    output.parent.mkdir(parents=True, exist_ok=True)
    figure.save(output, format="PNG", dpi=(PANEL_DPI, PANEL_DPI), optimize=True)
    print(f"COMPARISON_FIGURE {args.mode} {output.name} {figure.width}x{figure.height} "
          f"{PANEL_DPI}dpi")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
