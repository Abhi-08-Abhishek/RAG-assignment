"""Standalone PDF parser. This process never imports the application or its secrets."""
import base64
import json
import os
import sys
from io import BytesIO
from pathlib import Path

import pymupdf

MAX_BYTES = 10 * 1024 * 1024


class InvalidPDF(Exception):
    pass


def render(page, clip=None):
    bounds = page.rect if clip is None else page.rect & clip
    if bounds.is_empty or bounds.is_infinite:
        raise InvalidPDF
    scale = min(2, 1500 / max(bounds.width, bounds.height, 1))
    return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=bounds, alpha=False, annots=False).tobytes("png")


def structured(data, counts, assets):
    from docling.datamodel.base_models import InputFormat, DocumentStream
    from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions, TableStructureOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling_core.types.doc import PictureItem, TableItem, TextItem

    options = PdfPipelineOptions(
        artifacts_path=Path(os.environ["PARSER_ARTIFACTS"]),
        do_ocr=True, ocr_options=RapidOcrOptions(backend="onnxruntime", lang=["en"]),
        do_table_structure=True, table_structure_options=TableStructureOptions(),
        enable_remote_services=False, allow_external_plugins=False,
    )
    converter = DocumentConverter(allowed_formats=[InputFormat.PDF],
                                  format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
    result = converter.convert(DocumentStream(name="document.pdf", stream=BytesIO(data)),
                               max_num_pages=80, max_file_size=MAX_BYTES)
    doc = result.document
    if result.status.value != "success" or len(doc.pages) != len(counts):
        raise InvalidPDF
    rows = []
    section = ""
    for item, _ in doc.iterate_items():
        if not item.prov:
            continue
        prov = item.prov[0]
        page = prov.page_no
        box = prov.bbox.to_top_left_origin(page_height=doc.pages[page].size.height)
        rect = [round(v, 2) for v in (box.l, box.t, box.r, box.b)]
        meta = {"box": rect, "section": section, "label": item.label.value, "source": item.self_ref}
        kind = "text" if counts[page] else "ocr"
        if isinstance(item, TableItem):
            grid = item.data.grid
            if not grid or len(grid) > 1000 or len(grid[0]) > 100:
                raise InvalidPDF
            headers = [cell.text.strip() for cell in grid[0]]
            has_header = any(c.column_header for c in grid[0])
            for number, cells in enumerate(grid):
                if has_header and number == 0:
                    continue
                values = [cell.text.strip() for cell in cells]
                line = " | ".join(f"{h} = {v}" if has_header and h else v for h, v in zip(headers, values))
                if not line.strip(" |"):
                    continue
                # Some tables have no header flags. Preserve the first row as context, without
                # asserting that a data row is a confirmed heading.
                if not has_header and number > 0:
                    line = "First row — " + " | ".join(headers) + "\n" + line
                rows.append([page, "table", line, {**meta, "row": number+1, "cells": values,
                                                   "headers": headers if has_header else [],
                                                   "first_row": headers if not has_header else []}])
        elif isinstance(item, PictureItem):
            caption = item.caption_text(doc).strip()
            if caption and not item.captions:
                rows.append([page, "caption", caption, meta])
            assets.setdefault(page, []).append(rect)
        elif isinstance(item, TextItem):
            body = item.text.strip()
            if item.label.value in ("page_header", "page_footer") or not body:
                continue
            if item.label.value in ("section_header", "title"):
                section = body[:200]
                meta["section"] = section
            rows.append([page, "caption" if item.label.value == "caption" else kind, body, meta])
    return rows


def parse(data, method):
    if not data.startswith(b"%PDF-") or len(data) > MAX_BYTES:
        raise InvalidPDF
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        if pdf.needs_pass or not 1 <= len(pdf) <= 80:
            raise InvalidPDF
        if method.isdecimal():
            number = int(method)
            if not 1 <= number <= len(pdf):
                raise InvalidPDF
            return render(pdf[number-1])
        rows, counts, figures, images, seen = [], {}, {}, {}, set()
        size = 0

        def attach(name, image):
            nonlocal size
            size += len(image)
            if size > 32 * 1024 * 1024 or len(images) >= 80:
                raise InvalidPDF
            images[name] = base64.b64encode(image).decode("ascii")

        for n, page in enumerate(pdf, 1):
            if max(page.rect.width, page.rect.height) > 14400 or min(page.rect.width, page.rect.height) < 1:
                raise InvalidPDF
            blocks = page.get_text("blocks")
            counts[n] = sum(len(b[4]) for b in blocks)
            if counts[n] > 18000:
                raise InvalidPDF
            # Preserve PDF block order. Sorting by height interleaves columns.
            for left, top, right, bottom, body, *_ in blocks:
                if top > page.rect.height * .9 and body.strip().split("-")[-1] == str(n):
                    continue
                if body.strip():
                    rows.append([n, "text", " ".join(body.split()), {"box": [left,top,right,bottom]}])
            for ref, _, width, height, *_ in page.get_images():
                if ref in seen or min(width, height) < 64:
                    continue
                if width * height > 12000000 or len(seen) >= 80:
                    raise InvalidPDF
                seen.add(ref)
                image = pdf.extract_image(ref)
                if image and image["ext"] in {"png", "jpeg", "jpg"}:
                    attach(f"{n}-{ref}." + image["ext"], image["image"])
        if method == "docling":
            rows = structured(data, counts, figures)
            for n, page in enumerate(pdf, 1):
                boxes = figures.get(n, [])
                if not boxes and len(page.get_cdrawings()) >= 8:
                    boxes = [list(page.rect)]
                for i, box in enumerate(boxes):
                    clip = pymupdf.Rect(box) & page.rect
                    if min(clip.width, clip.height) >= 24:
                        attach(f"{n}-figure-{i}.png", render(page, clip))
        if not rows and not images:
            raise InvalidPDF
        if method == "docling":
            for row in rows:
                row[3]["parser"] = "docling"
        return json.dumps({"pages": len(pdf), "rows": rows, "images": images}, allow_nan=False).encode()


if __name__ == "__main__":
    try:
        content = parse(sys.stdin.buffer.read(MAX_BYTES + 1), sys.argv[1])
    except (InvalidPDF, pymupdf.FileDataError):
        sys.exit(2)
    sys.stdout.buffer.write(content)
