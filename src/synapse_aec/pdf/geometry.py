"""Map PDF coordinates to the displayed CropBox and back, including rotated pages."""
import math


def bounds(points):
    x, y = zip(*points)
    return [min(x), min(y), max(x), max(y)]


def rect(coords):
    a, b, c, d = map(float, coords)
    if not all(math.isfinite(v) for v in (a,b,c,d)):
        raise ValueError("non-finite box")
    return bounds([(a, b), (c, d)])


def _transform(box, crop, angle, inverse):
    x0, y0, x1, y1 = crop
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0 or angle not in (0, 90, 180, 270):
        raise ValueError("invalid page geometry")

    def point(x, y):
        if not inverse:
            x, y = (x - x0) / w, (y1 - y) / h
        for _ in range(((-angle if inverse else angle) % 360) // 90):
            x, y = 1 - y, x
        return (x0 + x * w, y1 - y * h) if inverse else (x, y)

    return bounds([point(*box[:2]), point(*box[2:])])


def project(box, crop, angle):
    return _transform(box, crop, angle, False)


def unproject(box, crop, angle):
    return _transform(box, crop, angle, True)
