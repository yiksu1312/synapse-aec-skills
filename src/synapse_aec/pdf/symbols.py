"""Text-layer proposals and an optional learned classifier for split circular tags."""
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
import json
import math
import re

from .geometry import project
from .models import Span
from .text import _DETAIL

# Deliberately narrower than free OCR. Do not consume dimensions or drawing paths.
CODE = r"[A-Za-z]{1,5}(?:\d{1,3}\.\d{1,3}\.(?:\d{1,3}|[A-Za-z])|\d{1,2}[-.]\d{1,4}|[-.‐‑‒–—−]?\d{1,5}(?:[.-]\d{1,3})?)[A-Za-z]?"
SHEET = re.compile(CODE)
NUMBER = re.compile(_DETAIL)
LABEL = re.compile(r"(?:SHEET|DRAWING|DWG)\s*(?:NO\.?|NUMBER|ID|#)?\s*:?", re.I)
FEATURES = ["ring","weak_arc","opposite","rim_contrast","divider","divider_ends",
            "divider_contrast","ring_divider","inside_density","outside_density"]
LIMIT = 350
REVIEW_FLOOR = .40
STANDARD_ID = re.compile(r"(?:M\s*)?\d{3}-\d{1,3}[A-Z]?",re.I)
LEGEND = re.compile(r"(?:(?:[A-Z]+ ){0,4}LEGEND|(?:DRAWING |GRAPHIC )?SYMBOLS)(?:\s*:)?",re.I)


def standard_ids(page):
    """Read FLH block IDs without globally treating dimensions as sheet numbers."""
    labels = [s for s in page.lines if s.text.strip().upper()=="FLH STANDARD"
              and s.view_bbox[0]>.72 and s.view_bbox[1]>.72]
    matches = []
    for span in page.lines:
        if not STANDARD_ID.fullmatch(span.text):
            continue
        x,y = center(span.view_bbox)
        h = span.view_bbox[3]-span.view_bbox[1]
        for label in labels:
            a,b = center(label.view_bbox)
            if abs(x-a)<.025 and 0<y-b<3.5*h:
                matches.append(span)
                break
    return matches


def under_legend(tag, headings):
    """A nearby heading is a reason to review. No legend boundaries are inferred."""
    x,y = center(tag.view_bbox)
    return any(0<y-b<.22 and abs(x-a)<.12 for a,b in headings)



@dataclass(frozen=True)
class Pair:
    top: Span
    bottom: Span
    x: float
    y: float
    height: float


def center(box):
    return (box[0]+box[2])/2, (box[1]+box[3])/2


def nearby(upper, lower):
    x, y = center(lower.bbox)
    h = lower.bbox[3]-lower.bbox[1]
    if h < 1:
        return False
    a, b = center(upper.bbox)
    return (abs(a-x) <= max(h*.82, (lower.bbox[2]-lower.bbox[0])*.22)
            and .64*h < b-y < 4*h and .4*h <= upper.bbox[3]-upper.bbox[1] <= 3*h)


def proposals(page):
    numbers = [s for s in page.lines if NUMBER.fullmatch(s.text)]
    sheets = [s for s in page.lines if SHEET.fullmatch(s.text)]
    if len(sheets)*len(numbers) > 1000000:
        return [], ["PAIR_LIMIT"]
    pairs, warnings = [], set()
    for lower in sheets:
        possible = [u for u in numbers if nearby(u,lower)]
        if len(possible)>1:
            warnings.add("AMBIGUOUS_STACK")
        elif possible:
            upper = possible[0]
            x, _ = center(lower.bbox)
            h = lower.bbox[3]-lower.bbox[1]
            y = (lower.bbox[3]+h*.49+upper.bbox[1]-.1*h)/2
            pairs.append(Pair(upper,lower,x,y,h))
    if len(pairs)>LIMIT:
        return [], ["PAIR_LIMIT"]
    counts = {}
    for pair in pairs:
        counts[id(pair.top)] = counts.get(id(pair.top),0)+1
    if len(counts)<len(pairs):
        warnings.add("AMBIGUOUS_STACK")
    return [p for p in pairs if counts[id(p.top)]==1],sorted(warnings)


def title_candidates(page):
    """Require an explicit adjacent heading and a sheet ID in the outer strip."""
    labels = [s for s in page.lines if LABEL.fullmatch(s.text)]
    matches = []
    for span in page.lines:
        if not SHEET.fullmatch(span.text):
            continue
        x, y = center(span.view_bbox)
        if x<.74 and y<.8:
            continue
        for label in labels:
            a,b = center(label.bbox)
            u,v = center(span.bbox)
            h = span.bbox[3]-span.bbox[1]
            if 0 < b-v < 2.2*h and abs(a-u) < 1.6*h:
                matches.append(span)
                break
    return matches


