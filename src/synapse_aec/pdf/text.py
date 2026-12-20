"""Group nearby glyphs by baseline. Never splice lines to invent a callout."""
from collections import defaultdict
from dataclasses import dataclass
import math
import re

from ..registry import sheet_key, has_identifier
from .geometry import project
from .models import Callout, Detail, Span

_SHEET = r"[A-Za-z]{1,5}(?:\d{1,3}\.\d{1,3}\.(?:\d{1,3}|[A-Za-z])|\d{1,2}[-.]\d{1,4}|[-.‐‑‒–—−]?\d{2,5}(?:[.-]\d{1,3})?)[A-Za-z]?"
_DETAIL = r"(?:[A-Za-z]?\d{1,4}[A-Za-z]?|[A-Za-z]{1,2}|\?)"
_LABEL = re.compile(rf"^SHEET(?:\s+(?:NO\.?|NUMBER|ID))?[\s:#]+({_SHEET})$", re.I)
_REV = re.compile(r"^REV(?:ISION)?\.?[\s:#]+([a-zA-Z0-9._-]+)$", re.I)
_TITLE = re.compile(r"^(?:SHEET\s+)?TITLE\s*:\s*(.+)$", re.I)
_HEADING = re.compile(rf"^DETAIL\s+({_DETAIL})\s*(?:[-:–—]\s*(.+))?$", re.I)
_REF = re.compile(rf"(?<![\w./-])({_DETAIL})\s*/\s*({_SHEET})(?![\w./-])")
_FRAGMENT = re.compile(rf"^(?:{_DETAIL}\s*/|/\s*{_SHEET})$")
_BARE = re.compile(_SHEET)


@dataclass
class Line:
    span: Span
    boxes: list

    def portion(self, match, crop, rotation):
        box = _union(self.boxes[match.start():match.end()])
        return Span(text=self.span.text[match.start():match.end()], page_number=self.span.page_number, bbox=box,
                    view_bbox=project(box, crop, rotation))


def _union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def read_lines(pdf_page, number, crop, rotation, warnings):
    from pdfminer.converter import PDFPageAggregator
    from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
    from pdfminer.layout import LTChar, LTContainer, LTImage

    # Suppress the display transform for extraction; store coordinates in original space.
    pdf_page.rotate = 0
    rm = PDFResourceManager()
    device = PDFPageAggregator(rm)
    PDFPageInterpreter(rm, device).process_page(pdf_page)
    layout = device.get_result()
    device.close()
    ox, oy = pdf_page.mediabox[:2]
    buckets = defaultdict(list)
    pending = [layout]
    count = 0
    while pending:
        obj = pending.pop()
        if isinstance(obj, LTContainer):
            pending.extend(obj)
        if isinstance(obj, LTImage):
            warnings.add("RASTER_PRESENT")
        if not isinstance(obj, LTChar):
            continue
        count += 1
        if count > 250000:
            raise ValueError("glyph limit")
        char = obj.get_text()
        if not char:
            continue
        if char.startswith("(cid:") or "\ufffd" in char:
            warnings.add("UNMAPPED_GLYPH")
            continue
        box = [obj.x0+ox, obj.y0+oy, obj.x1+ox, obj.y1+oy]
        if box[2] <= crop[0] or box[0] >= crop[2] or box[3] <= crop[1] or box[1] >= crop[3]:
            continue
        if box[0] < crop[0] or box[1] < crop[1] or box[2] > crop[2] or box[3] > crop[3]:
            warnings.add("CLIPPED_TEXT")
            continue
        a,b,_,_,tx,ty = obj.matrix
        turn = math.degrees(math.atan2(b,a)) / 90
        if abs(turn - round(turn)) > .01:
            warnings.add("NON_ORTHOGONAL_TEXT")
            continue
        q = round(turn) % 4
        # Baseline and extent in the glyph's own reading direction.
        baseline = (ty,-tx,-ty,tx)[q]
        start, end = ((box[0],box[2]),(box[1],box[3]),(-box[2],-box[0]),(-box[3],-box[1]))[q]
        height = (box[3]-box[1]) if q % 2 == 0 else (box[2]-box[0])
        buckets[(q,round(baseline,1))].append((start,end,height,char,box))

    lines = []
    def flush(text,boxes):
        if not text.strip():
            return
        boxes = boxes[len(text)-len(text.lstrip()):len(text.rstrip())]
        bb = _union(boxes)
        lines.append(Line(Span(page_number=number,text=text.strip(),bbox=bb,
                               view_bbox=project(bb,crop,rotation)), boxes))

    for glyphs in buckets.values():
        text, boxes, last, prev_height = "", [], None, 0
        # Identical overprinted glyphs can otherwise turn 14/A702 into 1144/AA770022.
        # Preserve actual repeated characters at different positions and ambiguous overlaps.
        seen = set()
        for start,end,height,char,box in sorted(glyphs, key=lambda g:g[0]):
            key = (char, tuple(box))
            if key in seen:
                continue
            seen.add(key)
            if last is not None:
                gap = start-last
                scale = max(1,min(height,prev_height))
                if gap > 1.25*scale:
                    flush(text,boxes)
                    text,boxes = "",[]
                elif gap > .15*scale and not text.endswith(" ") and not char.isspace():
                    text += " "
                    boxes.append(box)
            text += char
            boxes.extend([box]*len(char))
            last,prev_height = end,height
        flush(text, boxes)
    return sorted(lines, key=lambda row: (-row.span.bbox[3], row.span.bbox[0]))


