#!/usr/bin/env python3
"""Run one F2/F3 layout candidate on a single PDF page.

Heavy ML dependencies are imported lazily inside their candidate functions so
this module and its command-line parser remain usable without a GPU stack.
All output boxes use pixels on a 150-DPI rendering of the requested page.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import io
import json
import math
from pathlib import Path
import tempfile
from typing import Any, Iterator, Sequence

DOCLAYOUT_REPO = "juliozhao/DocLayout-YOLO-DocStructBench"
DOCLAYOUT_FILE = "doclayout_yolo_docstructbench_imgsz1024.pt"
DOCLAYOUT_REVISION = "8c3299a30b8ff29a1503c4431b035b93220f7b11"


def render_page(pdf_path: str | Path, page_number: int) -> Any:
    """Render one 1-based PDF page to an RGB PIL image at 150 DPI."""
    import pymupdf
    from PIL import Image

    document = pymupdf.open(str(pdf_path))
    try:
        if page_number < 1 or page_number > len(document):
            raise ValueError(f"Page {page_number} is outside 1..{len(document)}")
        pixmap = document[page_number - 1].get_pixmap(dpi=150, alpha=False)
        image = Image.open(io.BytesIO(pixmap.tobytes("png"))).convert("RGB")
        image.load()
        return image
    finally:
        document.close()


@contextmanager
def single_page_pdf(pdf_path: str | Path, page_number: int) -> Iterator[Path]:
    """Materialize one 1-based source page as a temporary one-page PDF."""
    import pymupdf

    source = pymupdf.open(str(pdf_path))
    target = None
    try:
        if page_number < 1 or page_number > len(source):
            raise ValueError(f"Page {page_number} is outside 1..{len(source)}")
        with tempfile.TemporaryDirectory(prefix="pod-adapter-") as directory:
            output = Path(directory) / "page.pdf"
            target = pymupdf.open()
            target.insert_pdf(source, from_page=page_number - 1, to_page=page_number - 1)
            target.save(output)
            target.close()
            target = None
            yield output
    finally:
        if target is not None:
            target.close()
        source.close()


def _split_at_gaps(boxes: Sequence[list[float]], axis: int) -> list[list[list[float]]]:
    """Split boxes into spatially separated runs along x=0 or y=1."""
    ordered = sorted(boxes, key=lambda box: (box[axis], box[axis + 2]))
    groups: list[list[list[float]]] = [[ordered[0]]]
    end = ordered[0][axis + 2]
    for box in ordered[1:]:
        if box[axis] > end:
            groups.append([box])
        else:
            groups[-1].append(box)
        end = max(end, box[axis + 2])
    return groups


def _reading_order(boxes: Sequence[list[float]], axis: int = 0) -> list[list[float]]:
    """Recursive XY-cut: rows spanning columns precede column-local reading."""
    if len(boxes) <= 1:
        return list(boxes)
    groups = _split_at_gaps(boxes, axis)
    if len(groups) > 1:
        return [box for group in groups for box in _reading_order(group, 1 - axis)]
    if axis == 0:
        return _reading_order(boxes, 1)
    return sorted(boxes, key=lambda box: (box[1], box[0]))


def prediction_document(size: tuple[int, int], boxes: Sequence[Sequence[float]]) -> dict[str, Any]:
    """Build the runner JSON schema with validated boxes in reading order."""
    width, height = size
    if width <= 0 or height <= 0:
        raise ValueError("Rendered image dimensions must be positive")
    cleaned = []
    for raw_box in boxes:
        if len(raw_box) != 4:
            raise ValueError("A layout box requires four coordinates")
        box = [float(value) for value in raw_box]
        if not all(math.isfinite(value) for value in box):
            raise ValueError("Layout box coordinates must be finite")
        if box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError("Layout box coordinates must be ordered x0<x1 and y0<y1")
        cleaned.append(box)
    if not cleaned:
        raise ValueError("Candidate returned no layout boxes")
    return {"width": width, "height": height,
            "pages": [{"target_page": index, "box": box}
                      for index, box in enumerate(_reading_order(cleaned), 1)]}


def predict_doclayout_yolo(image: Any) -> list[list[float]]:
    """Detect layout boxes with the immutable DocLayout-YOLO checkpoint."""
    from doclayout_yolo import YOLOv10
    from huggingface_hub import hf_hub_download

    checkpoint = hf_hub_download(repo_id=DOCLAYOUT_REPO, filename=DOCLAYOUT_FILE,
                                 revision=DOCLAYOUT_REVISION)
    model = YOLOv10(checkpoint)
    results = model.predict(image, imgsz=1024, conf=0.25, verbose=False)
    if not results:
        return []
    return [[float(value) for value in box] for box in results[0].boxes.xyxy.tolist()]


def predict_docling(pdf_path: str | Path, page_number: int, image: Any) -> list[list[float]]:
    """Convert Docling provenance boxes from PDF points to rendered pixels."""
    from docling.document_converter import DocumentConverter

    with single_page_pdf(pdf_path, page_number) as page_pdf:
        conversion = DocumentConverter().convert(str(page_pdf))
    document = conversion.document
    boxes = []
    for item, _level in document.iterate_items():
        for provenance in getattr(item, "prov", None) or []:
            if int(provenance.page_no) != 1:
                continue
            bbox = provenance.bbox
            page_size = document.pages[int(provenance.page_no)].size
            scale_x = image.size[0] / float(page_size.width)
            scale_y = image.size[1] / float(page_size.height)
            origin = str(getattr(bbox, "coord_origin", "BOTTOMLEFT")).upper()
            if "BOTTOMLEFT" in origin:
                top, bottom = float(page_size.height) - float(bbox.t), float(page_size.height) - float(bbox.b)
            elif "TOPLEFT" in origin:
                top, bottom = float(bbox.t), float(bbox.b)
            else:
                raise ValueError(f"Unsupported Docling coordinate origin: {origin}")
            boxes.append([float(bbox.l) * scale_x, top * scale_y,
                          float(bbox.r) * scale_x, bottom * scale_y])
    return boxes


def predict_marker_surya(image: Any) -> list[list[float]]:
    """Detect layout boxes with Surya's LayoutPredictor."""
    from surya.layout import LayoutPredictor

    predictions = LayoutPredictor()([image])
    if not predictions:
        return []
    return [[float(value) for value in item.bbox] for item in predictions[0].bboxes]


