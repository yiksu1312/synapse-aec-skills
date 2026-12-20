"""Self-contained image-based reviewer. No PDF actions or external resources."""
from base64 import b64encode
from hashlib import sha256
from importlib.resources import files
from io import BytesIO
import json

from ..adapters.csv_input import InputError
from ..registry import sheet_key
from .feedback import candidates,fingerprint

MAX_DATA=192*1024**2


def payload(doc,report):
    refs,pending=candidates(doc)
    codes={r.reference_id:r for r in report.results} if report else {}
    arms={s.reference_id or f"P{p.page_number:03d}-Q{i:03d}":s.elevation
                for p in doc.pages for i,s in enumerate(p.symbols,1) if s.elevation}
    rows=[]
    for key,ref in refs.items():
        loc=ref.location
        r=codes.get(key)
        arm=arms.get(key)
        rows.append(dict(id=key,page=loc.page_number,source=ref.source_sheet,
                         detail=ref.target_detail,sheet=sheet_key(ref.target_sheet),
                         raw=ref.raw_callout,box=loc.view_bbox,direction=arm.direction if arm else None,
                         shape=arm.head_shape if arm else None,
                         compact=arm.compact_method if arm else None,
                         visual=arm.visual_score if arm else None,
                         normalized=bool(arm and arm.contrast_normalized),
                         status="REVIEW" if key in pending else r.status if r else "UNKNOWN",
                         rule=pending.get(key) or (r.code if r else "NO_REGISTER")))
    pages=[dict(sheet=p.sheet_id,title=p.title,rev=p.revision,rotation=p.rotation,
                warnings=p.warnings,method=p.sheet_method,
                details=[dict(id=d.detail_id,title=d.title,box=d.location.view_bbox)
                         for d in p.details]) for p in doc.pages]
    return dict(sha256=doc.sha256,extraction=fingerprint(doc),file=doc.file,pages=pages,rows=rows,
                full=bool(report and report.complete_register))


def render_viewer(doc,path,report,width=1900):
    if not 600<=width<=3200:
        raise InputError("Use a viewer long edge from 600 through 3200 pixels.")
    try:
        import pypdfium2 as pf
        import PIL.Image
    except ImportError as exc:
        raise InputError("Install synapse-aec[viewer] for review HTML.") from exc
    data=path.read_bytes()
    if sha256(data).hexdigest()!=doc.sha256:
        raise InputError("The PDF changed after extraction.")
    images=[]
    size=0
    try:
        source=pf.PdfDocument(data)
        try:
            if len(source)!=len(doc.pages):
                raise InputError("Viewer page count mismatch.")
            for p in source:
                try:
                    scale=width/max(p.get_size())
                    bmp=p.render(scale=scale,draw_annots=False,may_draw_forms=False)
                    try:
                        stream=BytesIO()
                        bmp.to_pil().convert("RGB").save(stream,format="JPEG",quality=89)
                        images.append(b64encode(stream.getvalue()).decode("ascii"))
                        size+=len(images[-1])
                    finally:
                        bmp.close()
                finally:
                    p.close()
                if size>MAX_DATA:
                    raise InputError("Viewer exceeds the image budget. Lower --render-width or omit --viewer.")
        finally:
            source.close()
    except (RuntimeError,ValueError,OSError,pf.PdfiumError) as exc:
        raise InputError("Could not render review pages. Try without --viewer.") from exc
    state=payload(doc,report)
    # Script data must never contain the HTML raw-text terminator.
    encoded=json.dumps(state,ensure_ascii=True,allow_nan=False,separators=(",",":")).replace("<","\\u003c")
    template=files("synapse_aec.pdf").joinpath("viewer.html").read_text(encoding="utf-8")
    return template.replace("__JPEG_LIST__",json.dumps(images)).replace("__REVIEW_PAYLOAD__",encoded)
