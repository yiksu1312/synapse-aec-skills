"""Image-only compact square proposals from four pairs of short corner rails."""
from .compact import patch,predict,weights


def squares(image,scale):
    import cv2 as cv
    import numpy as np
    h,w=image.shape
    found=[]
    for r in (8.2,9.1,10.1,11.2,12.4,13.7,15.2):
        z=12/(r*scale)
        if min(w,h)*z<53:continue
        im=cv.resize(image,None,fx=z,fy=z,interpolation=cv.INTER_AREA if z<1 else cv.INTER_LINEAR)
        def rails(a):
            # Accumulate both ends of each rail without probing central whitespace.
            ink=cv.boxFilter(a,cv.CV_32F,(5,1))
            bg=np.minimum(np.roll(ink,2,axis=0),np.roll(ink,-2,axis=0))
            edge=np.clip(ink-bg,0,110)
            both=np.minimum(np.roll(edge,9,axis=1),np.roll(edge,-9,axis=1))
            side=cv.dilate(both,np.ones((3,1),'uint8'))
            return np.minimum(np.roll(side,12,axis=0),np.roll(side,-12,axis=0))
        score=np.minimum(rails(im),rails(im.T).T)
        score[:20]=score[-20:]=0
        score[:,:20]=score[:,-20:]=0
        ys,xs=np.nonzero((score>=15)&(score>=cv.dilate(score,np.ones((9,9),'uint8'))))
        for j in np.argsort(-score[ys,xs],kind='stable')[:36]:
            x,y=xs[j],ys[j]
            cx,cy=(x+.5)/z-.5,(y+.5)/z-.5
            found.append((float(score[y,x]),cx,cy,r*scale))
    if not found:return []
    def read(x,y):
        return image[np.rint(y).astype('i').clip(0,h-1),np.rint(x).astype('i').clip(0,w-1)].astype('f')/255
    hits=[]
    for strength,x,y,r in sorted(found,reverse=True)[:64]:
        if any((x-a)**2+(y-b)**2<(.55*r)**2 for a,b,_,_ in hits):continue
        # Paired, continuous rail segments with contrast on the inside.
        d=r*np.linspace(.86,1.14,11)[:,None,None]
        a=r*np.array([-1,1])[:,None]*np.linspace(.58,.89,9)
        rays=np.stack([read(x+d,y+a),read(x-d,y+a),read(x+a,y+d),read(x+a,y-d)])
        delta=rays[:,4:]-rays[:,:-4]
        rails=delta.mean(axis=-1).min(axis=-1).max(axis=1)
        if rails.min()<.065 or rails.mean()<.16:
            continue
        inner=read(x+r*np.linspace(-.84,.84,26),y+r*np.linspace(-.36,.36,14)[:,None])
        if not .06<(inner>.18).mean()<.50:
            continue
        if np.ptp(inner)<.45:
            continue
        if (read(x+np.linspace(-.85,.85,24)*r,y+np.array([-.56,.56])[:,None]*r)>.85).mean()>.38:
            continue
        radii=r*np.linspace(.94,1.06,5).reshape(-1,1,1,1)
        chips=np.vstack([patch(read,x,y,radii,k) for k in range(4)])
        mirror=chips.reshape(-1,2,182)[:,::-1,:].reshape(-1,364)
        values=predict(np.vstack([chips,mirror]),weights()).reshape(2,4,5)
        p=np.median(values,axis=(0,2))
        support=chips.reshape(4,5,2,14,13)[:,:,:,:,4:9].max(-1)
        dual=(support>.18).mean(-1).min(-1).max(-1)
        p[dual<.43]=0
        for k,(dx,dy) in enumerate(((1,0),(0,1),(-1,0),(0,-1))):
            if p[k]<.975:continue
            u=np.linspace(1.33,1.67,10)
            v=np.linspace(-.24,.24,12)[:,None]
            label=read(x+r*(dx*u-dy*v),y+r*(dy*u+dx*v))
            if np.ptp(label)<.5 or (label>.2).mean()<.08:
                p[k]=0
        if p.max()>=.975:
            hits.append((x,y,r,float(p.max())))
    return hits


def supplement(image,scale,base):
    """Keep the default proposals. Append distinct masked frame candidates."""
    boxes=list(base)
    for x,y,r,p in squares(image,scale):
        if not any((x-a)**2+(y-b)**2 < (.95*max(r,t))**2 for a,b,t,*_ in boxes):
            boxes.append((float(x),float(y),float(r),'rectangle',p,'corners'))
    return boxes