def pixels(pdf_page):
    """Use declared page rotation for rendering. Skip overlays and cap raster memory."""
    import numpy as np
    w,h = pdf_page.get_size()
    scale = min(2.4, 5200/max(w,h), math.sqrt(15_000_000/(w*h)))
    bitmap = pdf_page.render(scale=scale,grayscale=True,draw_annots=False,may_draw_forms=False)
    try:
        return 255 - np.asarray(bitmap.to_numpy()).reshape(bitmap.height,bitmap.width)
    finally:
        bitmap.close()


def _sample(image,x,y):
    import numpy as np
    h,w = image.shape
    i = np.rint(x).astype(int).clip(0,w-1)
    j = np.rint(y).astype(int).clip(0,h-1)
    return image[j,i].astype(np.float32)/255


def features(image,pair,page):
    """Fit the ring in original space, probe the divider separately from text."""
    import numpy as np
    x,y,h = pair.x,pair.y,pair.height
    x0,y0,x1,y1 = page.cropbox
    rows,cols = image.shape
    q = page.rotation//90
    def read(dx,dy):
        a = (x+dx-x0)/(x1-x0)
        b = (y1-y-dy)/(y1-y0)
        for _ in range(q):
            a,b = 1-b,a
        return _sample(image,a*cols-.5,b*rows-.5)
    radii = np.arange(1.42,4.31,.085)*h
    offsets = np.arange(-.60,.61,.12)*h
    theta = (np.arange(64)+.5)*np.pi/32
    c,s = np.cos(theta),np.sin(theta)
    rings = read(radii[:,None]*c,offsets[:,None,None]+radii[:,None]*s)
    support = np.maximum.reduce([rings[:,:-2],rings[:,1:-1],rings[:,2:]])
    score = support.mean(axis=2)
    # Prefer the narrow peak over rings formed by nearby rectangular boxes.
    i,j = np.unravel_index(np.argmax(score),score.shape)
    r,t = radii[j+1],offsets[i]
    arc = support[i,j].reshape(8,-1).mean(axis=1)
    inner = read(.76*r*c,t+.76*r*s).mean()
    outer = read(1.14*r*c,t+1.14*r*s).mean()
    across = np.linspace(-.87,.87,38)
    bands = read(r*across,t+np.linspace(-.28,.28,19)[:,None]*r)
    bar = bands[4:15]
    best = bar[bar.mean(axis=1).argmax()]
    rim = float(score[i,j])
    divider = float(best.mean())
    values = [rim, np.sort(arc)[1],np.minimum(arc[:4],arc[4:]).mean(),
              rim-.5*(inner+outer),divider, min(best[:8].mean(),best[-8:].mean()),
              divider-.5*(bands[:3].mean()+bands[-3:].mean()),rim*divider,inner,outer]
    return list(map(float,values)),[float(x-r),float(y+t-r),float(x+r),float(y+t+r)]


@lru_cache(maxsize=1)
def parameters():
    data = json.loads(files("synapse_aec.pdf").joinpath("stack-model.json").read_bytes())
    if data["features"] != FEATURES or len(data["weights"]) != len(FEATURES):
        raise ValueError("Incompatible symbol weights")
    return data


def predict(values):
    params = parameters()
    z = params["intercept"] + sum(a*b for a,b in zip(params["weights"],values))
    return 1/(1+math.exp(-max(-100,min(z,100))))


def oriented(page):
    """Work in upright display points, then map fitted boxes to raw PDF space."""
    if not page.rotation:
        return page
    a,b,c,d = page.cropbox
    w,h = c-a,d-b
    if page.rotation in (90,270):
        w,h = h,w
    lines = []
    for line in page.lines:
        x,y,u,v = line.view_bbox
        lines.append(line.model_copy(update={"bbox":[x*w,(1-v)*h,u*w,(1-y)*h]}))
    return page.model_copy(update=dict(lines=lines,cropbox=[0.,0.,w,h],rotation=0))


def corner_id(page):
    """Only a large standalone identifier in the lower-right title strip."""
    return [s for s in page.lines if SHEET.fullmatch(s.text) and
            s.view_bbox[0]>.84 and s.view_bbox[1]>.89 and
            s.view_bbox[3]-s.view_bbox[1]>.016]


def has_box_edges(image, box, view):
    """Veto table cells only with long straight edges on all four sides."""
    import numpy as np
    x,y = center(box)
    r = (box[2]-box[0])*.5
    a,b,c,d = view.cropbox
    rows,cols = image.shape
    xs = (x+r*np.linspace(-.77,.77,37)-a)*cols/(c-a)-.5
    for sign in (-1,1):
        ys = (d-y-sign*r*np.linspace(.82,1.13,24)[:,None])*rows/(d-b)-.5
        if _sample(image,xs,ys).mean(axis=1).max() < .48:
            return False
    ys = (d-y-r*np.linspace(-.77,.77,37))*rows/(d-b)-.5
    for sign in (-1,1):
        xs = (x+sign*r*np.linspace(.82,1.13,24)[:,None]-a)*cols/(c-a)-.5
        if _sample(image,xs,ys).mean(axis=1).max() < .48:
            return False
    return True


