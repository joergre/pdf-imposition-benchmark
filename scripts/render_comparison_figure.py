#!/usr/bin/env python3
"""Render a publication-ready F4/F4b source-sheet comparison without rulers."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Sequence

import fitz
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
}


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


def _requested_groups(works: Sequence[str] | None) -> dict[str, str]:
    requested_groups: dict[str, str] = {}
    ordered_works: list[str] = []
    for value in works or []:
        for item in value.split(","):
            item = item.strip()
            if not item:
                continue
            if "=" in item:
                class_name, work_id = item.split("=", 1)
                group = _class_group(class_name)
                if group is None:
                    raise ValueError(f"Unknown class in --works: {class_name}")
                requested_groups[group] = work_id
            else:
                ordered_works.append(item)
    if ordered_works:
        if requested_groups or len(ordered_works) != len(CLASS_ORDER):
            raise ValueError("--works takes either three ordered work IDs or CLASS=WORK_ID entries")
        requested_groups = dict(zip(CLASS_ORDER, ordered_works))
    return requested_groups


def select_examples(ground_truth: Sequence[dict[str, Any]], f4_rows: Sequence[dict[str, Any]],
                    f4b_rows: Sequence[dict[str, Any]], works: Sequence[str] | None = None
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
        if group in requested_groups:
            candidates = [row for row in candidates if str(row["work_id"]) == requested_groups[group]]
        if not candidates:
            raise ValueError(f"No jointly predicted source sheet available for {group}")
        truth = sorted(candidates, key=lambda row: (str(row["work_id"]), int(row["source_page"])))[0]
        key = _record_key(truth)
        selected.append({"group": group, "truth": truth, "f4": f4_by_key[key], "f4b": f4b_by_key[key]})
    return selected


def select_f6_examples(ground_truth: Sequence[dict[str, Any]], f4b_rows: Sequence[dict[str, Any]],
                       f6_rows: Sequence[dict[str, Any]], works: Sequence[str] | None = None
                       ) -> list[dict[str, Any]]:
    """Pick the three pinned F4b/F6 examples, one per topology group."""
    f4b_by_key = {_record_key(row): row for row in f4b_rows}
    f6_by_key = {_record_key(row): row for row in f6_rows}
    requested_groups = dict(DEFAULT_F6_WORKS)
    requested_groups.update(_requested_groups(works))
    selected = []
    for group in CLASS_ORDER:
        candidates = [row for row in ground_truth
                      if _class_group(str(row["class"])) == group and
                      _record_key(row) in f4b_by_key and _record_key(row) in f6_by_key and
                      str(row["work_id"]) == requested_groups[group]]
        if not candidates:
            raise ValueError(f"No jointly predicted source sheet available for {group} "
                             f"and work {requested_groups[group]}")
        truth = sorted(candidates, key=lambda row: (str(row["work_id"]), int(row["source_page"])))[0]
        key = _record_key(truth)
        selected.append({"group": group, "truth": truth, "f4b": f4b_by_key[key], "f6": f6_by_key[key]})
    return selected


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


def render_figure(examples: Sequence[dict[str, Any]], corpus_dir: Path,
                  mode: str = "f4_vs_f4b") -> Image.Image:
    if mode not in DEFAULT_OUTPUTS:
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=tuple(DEFAULT_OUTPUTS), default="f4_vs_f4b")
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--f4-jsonl", type=Path)
    parser.add_argument("--f4b-jsonl", type=Path, required=True)
    parser.add_argument("--f6-jsonl", type=Path)
    parser.add_argument("--output-png", type=Path)
    parser.add_argument("--works", nargs="+", help="three ordered work IDs or CLASS=WORK_ID selectors")
    args = parser.parse_args(argv)
    if args.mode == "f4_vs_f4b" and args.f4_jsonl is None:
        parser.error("--f4-jsonl is required with --mode f4_vs_f4b")
    if args.mode == "f4b_vs_f6" and args.f6_jsonl is None:
        parser.error("--f6-jsonl is required with --mode f4b_vs_f6")
    ground_truth = read_jsonl(args.ground_truth)
    if args.mode == "f4_vs_f4b":
        examples = select_examples(ground_truth, read_jsonl(args.f4_jsonl),
                                   read_jsonl(args.f4b_jsonl), args.works)
    else:
        examples = select_f6_examples(ground_truth, read_jsonl(args.f4b_jsonl),
                                      read_jsonl(args.f6_jsonl), args.works)
    figure = render_figure(examples, args.corpus_dir, args.mode)
    output = args.output_png or DEFAULT_OUTPUTS[args.mode]
    output.parent.mkdir(parents=True, exist_ok=True)
    figure.save(output, format="PNG", dpi=(300, 300), optimize=True)
    print(f"COMPARISON_FIGURE {args.mode} {output.name} 4500x2200 300dpi")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
