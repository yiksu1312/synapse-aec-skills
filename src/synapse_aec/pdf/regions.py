"""Review-only localization on the rendered page. No inferred references."""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from math import isfinite
from importlib.resources import files
import json
from pathlib import Path
from ..adapters.csv_input import InputError
from .locator import locate,dependencies
from .symbols import pixels


def scan(path,page_number,region=None,*,corners=False,transcribe=False,strict=False,adapter=None,second_ocr=False,adaptive=False):
    """Return the original page raster, normalized coordinates and image hypotheses."""
    dependencies()
    corners=corners or adaptive
    try:
        import pypdfium2 as pf
    except ImportError as exc:
        raise InputError("Install the locate extra for PDF rasterization.") from exc
    with Path(path).open('rb') as stream:
        data=stream.read(180000001)
    if len(data)>180000000:
        raise InputError('PDF exceeds 180 MB limit.')
    try:
        src=pf.PdfDocument(data)
        try:
            if type(page_number) is not int or not 1<=page_number<=len(src):
                raise InputError('Page must be a one-based PDF page number.')
            pg=src[page_number-1]
            try:
                width,height=pg.get_size()
                if min(width,height)<=0:
                    raise InputError('Invalid page geometry.')
                region=[0.,0.,width,height] if region is None else list(region)
                if len(region)!=4 or any(not isinstance(v,(float,int)) or not isfinite(v) for v in region):
                    raise InputError('Expected four finite coordinates.')
                x,y,u,v=region
                if not (0<=x<u<=width and 0<=y<v<=height):
                    raise InputError('Region must be left top right bottom on the displayed page.')
                ink=pixels(pg)
            finally:
                pg.close()
        finally:
            src.close()
    except (pf.PdfiumError,ValueError,RuntimeError) as exc:
        if isinstance(exc,InputError):raise
        raise InputError('Unable to render input PDF.') from exc
    h,w=ink.shape
    sx,sy=w/width,h/height
    if sx<.75:
        raise InputError('Page too large for reliable localization at the render limit.')
    left,top,right,bottom=round(x*sx),round(y*sy),round(u*sx),round(v*sy)
    if min(right-left,bottom-top)<32:
        raise InputError('The selected area is too small.')
    # Overlapping tiles bound the correlation pyramid and recover edge hypotheses.
    found=[]
    limits=False
    for j in range(top,bottom,650):
        for i in range(left,right,650):
            l,t=max(left,i-85),max(top,j-85)
            tile=ink[t:min(bottom,j+735),l:min(right,i+735)]
            hits=locate(tile,sx,methods=True)
            limits|=len(hits)==128
            if corners:
                from .corners import supplement
                hits=supplement(tile,sx,hits)
            if adaptive:
                from .flex import propose
                hits=propose(tile,sx,hits)
            limits|=len(hits)>=128
            for a,b,r,kind,score,source in hits:
                a+=l+.5
                b+=t+.5
                if i<=a<i+650 and j<=b<j+650:
                    found.append((score,a,b,r,kind,source))
    rows=[]
    kept=[]
    for score,a,b,r,kind,source in sorted(found,reverse=True):
        if any((a-c)**2+(b-d)**2<(.9*max(r,r0))**2 for c,d,r0 in kept):
            continue
        kept.append((a,b,r))
        box=[max(0,(a-r)/w),max(0,(b-r)/h),min(1,(a+r)/w),min(1,(b+r)/h)]
        rows.append(dict(id=f'V{len(rows)+1:03}',shape=kind,method=source,visual_score=round(score,7),
                         view_bbox=box,status='review_only'))
        if len(rows)==256:
            limits=True
            break
    report=dict(schema_version='head-locations-1',sha256=sha256(data).hexdigest(),
                model_sha256=sha256(files(__package__).joinpath('locator.npz').read_bytes()).hexdigest(),
                page=page_number,display_points=[width,height],region_points=region,
                coordinate_system='normalized displayed page, top-left origin, xyxy',
                corner_search=corners,review_only=True,truncated=limits,heads=rows)
    if adaptive:
        from .head_review import suggest
        try:
            doc=pf.PdfDocument(data)
            try:
                pdf_page=doc[page_number-1]
                try:
                    suggest(report,ink,strict,adapter,second_ocr,pdf_page)
                finally:
                    pdf_page.close()
            finally:
                doc.close()
        except (ValueError,RuntimeError,pf.PdfiumError) as exc:
            if isinstance(exc,InputError):raise
            raise InputError('Local high-resolution reading failed.') from exc
    elif transcribe or strict or adapter or second_ocr:
        from .head_review import suggest
        suggest(report,ink,strict,adapter,second_ocr)
    return report,ink


def html(report,ink):
    from PIL import Image
    stream=BytesIO()
    Image.fromarray(255-ink).save(stream,'PNG')
    page=b64encode(stream.getvalue()).decode('ascii')
    template=files(__package__).joinpath('regions.html').read_text(encoding='utf-8')
    return template.replace('__PAGE__',page).replace('__DATA__',json.dumps(report,allow_nan=False).replace('<','\\u003c'))
