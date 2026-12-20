"""Small offline glyph recognizer for printed drawing references."""

from functools import lru_cache
from importlib.resources import files

from .locator import dependencies
from .reading import AXES, refine
from .symbols import SHEET

ABC = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
MODEL = "glyphs.npz"


def feature(ink):
    cv, np = dependencies()
    h, w = ink.shape
    norm = cv.resize(ink, (15, 20), interpolation=cv.INTER_AREA if h >= 20 else cv.INTER_LINEAR)
    return np.concatenate((norm.ravel() / 255, np.full(5, min(1.5, w / h)))).astype("f")


@lru_cache(maxsize=1)
def weights():
    _, np = dependencies()
    with files(__package__).joinpath(MODEL).open("rb") as f, np.load(f, allow_pickle=False) as m:
        return tuple(m[k] for k in ("w0", "b0", "w1", "b1"))


def classify(X):
    _, np = dependencies()
    a, b, c, d = weights()
    s = np.maximum(X @ a + b, 0) @ c + d
    p = np.exp(np.clip(s - s.max(axis=1, keepdims=True), -50, 0))
    return p / p.sum(axis=1, keepdims=True)


def segments(image, x, y, r, cut):
    """Collect glyph-sized connected components in local radius coordinates."""
    cv, np = dependencies()
    rad = r * 3.1
    l, t = max(0, int(x - rad)), max(0, int(y - rad))
    arr = image[t : int(y + rad) + 1, l : int(x + rad) + 1]
    if not arr.size:
        return []
    count, index, stats, _ = cv.connectedComponentsWithStats((arr >= cut).astype("uint8"))
    feats = []
    pos = []
    for i, (a, b, w, h, area) in enumerate(stats[1:], 1):
        if not (0.023 * r <= h < 1.02 * r and 0.009 * r <= w < 1.05 * r and area >= 3):
            continue
        glyph = np.where(index[b : b + h, a : a + w] == i, arr[b : b + h, a : a + w], 0)
        peak = glyph.max()
        feats.append(feature(cv.convertScaleAbs(glyph, alpha=255 / max(1, int(peak)))))
        pos.append(((l + a + (w - 1) * 0.5 - x) / r, (t + b + (h - 1) * 0.5 - y) / r, w / r, h / r))
    if not feats:
        return []
    return [(*p, s) for p, s in zip(pos, classify(np.array(feats)))]


def center(parts):
    _, np = dependencies()
    seq = sorted(
        [v for v in parts if abs(v[1]) < 0.29 and abs(v[0]) < 0.965 and v[3] >= 0.155],
        key=lambda p: p[0],
    )
    if not seq:
        return "", 0
    height = max(p[3] for p in seq)
    seq = sorted(
        [
            v
            for v in parts
            if abs(v[1]) < max(0.15, 0.67 * height)
            and abs(v[0]) < 0.964
            and (
                v[3] > 0.54 * height
                and v[2] > 0.1 * v[3]
                or (v[3] < 0.39 * height and v[2] < 0.74 * height)
            )
        ],
        key=lambda p: p[0],
    )
    if not 2 <= len(seq) <= 12:
        return "", 0
    token = ""
    scores = []
    for u, v, w, h, p in seq:
        if h < height * 0.43:
            if w / h > 1.6 and abs(v) < height * 0.45:
                token += "-"
            elif v > 0.14 * height:
                token += "."
            else:
                continue
        else:
            if not token:
                idx = 10 + p[10:].argmax()
            elif any(t.isdigit() for t in token) or token[-1] in "-.":
                idx = p[:10].argmax()
            else:
                idx = p.argmax()
                if ABC[idx] in "OIZSB" and p[:10].max() > 0.08:
                    idx = p[:10].argmax()
            token += ABC[idx]
            scores.append(float(p[idx]))
    if not scores or not SHEET.fullmatch(token):
        return "", 0
    return token, float(np.mean(scores))


