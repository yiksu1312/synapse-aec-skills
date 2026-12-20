"""Render and flatten fresh compact and circular heads. No text reaches the detector."""
import argparse,json
from random import Random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from io import BytesIO
from reportlab.pdfgen.canvas import Canvas
from benchmarks.stress_elevations import draw as circle
from benchmarks.stress_compact import draw
from synapse_aec.pdf.locator import locate
import pypdfium2 as pf
import numpy as np

W,H=436,156
def scene(index):
    rng=Random(28611+index)
    buf=BytesIO()
    c=Canvas(buf,pagesize=(W,H),invariant=1)
    slots=[55,163,272,380]
    rng.shuffle(slots)
    gold=[]
    for j,x in enumerate(slots):
        y=rng.randint(57,99)
        ids=dict(zip(rng.sample(range(4),rng.randint(1,4)),rng.sample(['1','4','7','12'],4)))
        if j in [0,2]:
            r=rng.uniform(8.8,14.5)
            draw(c,x,y,r,'L7-2',ids,rng.choice(['white','thin','grey','wall']),
                 'tab' if j==0 else rng.choice(['cell','blank','half']),
                 rng.uniform(.22,.55),rng.uniform(.9,1.1),rng.uniform(.8,.96),
                 rng.choice(['Helvetica','Courier','Times-Roman']))
            if j==0:gold.append((x,H-y,r,'rectangle'))
        else:
            r=rng.uniform(13,20)
            circle(c,x,y,r,'L307',ids,rng.choice(['solid','solid','hollow','faint']) if j==1 else 'plain',rng)
            if j==1:gold.append((x,H-y,r,'circle'))
    c.showPage()
    c.save()
    scale=rng.choice([1.5,2.,2.5])
    doc=pf.PdfDocument(buf.getvalue())
    pg=doc[0]
    bitmap=pg.render(scale=scale,grayscale=True,draw_annots=False)
    try:
        im=255-np.asarray(bitmap.to_numpy()).reshape(bitmap.height,bitmap.width)
    finally:
        bitmap.close()
        pg.close()
        doc.close()
    return im,scale,gold


def overlap(a,b):
    x,y,r=a[:3]
    u,v,t=b[:3]
    w=max(0,min(x+r,u+t)-max(x-r,u-t))
    h=max(0,min(y+r,v+t)-max(y-r,v-t))
    return w*h/(4*(r*r+t*t)-w*h)


def run(i):
    image,scale,gold=scene(i)
    pred=locate(image,scale)
    counts=Counter(pages=1,decoys=2,rectangle=1,circle=1)
    for x,y,r,shape,score in sorted(pred,key=lambda p:-p[4]):
        match=next((g for g in gold if shape==g[3] and overlap((x/scale,y/scale,r/scale),g)>=.5),None)
        if match:
            counts[shape+'_found']+=1
            gold.remove(match)
        else:
            counts['extra']+=1
    return counts

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--workers',type=int,default=3)
    ap.add_argument('--start',type=int,default=100)
    ap.add_argument('--pages',type=int,default=1000)
    args=ap.parse_args()
    totals=Counter()
    with ProcessPoolExecutor(args.workers) as pool:
        for row in pool.map(run,range(args.start,args.start+args.pages),chunksize=5):
            totals.update(row)
    print(json.dumps(dict(seed=28611,start=args.start,totals=totals),indent=2))

if __name__=='__main__':
    main()
