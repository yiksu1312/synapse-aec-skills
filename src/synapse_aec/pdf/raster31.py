"""Specialist recognition for small raster tags. Pixel input only."""

from functools import lru_cache
from importlib.resources import files

from .flex import circle_center
from .locator import dependencies
from .reading import AXES, refine, sample


def crop(im, x, y, r, kind):
    cv, np = dependencies()
    rect = kind == "rectangle"
    if rect:
        x, y, r = refine(im, x, y, r, kind)
    else:
        x, y, r = circle_center(im, x, y, r)
        r += 0.65
    w, h, d, aw, ah = (
        (1.37, 0.45, 1.5, 0.65, 0.55) if rect else (0.83, 0.29, 1.92, 0.53, 0.54)
    )
    c = sample(im, x, y, r, w, h, 56, 16)
    a = np.array(
        [
            sample(im, x + i * d * r, y + j * d * r, r, aw, ah, 22, 20)
            for i, j in AXES.values()
        ]
    )
    return c.reshape(-1), a.reshape(4, -1)


def normalize(X):
    _, np = dependencies()
    return (X - X.mean(axis=1, keepdims=True)) / np.maximum(
        X.std(axis=1, keepdims=True), 0.075
    )


SIZES = (3, 5, 11, 11, 11)


def probabilities(x, weights, sizes):
    _, np = dependencies()
    w, b, v, c, m, d = weights
    a = np.maximum(0, x @ w + b)
    h = np.maximum(0, a @ v + c)
    outputs = []
    for s in np.split(h @ m + d, np.cumsum(sizes)[:-1], axis=1):
        p = np.exp(s - s.max(axis=1, keepdims=True))
        outputs.append(p / p.sum(axis=1, keepdims=True))
    return a, h, outputs


@lru_cache(maxsize=1)
def load():
    _, np = dependencies()
    with (
        files(__package__).joinpath("raster31.npz").open("rb") as f,
        np.load(f, allow_pickle=False) as z,
    ):
        return {
            tag: [z[tag + str(i)] for i in range(6)] for tag in ("00", "01", "10", "11")
        }


def predict(c, a, kind):
    _, np = dependencies()
    key = "0" if kind == "rectangle" else "1"
    group = probabilities(normalize(c), load()[key + "0"], SIZES)[-1]
    fields = [p.mean(0) for p in group]
    letter, layout, *digits = [int(p.argmax()) for p in fields]
    chars = ["" if v == 10 else str(v) for v in digits]
    token = ["{}{}{}", "-{}", "-{}{}{}", "{}-{}", "{}.{}{}"][layout].format(*chars)
    if len(token.replace("-", "").replace(".", "")) != [3, 1, 3, 2, 3][layout]:
        token = ""
    ids = (
        probabilities(normalize(a.reshape(-1, a.shape[-1])), load()[key + "1"], (36,))[
            -1
        ][0]
        .reshape(-1, 4, 36)
        .mean(0)
    )
    result = dict(sheet="ALS"[letter] + token if token else "")
    scores = dict(sheet=round(float(min(p.max() for p in fields)), 5))
    for name, p in zip(AXES, ids):
        value = int(p.argmax())
        result[name] = str(value) if value else ""
        scores[name] = round(float(p.max()), 5)
    return result, scores


def read_raster(im, x, y, r, kind):
    c, a = crop(im, x, y, r, kind)
    return predict(c[None], a[None], kind)


def candidates(im, z):
    from .corners import supplement
    from .flex import propose
    from .locator import locate

    return sorted(
        propose(im, z, supplement(im, z, locate(im, z, methods=True))),
        key=lambda b: -b[4],
    )


def image_review(path, dpi):
    from hashlib import sha256
    from io import BytesIO

    from PIL import Image

    from ..adapters.csv_input import InputError

    _, np = dependencies()
    if dpi not in (108, 144, 180):
        raise InputError("Expected 108, 144 or 180 dpi.")
    with path.open("rb") as f:
        raw = f.read(12000001)
    if len(raw) > 12000000:
        raise InputError("Choose a smaller image region.")
    try:
        with Image.open(BytesIO(raw), formats=["PNG"]) as src:
            if (
                min(src.size) < 32
                or max(src.size) > 2048
                or src.width * src.height > 2400000
            ):
                raise InputError(
                    "Supply a local PNG region up to 2048 pixels and 2.4 MP."
                )
            if src.mode in ("RGBA", "LA") or "transparency" in src.info:
                raise InputError("Flatten transparency on a white background.")
            im = 255 - np.array(src.convert("L"))
    except (OSError, Image.DecompressionBombError) as exc:
        raise InputError("Unreadable PNG.") from exc
    z = dpi / 72
    found = candidates(im, z)
    rows = []
    for i, (x, y, r, k, score, method) in enumerate(found):
        values, confidence = read_raster(im, x, y, r, k)
        rows.append(
            dict(
                id=f"R{i + 1:03}",
                box_points=[float(x / z), float(y / z), float(r / z), k],
                suggestion=values,
                field_scores=confidence,
                method=method,
            )
        )
    return dict(
        source=sha256(raw).hexdigest(),
        schema="small-raster-1",
        review_only=True,
        dpi=dpi,
        model_sha256=sha256(
            files(__package__).joinpath("raster31.npz").read_bytes()
        ).hexdigest(),
        warning="Closed set only: A/L/S, 5 layouts, numeric details 1..35. Out-of-set inputs can produce confident errors. Not for automatic decisions.",
        coordinates="top left, center x,y,radius in points,shape",
        truncated=len(rows) >= 128,
        heads=rows,
    )
