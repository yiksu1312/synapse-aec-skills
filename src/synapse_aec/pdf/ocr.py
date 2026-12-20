"""Optional offline title suggestions on pages without a searchable text layer."""
from io import BytesIO
import shutil
import subprocess

from ..adapters.csv_input import InputError
from .geometry import unproject
from .models import Span
from .symbols import SHEET


def candidates(page, tsv, width, height):
    found = []
    for line in tsv.splitlines():
        cells = line.split("\t",11)
        if len(cells)!=12 or cells[0]!="5":
            continue
        text = cells[11].strip()
        if not SHEET.fullmatch(text) or text!=text.upper():
            continue
        x,y,w,h = map(int,cells[6:10])
        score = float(cells[10])
        if not 75<=score<=100 or h/height<.12 or w<=0:
            continue
        if not (0<=x<x+w<=width and 0<=y<y+h<=height):
            continue
        box = [.86+.14*x/width,.90+.10*y/height,.86+.14*(x+w)/width,.90+.10*(y+h)/height]
        found.append(Span(page_number=page.page_number,view_bbox=box,text=text,
                          bbox=unproject(box,page.cropbox,page.rotation)))
    return found


def read_corner(raster,page,exe):
    width,height = raster.get_size()
    scale = min(600/(width*.14),1000/(height*.10))
    bmp = raster.render(scale=scale,crop=(width*.86,0,0,height*.90),
                        grayscale=True,draw_annots=False,may_draw_forms=False)
    try:
        payload = BytesIO()
        bmp.to_pil().save(payload,format="PNG")
        run = subprocess.run([exe,"stdin","stdout","-l","eng","--psm","11","tsv"],
                             input=payload.getvalue(),capture_output=True,timeout=12,check=True)
        return candidates(page,run.stdout.decode("utf-8"),bmp.width,bmp.height)
    finally:
        bmp.close()


def suggest_titles(doc, data):
    from hashlib import sha256
    if sha256(data).hexdigest()!=doc.sha256:
        raise InputError("OCR input differs from the extracted PDF.")
    try:
        import pypdfium2 as pdfium
        import PIL.Image
    except ImportError as exc:
        raise InputError("Install the ocr extra to render title crops.") from exc
    exe = shutil.which("tesseract")
    if not exe:
        raise InputError("Local Tesseract with English data is required for --ocr-titles.")
    pages=[]
    try:
        source = pdfium.PdfDocument(data)
    except Exception as exc:
        raise InputError("Unable to open PDF for title OCR.") from exc
    try:
        if len(source)!=len(doc.pages):
            raise InputError("Page counts differ between PDF readers.")
        for page in doc.pages:
            if page.lines or page.sheet_id or "AMBIGUOUS_TITLE_BLOCK" in page.warnings:
                pages.append(page)
                continue
            flags=set(page.warnings)
            try:
                raster=source[page.page_number-1]
                try:
                    found=read_corner(raster,page,exe)
                finally:
                    raster.close()
            except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,pdfium.PdfiumError):
                found=[]
                flags.add("OCR_TITLE_FAILED")
            props={"sheet_candidates":page.sheet_candidates+found}
            if len(found)==1:
                props.update(sheet_id=found[0].text,sheet_method="ocr_corner")
                flags.add("VERIFY_OCR_ID")
            elif found:
                flags.add("AMBIGUOUS_TITLE_BLOCK")
            elif "OCR_TITLE_FAILED" not in flags:
                flags.add("OCR_TITLE_UNRESOLVED")
            pages.append(page.model_copy(update=dict(props,warnings=sorted(flags))))
    finally:
        source.close()
    return doc.model_copy(update={"pages":pages})
