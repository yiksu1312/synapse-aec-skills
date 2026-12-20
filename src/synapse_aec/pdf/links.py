"""Audit local PDF jumps without following any action or changing a verdict."""
from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
import math
from pathlib import Path

from ..adapters.csv_input import InputError
from ..registry import sheet_key
from ..reports import _escape
from .feedback import candidates, fingerprint
from .geometry import rect, project


def overlap(a, b):
    """Intersection as a fraction of the smaller box, allowing nested link rectangles."""
    def area(r):
        return max(0, r[2]-r[0]) * max(0, r[3]-r[1])
    if not a or not b or len(a)!=4 or len(b)!=4 or not all(map(math.isfinite, [*a,*b])):
        return 0.0
    size = min(area(a), area(b))
    if size <= 0:
        return 0.0
    return area([max(a[0],b[0]), max(a[1],b[1]), min(a[2],b[2]), min(a[3],b[3])])/size


def _destination(annotation, index):
    if "/A" in annotation and "/Dest" in annotation:
        return None, "AMBIGUOUS_ACTION"
    if "/A" in annotation:
        action = annotation["/A"]
        if action.get("/S") != "/GoTo":
            return None, "NONLOCAL_OR_UNSUPPORTED"
        dest = action["/D"]
    elif "/Dest" in annotation:
        dest = annotation["/Dest"]
    else:
        return None, "NO_DESTINATION"
    if isinstance(dest, str):
        return None, "NAMED_DESTINATION"
    if not isinstance(dest, list) or len(dest)<2:
        return None, "INVALID_DESTINATION"
    ref = dest[0]
    number = index.get((getattr(ref,"idnum",None),getattr(ref,"generation",None)))
    return (number, "INTERNAL") if number else (None, "INVALID_DESTINATION")


