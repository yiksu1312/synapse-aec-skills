"""Text-only review hints. Never infer a shape or a verified reference."""
from .geometry import project, unproject
from .models import Span
from .symbols import NUMBER, SHEET, center, oriented


def riser_hints(page):
    """Find three aligned lines (number, sheet, RISER), skipping duplicate symbols."""
    if not any(l.text.upper()=="RISER" for l in page.lines):
        return []
    view = oriented(page)
    labels = [l for l in view.lines if l.text.upper()=="RISER"]
    sheets = [l for l in view.lines if SHEET.fullmatch(l.text)]
    numbers = [l for l in view.lines if NUMBER.fullmatch(l.text)
               and any(c.isdigit() for c in l.text)]
    if len(sheets)*(len(labels)+len(numbers)+len(page.symbols))>1000000:
        return []
    hints=[]
    for sheet in sheets:
        x,y = center(sheet.bbox)
        h = sheet.bbox[3]-sheet.bbox[1]
        if h<1:
            continue

        def aligned(line,sign):
            a,b = center(line.bbox)
            return abs(a-x)<.65*h and .7*h<(b-y)*sign<1.9*h

        bottom = [l for l in labels if aligned(l,-1)]
        top = [l for l in numbers if aligned(l,1)]
        if len(top)!=1 or len(bottom)!=1:
            continue
        upper,lower = top[0],bottom[0]
        a,b = center(sheet.view_bbox)
        if any((s.accepted or s.review_reason or s.reviewed) and s.upper==upper.text and s.lower==sheet.text
               and s.view_bbox[0]<=a<=s.view_bbox[2] and s.view_bbox[1]<=b<=s.view_bbox[3]
               for s in page.symbols):
            continue
        boxes=[s.bbox for s in (upper,sheet,lower)]
        box=[f(b[i] for b in boxes) for i,f in enumerate((min,min,max,max))]
        norm=project(box,view.cropbox,0)
        span=Span(page_number=page.page_number,view_bbox=norm,
                  bbox=unproject(norm,page.cropbox,page.rotation),
                  text=upper.text+"/"+sheet.text)
        hints.append((upper.text,sheet.text,span))
    return hints