def digit(parts, dx, dy, rect):
    dist = 1.49 if rect else 1.86
    seq = []
    for u, v, w, h, p in parts:
        a = u * dx + v * dy
        b = u * dy - v * dx
        if not (
            (1.08 < a < 1.82 if rect else 1.31 < a < 2.52)
            and abs(b) < (0.51 if rect else 0.42)
            and 0.19 < h < 0.95
            and w < 0.80
        ):
            continue
        idx = p[:10].argmax()
        if p[idx] < 0.11:
            continue
        loss = abs(b) * 1.5 + abs(a - dist) + 0.16 * (1 - p[idx])
        seq.append((loss, u, v, w, h, str(idx), float(p[idx])))
    if not seq:
        return "", 0
    best = min(seq)
    group = [
        v
        for v in seq
        if abs(best[2] - v[2]) < best[4] * 0.29
        and 0.68 < v[4] / best[4] < 1.40
        and abs(v[1] - best[1]) < best[4] * 1.16
    ]
    group.sort(key=lambda v: v[1])
    if len(group) > 3:
        return "", 0
    token = "".join(v[5] for v in group)
    confidence = min(v[6] for v in group)
    # Nearby alphabetic prefix in the same baseline, e.g. E1, D4 or A12.
    first = group[0]
    for u, v, w, h, p in parts:
        idx = p.argmax()
        if idx < 10 or p[idx] < 0.68 or ABC[idx] in "IO":
            continue
        if not 0.77 < h / first[4] < 1.27 or abs(v - first[2]) > 0.21 * h:
            continue
        gap = first[1] - u - (first[3] + w) / 2
        if not -0.08 * h < gap < 0.44 * h:
            continue
        if abs(u * dx + v * dy - dist) > 0.86 or abs(u * dy - v * dx) > 0.61:
            continue
        return ABC[idx] + token, min(confidence, float(p[idx]))
    return token, confidence


def decode(im, x, y, r, kind):
    """Variable-length strings, upright directional digits, no register or words."""
    _, np = dependencies()
    fields = {}
    confidence = {}
    from .flex import circle_center

    u, v, s = (
        circle_center(im, x, y, r)
        if kind == "circle"
        else circle_center(im, *refine(im, x, y, r, kind), kind)
    )
    versions = [segments(im, u, v, s, cut) for cut in (105, 195, 70)]
    if kind == "rectangle":
        l, t = max(int(u - 0.96 * s), 0), max(int(v - 0.455 * s), 0)
        region = im[t : round(v + 0.455 * s), l : round(u + 0.96 * s)]
        centers = [segments(region, u - l, v - t, s, cut) for cut in (105, 195, 70)]
    else:
        centers = versions
    for key in ["sheet", *AXES]:
        readings = [
            center(parts) if key == "sheet" else digit(parts, *AXES[key], kind == "rectangle")
            for parts in (centers if key == "sheet" else versions)
        ]
        choices = {
            a: sum(0.2 + p for text, p in readings if text == a)
            for a, score in readings
            if a and score > 0.08
        }
        winner = max(choices, key=choices.get, default="")
        fields[key] = winner
        confidence[key] = round(float(choices.get(winner, 0) / 3.6), 4)
    return fields, confidence


def read_pdf(page, x, y, r, kind):
    """Re-render only the local neighborhood at 432 dpi, in displayed points."""
    _, np = dependencies()
    w, h = page.get_size()
    if not (0 <= x <= w and 0 <= y <= h and 0 < r <= 42):
        raise ValueError("Candidate outside displayed page")
    margin = min(135, max(50, r * 3.45))
    l, t = max(0, int(x - margin)), max(0, int(y - margin))
    end_x, end_y = min(w, int(x + margin + 1)), min(h, int(y + margin + 1))
    b = page.render(
        scale=6,
        grayscale=True,
        crop=(l, h - end_y, w - end_x, t),
        draw_annots=False,
        may_draw_forms=False,
    )
    try:
        ink = 255 - b.to_numpy().reshape(b.height, b.width)
    finally:
        b.close()
    return decode(ink, (x - l) * 6 - 0.5, (y - t) * 6 - 0.5, r * 6, kind)
