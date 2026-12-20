"""Associate exterior detail IDs with distinct arrow tips on a shared head.

Only text and page pixels are inputs. No link destinations, project conventions or
ground truth enter detection. Geometry is measured in displayed, top-down points.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import math

from ..adapters.csv_input import InputError
from .geometry import unproject
from .models import Callout, Elevation, Span, Symbol
from .rectangles import detect_tabs
from .symbols import LEGEND, NUMBER, SHEET, center, pixels, under_legend

DIRECTIONS = ("right", "down", "left", "up")
MAX_HEADS = 240


@dataclass(frozen=True)
class Token:
    span: Span
    x: float
    y: float
    width: float
    height: float


def _size(page):
    a,b,c,d = page.cropbox
    return (d-b,c-a) if page.rotation in (90,270) else (c-a,d-b)


def groups(page):
    """Bound the pairing work before rendering. Number glyphs may be turned."""
    w,h = _size(page)
    numbers, sheets = [], []
    for line in page.lines:
        sheet = SHEET.fullmatch(line.text)
        if not sheet and (line.text=="?" or not NUMBER.fullmatch(line.text)):
            continue
        a,b,c,d = line.view_bbox
        if not (0<=a<c<=1 and 0<=b<d<=1):
            continue
        t = Token(line,(a+c)*w/2,(b+d)*h/2,(c-a)*w,(d-b)*h)
        if sheet:
            sheets.append(t)
        if line.text!="?" and NUMBER.fullmatch(line.text):
            numbers.append(t)
    if len(numbers)*len(sheets)>1_000_000:
        return None
    candidates=[]
    for s in sheets:
        size = min(s.width,s.height)
        if size<2 or max(s.width,s.height)>6*size:
            continue
        near=[]
        for n in numbers:
            if len(n.span.text)>=3 and SHEET.fullmatch(n.span.text):
                continue
            dx,dy = abs(s.x-n.x), abs(s.y-n.y)
            if (1.42*size<=max(dx,dy)<=6.3*size and min(dx,dy)<.72*size
                    and .5*size<=max(n.width,n.height)<=2.55*size):
                near.append(n)
        if near:
            candidates.append((s,near))
    return candidates if len(candidates)<=MAX_HEADS else None


def _fit(read, s, size):
    """Search for a closed ring around the sheet ID, allowing a modest text offset."""
    import numpy as np
    angle = (np.arange(48)+.5)*(math.pi/24)
    radii = np.arange(1.19,3.21,.055)*size
    offsets = np.arange(-3,4)*.085*size
    x,y = np.meshgrid(offsets,offsets)
    x = s.x+x.reshape(-1,1,1)
    y = s.y+y.reshape(-1,1,1)
    z = read(x+radii[:,None]*np.cos(angle),y+radii[:,None]*np.sin(angle))
    support = np.maximum.reduce((z[:,:-2],z[:,1:-1],z[:,2:]))
    # Reject lines running through text or solid areas with no circular peak.
    arcs = support.reshape(len(x),-1,8,6).mean(axis=-1)
    strength = support.mean(axis=2) + .40*arcs.min(axis=2)
    i,j = np.unravel_index(strength.argmax(),strength.shape)
    cx,cy,r = float(x[i,0,0]),float(y[i,0,0]),float(radii[j+1])
    rim,weak = float(support[i,j].mean()),float(np.sort(arcs[i,j])[1])
    # A low-contrast ring must still have broad angular support.
    level = float(np.quantile(support[i,j], .90))
    if level < .33 or rim<.68*level or weak<.32*level or max(s.width,s.height)>1.9*r:
        return None
    if min(cx,cy)<r:
        return None
    return cx,cy,r,rim,level


def _arrow(read, cx, cy, radius, k):
    """Probe both diagonal edges, the triangular fill, and outside contrast."""
    import numpy as np
    dx,dy = ((1,0),(0,1),(-1,0),(0,-1))[k]

    def ray(u,v):
        return read(cx+radius*(dx*u-dy*v),cy+radius*(dy*u+dx*v))

    v = np.array([-1.,1.])[:,None]*np.linspace(.035,.48,13)
    tips = np.arange(1.31,1.535,.025)
    u = tips[:,None,None,None] - np.abs(v) + np.linspace(-.056,.056,5)[:,None,None]
    edge = ray(u,v).max(axis=1).mean(axis=-1)
    quality = edge.min(axis=1)
    # Filled pointers have a plateau. Measure the exterior past its far edge.
    i = len(quality)-1-quality[::-1].argmax()
    tip = tips[i]
    outside = ray(tip+.17-np.abs(v),v).mean()
    core = ray(np.linspace(1.045,1.19,6)[:,None],np.linspace(-.14,.14,9)).mean()
    score = float(quality[i])
    if core < .07 and outside < .12 and score < .69:
        # A slightly off-centre fit shifts opposite edges of an open arrow
        # in different directions. Verify both edges all the way to the tip.
        jitter = np.linspace(-.10,.10,11)[:,None,None]
        u = tips[:,None,None,None] - np.abs(v) + jitter
        sampled = ray(u,v).max(axis=1)
        quality = np.minimum(sampled.mean(axis=2),sampled[:,:,:5].mean(axis=2)).min(axis=1)
        j = quality.argmax()
        if quality[j] > score and quality[j] >= .72:
            score = float(quality[j])
            outside = ray(tips[j]+.20-np.abs(v),v).mean()
    return score,float(core),float(outside)


def _resolve(choices,near,cx,cy,r,k):
    """A split centreline CL can sit beyond a numeral on the same ray.

    Only ignore an adjacent C/L pair with both letters farther out than
    the single on-axis numeral. Other competing labels remain ambiguous.
    """
    if len(choices)==1:
        return choices[0]
    if len(choices) not in (2,3):
        return None
    n,*others=sorted(choices,key=lambda t:math.hypot(t.x-cx,t.y-cy))
    if not n.span.text.isdigit() or abs(n.y-cy if k%2==0 else n.x-cx)>=.1*r:
        return None
    a=others[0]
    if math.hypot(n.x-a.x,n.y-a.y)<=.25*r:
        return None
    # The second letter may fall outside the number search annulus.
    for b in (others[1:] or near):
        if ({a.span.text.upper(),b.span.text.upper()}=={"C","L"}
                and math.hypot(a.x-b.x,a.y-b.y)<.48*r
                and math.hypot(b.x-cx,b.y-cy)>math.hypot(n.x-cx,n.y-cy)):
            return n
    return None


def detect(page, image, proposals, *, compact="vision"):
    """One text token per direction and one direction per exterior text token."""
    import numpy as np
    w,h = _size(page)
    sy,sx = image.shape[0]/h,image.shape[1]/w

    def read(x,y):
        ix = np.floor(x*sx).astype(int).clip(0,image.shape[1]-1)
        iy = np.floor(y*sy).astype(int).clip(0,image.shape[0]-1)
        return image[iy,ix].astype(np.float32)/255

    headings=[l for l in page.lines if LEGEND.fullmatch(l.text)]
    heads=[center(l.view_bbox) for l in headings]
    text_centres=[(l,*center(l.view_bbox)) for l in page.lines if l.text.strip()]
    captions=[(l.view_bbox[0]*w,center(l.view_bbox)[1]*h) for l in page.lines
              if l.text.strip().upper() in {"ELEVATION","ELEVATIONS","INTERIOR ELEVATIONS",
                                             "EXTERIOR ELEVATIONS","ELEVATION REFERENCE SYMBOL"}]
    keys=[(l.view_bbox[0]*w,center(l.view_bbox)[1]*h) for l in page.lines
          if l.text.strip().upper() in {"ELEVATION NUMBER","DETAIL NUMBER"}]
    # A paired label can be stacked above the icon. Check the extent of
    # the pair so a lower "sheet number" caption still flags that diagram.
    labels=[(l.view_bbox[0]*w,center(l.view_bbox)[1]*h) for l in page.lines
            if l.text.strip().upper()=="SHEET NUMBER"]
    legends_at=[(x,y,v) for x,y in keys for u,v in labels
                if abs(u-x)<24 and 0<v-y<80]
    options=[]
    def record(s,n,k,frame,rim,edge,outside,strong,core=None,normalized=False,method=None,score=None):
        cx,cy,rx,ry=frame
        a,b,c,d=s.span.view_bbox
        x,y,u,v=n.span.view_bbox
        box=[min(a,x),min(b,y),max(c,u),max(d,v)]
        info=Elevation(direction=DIRECTIONS[k],
                       head_shape="rectangle" if core is None else "circle",
                       contrast_normalized=normalized,compact_method=method,visual_score=score,
                       head_box=[(cx-rx)/w,(cy-ry)/h,(cx+rx)/w,(cy+ry)/h],
                       detail_box=n.span.view_bbox,sheet_box=s.span.view_bbox,
                       rim=round(rim,5),flanks=round(edge,5),
                       fill=None if core is None else round(core,5),outside=round(outside,5))
        tag=Symbol(page_number=page.page_number,bbox=unproject(box,page.cropbox,page.rotation),
                   view_bbox=box,upper=n.span.text,lower=s.span.text,
                   score=round(min(rim,edge),5),geometry_ok=True,accepted=True,elevation=info)
        reason=None
        diagram=any(0<x-cx<12*rx and y-3*ry<cy<v+3*ry for x,y,v in legends_at)
        local=heads
        if method:
            from .compact import relevant_headings
            local=relevant_headings(headings,cx,rx,w)
        if diagram or under_legend(tag,local) or any(
                1.6*rx < x-cx < 6*rx and abs(y-cy)<1.25*ry for x,y in captions):
            reason="POSSIBLE_LEGEND"
        elif not strong:
            reason="ELEVATION_WEAK"
        if reason:
            tag=tag.model_copy(update=dict(accepted=False,review_reason=reason))
        options.append(tag)

    for s,near in proposals:
        if compact!="off":
            from .compact import detect_compact
            small=list(detect_compact(read,s,near,text_centres,w,h,min(sx,sy),compact))
            if small:
                for *geom,prob in small:
                    # Suppress clear shape negatives, including crossed grid cells.
                    if prob is not None and prob<.10:
                        continue
                    record(s,*geom,method=compact,score=prob)
                continue
        tabs=list(detect_tabs(read,s,near,text_centres,w,h,min(sx,sy)))
        # A weak partial frame can be wall linework around an open circle.
        # Check the circular evidence before falling back to a weak tab.
        def fallback():
            for tab in tabs:
                record(s,*tab)
        if any(tab[-1] for tab in tabs):
            fallback()
            continue
        start = len(options)
        fit = _fit(read,s,min(s.width,s.height))
        if not fit:
            fallback()
            continue
        cx,cy,r,rim,level = fit
        if cx+r>w or cy+r>h or r*min(sx,sy)<9:
            fallback()
            continue
        # A second text centre inside the head can be a schedule, a split
        # symbol or a clouded revision. None has one unambiguous sheet token.
        if any(l is not s.span and math.hypot(x*w-cx,y*h-cy)<.87*r
               for l,x,y in text_centres):
            fallback()
            continue
        near=[n for n in near if max(abs(n.x-s.x),abs(n.y-s.y))>=1.95*min(s.width,s.height)]
        by_dir = defaultdict(list)
        for n in near:
            dx,dy = (n.x-cx)/r,(n.y-cy)/r
            if abs(dx)>abs(dy):
                k = 0 if dx>0 else 2
            else:
                k = 1 if dy>0 else 3
            if 1.49<=max(abs(dx),abs(dy))<=2.35 and min(abs(dx),abs(dy))<=.30:
                by_dir[k].append(n)
        for k,choices in sorted(by_dir.items()):
            n=_resolve(choices,near,cx,cy,r,k)
            if n is None:
                continue
            edge,core,outside = _arrow(read,cx,cy,r,k)
            if edge<.65*level or edge-outside<.40*level or outside>.37:
                continue
            # Scale against the local ring only for uniformly filled, clean arrows.
            # An outline, a background shadow or a partial ring cannot qualify.
            normalized=(.33<=level<.69 and rim>=.89*level and edge>=.92*level
                        and .88*level<=core<=1.13*level and edge<=1.14*level
                        and outside<=.24*level and edge-outside>=.71*level)
            strong=normalized or (edge>=.69 and rim>=.68 and edge-outside>=.50)
            record(s,n,k,(cx,cy,r,r),rim,edge,outside,strong,core,normalized)
        if len(options)==start:
            fallback()
    # A heading can be closer to the upper tip than the lower tip.
    # Apply its review status to the entire head.
    legends={tuple(s.elevation.sheet_box) for s in options if s.review_reason=="POSSIBLE_LEGEND"}
    options=[s.model_copy(update=dict(accepted=False,review_reason="POSSIBLE_LEGEND"))
             if tuple(s.elevation.sheet_box) in legends else s for s in options]
    freq=Counter(tuple(t.elevation.detail_box) for t in options)
    return [s for s in options if freq[tuple(s.elevation.detail_box)]==1]


def enhance_elevations(doc, data, *, tab_lines=None, compact="vision"):
    """Keep prior references and IDs intact. Can also replay a symbols-only cache."""
    import pypdfium2 as pf
    if (not doc.symbol_model or doc.elevations or doc.review_digest
            or sha256(data).hexdigest()!=doc.sha256):
        raise InputError("Expected original symbols extraction and matching PDF.")
    refs = list(doc.references)
    pages = []
    source=pf.PdfDocument(data)
    try:
        if len(source)!=len(doc.pages):
            raise InputError("Page count mismatch in elevation pass.")
        for i,page in enumerate(doc.pages,1):
            if page.page_number!=i:
                raise InputError("Nonconsecutive source pages.")
            warnings=set(page.warnings)
            tags=list(page.symbols)
            found=[]
            view = (page.model_copy(update={"lines":tab_lines[i]})
                    if tab_lines and i in tab_lines else page)
            probes=groups(view)
            if probes is None:
                warnings.add("ELEVATION_PAIR_LIMIT")
            elif probes:
                pg=source[i-1]
                try:
                    found=detect(view,pixels(pg),probes,compact=compact)
                except (RuntimeError,ValueError,pf.PdfiumError):
                    warnings.add("ELEVATION_RENDER_FAILED")
                finally:
                    pg.close()
            for j,s in enumerate(found,1):
                if s.accepted:
                    key=f"P{i:03d}-E{j:03d}"
                    s=s.model_copy(update=dict(reference_id=key))
                    pair=s.upper+"/"+s.lower
                    loc=Span(page_number=i,bbox=s.bbox,view_bbox=s.view_bbox,text=pair)
                    refs.append(Callout(reference_id=key,source_sheet=page.sheet_id or "",
                                        target_sheet=s.lower,target_detail=s.upper,raw_callout=pair,location=loc))
                if s.review_reason:
                    warnings.add("SYMBOL_REVIEW_PENDING")
                tags.append(s)
            pages.append(page.model_copy(update=dict(symbols=tags,warnings=sorted(warnings))))
    finally:
        source.close()
    return doc.model_copy(update=dict(pages=pages,references=refs,elevations=True))


def separate_tab_lines(lines, crop, rotation, *, compact=False):
    """Use exact glyph boxes for a single sheet flanked by separated numerals.

    The original extraction remains intact. A glued suffix needs a second
    aligned number. Geometry must still support every proposed tab.
    """
    import re
    derived=[]
    changed=False
    for line in lines:
        text=line.span.text
        if compact and len(text)<=14 and ("-" in text or "." in text):
            from .compact import glued
            pieces=glued(line,lines,crop,rotation)
            if pieces:
                derived.extend(pieces)
                changed=True
                continue
        if " " in text and len(text)<=30:
            tokens=list(re.finditer(r"\S+",text))
            if (2<=len(tokens)<=3 and len(text)==len(line.boxes)
                    and sum(bool(SHEET.fullmatch(t[0])) for t in tokens)==1
                    and all(SHEET.fullmatch(t[0]) or re.fullmatch(r"\d{1,2}",t[0])
                            for t in tokens)):
                derived.extend(line.portion(t,crop,rotation) for t in tokens)
                changed=True
                continue
        derived.append(line.span)
    return derived if changed else None
