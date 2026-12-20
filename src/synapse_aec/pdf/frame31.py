"""Review-only frame candidates even when titles are unavailable."""
from hashlib import sha256
from ..adapters.csv_input import InputError
from .views import rectangles,pixels

def intersection(a,b):
    def area(v):return max(0,v[2]-v[0])*max(0,v[3]-v[1])
    same=area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])
    return same/(area(a)+area(b)-same)

def inspect(ink):
    h,w=ink.shape
    keep=[];all_rows=[]
    for box in rectangles(ink):
        l,t,r,b=box
        dx,dy=.045*(r-l),.045*(b-t)
        core=ink[round((t+dy)*h):round((b-dy)*h),round((l+dx)*w):round((r-dx)*w)]
        reason=None
        if not core.size or (core>48).mean()<.001:reason='little_content'
        elif any(intersection(box,prev)>.80 for prev in keep):reason='overlap'
        elif min(r-l,b-t)<.12 and (b>.92 or r>.92):reason='possible_title_block'
        if not reason:keep.append(box)
        all_rows.append(dict(box=box,defer=reason))
    return all_rows

def report(pdf,n):
    import pypdfium2 as pf
    with pdf.open('rb') as stream:data=stream.read(180000001)
    if len(data)>180000000:raise InputError("PDF too large.")
    try:
        doc=pf.PdfDocument(data)
        try:
            if not 1<=n<=len(doc):raise InputError("Invalid page.")
            page=doc[n-1]
            try:rows=inspect(pixels(page))
            finally:page.close()
        finally:doc.close()
    except pf.PdfiumError as e:raise InputError("Cannot read PDF.") from e
    return dict(sha256=sha256(data).hexdigest(),page=n,review_only=True,coordinates='normalized displayed xyxy',frames=rows)