def parse_lines(lines, crop, rotation, number, warnings):
    candidates, details, refs, unresolved = [], [], [], []
    ids, titles, revisions = set(), set(), set()
    for line in lines:
        span = line.span
        # Some PDF fonts map a printed intra-code dash to U+00AD.
        # Retain the exact text in location evidence, including no-break spaces.
        value = re.sub(r"(?<=\d)\u00ad(?=\d)", "-", span.text)
        if match := _LABEL.fullmatch(value):
            candidates.append(span)
            ids.add(sheet_key(match[1]))
        elif match := _REV.fullmatch(value):
            revisions.add(match[1])
        elif match := _TITLE.fullmatch(value):
            titles.add(match[1])
        elif match := _HEADING.fullmatch(value):
            if has_identifier(match[1]):
                details.append(Detail(detail_id=match[1], title=match[2] or "", location=span))
            else:
                unresolved.append(span)
        elif _FRAGMENT.fullmatch(value):
            unresolved.append(span)
        elif _BARE.fullmatch(value):
            # A bare sheet key might be a title, a stacked callout, or ordinary text.
            candidates.append(span)
        else:
            for match in _REF.finditer(value):
                source = line.portion(match,crop,rotation)
                if "\u00ad" in source.text:
                    warnings.add("VERIFY_ENCODED_SEPARATOR")
                refs.append((match[1],match[2],source))
    sheet = next(iter(ids)) if len(ids) == 1 else None
    if not sheet:
        warnings.add("AMBIGUOUS_TITLE_BLOCK" if ids else "NO_SHEET_LABEL")
    if len(revisions) != 1:
        warnings.add("REVISION_UNRESOLVED")
    if unresolved:
        warnings.add("UNRESOLVED_FRAGMENT")
    if any(_BARE.fullmatch(s.text) for s in candidates):
        warnings.add("BARE_SHEET_CANDIDATE")
    if not lines:
        warnings.add("NO_TEXT")
    callouts = [Callout(reference_id=f"P{number:03d}-R{i:03d}", source_sheet=sheet or "",
                        target_sheet=target, target_detail="" if det == "?" else det,
                        raw_callout=span.text, location=span)
                for i,(det,target,span) in enumerate(refs,1)]
    meta = dict(sheet_candidates=candidates, sheet_id=sheet,
                title=next(iter(titles)) if len(titles)==1 else "",
                revision=next(iter(revisions)) if len(revisions)==1 else "",
                details=details, unresolved=unresolved)
    return meta,callouts
