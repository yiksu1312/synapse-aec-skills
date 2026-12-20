"""End-to-end synthetic stress test of multi-directional elevation heads."""
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import argparse
import json
import math

from reportlab.pdfgen.canvas import Canvas
from synapse_aec.pdf import extract_pdf

W,H = 430,270
AXES = [(1,0,"right"),(0,1,"up"),(-1,0,"left"),(0,-1,"down")]


def draw(c, x, y, r, sheet, ids, style, rng):
    c.saveState()
    c.translate(x,y)
    c.setLineWidth(rng.choice([.52,.75,1.05]))
    c.setStrokeGray(.52 if style=="faint" else 0)
    c.setFillGray(.52 if style=="faint" else 0)
    font = rng.choice(["Helvetica","Helvetica-Bold","Times-Roman"])
    size = r*rng.uniform(.44,.54)
    if style=="grid":
        c.rect(-r,-r,2*r,2*r)
        c.line(-r,.55*r,r,.55*r)
    elif style in ("diamond","hollow"):
        a = math.sqrt(2)*r
        c.lines([(a,0,0,a),(0,a,-a,0),(-a,0,0,-a),(0,-a,a,0)])
    elif style!="plain":
        for k in ids:
            c.saveState()
            c.rotate(90*((k+2)%4 if style=="opposite" else k))
            a = r/math.sqrt(2)
            path = c.beginPath()
            path.moveTo(a,-a)
            path.lineTo(2*a,0)
            path.lineTo(a,a)
            path.close()
            c.drawPath(path,fill=1)
            c.restoreState()
    if style not in ("diamond","grid"):
        c.saveState()
        c.setFillGray(1)
        c.circle(0,0,r,fill=1)
        c.restoreState()
    c.setFillGray(0)
    c.setFont(font,size)
    c.drawCentredString(0,-.34*size,sheet)
    for k,label in ids.items():
        dx,dy,_ = AXES[k]
        length=r*rng.uniform(1.73,2.11)
        c.saveState()
        c.translate(dx*length,dy*length)
        if dx and rng.random()<.45:
            c.rotate(rng.choice([-90,90]))
        c.drawCentredString(0,-.34*size,label)
        c.restoreState()
    c.restoreState()


def build(path, index):
    rng = Random(804213+index)
    gold = {}
    c = Canvas(str(path),pagesize=(W,H),invariant=1)
    for i in range(40):
        angle = (i+index)%4
        c.setPageRotation(90*angle)
        c.translate(*[(0,0),(H,0),(W,H),(0,W)][angle])
        c.rotate(90*angle)
        c.setFont("Helvetica",10)
        c.drawString(290,12,f"SHEET: L-{101+i}")
        c.drawString(15,12,"SYNTHETIC   /   ELEVATION TEST")
        x,y = rng.randint(85,140),rng.randint(90,195)
        sheet = rng.choice(["L-501","A202","C5.2","A-701"])
        style = rng.choice(["solid","solid","hollow","faint"])
        ids = dict(zip(rng.sample(range(4),1+rng.randrange(4)),rng.sample(["1","2","3","4","5A","12","B"],4)))
        draw(c,x,y,rng.randint(14,22),sheet,ids,style,rng)
        neg = ["grid","opposite","plain","diamond"][i//4%4 if i<32 else (index+i)%4]
        draw(c,320,142,18,"S-801",{rng.randrange(4):"8"},neg,rng)
        gold[i+1]=(style,neg,angle*90,x,y,{(AXES[k][2],label,sheet) for k,label in ids.items()})
        c.showPage()
    c.save()
    return gold


def run(index):
    with TemporaryDirectory() as directory:
        path=Path(directory)/"study.pdf"
        gold=build(path,index)
        doc=extract_pdf(path,elevations=True)
    counts=defaultdict(Counter)
    misses=[]
    assert len(doc.pages)==len(gold)
    for p in doc.pages:
        style,neg,rotation,x,y,ids=gold[p.page_number]
        assert p.rotation==rotation
        for group in ("all",style,str(rotation)):
            counts[group]["pages"]+=1
            counts[group]["expected"]+=len(ids)
        counts[neg]["distractors"]+=1
        counts["all"]["distractors"]+=1
        for d,_,_ in ids:
            counts[d]["expected"]+=1
        for s in p.symbols:
            if not s.elevation and (s.accepted or s.review_reason):
                counts["other_extractors"]["accepted" if s.accepted else "pending"]+=1
        for s in sorted((s for s in p.symbols if s.elevation),key=lambda t:not t.accepted):
            e=s.elevation
            a,b,u,v=e.head_box
            cx,cy=(a+u)*W/2,H-(b+v)*H/2
            key=e.direction,s.upper,s.lower
            if key in ids and math.hypot(cx-x,cy-y)<5:
                ids.remove(key)
                outcome="automatic" if s.accepted else "pending"
            else:
                outcome="false_auto" if s.accepted else "false_pending"
                if cx>230:
                    counts[neg][outcome]+=1
            for group in ("all",style,str(rotation),e.direction):
                counts[group][outcome]+=1
        for d,num,sheet in sorted(ids):
            misses.append(dict(set_index=index,page=p.page_number,style=style,direction=d,
                               detail=num,sheet=sheet,rotation=rotation))
            for group in ("all",style,str(rotation),d):
                counts[group]["missed"]+=1
    return counts,misses


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--sets",type=int,default=500)
    ap.add_argument("--workers",type=int,default=1)
    args=ap.parse_args()
    if args.sets<=0:
        ap.error("Expected positive set count")
    totals=defaultdict(Counter)
    failures=[]
    with ProcessPoolExecutor(args.workers) as pool:
        for result,misses in pool.map(run,range(args.sets)):
            failures.extend(misses)
            for k,v in result.items():
                totals[k].update(v)
    print(json.dumps(dict(sets=args.sets,seed=804213,results=totals,misses=failures),indent=2,sort_keys=True))


if __name__=="__main__":
    main()