def link_regions(doc, path):
    """Match by exact input hash and physical page. Return metadata only."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise InputError("Install the pdf extra for local link inspection.") from exc
    with Path(path).open("rb") as source:
        data = source.read(256*1024**2+1)
    if len(data)>256*1024**2 or sha256(data).hexdigest()!=doc.sha256:
        raise InputError("PDF exceeds 256 MiB or does not match the extraction.")
    rows = []
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted or not 0<len(doc.pages)<=250 or len(reader.pages)!=len(doc.pages):
            raise InputError("Unsupported PDF or inconsistent page count.")
        index = {(p.indirect_reference.idnum,p.indirect_reference.generation):i
                 for i,p in enumerate(reader.pages,1)}
        for n,(p,meta) in enumerate(zip(reader.pages,doc.pages,strict=True),1):
            if (meta.page_number!=n or meta.rotation!=p.rotation%360 or
                    meta.cropbox!=rect(p.cropbox)):
                raise InputError("Page metadata does not match PDF.")
            for ordinal,obj in enumerate(p["/Annots"] if "/Annots" in p else [],1):
                status,box,destination = "UNREADABLE",None,None
                try:
                    a = obj.get_object()
                    if a.get("/Subtype")!="/Link":
                        continue
                    destination,status = _destination(a,index)
                    if destination or status=="INVALID_DESTINATION":
                        coords = rect(a["/Rect"])
                        box = project(coords,meta.cropbox,meta.rotation)
                        if not overlap(box,[0,0,1,1]):
                            status = "INVALID_REGION"
                except (AttributeError,ValueError,TypeError,IndexError,KeyError,OverflowError):
                    status = "UNREADABLE"
                rows.append(dict(page=n,ordinal=ordinal,object=getattr(obj,"idnum",None),
                                 box=box,destination=destination,status=status))
    except InputError:
        raise
    except Exception as exc:
        raise InputError("Cannot read PDF link metadata.") from exc
    return rows


def _hint(page, box):
    """Read a compact link region independently of its destination. Never auto-accept."""
    from .symbols import SHEET, NUMBER
    x0,y0,x1,y1 = page.cropbox
    w,h = x1-x0,y1-y0
    if page.rotation in (90,270):
        w,h = h,w
    if (box[2]-box[0])*w>180 or (box[3]-box[1])*h>140:
        return None
    local = []
    for span in page.lines:
        x,y,a,b = span.view_bbox
        cx,cy = (x+a)/2,(y+b)/2
        if box[0]<=cx<=box[2] and box[1]<=cy<=box[3]:
            local.append((span.text,cx*w,cy*h,(b-y)*h))
    if not 1<=len(local)<=10:
        return None
    def valid(num, sheet):
        return (num!="?" and NUMBER.fullmatch(num) and SHEET.fullmatch(sheet)
                and any(c.isdigit() for c in sheet))
    options = set()
    for text,x,y,size in local:
        parts = text.split("/")
        if len(parts)==2:
            num, sheet = [v.strip() for v in parts]
            if valid(num,sheet):
                options.add((num,sheet_key(sheet),"INLINE"))
        words = text.split()
        if len(words)==2 and valid(*words) and any(
            other.strip().upper() in ("/","DETAIL /","DETAIL/") and abs(b-y)<size*.65
            for other,_,b,_ in local
        ):
            options.add((words[0],sheet_key(words[1]),"FRAGMENTS"))
        if not SHEET.fullmatch(text) or size<1:
            continue
        for num,a,b,t in local:
            if not valid(num,text) or not .45*size<t<2.1*size:
                continue
            dx,dy = abs(a-x)/size,abs(b-y)/size
            if (dx<.75 and .6<dy<4.8) or (dy<.75 and 1.0<dx<5.5):
                options.add((num,sheet_key(text),"ALIGNED"))
    if len(options)!=1:
        return None
    num,sheet,method = options.pop()
    return {"pair":num+"/"+sheet,"method":method}


def _ink_check(doc, path):
    """Only report an empty raster or unavailable evidence. Ink cannot prove a reading."""
    try:
        import pypdfium2 as pf
        import numpy as np
    except ImportError as exc:
        raise InputError("Install synapse-aec[symbols] to use --check-ink.") from exc
    from .symbols import pixels
    with Path(path).open("rb") as stream:
        data = stream.read(256*1024**2+1)
    if len(data)>256*1024**2 or sha256(data).hexdigest()!=doc.sha256:
        raise InputError("Source changed before raster inspection.")
    grouped = defaultdict(list)
    for r in doc.references:
        grouped[r.location.page_number].append(r)
    issues = []
    assessed = 0
    try:
        pdf = pf.PdfDocument(data)
        try:
            for number,refs in grouped.items():
                try:
                    page = pdf[number-1]
                    try:
                        image = pixels(page)
                    finally:
                        page.close()
                except (pf.PdfiumError,RuntimeError,ValueError):
                    image = None
                for r in refs:
                    box = r.location.view_bbox
                    reason = None
                    if image is None:
                        reason = "RENDER_FAILED"
                    elif (not overlap(box,[0,0,1,1]) or min(box)<0 or max(box)>1):
                        reason = "OUTSIDE_IMAGE"
                    else:
                        height,width = image.shape
                        x,y,a,b = box
                        crop = image[int(y*height):math.ceil(b*height),
                                     int(x*width):math.ceil(a*width)]
                        if min(crop.shape)<3:
                            reason = "TOO_SMALL"
                        else:
                            assessed += 1
                            if not np.any(crop):
                                reason = "BLANK_RENDER"
                    if reason:
                        issues.append(dict(id=r.reference_id,page=number,box=box,reason=reason))
        finally:
            pdf.close()
    except (pf.PdfiumError,RuntimeError,ValueError) as exc:
        raise InputError("Unable to render the PDF for the ink check.") from exc
    return dict(total=len(doc.references),assessed=assessed,issues=issues)


def audit_links(doc, path, *, check_ink=False):
    rows = link_regions(doc,path)
    refs,pending = candidates(doc)
    pages = defaultdict(list)
    for key,r in refs.items():
        pages[r.location.page_number].append(key)
    frequencies = Counter(sheet_key(p.sheet_id) for p in doc.pages if p.sheet_id)
    for row in rows:
        if row["status"]!="INTERNAL":
            continue
        target = doc.pages[row["destination"]-1]
        row["landed_sheet"] = target.sheet_id
        hits = [k for k in pages[row["page"]] if overlap(row["box"],refs[k].location.view_bbox)>=.5]
        row["references"] = hits
        if len(hits)!=1:
            row["status"] = "MULTIPLE" if hits else "UNPAIRED"
            if not hits:
                hint = _hint(doc.pages[row["page"]-1],row["box"])
                if hint:
                    row["hint"] = hint
                    row["status"] = "REVIEW_HINT"
            continue
        key = hits[0]
        expected = sheet_key(refs[key].target_sheet)
        row["printed_pair"] = (refs[key].target_detail or "?") + "/" + expected
        if key in pending or refs[key].target_detail in ("","?") or "\u00ad" in refs[key].raw_callout:
            row["status"] = "REVIEW_SOURCE"
        elif (not target.sheet_id or frequencies[sheet_key(target.sheet_id)]!=1 or
              frequencies[expected]>1 or target.sheet_method in {"corner_candidate","ocr_corner"} or
              set(target.warnings) & {"VERIFY_CORNER_ID","VERIFY_OCR_ID","AMBIGUOUS_TITLE_BLOCK"}):
            row["status"] = "REVIEW_TARGET"
        elif sheet_key(target.sheet_id)==expected:
            row["status"] = "SHEET_AGREES"
        else:
            row["status"] = "POSSIBLE_CONFLICT"
    result = dict(schema_version="links-1",sha256=doc.sha256,extraction=fingerprint(doc),
                pages=len(doc.pages),summary=dict(Counter(r["status"] for r in rows)),links=rows)
    if check_ink:
        result["ink"] = _ink_check(doc,path)
    return result


def link_markdown(result):
    lines = ["# Local PDF link review", "",
             "Sheet agreement alone cannot verify a detail. Check conflicts on both pages.",
             "Unpaired jumps may lead from indexes, notes or unrelated objects.",
             "Question marks before a pair identify tentative REVIEW_HINT readings. Check the original.",
             "No action was executed. All PDF pages are one-based.", "",
             f"PDF SHA-256 · {result['sha256']}", ""]
    lines.extend(f"- {k} · {v}" for k,v in sorted(result["summary"].items()))
    if "ink" in result:
        ink = result["ink"]
        lines += ["","## Pixel evidence","",
                  f"Assessed {ink['assessed']} / {ink['total']} retained references without annotation overlays.",
                  "Blank or unassessed areas require review. Nonwhite pixels cannot confirm text.", ""]
        lines.extend(f"- Page {item['page']} · {_escape(item['id'])} · {item['reason']}"
                     for item in ink["issues"])
    lines += ["","| Source page / annotation | Printed pair | Destination page | Sheet | Status |",
              "|---|---|---|---|---|"]
    for r in sorted(result["links"], key=lambda x:x["status"]!="POSSIBLE_CONFLICT"):
        pair = _escape(r.get("printed_pair",""))
        if r.get("hint"):
            pair = "? " + _escape(r["hint"]["pair"])
        sheet = _escape(r.get("landed_sheet") or "")
        lines.append(f"| {r['page']} / {r['ordinal']} | {pair} | {r['destination'] or ''} | {sheet} | {r['status']} |")
    return "\n".join(lines)+"\n"
