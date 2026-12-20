"""Keep native annotation geometry separate from the affected design region."""
import math

from .geometry import bounds, project, rect
from .models import Mark


def _points(values):
    result = list(map(float, values))
    if len(result) % 2 or not all(math.isfinite(v) for v in result):
        raise ValueError("bad coordinates")
    return result


def annotations(page, number, crop, rotation, warnings):
    marks = []
    try:
        items = list(page.get("/Annots", []).get_object() if "/Annots" in page else [])
    except Exception:
        warnings.append("ANNOTATIONS_UNREADABLE")
        return marks
    for ordinal, obj in enumerate(items, 1):
        try:
            data = obj.get_object()
            kind = str(data.get("/Subtype", "/Unknown")).removeprefix("/")
            def read(key, parser, default):
                if key not in data:
                    return default
                try:
                    return parser(data[key])
                except Exception:
                    warnings.append(f"ANNOTATION_{ordinal}_BAD_{key[1:].upper()}")
                    return default

            box = read("/Rect", rect, None)
            line = read("/CL", _points, [])
            quads = read("/QuadPoints", _points, [])
            ink = read("/InkList", lambda strokes: [_points(s) for s in strokes], [])
            target = None
            if kind == "Highlight" and quads and len(quads) % 8 == 0:
                target = bounds(list(zip(quads[::2], quads[1::2])))
            marks.append(Mark(
                page_number=number, ordinal=ordinal, subtype=kind,
                contents=read("/Contents", str, ""),
                review_candidate=kind in {"Text", "FreeText", "Highlight", "Ink"} and "/IRT" not in data,
                bbox=box, view_bbox=project(box, crop, rotation) if box else None,
                target_bbox=target, quad_points=quads, callout_line=line, ink_paths=ink,
                leader_tip=line[:2] if kind == "FreeText" and len(line) in (4, 6) else None))
        except Exception:
            warnings.append(f"ANNOTATION_{ordinal}_UNREADABLE")
    return marks
