"""Compact elevation tabs. Pixels establish shape, never text or destination."""
from functools import lru_cache
from importlib.resources import files


def grid():
    """Warp the two corners to strips, with the expected diagonal at column 8."""
    import numpy as np
    v=np.array([-1,1],np.float32)[:,None,None]*np.linspace(.32,.96,14,dtype=np.float32)[None,:,None]
    return 1-abs(v)+np.linspace(-.40,.40,17,dtype=np.float32),v


def features(ink):
    """Local positive contrast relative to the two margins, also on grey paper."""
    import numpy as np
    bg=np.median(np.concatenate([ink[...,:3],ink[...,-3:]],axis=-1),axis=-1,keepdims=True)
    return np.clip((ink[...,2:-2]-bg)*2.6,0,1).reshape(-1,364).astype(np.float32)


@lru_cache(maxsize=1)
def weights():
    import numpy as np
    with files(__package__).joinpath('compact.npz').open('rb') as f, np.load(f,allow_pickle=False) as z:
        return tuple(z[k] for k in ('w0','b0','w1','b1','w2','b2','cutoff'))


def predict(x,model):
    import numpy as np
    a,b,c,d,e,f,_=model
    logits=np.maximum(np.maximum(x@a+b,0)@c+d,0)@e+f
    return 1/(1+np.exp(-np.clip(logits.ravel(),-60,60)))


def glued(line,lines,crop,rotation):
    """Recover tight IDs from actual glyph positions. A trailing number inside
    a valid sheet ID needs an independent axis through the proposed centre.
    Keep the unsplit reading when two interpretations have support.
    """
    import re
    from .symbols import SHEET
    text=line.span.text
    match=re.fullmatch(r'(?:(\d{1,2}) ?)?([A-Za-z]{1,3}\d{1,2}[-.]\d{1,4})(?: (\d{1,2}))?',text)
    if not match or len(text)!=len(line.boxes):
        return
    w,h=crop[2]-crop[0],crop[3]-crop[1]
    if rotation in (90,270):
        w,h=h,w

    def pos(t):
        a,b,c,d=t.view_bbox
        return (a+c)*w/2,(b+d)*h/2,(c-a)*w,(d-b)*h

    def part(start,end):
        return line.portion(re.compile(r'.+').match(text,start,end),crop,rotation)

    lead=part(*match.span(1)) if match[1] else None
    start,stop=match.span(2)
    valid=[]
    for extra in ([0] if match[3] else [0,1,2]):
        end=stop-extra
        if not SHEET.fullmatch(text[start:end]) or not (lead or extra):
            continue
        sheet=part(start,end)
        x,y,width,size=pos(sheet)
        if not (size>0 and 1.62*size<width<2.45*size):
            continue
        tail=part(*match.span(3)) if match[3] else (part(end,stop) if extra else None)
        if lead:
            a,b,_,_=pos(lead)
            if not (1.42*size<x-a<1.96*size and abs(y-b)<.10*size):
                continue
        if tail:
            u,v,_,_=pos(tail)
            if not (1.42*size<u-x<1.96*size and abs(v-y)<.10*size):
                continue
            if lead and abs(u+a-2*x)>.13*size:
                continue
        if extra and not lead:
            # A bare suffix like A5-319 has no trustworthy boundary by itself.
            if not any(abs(px-x)<.12*size and 1.42*size<abs(py-y)<1.96*size
                       and .76*size<ph<1.22*size
                       for px,py,_,ph in (pos(row.span) for row in lines
                                          if re.fullmatch(r'\d{1,2}',row.span.text))):
                continue
        valid.append([t for t in (lead,sheet,tail) if t])
    if len(valid)==1:
        return valid[0]


def relevant_headings(headings,x,r,w):
    """Limit a material-key heading's lateral reach on wide sheets.
    Keep general legends, elevation keys and nearby material headings.
    """
    import re
    from .symbols import center
    for line in headings:
        a,_,b,_=line.view_bbox
        if (re.fullmatch(r'(?:[A-Z]+ )*(?:HATCH PATTERN|FINISH|MATERIAL|PAVING|PLANTING) LEGEND:?',
                         line.text,re.I) and (x<a*w-10*r or x>b*w+10*r)):
            continue
        yield center(line.view_bbox)