def _entry_box(value: Any) -> list[float] | None:
    for name in ("block_bbox", "coordinate", "bbox", "box"):
        candidate = value.get(name) if isinstance(value, dict) else getattr(value, name, None)
        if candidate is not None:
            if len(candidate) != 4:
                raise ValueError(f"PaddleOCR {name} must contain four coordinates")
            return [float(number) for number in candidate]
    return None


def _layout_result_boxes(value: Any) -> list[list[float]]:
    entries = value.get("boxes", []) if isinstance(value, dict) else getattr(value, "boxes", value)
    boxes = []
    for entry in entries or []:
        box = _entry_box(entry)
        if box is not None:
            boxes.append(box)
    return boxes


def _paddle_layout_boxes(value: Any) -> list[list[float]]:
    """Extract only layout/block boxes; never substitute OCR text polygons."""
    if hasattr(value, "json"):
        return _paddle_layout_boxes(value.json)
    if isinstance(value, dict):
        direct = _entry_box(value)
        if direct is not None:
            return [direct]
        if "layout_det_res" in value:
            return _layout_result_boxes(value["layout_det_res"])
        if "parsing_res_list" in value:
            return [box for entry in value["parsing_res_list"] or []
                    if (box := _entry_box(entry)) is not None]
        for key in ("res", "result"):
            if key in value:
                boxes = _paddle_layout_boxes(value[key])
                if boxes:
                    return boxes
        return []
    if isinstance(value, (list, tuple)):
        return [box for entry in value for box in _paddle_layout_boxes(entry)]
    return []


def predict_paddleocr_vl(image: Any) -> list[list[float]]:
    """Run PaddleOCR-VL when its installed result exposes layout boxes."""
    from paddleocr import PaddleOCRVL

    results = PaddleOCRVL().predict(image)
    boxes = _paddle_layout_boxes(results)
    if not boxes:
        raise RuntimeError("Installed PaddleOCR-VL result exposes no layout boxes")
    return boxes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True,
                        choices=("doclayout-yolo", "docling", "marker-surya", "paddleocr-vl"))
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--page", type=int, required=True, help="1-based source PDF page")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    image = render_page(args.pdf, args.page)
    if args.candidate == "doclayout-yolo":
        boxes = predict_doclayout_yolo(image)
    elif args.candidate == "docling":
        boxes = predict_docling(args.pdf, args.page, image)
    elif args.candidate == "marker-surya":
        boxes = predict_marker_surya(image)
    else:
        boxes = predict_paddleocr_vl(image)
    document = prediction_document(image.size, boxes)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print("ADAPTER " + json.dumps({"candidate": args.candidate, "page": args.page,
                                  "targets": len(document["pages"])}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
