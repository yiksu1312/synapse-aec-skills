"""Image-only proposals for review. No OCR, PDF text or register access."""
from functools import lru_cache
from importlib.resources import files

from ..adapters.csv_input import InputError

def dependencies():
    try:
        import cv2
        import numpy as np
        return cv2,np
    except ImportError as exc:
        raise InputError("Install synapse-aec[locate] for the raster detector.") from exc


def feature(image,x,y,r):
    """30x30 local contrast image spanning 4.5 radii, in displayed coordinates."""
    cv,np=dependencies()
    a=r*4.5/30
    chip=cv.warpAffine(image,np.array([[a,0,x-14.5*a],[0,a,y-14.5*a]],'f'),
                       (30,30),flags=cv.INTER_LINEAR|cv.WARP_INVERSE_MAP)
    # Ink is positive. Local subtraction reduces solid bands and grey backgrounds.
    v=chip.astype('f')
    return np.clip((v-.65*cv.blur(v,(7,7)))/125,0,1).ravel()


@lru_cache(maxsize=1)
def weights():
    _,np=dependencies()
    with files(__package__).joinpath('locator.npz').open('rb') as f,np.load(f,allow_pickle=False) as z:
        return tuple(z[k] for k in ('w0','b0','w1','b1','w2','b2'))


def predict(x,model):
    _,np=dependencies()
    a,b,c,d,e,f=model
    v=np.maximum(np.maximum(x@a+b,0)@c+d,0)@e+f
    v=np.exp(np.maximum(v-v.max(1,keepdims=True),-60))
    return v/v.sum(axis=1,keepdims=True)


@lru_cache(maxsize=1)
def masks():
    cv,np=dependencies()
    res=[]
    for shape in ('circle','rectangle'):
        v=np.zeros((29,29),'f')
        if shape=='circle':
            cv.circle(v,(14,14),11,1,1)
        else:
            cv.rectangle(v,(3,3),(25,25),1,1)
        ring=cv.dilate(v,np.ones((3,3),'uint8'))
        surround=cv.dilate(ring,np.ones((5,5),'uint8'))-ring
        res.append((shape,ring/ring.sum()-surround/surround.sum()))
    return res


def proposals(image,scale):
    """Correlation pyramid. Radius values are PDF display points."""
    cv,np=dependencies()
    h,w=image.shape
    candidates=[]
    for radius in (8.,9.3,10.8,12.5,14.5,16.8,19.5,22.6,26.2):
        z=11/(radius*scale)
        if min(w,h)*z<31:
            continue
        # Downsample at the requested physical scale.
        view=cv.resize(image,None,fx=z,fy=z,interpolation=cv.INTER_AREA if z<1 else cv.INTER_LINEAR)
        for shape,kernel in masks():
            s=cv.matchTemplate(view.astype('f'),kernel,cv.TM_CCORR)
            ys,xs=np.nonzero((s>=12)&(s>=cv.dilate(s,np.ones((9,9),'uint8'))))
            if len(ys)>96:
                ix=np.argsort(-s[ys,xs],kind='stable')[:96]
                ys,xs=ys[ix],xs[ix]
            candidates.extend((float(s[j,i]),(i+14.5)/z-.5,(j+14.5)/z-.5,radius*scale,shape)
                              for j,i in zip(ys,xs))
    return sorted(candidates,reverse=True)



def ring_evidence(image,x,y,r):
    """Look for a clean circular rim, an exterior pointer and no split bar."""
    _,np=dependencies()
    from .elevations import _arrow

    def read(a,b):
        return image[np.rint(b).astype('i').clip(0,image.shape[0]-1),
                     np.rint(a).astype('i').clip(0,image.shape[1]-1)].astype('f')/255

    a=np.arange(48)*np.pi/24
    dx,dy=np.meshgrid(np.arange(-1,2)*.045*r,np.arange(-1,2)*.045*r)
    xx=x+dx.reshape(-1,1,1)
    yy=y+dy.reshape(-1,1,1)
    radii=r*np.linspace(.85,1.15,15)
    rays=read(xx+radii[:,None]*np.cos(a),yy+radii[:,None]*np.sin(a))
    rim=np.maximum.reduce([rays[:,i:i+11] for i in range(1,4)])
    contrast=rim-rays[:,:11]*.35-rays[:,4:]*.35
    quality=contrast.mean(axis=2)+.3*rim.mean(axis=2)
    i,j=np.unravel_index(quality.argmax(),quality.shape)
    if quality[i,j]<.235 or (rim[i,j]>.12).mean()<.86:
        return None
    cx,cy,rad=float(xx[i,0,0]),float(yy[i,0,0]),float(radii[j+2])
    stripe=read(cx+rad*np.linspace(-.84,.84,32),cy+rad*np.linspace(-.12,.12,9)[:,None])
    if (stripe>.12).mean(axis=1).max()>.85:
        return False
    for k in range(4):
        edge,core,outside=_arrow(read,cx,cy,rad,k)
        if edge>=.38 and core>=.38 and edge-outside>=.28 and outside<.25:
            return cx,cy,rad
    return None


def divided(image,x,y,r,kind):
    """A full-width horizontal divider suggests a section or stacked tag."""
    _,np=dependencies()
    a=np.rint(x+r*np.linspace(-.96,.96,46)).astype('i').clip(0,image.shape[1]-1)
    span=.22 if kind=="rectangle" else .50
    b=np.rint(y+r*np.linspace(-span,span,45)).astype('i').clip(0,image.shape[0]-1)
    return (image[b[:,None],a]>28).mean(axis=1).max()>.91


def locate(image,scale,threshold=.99,*,methods=False):
    """Detect heads using positive ink bytes and pixels per displayed PDF point."""
    cv,np=dependencies()
    if (image.ndim!=2 or image.dtype!=np.uint8 or not 0.4<=scale<=4 or
            image.size>15000000 or not .5<=threshold<=1):
        raise InputError("Expected a bounded 8-bit grayscale ink image and valid scale.")
    if not image.size or not image.any():
        return []
    candidates=proposals(image,scale)
    if not candidates:
        return []
    patches=np.stack([feature(image,x,y,r) for _,x,y,r,_ in candidates])
    probs=predict(patches,weights())
    hits=[]
    inspected=0
    for (contrast,x,y,r,kind),p in zip(candidates,probs):
        idx=1 if kind=='circle' else 2
        score=float(p[idx])
        if kind=='circle' and (score>=threshold or (contrast>=33 and inspected<90)):
            inspected+=1
            evidence=ring_evidence(image,x,y,r)
            if evidence is False:
                continue
            if evidence:
                x,y,r=evidence
                hits.append((min(1.,.80+contrast/480),score,x,y,r,'ring'))
                continue
        if score<threshold:
            continue
        hits.append((score*min(1.,.58+contrast/90),score,x,y,r,kind))
    kept=[]
    origins=[]
    for _,score,x,y,r,kind in sorted(hits,reverse=True):
        if any((x-a)**2+(y-b)**2 < (.90*max(r,t))**2 for a,b,t,_,_ in kept):
            continue
        if divided(image,x,y,r,kind):
            continue
        origins.append('geometry' if kind=='ring' and score<threshold else 'model')
        kept.append((float(x),float(y),float(r),'circle' if kind=='ring' else kind,score))
        if len(kept)==128:
            break
    return [(*box,source) for box,source in zip(kept,origins)] if methods else kept
