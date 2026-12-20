"""Optional grayscale patch MLP. It can only add review hints."""
from functools import lru_cache
from importlib.resources import files
from io import BytesIO


def patch(image,pair,view):
    """Pool from an upright box scaled by the two baselines, independent of the ring fit."""
    import numpy as np
    x0,y0,x1,y1=view.cropbox
    height,width=image.shape
    gap=(pair.top.bbox[1]+pair.top.bbox[3]-pair.bottom.bbox[1]-pair.bottom.bbox[3])*.5
    radius=max(pair.height*2,min(3.8*pair.height,2.3*gap))
    t=((np.arange(112)+.5)/56-1)*radius
    ix=((pair.x+t-x0)*width/(x1-x0)).astype(int).clip(0,width-1)
    iy=((y1-pair.y+t)*height/(y1-y0)).astype(int).clip(0,height-1)
    a=image[iy[:,None],ix].reshape(28,4,28,4).max(axis=(1,3)).astype(np.float32)/255
    return a.reshape(-1)


@lru_cache(maxsize=1)
def weights():
    import numpy as np
    data=files("synapse_aec.pdf").joinpath("second-look.npz").read_bytes()
    with np.load(BytesIO(data),allow_pickle=False) as raw:
        return {name:raw[name] for name in raw.files}


def score_patches(rows):
    import numpy as np
    p=weights()
    x=np.asarray(rows,dtype=np.float32)
    for i in (0,1):
        x=np.maximum(0,x@p[f"w{i}"]+p[f"b{i}"])
    logits=x@p["w2"]+p["b2"]
    return (1/(1+np.exp(-np.clip(logits,-40,40)))).reshape(-1)


def in_table(pair, view):
    """Require a four-row grid with aligned cells in both neighboring columns."""
    h = pair.height
    top = (pair.top.bbox[1] + pair.top.bbox[3]) / 2
    pitch = top - (pair.bottom.bbox[1] + pair.bottom.bbox[3]) / 2
    if not .8*h <= pitch <= 3*h:
        return False
    rows = {i: [] for i in range(-2, 4)}
    for line in view.lines:
        a,b,c,d = line.bbox
        y = top - (b+d)/2
        row = round(y/pitch)
        x = ((a+c)/2 - pair.x)/h
        if row in rows and abs(y-row*pitch)<.23*h and abs(x)<10 and c-a<8*h:
            rows[row].append(x)
    for start in (-2,-1,0):
        cells = [rows[i] for i in range(start,start+4)]
        if not all(any(abs(x)<.6 for x in row) for row in cells):
            continue
        if all(any(2<sign*x<10 and all(any(abs(x-y)<.65 for y in row)
                                         for row in cells[1:])
                   for x in cells[0]) for sign in (-1,1)):
            return True
    return False


def add_hints(tags, pairs, view, image):
    """Apply only to first-pass results. Keep excluded table evidence inspectable."""
    if not pairs:
        return tags
    scores = score_patches([patch(image,p,view) for p in pairs])
    threshold = float(weights()["threshold"])
    out = []
    for tag,pair,score in zip(tags,pairs,scores,strict=True):
        changes = {"patch_score":float(score)}
        if not tag.accepted and not tag.review_reason and score>=threshold:
            if in_table(pair,view):
                changes["patch_exclusion"]="TABLE_GRID"
            else:
                changes["review_reason"]="PATCH_REVIEW"
        out.append(tag.model_copy(update=changes))
    return out
