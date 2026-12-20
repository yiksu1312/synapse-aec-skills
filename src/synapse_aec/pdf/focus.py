"""Prioritize auditable elevation suggestions while retaining every region."""

import json
from hashlib import sha256
from importlib.resources import files

from ..adapters.csv_input import InputError
from . import glyphs
from .flex import circle_center, pointer
from .head_review import fields_ok
from .reading import AXES, refine
from .regions import scan


def rectangle(ink, x, y, r, baseline, scores):
    """Read the original frame when contrast pulls the fitted rails off center."""
    u, v, s = circle_center(ink, *refine(ink, x, y, r, "rectangle"), "rectangle")
    fallback = (
        not baseline["sheet"] or max(abs(u - x), abs(v - y), abs(r - s)) > 0.17 * r
    )
    result = baseline.copy()
    conf = scores.copy()
    if fallback:
        u, v, s = x, y, r
    votes = {k: {} for k in result}
    for cut in (105, 195, 225, 245):
        l, t = max(0, round(u - 0.96 * s)), max(0, round(v - 0.45 * s))
        patch = ink[t : round(v + 0.45 * s), l : round(u + 0.96 * s)]
        parts = glyphs.segments(ink, u, v, s, cut)
        if not patch.size:
            continue
        readings = {
            "sheet": glyphs.center(glyphs.segments(patch, u - l, v - t, s, cut))
        }
        for k, (dx, dy) in AXES.items():
            # Admit both digits on a horizontal tab. Keep prefixes within the tab.
            nearby = []
            for a, b, w, h, p in parts:
                if abs(a * dx + b * dy) > 1.94:
                    continue
                if dx and abs(a) > 1.79 and p.argmax() < 10:
                    a *= 0.925
                nearby.append((a, b, w, h, p))
            readings[k] = glyphs.digit(nearby, dx, dy, True)
        for k, (value, prob) in readings.items():
            if value and prob > 0.1:
                votes[k][value] = votes[k].get(value, 0) + float(prob)
    for key, counts in votes.items():
        if not counts:
            continue
        best = max(counts, key=counts.get)
        if counts[best] >= 1.7 and (
            fallback
            or key != "sheet"
            and (
                not result[key]
                or result[key].endswith(best)
                or best.endswith(result[key])
            )
        ):
            result[key] = best
            conf[key] = round(counts[best] / 4, 5)
    return result, conf


def recheck(page, x, y, r, kind, baseline):
    if kind != "rectangle":
        return baseline
    w, h = page.get_size()
    a = max(0, int(x - 3.6 * r))
    b = max(0, int(y - 3.6 * r))
    c = min(w, int(x + 3.6 * r + 1))
    d = min(h, int(y + 3.6 * r + 1))
    bmp = page.render(
        scale=6,
        grayscale=True,
        crop=(a, h - d, w - c, b),
        draw_annots=False,
        may_draw_forms=False,
    )
    try:
        im = 255 - bmp.to_numpy().reshape(bmp.height, bmp.width)
    finally:
        bmp.close()
    return rectangle(im, (x - a) * 6 - 0.5, (y - b) * 6 - 0.5, r * 6, *baseline)


def prioritize(report, ink, page):
    w, h = report["display_points"]
    hh, ww = ink.shape
    for q in report["heads"]:
        l, t, r, b = q["view_bbox"]
        x, y, s = (l + r) * ww / 2 - 0.5, (t + b) * hh / 2 - 0.5, (r - l) * ww / 2
        if q["shape"] == "circle":
            a, c, d = circle_center(ink, x, y, s)
            if abs(a - x) + abs(c - y) < 0.5 * s and 0.76 * s < d < 1.24 * s:
                x, y, s = a, c, d
        q["raw_bbox"] = q["view_bbox"]
        q["view_bbox"] = [
            max(0, (x + 0.5 - s) / ww),
            max(0, (y + 0.5 - s) / hh),
            min(1, (x + 0.5 + s) / ww),
            min(1, (y + 0.5 + s) / hh),
        ]
        q["original"] = q["suggestion"]
        q["suggestion"], q["field_scores"] = recheck(
            page,
            (l + r) * w / 2,
            (t + b) * h / 2,
            (r - l) * w / 2,
            q["shape"],
            (q["suggestion"], q["field_scores"]),
        )
        q["min_score"] = min(
            (q["field_scores"][k] for k, tok in q["suggestion"].items() if tok),
            default=0.0,
        )
        reasons = []
        if not fields_ok(q["suggestion"]):
            reasons.append("incomplete")
        if q["field_scores"]["sheet"] < 0.80:
            reasons.append("weak_sheet")
        if not pointer(ink, x, y, s, q["shape"]):
            reasons.append("pointer_unverified")
        q["reasons"] = reasons
        q["priority"] = not reasons
        q["filter_pass"] = not reasons
    report.update(
        schema_version="head-locations-4",
        focus=True,
        priority_count=sum(q["priority"] for q in report["heads"]),
        policy_sha256=sha256(
            files(__package__).joinpath("focus.py").read_bytes()
        ).hexdigest(),
    )
    return report


def focused(pdf, n, region=None):
    import pypdfium2 as pf

    report, im = scan(pdf, n, region, adaptive=True)
    data = pdf.read_bytes()
    if sha256(data).hexdigest() != report["sha256"]:
        raise InputError("PDF changed during review.")
    doc = pf.PdfDocument(data)
    try:
        page = doc[n - 1]
        try:
            return prioritize(report, im, page), im
        finally:
            page.close()
    finally:
        doc.close()


def export(pdf, data):
    marks = data.pop("marks", {})
    edits = data.pop("edits", {})
    if (
        not isinstance(marks, dict)
        or not isinstance(edits, dict)
        or not isinstance(data.get("region_points"), list)
    ):
        raise InputError("Invalid review.")
    source, _ = focused(pdf, data.get("page"), data["region_points"])
    valid = {q["id"] for q in source["heads"]}
    if source != data or (set(marks) | set(edits)) - valid:
        raise InputError("Review differs from original.")
    out = []
    for q in source["heads"]:
        key = q["id"]
        decision = marks.get(key, "pending")
        if decision == "pending":
            continue
        vals = edits.get(key, q["suggestion"]) if decision == "confirm" else None
        if (
            decision not in ("reject", "confirm")
            or decision == "confirm"
            and not fields_ok(vals)
        ):
            raise InputError("Invalid decision or fields.")
        out.append(
            json.dumps(
                dict(
                    source=source["sha256"],
                    page=source["page"],
                    id=key,
                    shape=q["shape"],
                    view_bbox=q["view_bbox"],
                    decision=decision,
                    fields=vals,
                    suggested=q["suggestion"],
                    policy=source["policy_sha256"],
                    rights=None,
                )
            )
        )
    if not out:
        raise InputError("Review one or more candidates.")
    return {"labels.jsonl": "\n".join(out) + "\n"}