def classify(page, image):
    from .geometry import unproject
    from .models import Symbol
    view = oriented(page)
    pairs,warnings = proposals(view)
    params = parameters()
    found = []
    for pair in pairs:
        values,box = features(image,pair,view)
        score = predict(values)
        normalized = project(box,view.cropbox,0)
        raw = unproject(normalized,page.cropbox,page.rotation)
        ok = values[1]>=.15 and values[5]>=.15 and not has_box_edges(image,box,view)
        found.append(Symbol(
            page_number=page.page_number, bbox=raw, view_bbox=normalized,
            upper=pair.top.text, lower=pair.bottom.text,
            score=round(score,8), geometry_ok=ok,
            accepted=score>=params["threshold"] and ok))
    return found,warnings


def enhance(doc, data, *, second_look=False):
    """Augment an extraction using exactly the same immutable PDF bytes."""
    from hashlib import sha256
    from ..adapters.csv_input import InputError
    from ..registry import sheet_key
    from .models import Callout
    try:
        import pypdfium2 as pdfium
        import numpy
    except ImportError as exc:
        raise InputError("Install synapse-aec[symbols] for stacked symbols.") from exc
    if sha256(data).hexdigest()!=doc.sha256 or doc.symbol_model:
        raise InputError("Mismatched PDF or already classified extraction.")
    model = parameters()
    try:
        source = pdfium.PdfDocument(data)
    except Exception as exc:
        raise InputError("Cannot render PDF for symbol review.") from exc
    new_pages, refs = [], []
    by_page = {}
    for r in doc.references:
        by_page.setdefault(r.location.page_number,[]).append(r)
    try:
        if len(source)!=len(doc.pages):
            raise InputError("PDF page counts disagree across parsers.")
        for page in doc.pages:
            view = oriented(page)
            warnings = set(page.warnings)
            sheet = page.sheet_id
            method = "label" if sheet else None
            nearby_ids = title_candidates(view)
            large_ids = corner_id(view)
            standards = standard_ids(view)
            choices = {sheet_key(s.text) for s in nearby_ids+large_ids}
            choices.update(sheet_key("".join(s.text.split())) for s in standards)
            if sheet:
                choices.add(sheet)
            if len(choices)>1:
                sheet,method = None,None
                warnings.add("AMBIGUOUS_TITLE_BLOCK")
            elif choices and not sheet and "AMBIGUOUS_TITLE_BLOCK" not in warnings:
                sheet = next(iter(choices))
                method = ("flh_standard" if standards else
                          "adjacent_label" if nearby_ids else "corner_candidate")
                warnings.discard("NO_SHEET_LABEL")
                if method=="corner_candidate":
                    warnings.add("VERIFY_CORNER_ID")
            num=page.page_number
            refs.extend(r.model_copy(update={"source_sheet":sheet or ""})
                        for r in by_page.get(num,[]))
            pairs, gaps = proposals(view)
            warnings.update(gaps)
            tags=[]
            if pairs:
                try:
                    raster=source[num-1]
                    try:
                        image=pixels(raster)
                        tags,_=classify(page,image)
                    finally:
                        raster.close()
                except (RuntimeError, ValueError, pdfium.PdfiumError):
                    warnings.add("SYMBOL_RENDER_FAILED")
            headings = [center(line.view_bbox) for line in page.lines
                        if LEGEND.fullmatch(line.text)]
            reviewed=[]
            for i,tag in enumerate(tags,1):
                if tag.accepted and under_legend(tag,headings):
                    tag=tag.model_copy(update={"accepted":False,"review_reason":"POSSIBLE_LEGEND"})
                elif not tag.accepted and tag.geometry_ok and tag.score>=REVIEW_FLOOR:
                    tag=tag.model_copy(update={"review_reason":"BELOW_THRESHOLD"})
                if tag.accepted:
                    rid=f"P{num:03d}-S{i:03d}"
                    tag=tag.model_copy(update={"reference_id":rid})
                    text=f"{tag.upper}/{tag.lower}"
                    location=Span(page_number=num,bbox=tag.bbox,view_bbox=tag.view_bbox,text=text)
                    refs.append(Callout(reference_id=rid,location=location,source_sheet=sheet or "",
                                        target_sheet=tag.lower,target_detail=tag.upper,raw_callout=text))
                reviewed.append(tag)
            if any(t.review_reason for t in reviewed):
                warnings.add("SYMBOL_REVIEW_PENDING")
            # Hints are added after coverage checks so they never change a verdict.
            if second_look and reviewed:
                from .second import add_hints
                reviewed=add_hints(reviewed,pairs,view,image)
            candidates = list(page.sheet_candidates)
            for line in page.lines:
                if any(line.view_bbox == s.view_bbox for s in nearby_ids+large_ids+standards) and line not in candidates:
                    candidates.append(line)
            new_pages.append(page.model_copy(update=dict(sheet_id=sheet,sheet_method=method,
                sheet_candidates=candidates,symbols=reviewed,warnings=sorted(warnings))))
    finally:
        source.close()
    return doc.model_copy(update=dict(pages=new_pages,references=refs,
                           second_look=second_look,symbol_model=model["name"],symbol_threshold=model["threshold"]))
