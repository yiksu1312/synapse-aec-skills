"""Independent PDF renderer for compact heads, including a negative row on each page."""
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import argparse,json,math
from reportlab.pdfgen.canvas import Canvas
from benchmarks.stress_elevations import AXES
from synapse_aec.pdf import extract_pdf

SEED=27041
W,H=510,224
MODES=('off','geometry','vision')


def draw(c,x,y,r,sheet,ids,style='white',shape='tab',stroke=.32,depth=1,size=.90,font="Helvetica"):
    c.saveState()
    c.translate(x,y)
    if style=='grey':
        c.setFillGray(.43)
        c.rect(-3*r,-3*r,6*r,6*r,fill=1,stroke=0)
    if style=='wall':
        c.setLineWidth(.59)
        c.line(1.29*r,-3*r,1.29*r,3*r)
        c.line(-3*r,1.84*r,3*r,1.84*r)
    c.setLineWidth(stroke)
    c.rect(-r,-r,2*r,2*r)
    for k in ids:
        c.saveState()
        c.rotate(90*k+(180 if shape=='opposite' else 0))
        if shape=='cell':
            c.rect(r,-r,r,2*r)
        elif shape in ('tab','opposite','half'):
            c.line(r,r,r*(1+depth),0)
            if shape!='half':
                c.line(r,-r,r*(1+depth),0)
        c.restoreState()
    em=size*r
    c.setFont(font,em)
    def label(u,v,text):
        width=c.stringWidth(text,font,em)
        c.setFillGray(1)
        c.rect(u-width/2-.015*r,v-.53*em,width+.03*r,1.06*em,fill=1,stroke=0)
        c.setFillGray(0)
        c.drawCentredString(u,v-.31*em,text)
    label(0,0,sheet)
    for k,number in ids.items():
        dx,dy,_=AXES[k]
        label(dx*1.5*r,dy*1.5*r,number)
    c.restoreState()


def build(path,index,holdout=False):
    rng=Random((27581 if holdout else SEED)+index)
    c=Canvas(str(path),pagesize=(W,H),invariant=1)
    truth=[]
    for i in range(40):
        rot=(i+index)%4
        c.setPageRotation(90*rot)
        c.translate(*[(0,0),(H,0),(W,H),(0,W)][rot])
        c.rotate(90*rot)
        style=('white','grey','wall','thin')[(i//4+index)%4]
        stroke=rng.uniform(.17,.26) if style=='thin' else rng.uniform(.27,.57)
        size=rng.uniform(.83,.93)
        r=rng.uniform(8.5,13.8)
        depth=rng.uniform(.91,1.09)
        font="Helvetica"
        if holdout:
            font=rng.choice(["Helvetica-Bold","Times-Roman","Courier"])
            depth=rng.uniform(.84,1.16)
            size=rng.uniform(.79,.98)
            r=rng.uniform(7.8,15.2)
        ids=dict(zip(rng.sample(range(4),rng.randint(1,4)),rng.sample(['1','2','5','8','9','10','12','15','21'],4)))
        wanted={(AXES[k][2],v,'B4-7','rectangle') for k,v in ids.items()}
        x=rng.uniform(47,63)
        y=rng.uniform(84,141)
        draw(c,x,y,r,'B4-7',ids,style,'tab',stroke,depth,size,font)
        negatives=['half','blank','cell','opposite']
        rng.shuffle(negatives)
        for j,shape in enumerate(negatives):
            draw(c,155+98*j,y,r,'D2-6',{rng.randrange(4):rng.choice(['4','7','11'])},style,shape,stroke,depth,size,font)
        c.setFont('Helvetica',10)
        c.drawString(360,10,f'SHEET: A-{101+i}')
        c.showPage()
        truth.append((style,x,H-y,wanted,negatives))
    c.save()
    return truth


def run(index,holdout=False):
    totals=defaultdict(Counter)
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/'compact.pdf'
        truth=build(path,index,holdout)
        for mode in MODES:
            doc=extract_pdf(path,elevations=True,compact=mode)
            for pg,(style,x,y,gold,negs) in zip(doc.pages,truth,strict=True):
                missing=set(gold)
                counts=Counter(pages=1,labels=len(gold),decoys=len(negs))
                for s in sorted(pg.symbols,key=lambda t:not t.accepted):
                    e=s.elevation
                    if not e:
                        continue
                    a,b,u,v=e.head_box
                    cx,cy=(a+u)*W/2,(b+v)*H/2
                    key=e.direction,s.upper,s.lower,e.head_shape
                    tier='auto' if s.accepted else 'pending'
                    if math.hypot(cx-x,cy-y)<5 and key in missing:
                        missing.remove(key)
                        counts[tier]+=1
                    else:
                        counts['extra_'+tier]+=1
                        j=round((cx-155)/98)
                        name=negs[j] if 0<=j<4 and abs(cx-155-98*j)<5 else 'other'
                        counts[name+'_'+tier]+=1
                counts['absent']+=len(missing)
                for group in (mode,mode+'/'+style):
                    totals[group].update(counts)
    return totals


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--sets',type=int,default=100)
    ap.add_argument('--workers',type=int,default=3)
    ap.add_argument('--holdout',action='store_true')
    args=ap.parse_args()
    totals=defaultdict(Counter)
    with ProcessPoolExecutor(args.workers) as pool:
        for result in pool.map(run,range(args.sets),[args.holdout]*args.sets):
            for k,v in result.items():
                totals[k].update(v)
    print(json.dumps(dict(seed=27581 if args.holdout else SEED,results=totals),indent=2,sort_keys=True))

if __name__=='__main__':
    main()
