"""Experimental local geometry rescue for OCR-incomplete circular heads."""

from .locator import dependencies, divided


def evidence(ink, box):
    _, np = dependencies()
    l, t, r, b = box
    h, w = ink.shape
    x, y, s = (l + r) * w / 2 - 0.5, (t + b) * h / 2 - 0.5, (r - l) * w / 2
    if divided(ink, x, y, s, "circle"):
        return 0.0

    def sample(u, v):
        a = np.rint(x + s * u).astype(int).clip(0, w - 1)
        b = np.rint(y + s * v).astype(int).clip(0, h - 1)
        return ink[b, a].astype(float) / 255

    # Each half of an arrow must have solid infill and a contrasting sloped edge.
    v = np.array([-1, 1])[:, None, None] * np.linspace(0.04, 0.40, 11)[None, :, None]
    top = np.sqrt(1 - v * v)
    inside = top + (1.4142 - abs(v) - top) * np.linspace(0.27, 0.84, 7)
    outside = 1.4142 - abs(v) + np.linspace(0.10, 0.21, 7)
    contrast = []
    for a, b in [(0, 1), (0, -1), (1, 0), (-1, 0)]:

        def rotated(u):
            return sample(a * u - b * v, b * u + a * v)

        contrast.append((rotated(inside) - rotated(outside)).mean((1, 2)).min())
    return round(float(max(contrast)), 5)


def ring(ink, box):
    _, np = dependencies()
    l, t, r, b = box
    h, w = ink.shape
    x, y, s = (l + r) * w / 2 - 0.5, (t + b) * h / 2 - 0.5, (r - l) * w / 2
    theta = np.linspace(0, np.pi * 2, 144, endpoint=False)
    rho = np.array([1.0, 1.06])[:, None]
    xx = np.rint(x + s * rho * np.cos(theta)).astype(int).clip(0, w - 1)
    yy = np.rint(y + s * rho * np.sin(theta)).astype(int).clip(0, h - 1)
    a = ink[yy, xx] > 28
    return tuple(a.mean(1))


def supplemental(report, ink):
    """Separate review list. Never complete an absent field or change a v4 annotation."""
    from hashlib import sha256
    from importlib.resources import files

    ids = []
    audit = []
    for q in report["heads"]:
        keep = q["priority"]
        reason = "baseline"
        if q["shape"] == "circle":
            inner, outer = ring(ink, q["view_bbox"])
            if inner < 0.70 and outer > 0.90:
                keep = False
                reason = "outer_band"
            elif not keep and evidence(ink, q["view_bbox"]) >= 0.85:
                keep = True
                reason = "arrow_only_verify_text"
        if keep:
            ids.append(q["id"])
        audit.append(dict(id=q["id"], reason=reason))
    return dict(
        ids=ids,
        audit=audit,
        review_only=True,
        sha256=report["sha256"],
        page=report["page"],
        policy=sha256(
            files(__package__).joinpath("focus_plus.py").read_bytes()
        ).hexdigest(),
    )
