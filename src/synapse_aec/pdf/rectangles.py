"""Four-sided elevation heads with a number inside a projecting triangular tab."""
from collections import defaultdict


def _frame(read, s):
    """Fit opposite, continuous rails around the text, then recheck each side."""
    import numpy as np
    size = min(s.width, s.height)
    offsets = np.arange(.91, 3.18, .025) * size
    across = np.linspace(-.85, .85, 21) * size
    u = offsets[:, None]
    sides = []
    incomplete = 0
    for i, ink in enumerate((read(s.x+u, s.y+across), read(s.x+across, s.y+u),
                             read(s.x-u, s.y+across), read(s.x+across, s.y-u))):
        dimension = s.width if i%2 == 0 else s.height
        valid = (offsets > .49*dimension) & ((ink > .09).sum(axis=1) >= 18)
        # Nearby walls may have heavier strokes than the actual frame.
        scores = np.where(valid, ink.mean(axis=1), 0)
        inds = np.flatnonzero(scores >= .17)
        if not len(inds):
            # One wall can obscure a side. Partial frames never auto-promote.
            incomplete += 1
            if incomplete>1:
                return None
            valid=(offsets>.49*dimension) & ((ink>.09).sum(axis=1)>=9)
            scores=np.where(valid,ink.mean(axis=1),0)
            inds=np.flatnonzero(scores>=.14)
            if not len(inds):
                return None
        # Keep one peak for each continuous run of pixels on a rail.
        runs = np.split(inds, np.flatnonzero(np.diff(inds)>1)+1)
        peaks = [run[scores[run].argmax()] for run in runs]
        sides.append([(float(offsets[j]), float(scores[j])) for j in peaks])
    best = None
    for right,qr in sides[0][:6]:
        for left,ql in sides[2][:6]:
            if abs(right-left)>.68*size:
                continue
            for bottom,qb in sides[1][:6]:
                for top,qt in sides[3][:6]:
                    if abs(top-bottom)>.68*size:
                        continue
                    error = (abs(right-left)+abs(bottom-top)
                             + .55*abs(right+left-bottom-top))/size
                    score = sum(min(.52,v) for v in (qr,ql,qb,qt)) - .65*error
                    if best is None or score>best[0]:
                        best = score,(right,bottom,left,top)
    if best is None:
        return None
    right,bottom,left,top = best[1]
    rx, ry = (right+left)/2, (bottom+top)/2
    x, y = s.x+(right-left)/2, s.y+(bottom-top)/2
    if (max(abs(s.x-x),abs(s.y-y)) > .34*size or not .63 <= rx/ry <= 1.6
            or min(rx,ry) < .97*size):
        return None
    t = np.linspace(-.93,.93,31)
    rails = np.stack([read(x+rx*k,y+ry*t) for k in (1,-1)] +
                     [read(x+rx*t,y+ry*k) for k in (1,-1)])
    support = sorted((rails > .09).mean(axis=1))
    if support[0] < .42 or support[1] < .88:
        return None
    return x,y,rx,ry,float(rails.mean(axis=1).min()),not incomplete and support[0]>=.88


def _tab(read, x, y, rx, ry, k):
    """Check for two diagonal edges running from adjacent corners to one tip."""
    import numpy as np
    dx,dy = ((1,0),(0,1),(-1,0),(0,-1))[k]
    a,b = (rx,ry) if dx else (ry,rx)

    def sample(u,v):
        return read(x+dx*(a+u*b)-dy*v*b, y+dy*(a+u*b)+dx*v*b)

    v = np.array([-1.,1.])[:,None] * np.linspace(.12,.86,20)
    depths = np.arange(.68,1.33,.025)
    u = depths[:,None,None] * (1-np.abs(v))
    jitter = np.linspace(-.095,.095,11)[:,None,None]
    edges = sample(u[:,None]+jitter,v).max(axis=1)
    strength = edges.mean(axis=2).min(axis=1)
    j = int(strength.argmax())
    coverage = float((edges[j]>.11).mean(axis=1).min())
    outside = float(sample(u[j]+.20,v).mean())
    return float(strength[j]),coverage,outside,float(depths[j])


def detect_tabs(read, s, near, text_centres, w, h, pixel_scale):
    """Yield only unambiguous directions, in displayed points."""
    frame = _frame(read,s)
    if frame is None:
        return
    x,y,rx,ry,rim,complete = frame
    if (min(rx,ry)*pixel_scale<9 or x-rx<0 or y-ry<0 or x+rx>w or y+ry>h
            or any(l is not s.span and abs(u*w-x)<rx*.91 and abs(v*h-y)<ry*.91
                   for l,u,v in text_centres)):
        return
    candidates=defaultdict(list)
    for n in near:
        dx,dy = n.x-x,n.y-y
        if abs(dx)>abs(dy):
            k = 0 if dx>0 else 2
            distance,offset = (abs(dx)-rx)/ry,abs(dy)/ry
        else:
            k = 1 if dy>0 else 3
            distance,offset = (abs(dy)-ry)/rx,abs(dx)/rx
        if .18<=distance<=.74 and offset<.25:
            candidates[k].append((n,distance,offset))
    for k,choices in sorted(candidates.items()):
        if len(choices)!=1:
            continue
        n,distance,offset=choices[0]
        edge,coverage,outside,depth=_tab(read,x,y,rx,ry,k)
        if (coverage < .80 or edge < .21 or edge-outside < .16 or outside>.25
                or not .19<=distance/depth<=.68):
            continue
        strong = (complete and coverage>=.90 and edge>=.32 and rim>=.23 and
                  edge-outside>=.24 and offset<.17 and .23<=distance/depth<=.61)
        yield n,k,(x,y,rx,ry),rim,edge,outside,strong
