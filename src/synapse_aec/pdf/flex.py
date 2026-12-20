"""Optional scale-independent search for closed frames with exterior pointers."""

from .locator import dependencies, divided


def frames(image, scale, low=7, high=34):
    cv, np = dependencies()
    # Both white interiors and dark outlines can be closed.
    for cutoff in (32, 105, 14):
        contours, _ = cv.findContours(
            (image >= cutoff).astype("uint8"), cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE
        )
        for contour in contours:
            l, t, w, h = cv.boundingRect(contour)
            r = (w + h - 2) / 4
            if not low * scale <= r <= high * scale or not 0.91 < w / h < 1.1:
                continue
            ratio = cv.contourArea(contour) / ((w - 1) * (h - 1))
            if 0.715 < ratio < 0.85:
                kind = "circle"
            elif ratio > 0.948:
                kind = "rectangle"
            else:
                continue
            yield l + (w - 1) / 2, t + (h - 1) / 2, r, kind, ratio


def circle_center(im, x, y, r, shape="circle"):
    cv, np = dependencies()
    l, t = max(0, int(x - 1.9 * r)), max(0, int(y - 1.9 * r))
    part = im[t : int(y + 1.9 * r), l : int(x + 1.9 * r)]
    candidates = []
    for a, b, s, kind, ratio in frames(part, 1, 0.64 * r, 1.42 * r):
        if kind != shape:
            continue
        dist = np.hypot(a + l - x, b + t - y)
        if dist > 0.54 * r:
            continue
        candidates.append(
            (
                dist + abs(r - s) * 0.3 + abs((0.785 if kind == "circle" else 1) - ratio) * r,
                a + l,
                b + t,
                s,
            )
        )
    return min(candidates)[1:] if candidates else (x, y, r)


def pointer(ink, x, y, r, kind):
    _, np = dependencies()
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):

        def values(u, v):
            i = np.rint(x + r * (dx * u - dy * v)).astype("i").clip(0, ink.shape[1] - 1)
            j = np.rint(y + r * (dx * v + dy * u)).astype("i").clip(0, ink.shape[0] - 1)
            return ink[j, i].astype("f") / 255

        if kind == "circle":
            fill = values(np.linspace(1.05, 1.22, 6)[:, None], np.linspace(-0.1, 0.1, 7))
            if fill.mean() < 0.3:
                continue
            edge = np.linspace(0.08, 0.46, 11)[None, :] * np.array([[-1], [1]])
            outside = values(1.61 - abs(edge), edge)
            if outside.mean() < fill.mean() * 0.52 and values(1.32 - abs(edge), edge).mean() > 0.24:
                return True
        else:
            v = np.linspace(0.53, 0.88, 14)[None, :] * np.array([[-1], [1]])
            edge = values(2 - abs(v) + np.linspace(-0.1, 0.1, 9)[:, None, None], v)
            if (edge.max(0) > 0.12).mean(1).min() > 0.71 and values(2.25 - abs(v), v).mean() < 0.19:
                return True
    return False


def propose(image, scale, hits):
    out = list(hits)
    for x, y, r, k, _ in frames(image, scale):
        if any((x - a) ** 2 + (y - b) ** 2 < (0.83 * max(r, c)) ** 2 for a, b, c, *_ in out):
            continue
        if divided(image, x, y, r, k) or not pointer(image, x, y, r, k):
            continue
        out.append((float(x), float(y), float(r), k, 0.0, "frame"))
        if len(out) >= 128:
            break
    return out
