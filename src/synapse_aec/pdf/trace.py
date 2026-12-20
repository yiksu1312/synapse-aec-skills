"""Reverse lookup on an extraction. All locations refer to source evidence."""
from pathlib import Path
from typing import Literal
import re

from ..adapters.csv_input import InputError
from ..models import Model
from ..registry import sheet_key
from ..reports import _escape
from .models import Extraction, Location, Correction
from .review import _edits
from .risers import riser_hints
from .symbols import SHEET, STANDARD_ID, NUMBER


class Occurrence(Location):
    source_sheet: str | None
    evidence_id: str
    kind: Literal["inline","symbol","elevation","manual","review"]
    direction: Literal["up","right","down","left"] | None = None
    head_shape: Literal["circle","rectangle"] | None = None
    contrast_normalized: bool = False
    compact_method: Literal["geometry","vision"] | None = None
    visual_score: float | None = None
    reason: str | None = None
    score: float | None = None
    provisional_source: bool


class Trace(Model):
    schema_version: str = "trace-0.6.0"
    file: str
    sha256: str
    target_sheet: str
    target_detail: str
    target_pages: list[int]
    pages_total: int
    pages_unidentified: list[int]
    pages_without_text: list[int]
    symbol_model: str | None
    matches: list[Occurrence]
    same_sheet: list[Occurrence]
    pending: list[Occurrence]
    corrections: list[Correction]
    page_warnings: dict[str,list[str]]
    scope: str = "Source occurrences only. Verify tags, revisions and destination manually."


def trace_references(doc: Extraction, sheet: str, detail: str, *,
                     corrections: str | Path | None = None) -> Trace:
    """Match the full normalized sheet and exact detail string, retaining duplicates."""
    key, number = sheet_key(sheet), detail.strip()
    if (not (SHEET.fullmatch(key) or STANDARD_ID.fullmatch(key)) or
            not NUMBER.fullmatch(number) or number=="?"):
        raise InputError("Supply a supported sheet ID and an exact detail number.")
    pages = {p.page_number:p for p in doc.pages}
    if (not pages or list(pages)!=list(range(1,len(doc.pages)+1)) or
            not re.fullmatch("[0-9a-f]{64}",doc.sha256) or
            len({r.reference_id for r in doc.references})!=len(doc.references)):
        raise InputError("Inconsistent extraction metadata.")
    edits, refs = _edits(doc,corrections)
    edited = {e.reference_id for e in edits} | set(doc.review_actions)
    symbols = {s.reference_id:s for p in doc.pages for s in p.symbols if s.reference_id}
    matches, same_sheet, pending = [], [], []

    def hit(loc, evidence_id, kind, score=None, reason=None):
        p = pages.get(loc.page_number)
        if (p is None or len(loc.bbox)!=4 or len(loc.view_bbox)!=4 or
                not all(float("-inf")<v<float("inf") for v in loc.bbox+loc.view_bbox)):
            raise InputError("Invalid occurrence location.")
        evidence = symbols.get(evidence_id,loc)
        elevation = getattr(evidence,"elevation",None)
        if kind=="symbol" and elevation:
            kind="elevation"
        return Occurrence(head_shape=elevation.head_shape if elevation else None,
                          compact_method=elevation.compact_method if elevation else None,
                          visual_score=elevation.visual_score if elevation else None,
                          contrast_normalized=bool(elevation and elevation.contrast_normalized),
                          direction=elevation.direction if elevation else None,
                          page_number=p.page_number, bbox=loc.bbox,view_bbox=loc.view_bbox,
                          source_sheet=p.sheet_id,evidence_id=evidence_id,kind=kind,
                          provisional_source=not p.sheet_id or "VERIFY_CORNER_ID" in p.warnings or "VERIFY_OCR_ID" in p.warnings,
                          score=score,reason=reason)

    for r in refs:
        if sheet_key(r.target_sheet)!=key or r.target_detail!=number:
            continue
        tag = symbols.get(r.reference_id)
        kind = "manual" if r.reference_id in edited else "symbol" if tag else "inline"
        row = hit(r.location,r.reference_id,kind,tag.score if tag else None)
        group = same_sheet if row.source_sheet==key else matches
        group.append(row)
    for p in doc.pages:
        for i,s in enumerate(p.symbols,1):
            if (s.review_reason and not s.accepted and sheet_key(s.lower)==key and
                    s.upper==number):
                if s.page_number!=p.page_number:
                    raise InputError("Inconsistent symbol location.")
                score = s.patch_score if s.review_reason=="PATCH_REVIEW" else s.score
                pending.append(hit(s,f"P{p.page_number:03d}-Q{i:03d}","review",score,s.review_reason))
        for i,(upper,lower,span) in enumerate(riser_hints(p),1):
            if f"P{p.page_number:03d}-H{i:03d}" in doc.review_actions:
                continue
            if upper==number and sheet_key(lower)==key:
                pending.append(hit(span,f"P{p.page_number:03d}-H{i:03d}","review",reason="RISER_TEXT"))
    order = lambda r:(r.page_number,r.view_bbox[1],r.view_bbox[0],r.evidence_id)
    return Trace(file=doc.file,sha256=doc.sha256,target_sheet=key,target_detail=number,
                 target_pages=[p.page_number for p in doc.pages if p.sheet_id==key],
                 pages_total=len(pages),symbol_model=doc.symbol_model,
                 pages_unidentified=[p.page_number for p in doc.pages if not p.sheet_id],
                 pages_without_text=[p.page_number for p in doc.pages if not p.lines],
                 page_warnings={str(p.page_number):p.warnings for p in doc.pages if p.warnings},
                 matches=sorted(matches,key=order), same_sheet=sorted(same_sheet,key=order),
                 pending=sorted(pending,key=order),corrections=edits)


def trace_markdown(trace):
    pages = ", ".join(map(str,trace.target_pages)) or "none identified"
    lines = [f"# Where is {trace.target_detail}/{trace.target_sheet} referenced?", "",
             f"{_escape(trace.file)} · {trace.pages_total} pages · Target sheet pages {pages}",
             "",trace.scope,"",
             f"Unidentified pages {len(trace.pages_unidentified)} · "
             f"No searchable text {len(trace.pages_without_text)} · "
             f"Symbol pass {trace.symbol_model or 'off'}","",
             "Zero matches cannot establish absence. Review the original PDF and page warnings.",""]
    for name,rows in (("Source matches",trace.matches),
                      ("On the target sheet, verify self-references and headings",trace.same_sheet),
                      ("Pending review",trace.pending)):
        lines += [f"## {name} ({len(rows)})",""]
        if not rows:
            lines += ["No occurrences in this group.",""]
            continue
        lines += ["| Page | Source | Evidence | Left, top | Type |","|---|---|---|---|---|"]
        for r in rows:
            x,y = r.view_bbox[:2]
            src = _escape(r.source_sheet or "unknown") + (" (verify)" if r.provisional_source else "")
            lines.append(f"| {r.page_number} | {src} | {_escape(r.evidence_id)} | "
                         f"{x:.1%}, {y:.1%} | {_escape(r.reason or r.kind)}{(' · '+r.direction) if r.direction else ''} |")
        lines.append("")
    lines += ["Source PDF SHA-256 " + trace.sha256,""]
    return "\n".join(lines)
