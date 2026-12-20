"""Deterministic synthetic drawing projects. All drawings, text and labels are original."""
from concurrent.futures import ProcessPoolExecutor
import argparse
from hashlib import sha256
import json
from pathlib import Path
from random import Random

from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase.pdfmetrics import stringWidth

W, H = 840, 550
SEED = 281617
SPLITS = ("train",)*8 + ("validation", "test")


def project(dest, index):
    rng = Random(SEED + index)
    split = SPLITS[index % 10]
    project_id = f"site-{index:04d}"
    path = dest / split / (project_id + ".pdf")
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf = Canvas(str(path), pagesize=(W,H), invariant=1)
    pdf.setTitle("SYNAPSE / " + project_id)
    pdf.setAuthor("synapse-aec-skills")
    font = rng.choice(["Helvetica","Helvetica-Bold","Times-Roman","Courier-Bold"])
    ink = rng.choice([(.09,.17,.23),(.12,.18,.16),(.13,.13,.13),(.07,.19,.32)])
    prefix = rng.choice(["L","A","C","LA","LD"])
    style = rng.randrange(4)
    radius = rng.uniform(13,23)
    weight = rng.uniform(.38,1.35)
    grid = rng.randint(14,35)
    rows = []

    def text(x,y,value,size=10,face=font):
        pdf.setFont(face,size)
        pdf.drawCentredString(x,y,value)

    for page in range(1,11):
        sheet = prefix + "-" + str(100+page)
        labels = []
        pdf.setStrokeColorRGB(*ink)
        pdf.setFillColorRGB(*ink)
        pdf.setLineWidth(.6)
        pdf.rect(18,18,W-36,H-36)
        pdf.line(18,82,W-18,82)
        text(132,53,project_id.upper() + "    /    STUDY " + str(page),12,"Helvetica-Bold")
        text(132,34,"SYNTHETIC   /   NOT FOR CONSTRUCTION",8,"Helvetica")
        text(455,44,"REV: B",12)
        pdf.rect(644,18,178,64)
        if style == 0:
            text(733,42,"SHEET: "+sheet,18)
        else:
            text(733,63,["","DRAWING","SHEET NO.","SHEET NUMBER"][style],9,"Helvetica")
            text(733,32,sheet,22)
        labels.append(dict(kind="title_block",sheet=sheet,box=[644,18,822,82]))
        pdf.saveState()
        pdf.setLineWidth(.45)
        pdf.setStrokeColorRGB(.75,.78,.76)
        for j in range(35,810,grid):
            pdf.line(j,99,j,517)
        for j in range(110,516,grid):
            pdf.line(34,j,806,j)
        for _ in range(13):
            x,y = rng.uniform(73,753),rng.uniform(148,466)
            pdf.setStrokeColorRGB(*rng.choice([(.58,.66,.62),(.35,.43,.49),(.77,.79,.78)]))
            if rng.random() < .5:
                r = rng.uniform(6,32)
                pdf.circle(x,y,r)
                pdf.circle(x,y,r*.45)
            else:
                pdf.rect(x-30,y-22,rng.uniform(20,72),rng.uniform(10,54))
        for j in range(2):
            pdf.setStrokeColorRGB(.3,.45,.48)
            pdf.setLineWidth(rng.uniform(.45,1.3))
            y = rng.uniform(155,410)
            pdf.bezier(42,y,248,y+130,560,y-100,809,y+60)
        pdf.restoreState()
        cells = [(116+196*j+rng.uniform(-38,38),190+218*k+rng.uniform(-43,43))
                 for j in range(4) for k in range(2)]
        rng.shuffle(cells)
        # Two spatially plausible negatives and one near-miss per drawing.
        kinds = ["detail"]*4 + ["section", "plain_pair", "boxed_pair",
                                rng.choice(["plain_pair","no_bar","boxed_pair","bar_only"])]
        for (x,y),kind in zip(cells,kinds):
            pdf.saveState()
            r = radius * rng.uniform(.84,1.13)
            code = rng.choice(["A","L","C","LA","LD"]) + rng.choice([
                f"-{rng.randint(301,699)}",f"{rng.randint(1,12)}-0{rng.randint(1,9)}",
                str(rng.randint(201,799)),f"-{rng.randint(3,8)}.{rng.randint(1,9)}0"])
            detail = rng.choice([str(rng.randint(1,19)),f"0{rng.randint(1,9)}",rng.choice("ABCD")])
            if rng.random() < .77:
                pdf.setFillColorRGB(1,1,1)
                pdf.circle(x,y,r+.3,stroke=0,fill=1)
            pdf.setFillColorRGB(*ink)
            pdf.setLineWidth(weight*rng.uniform(.7,1.2))
            if kind in ("detail","section","no_bar"):
                pdf.circle(x,y,r)
            if kind == "boxed_pair":
                pdf.rect(x-r,y-r,2*r,2*r)
            if kind not in ("plain_pair","no_bar"):
                pdf.line(x-r,y,x+r,y)
            if kind == "section":
                triangle = pdf.beginPath()
                triangle.moveTo(x+.72*r,y-.72*r)
                triangle.lineTo(x+1.65*r,y)
                triangle.lineTo(x+.72*r,y+.72*r)
                triangle.close()
                pdf.drawPath(triangle,fill=1)
            if rng.random() < .6:
                pdf.line(x-r,y,x-r-15,y)
                pdf.line(x-r-15,y,x-r-31,y-18)
            upper = r*rng.uniform(.44,.69)
            lower = min(r*rng.uniform(.34,.51),1.68*r/stringWidth(code,font,1))
            text(x+r*rng.uniform(-.06,.06),y+r*rng.uniform(.095,.24),detail,upper)
            text(x+r*rng.uniform(-.04,.04),y-r*rng.uniform(.49,.65),code,lower)
            pdf.restoreState()
            labels.append(dict(kind=kind,detail=detail,target=code,
                               box=[round(v,3) for v in (x-r,y-r,x+r,y+r)]))
        pdf.showPage()
        rows.append(dict(project=project_id,split=split,file=f"{split}/{path.name}",
                         page=page,size=[W,H],sheet=sheet,objects=labels))
    pdf.save()
    digest = sha256(path.read_bytes()).hexdigest()
    for row in rows:
        row["sha256"] = digest
    return rows


def generate(dest, count, workers):
    dest.mkdir(parents=True,exist_ok=True)
    with ProcessPoolExecutor(max_workers=workers) as pool, (dest/"labels.jsonl").open("w") as output:
        for rows in pool.map(project,[dest]*count,range(count)):
            for row in rows:
                output.write(json.dumps(row,separators=(",",":"))+"\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out",type=Path,default=Path("build/symbols"))
    p.add_argument("--projects",type=int,default=500)
    p.add_argument("--workers",type=int,default=4)
    args = p.parse_args()
    generate(args.out,args.projects,args.workers)
