"""A separate controlled set of rectangular heads, distractors and faint rings."""
import argparse
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor
import json
from math import hypot
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from reportlab.pdfgen.canvas import Canvas
from synapse_aec.pdf import extract_pdf
from benchmarks.stress_elevations import AXES

W,H=540,248
SEED=631204


def rectangle(c,x,y,rx,ry,sheet,ids,size,depth,style,width):
    c.saveState()
    c.translate(x,y)
    c.setStrokeGray(.55 if style=="light" else 0)
    c.setLineWidth(width)
    c.rect(-rx,-ry,2*rx,2*ry)
    c.setFont("Helvetica",size)
    c.drawCentredString(0,-.34*size,sheet)
    for k,number in ids.items():
        c.saveState()
        c.rotate(k*90)
        a,b=(rx,ry) if k%2==0 else (ry,rx)
        tip=a+depth*b
        if style=="opposite":
            c.rotate(180)
        if style=="cell":
            c.rect(a,-b,b,2*b)
        elif style!="box":
            c.line(a,-b,tip,0)
            if style!="one_edge":
                c.line(a,b,tip,0)
        if style=="opposite":
            c.rotate(-180)
        c.translate(a+.39*depth*b,0)
        c.rotate(-90*k)
        c.drawCentredString(0,-.34*size,number)
        c.restoreState()
    c.restoreState()


def build(path,index):
    c=Canvas(str(path),pagesize=(W,H),invariant=1)
    rng=Random(SEED+index)
    truth={}
    for i in range(40):
        rotation=(i+index)%4
        c.setPageRotation(90*rotation)
        c.translate(*[(0,0),(H,0),(W,H),(0,W)][rotation])
        c.rotate(90*rotation)
        c.setFont("Helvetica",10)
        c.drawString(394,12,f"SHEET: A-{101+i}")
        c.drawString(28,12,"SYNTHETIC    /    PROJECTION CHECK")
        rx=rng.randint(17,23)
        ry=rng.randint(16,21)
        style=["square","wide","light","standard"][i//4%4]
        if style=="square":
            ry=rx
        if style=="wide":
            rx,ry=23,16
        labels=dict(zip(rng.sample(range(4),rng.randint(1,4)),rng.sample(["1","3","5","7","9"],4)))
        negative=["box","opposite","one_edge","cell"][(index+i//4)%4]
        depth=rng.uniform(.87,1.14)
        size=min(rx,ry)*.49
        width=rng.choice([.35,.52,.78])
        rectangle(c,90,128,rx,ry,"A-3",labels,size,depth,style,width)
        rectangle(c,448,128,rx,ry,"S-4",{rng.randrange(4):"2"},size,depth,negative,width)
        # Vary stroke contrast independently of page rotation.
        k=rng.randrange(4)
        shade=rng.choice([.36,.43,.50,.57,.64])
        c.saveState()
        c.setStrokeGray(shade)
        c.setFillGray(shade)
        c.setLineWidth(width)
        c.translate(270,128)
        c.rotate(90*k)
        p=c.beginPath()
        p.moveTo(12.73,-12.73)
        p.lineTo(25.46,0)
        p.lineTo(12.73,12.73)
        p.close()
        c.drawPath(p,fill=1)
        c.setFillGray(1)
        c.circle(0,0,18,fill=1)
        c.rotate(-90*k)
        c.setFillGray(0)
        c.setFont("Helvetica",9)
        c.drawCentredString(0,-3,"A502")
        dx,dy,direction=AXES[k]
        c.drawCentredString(dx*34,dy*34-3,"8")
        c.restoreState()
        wanted={(AXES[t][2],label,"A-3","rectangle"):90 for t,label in labels.items()}
        wanted[(direction,"8","A502","circle")]=270
        truth[i+1]=(style,negative,str(shade),wanted)
        c.showPage()
    c.save()
    return truth


def run(index):
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/"sheet.pdf"
        truth=build(path,index)
        doc=extract_pdf(path,elevations=True)
    counts=defaultdict(Counter)
    if len(doc.pages)!=40:
        raise ValueError("Incomplete extraction")
    for p in doc.pages:
        style,negative,shade,wanted=truth[p.page_number]
        counts[negative]["distractors"]+=1
        for key in wanted:
            for group in [key[3],style if key[3]=="rectangle" else shade]:
                counts[group]["expected"]+=1
        for s in sorted(p.symbols,key=lambda s:not s.accepted):
            if not s.elevation:
                if s.accepted or s.review_reason:
                    counts["legacy"]["auto" if s.accepted else "pending"]+=1
                continue
            e=s.elevation
            shape=getattr(e,"head_shape","circle")
            a,b,u,v=e.head_box
            cx=(a+u)*W/2
            key=(e.direction,s.upper,s.lower,shape)
            tier="auto" if s.accepted else "pending"
            if key in wanted and hypot(cx-wanted[key],(b+v)*H/2-(H-128))<5:
                del wanted[key]
                for group in [shape,style if shape=="rectangle" else shade]:
                    counts[group][tier]+=1
            else:
                counts["extras"]["extra_"+tier]+=1
                if cx>355:
                    counts[negative]["extra_"+tier]+=1
        for key in wanted:
            for group in [key[3],style if key[3]=="rectangle" else shade]:
                counts[group]["missed"]+=1
    return counts


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--sets",type=int,default=100)
    ap.add_argument("--workers",type=int,default=2)
    args=ap.parse_args()
    totals=defaultdict(Counter)
    with ProcessPoolExecutor(args.workers) as pool:
        for result in pool.map(run,range(args.sets)):
            for k,v in result.items():
                totals[k].update(v)
    print(json.dumps(dict(seed=SEED,pages=40*args.sets,results=totals),sort_keys=True,indent=2))