def frame(read,x,y,size,*,wide=False):
    """Fit a square with partial rails. Look near corners, outside centre masks."""
    import numpy as np
    radii=np.arange(.96,1.36 if wide else 1.28,.01)*size
    d=radii[:,None,None]
    t=np.array([-1,1])[None,:,None]*np.linspace(.59,.93,9)*d
    rays=np.stack([read(x+d,y+t),read(x-d,y+t),read(x+t,y+d),read(x+t,y-d)])
    # Max contrast of each rail against the local paper at +/- 0.05 em.
    contrast=np.maximum(0,rays[:,5:-5]-np.minimum(rays[:,:-10],rays[:,10:]))
    quality=np.minimum(contrast.mean(axis=-1),.35).mean(axis=-1)
    choices=radii[5:-5]
    i=(quality.mean(axis=0)-.15*abs(choices/size-1.08)).argmax()
    r=choices[i]
    peaks=quality[:,max(0,i-5):i+6].max(axis=1)
    return float(r),round(float(peaks.mean()),5),float(min(peaks))


def patch(read,x,y,r,k):
    dx,dy=((1,0),(0,1),(-1,0),(0,-1))[k]
    u,v=grid()
    return features(read(x+r*(dx*(1+u)-dy*v),y+r*(dy*(1+u)+dx*v)))


def visual_score(read,x,y,r,k,size,distance):
    """Marginalize over raster rounding, mirror order and radius uncertainty."""
    import numpy as np
    radii=np.array([r,(r+distance/1.5)/2])[:,None]+size*np.linspace(-.05,.05,5)
    z=patch(read,x,y,radii.reshape(-1,1,1,1),k)
    reflected=z.reshape(-1,2,182)[:,::-1,:].reshape(-1,364)
    return float(np.median(predict(np.vstack([z,reflected]),weights())))


def detect_compact(read,s,near,centres,w,h,scale,mode):
    """Return candidates only for tight, isolated and axis-aligned labels."""
    import numpy as np
    size=s.height
    x,y=s.x,s.y
    if not (1.62*size<=s.width<=2.46*size and min(x,y,w-x,h-y)>2.3*size):
        return
    choices={}
    for n in near:
        dx,dy=n.x-x,n.y-y
        along,off=max(abs(dx),abs(dy)),min(abs(dx),abs(dy))
        if 1.42*size<=along<=2.05*size and off<.24*size:
            k=(0 if dx>0 else 2) if abs(dx)>abs(dy) else (1 if dy>0 else 3)
            choices.setdefault(k,[]).append((n,along,off))
    if not choices:
        return
    distance=float(np.median([a for group in choices.values() for _,a,_ in group]))
    r,rim,weak=frame(read,x,y,size,wide=distance>1.80*size)
    # Wide glyph cells may extend beyond the rails. Permit overhang only
    # with a measured four-sided frame and a centred label at tab depth.
    if s.width>2.18*r and not (s.width<=2.48*r and 1.38*r<distance<1.66*r
                                and weak>=.09 and rim>=.15):
        return
    if (r*scale<12 or rim<.115 or weak<.065 or
            any(l is not s.span and max(abs(u*w-x),abs(v*h-y))<.91*r for l,u,v in centres)):
        return
    for k,group in sorted(choices.items()):
        if len(group)!=1:
            continue
        n,along,off=group[0]
        if not (n.span.text.isdigit() and len(n.span.text)<=2 and .76*size<=n.height<=1.22*size
                and 1.27*r<=along<=1.77*r and off<=.16*r):
            continue
        bands=patch(read,x,y,r,k).reshape(2,14,13)
        edges=bands[:,:,4:9].max(axis=-1)
        edge=float(edges.mean(axis=1).min())
        coverage=float((edges>.18).mean(axis=1).min())
        outside=float(bands[:,:,10:].mean())
        if coverage<.35 or edge<.16:
            continue
        strong=coverage>=.85 and edge>=.52 and outside<.22
        score=None
        if mode=='vision':
            score=visual_score(read,x,y,r,k,size,distance)
            strong=score>=float(weights()[-1])
        yield n,k,(x,y,r,r),rim,edge,outside,strong,score
