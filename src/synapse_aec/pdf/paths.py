"""Follow only explicitly scoped cross-sheet references, with page evidence."""

from math import isfinite

from ..adapters.csv_input import InputError
from ..models import Model
from ..registry import sheet_key
from .geometry import unproject
from .head_review import fields_ok, load_json
from .models import Callout, Extraction, Span
from .reading import AXES


class View(Model):
    page: int
    detail: str
    box: list[float]


class Views(Model):
    sha256: str
    views: list[View]


def valid(b):
    return (
        len(b) == 4 and all(isfinite(v) for v in b) and 0 <= b[0] < b[2] <= 1 and 0 <= b[1] < b[3] <= 1
    )


def inside(small, big):
    return (
        valid(small)
        and big[0] <= small[0]
        and big[1] <= small[1]
        and small[2] <= big[2]
        and small[3] <= big[3]
    )


def intersect(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def follow(doc, reference, views=None):
    pages = {p.page_number: p for p in doc.pages}
    refs = {r.reference_id: r for r in doc.references}
    if len(pages) != len(doc.pages) or len(refs) != len(doc.references) or reference not in refs:
        raise InputError("Duplicate evidence IDs or unknown starting reference.")
    if views and views.sha256 != doc.sha256:
        raise InputError("View map belongs to another PDF.")
    scopes = {}
    for v in views.views if views else ():
        if v.page not in pages or not valid(v.box):
            raise InputError("Invalid displayed view bounds or page.")
        page = pages[v.page]
        key = (v.page, sheet_key(v.detail))
        contained = [d for d in page.details if intersect(d.location.view_bbox, v.box)]
        if (
            key in scopes
            or len(contained) != 1
            or sheet_key(contained[0].detail_id) != key[1]
            or not inside(contained[0].location.view_bbox, v.box)
            or any(n == v.page and intersect(v.box, b) for (n, _), b in scopes.items())
        ):
            raise InputError("Every disjoint view must contain its unique detail heading.")
        scopes[key] = v.box

    edges = []
    queue = [(refs[reference], None, ())]
    seen = set()
    while queue:
        if len(edges) >= 2000:
            raise InputError("Path exceeds 2000 edges.")
        ref, parent, history = queue.pop()
        n = ref.location.page_number
        token = sheet_key(ref.target_detail)
        edge = dict(
            id=ref.reference_id,
            parent=parent,
            source=ref.source_sheet,
            page=n,
            source_box=ref.location.view_bbox,
            sheet=ref.target_sheet,
            detail=ref.target_detail,
        )
        edges.append(edge)
        if (
            n not in pages
            or not pages[n].sheet_id
            or not valid(ref.location.view_bbox)
            or sheet_key(pages[n].sheet_id) != sheet_key(ref.source_sheet)
        ):
            edge["state"] = "source_unresolved"
            continue
        destinations = [
            p for p in doc.pages if p.sheet_id and sheet_key(p.sheet_id) == sheet_key(ref.target_sheet)
        ]
        if len(destinations) != 1:
            edge["state"] = "ambiguous_sheet" if destinations else "sheet_unresolved"
            continue
        target = destinations[0]
        edge["target_page"] = target.page_number
        details = [
            d for d in target.details if sheet_key(d.detail_id) == token and token not in ("", "?")
        ]
        if len(details) != 1:
            edge["state"] = "ambiguous_detail" if details else "detail_unresolved"
            continue
        d = details[0]
        if d.location.page_number != target.page_number or not valid(d.location.view_bbox):
            edge["state"] = "invalid_heading"
            continue
        edge.update(title=d.title, target_box=d.location.view_bbox)
        key = (target.page_number, token)
        if key in history:
            edge["state"] = "cycle"
        elif key in seen:
            edge["state"] = "previously_visited"
        elif key not in scopes:
            edge["state"] = "matched_no_scope"
        else:
            seen.add(key)
            scope = scopes[key]
            children = [
                r
                for r in doc.references
                if r.location.page_number == key[0] and inside(r.location.view_bbox, scope)
            ]
            edge.update(state="expanded" if children else "no_scoped_reference", scope=scope)
            queue.extend((r, ref.reference_id, history + (key,)) for r in reversed(children))
    return dict(
        schema="reference-path-1",
        sha256=doc.sha256,
        review_only=True,
        edges=edges,
        unidentified_pages=[n for n, p in pages.items() if not p.sheet_id],
    )


def reviewed_start(doc, reference, labels):
    """Use one explicitly confirmed arm as a provisional entry point."""
    import json

    key, _, direction = reference.partition(".")
    if direction not in AXES:
        raise InputError("Use a confirmed candidate and direction such as V001.up.")
    with labels.open("rb") as stream:
        data = stream.read(2_000_001)
    if len(data) > 2_000_000:
        raise InputError("Provide one page of reviewed labels.")
    rows = [json.loads(line) for line in data.splitlines()]
    if not all(isinstance(r, dict) and r.get("source") == doc.sha256 for r in rows):
        raise InputError("Labels belong to a different document.")
    selected = [r for r in rows if r.get("id") == key]
    if len(selected) != 1:
        raise InputError("Expected one matching label.")
    row = selected[0]
    fields = row.get("fields")
    if row.get("decision") != "confirm" or not fields_ok(fields) or not fields[direction]:
        raise InputError("A confirmed direction is required.")
    box = row.get("view_bbox")
    n = row.get("page")
    if (
        type(n) is not int
        or not isinstance(box, list)
        or not all(type(x) in (float, int) for x in box)
        or not valid(box)
    ):
        raise InputError("Invalid label location.")
    page = next((p for p in doc.pages if p.page_number == n), None)
    if page is None:
        raise InputError("Review page not found.")
    value = fields[direction] + "/" + fields["sheet"]
    location = Span(
        page_number=n, text=value, view_bbox=box, bbox=unproject(box, page.cropbox, page.rotation)
    )
    ref = Callout(
        reference_id=reference,
        source_sheet=page.sheet_id or "",
        target_sheet=fields["sheet"],
        target_detail=fields[direction],
        raw_callout=value,
        location=location,
    )
    return doc.model_copy(update={"references": doc.references + [ref]})


def command(extraction, reference, views, labels=None):
    import json

    from ..reports import _escape

    try:
        doc = Extraction.model_validate_json(extraction.read_bytes())
        if labels:
            doc = reviewed_start(doc, reference, labels)
        view_map = Views.model_validate(load_json(views)) if views else None
    except InputError:
        raise
    except (ValueError, RecursionError) as exc:
        raise InputError("Invalid extraction or view map.") from exc
    result = follow(doc, reference, view_map)
    result["origin"] = "reviewed_arm" if labels else "extraction"
    lines = [
        "# Cross-sheet evidence",
        "",
        "Review only. Unscoped target views stop traversal.",
        "",
        "| From | Callout | Target | Page | State | Parent |",
        "|---|---|---|---|---|---|",
    ]
    for e in result["edges"]:
        row = (
            e["source"],
            e["id"],
            e["detail"] + "/" + e["sheet"],
            e.get("target_page", "?"),
            e["state"],
            e["parent"] or "-",
        )
        lines.append("| " + " | ".join(_escape(str(x)) for x in row) + " |")
    return {"path.json": json.dumps(result, indent=2) + "\n", "path.md": "\n".join(lines) + "\n"}
