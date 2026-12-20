"""Pixel-only, constrained elevation-head transcription. Suggestions require review."""
from functools import lru_cache
from importlib.resources import files
from .locator import dependencies, feature

AXES = dict(right=(1,0), up=(0,-1), left=(-1,0), down=(0,1))
GROUPS = ("ALSB", "0123456789", "-0123456789", "0123456789")
MODEL = "reader.npz"


def sample(im, x, y, r, half_width, half_height, width, height):
    cv, np = dependencies()
    dx, dy = 2*r*half_width/width, 2*r*half_height/height
    mat = np.array([[dx,0,x-(width-1)*dx/2],[0,dy,y-(height-1)*dy/2]], 'f')
    chip = cv.warpAffine(im, mat, (width,height), flags=cv.INTER_LINEAR|cv.WARP_INVERSE_MAP)
    return chip.astype('f')/255


def coarse(im, x, y, r, kind):
    """Snap an estimated square to four long, dark rails."""
    if kind != 'rectangle':
        return x,y,r
    _, np = dependencies()
    chip = sample(im,x,y,r,1.31,1.31,81,81)
    offsets = []
    for v in (chip,chip.T):
        line = v[17:64].mean(0)
        for sign in (-1,1):
            positions = np.arange(23,40)
            strength = line[40+sign*positions]
            idx = (strength-.013*abs(positions-31)).argmax()
            offsets.append(sign*(positions[idx]*2.62/81 if strength[idx]>.14 else 1))
    a,b,c,d = offsets
    return x+r*(a+b)/2, y+r*(c+d)/2, r*(b-a+d-c)/4


@lru_cache(maxsize=1)
def rails():
    _, np = dependencies()
    u,v,r = np.mgrid[32:49,32:49,23:38].reshape(3,-1)
    return u,v,r, .004*(abs(u-40)+abs(v-40)+abs(r-30))


def refine(im,x,y,r,kind):
    if kind != "rectangle":
        return x,y,r
    cv,np = dependencies()
    frame = sample(im,x,y,r,1.5,1.5,91,91)
    u,v,t,cost = rails()
    score = -cost
    for arr,a,b in ((frame,u,v),(frame.T,v,u)):
        avg = cv.blur(arr,(7,1))
        edge = avg-np.minimum(np.roll(avg,-3,0),np.roll(avg,3,0))
        for sign in (-1,1):
            row = b+5+t*sign
            offset = (t*3)//4
            score = score+np.minimum(edge[row,a+5-offset],edge[row,a+5+offset]).clip(0,.45)
    i = score.argmax()
    if score[i]<.35:
        return coarse(im,x,y,r,kind)
    return x+(u[i]-40)*r*3/91,y+(v[i]-40)*r*3/91,r*t[i]*3/91


def chips(im,x,y,r,kind,*,align=True):
    _,np = dependencies()
    patch = feature(im,*coarse(im,x,y,r,kind))
    x,y,r = (refine if align else coarse)(im,x,y,r,kind)
    rect = kind=='rectangle'
    w,h,d,s = (1.10,.48,1.50,.61) if rect else (.77,.33,1.92,.53)
    center = sample(im,x,y,r,w,h,40,16).ravel()
    arms = np.stack([sample(im,x+u*r*d,y+v*r*d,r,s,s,18,18).ravel()
                     for u,v in AXES.values()])
    # Multiple views of the same head support a separate verification stage.
    return center, arms, np.append(patch,np.float32(rect))


@lru_cache(maxsize=1)
def reader():
    _,np = dependencies()
    with files(__package__).joinpath(MODEL).open("rb") as stream, np.load(stream,allow_pickle=False) as model:
        return dict(model)


def forward(name, x):
    _,np = dependencies()
    m = reader()
    hidden = np.maximum(x@m[name+'0']+m[name+'1'],0)
    return hidden@m[name+'2']+m[name+'3']


def read(chip):
    _,np = dependencies()
    center, arms, patch = chip
    glyphs = forward("sheet",center)
    sheet = ''
    confidence = 1.
    start = 0
    for alphabet in GROUPS:
        z = glyphs[start:start+len(alphabet)]
        sheet += alphabet[z.argmax()]
        start += len(alphabet)
        confidence = min(confidence,float(1/(1+np.exp(np.clip(-z.max(),-50,50)))))
    logits = forward('detail',arms)
    prob = 1/np.exp(logits-logits.max(1,keepdims=True)).sum(1)
    fields = dict(sheet=sheet)
    for direction,idx,p in zip(AXES,logits.argmax(1),prob):
        fields[direction] = str(idx) if idx else ''
        confidence = min(confidence,float(p))
    score = float(1/(1+np.exp(np.clip(-forward('gate',patch)[0],-50,50))))
    return fields,round(confidence,5),round(score,6)
