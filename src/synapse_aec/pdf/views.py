"""Propose closed view frames for human approval. No proximity-only joins."""

import json
from base64 import b64encode
from hashlib import sha256
from importlib.resources import files
from ..adapters.csv_input import InputError
from ..registry import sheet_key
from .models import Extraction
from .locator import dependencies
from .symbols import pixels
from .paths import inside, intersect, valid


def rectangles(ink):
    cv, np = dependencies()
    h, w = ink.shape
    edges = (ink >= 45).astype("uint8")
    horizontal = cv.morphologyEx(
        edges, cv.MORPH_OPEN, np.ones((1, max(18, w // 20)), "uint8")
    )
    vertical = cv.morphologyEx(
        edges, cv.MORPH_OPEN, np.ones((max(18, h // 20), 1), "uint8")
    )
    frame = cv.morphologyEx(
        horizontal | vertical, cv.MORPH_CLOSE, np.ones((5, 5), "uint8")
    )
    contours, _ = cv.findContours(frame, cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)
    for c in contours:
        x, y, a, b = cv.boundingRect(c)
        if (
            a < 0.10 * w
            or b < 0.08 * h
            or a * b > 0.78 * w * h
            or cv.contourArea(c) < 0.965 * a * b
        ):
            continue
        # Use the inside of a border to avoid attaching marks in the adjoining cell.
        yield [(x + 1) / w, (y + 1) / h, (x + a - 1) / w, (y + b - 1) / h]


def propose(page, ink):
    boxes = list(rectangles(ink))
    rows = []
    skipped = []
    for d in page.details:
        same = [
            v for v in page.details if sheet_key(v.detail_id) == sheet_key(d.detail_id)
        ]
        item = dict(page=page.page_number, detail=d.detail_id)
        if (
            len(same) != 1
            or not valid(d.location.view_bbox)
            or d.location.page_number != page.page_number
        ):
            skipped.append(dict(**item, reason="ambiguous_heading"))
            continue
        matches = [
            b
            for b in boxes
            if inside(d.location.view_bbox, b)
            and sum(intersect(t.location.view_bbox, b) for t in page.details) == 1
        ]
        if not matches:
            skipped.append(dict(**item, reason="no_unique_frame"))
            continue
        box = min(matches, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
        rows.append(dict(**item, box=box))
    keep = []
    for r in rows:
        if any(q is not r and intersect(r["box"], q["box"]) for q in rows):
            skipped.append(dict(page=r["page"], detail=r["detail"], reason="overlap"))
        else:
            keep.append(r)
    return keep, skipped


def suggest_views(pdf, extraction, pages):
    cv, _ = dependencies()
    try:
        import pypdfium2 as pf
    except ImportError as exc:
        raise InputError("Install the locate extra.") from exc
    if pdf.stat().st_size > 180_000_000 or extraction.stat().st_size > 160_000_000:
        raise InputError("Input too large.")
    try:
        doc = Extraction.model_validate_json(extraction.read_bytes())
    except ValueError as exc:
        raise InputError("Invalid extraction.") from exc
    data = pdf.read_bytes()
    if sha256(data).hexdigest() != doc.sha256:
        raise InputError("Different source PDF.")
    index = {p.page_number: p for p in doc.pages}
    if len(index) != len(doc.pages):
        raise InputError("Duplicate page number.")
    selected = sorted(set(pages or [n for n, p in index.items() if p.details]))
    if (
        not selected
        or len(selected) > 25
        or any(n not in index or n < 1 for n in selected)
    ):
        raise InputError("Select one to 25 detail pages using --page.")
    payload = dict(sha256=doc.sha256, views=[], skipped=[], pages=selected)
    images = {}
    try:
        source = pf.PdfDocument(data)
        try:
            if set(index) != set(range(1, len(source) + 1)):
                raise InputError("Page count mismatch.")
            for n in selected:
                pg = source[n - 1]
                try:
                    im = pixels(pg)
                finally:
                    pg.close()
                rows, failed = propose(index[n], im)
                payload["views"].extend(rows)
                payload["skipped"].extend(failed)
                h, w = im.shape
                scale = min(1, 1450 / max(w, h))
                small = cv.resize(
                    255 - im, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA
                )
                images[n] = b64encode(cv.imencode(".png", small)[1]).decode("ascii")
        finally:
            source.close()
    except (ValueError, RuntimeError, pf.PdfiumError, cv.error) as exc:
        if isinstance(exc, InputError):
            raise
        raise InputError("View segmentation failed.") from exc
    viewer = files(__package__).joinpath("views.html").read_text(encoding="utf8")
    data = json.dumps(dict(**payload, images=images), allow_nan=False).replace(
        "<", "\\u003c"
    )
    return {
        "proposals.json": json.dumps(payload, indent=2) + "\n",
        "views.html": viewer.replace("__PAYLOAD__", data),
    }
