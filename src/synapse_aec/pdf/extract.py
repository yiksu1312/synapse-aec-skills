import hashlib
from io import BytesIO
from pathlib import Path

from ..adapters.csv_input import InputError
from .annotations import annotations
from .geometry import rect, project
from .models import Extraction, Page
from .text import read_lines, parse_lines


def extract_pdf(path: str | Path, *, symbols: bool = False, ocr_titles: bool = False, second_look: bool = False, elevations: bool = False, compact: str = "vision", source_pages: set[int] | None = None, max_pages=250, max_bytes=64*1024*1024) -> Extraction:
    try:
        from pypdf import PdfReader
        from pdfminer.pdfpage import PDFPage
    except ImportError as exc:
        raise InputError("Install synapse-aec[pdf] to read PDFs.") from exc
    if compact not in ("off","geometry","vision"):
        raise InputError("Unknown compact method.")
    path = Path(path)
    try:
        with path.open("rb") as fp:
            data = fp.read(max_bytes+1)
    except OSError as exc:
        raise InputError(f"{path.name}: cannot read PDF") from exc
    if len(data) > max_bytes:
        raise InputError(f"{path.name}: SIZE_LIMIT")
    try:
        pdf = PdfReader(BytesIO(data))
        if pdf.is_encrypted:
            raise InputError(f"{path.name}: ENCRYPTED")
        count = len(pdf.pages)
        if not count:
            raise InputError(f"{path.name}: INVALID_PDF (empty)")
        if count > max_pages:
            raise InputError(f"{path.name}: PAGE_LIMIT")
    except InputError:
        raise
    except Exception as exc:
        raise InputError(f"{path.name}: INVALID_PDF") from exc

    if source_pages is not None:
        if (not isinstance(source_pages, (set,frozenset)) or not source_pages
                or any(type(n) is not int or not 1<=n<=count for n in source_pages)):
            raise InputError("Expected a nonempty set of physical page numbers.")
        if ocr_titles:
            raise InputError("Title OCR requires full-document extraction.")
    # Match parser pages by PDF object identity so a skipped page cannot shift citations.
    try:
        miners = {p.pageid: p for p in PDFPage.get_pages(BytesIO(data), maxpages=max_pages)}
    except Exception:
        miners = {}
    pages, refs = [], []
    tab_lines = {}
    for n in range(1,count+1):
        try:
            page = pdf.pages[n-1]
            media, crop = rect(page.mediabox), rect(page.cropbox)
            rotation = page.rotation % 360
            project(crop,crop,rotation)
            unit = float(page.user_unit)
            key = page.indirect_reference.idnum
        except Exception as exc:
            raise InputError(f"{path.name}: INVALID_GEOMETRY page {n}") from exc
        warnings = set()
        try:
            if source_pages is not None and n not in source_pages:
                lines = []
                warnings.add("PAGE_NOT_SAMPLED")
            else:
                lines = read_lines(miners[key], n, crop, rotation, warnings)
        except Exception as exc:
            lines = []
            warnings.add("TEXT_EXTRACTION_FAILED")
            warnings.add("TEXT_ERROR_" + type(exc).__name__)
        meta, found = parse_lines(lines, crop, rotation, n, warnings)
        refs.extend(found)
        if elevations:
            from .elevations import separate_tab_lines
            derived = separate_tab_lines(lines,crop,rotation,compact=compact!="off")
            if derived:
                tab_lines[n] = derived
        issues = []
        marks = annotations(page, n, crop, rotation, issues)
        pages.append(Page(page_number=n, cropbox=crop, mediabox=media, rotation=rotation,
                          user_unit=unit, lines=[row.span for row in lines], annotations=marks,
                          warnings=sorted(warnings.union(issues)), **meta))
    doc = Extraction(file=path.name, sha256=hashlib.sha256(data).hexdigest(),
                      pages=pages, references=refs)
    if symbols or second_look or elevations:
        from .symbols import enhance
        doc = enhance(doc, data,second_look=second_look)
    if elevations:
        from .elevations import enhance_elevations
        doc = enhance_elevations(doc, data, tab_lines=tab_lines,compact=compact)
    if ocr_titles:
        from .ocr import suggest_titles
        doc = suggest_titles(doc,data)
    return doc
