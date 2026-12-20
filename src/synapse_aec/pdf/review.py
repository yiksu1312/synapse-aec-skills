"""Export the evidence first. Replay the exact CSV bytes through the original M1 SDK."""
import csv
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from ..adapters.csv_input import InputError, load_references, load_register
from ..checks.references import check_references
from ..registry import sheet_key
from ..reports import markdown, _escape
from .models import Extraction, PDFContext, PDFReport, ReviewEdits
from .text import _REF
from .risers import riser_hints


@dataclass
class Review:
    report: PDFReport | None
    files: dict[str, str]


def _csv(header, rows):
    stream = StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(header.split())
    for row in rows:
        # Keep verbatim text in the sidecar; avoid spreadsheet formulas on CSV import.
        writer.writerow(["'" + v if v.lstrip().startswith(("=", "+", "-", "@")) else v
                         for v in row])
    return stream.getvalue()


def _edits(doc, path):
    if path is None:
        return [], doc.references
    try:
        edits = ReviewEdits.model_validate_json(Path(path).read_bytes())
    except (ValueError, OSError) as exc:
        raise InputError("CORRECTION_INVALID: check the JSON file and required fields.") from exc
    if edits.sha256 != doc.sha256:
        raise InputError("CORRECTION_STALE: source PDF hash differs.")
    current = {r.reference_id:r for r in doc.references}
    seen = set()
    for change in edits.changes:
        key = change.reference_id
        pair = _REF.fullmatch(change.corrected)
        if (key in seen or key not in current or current[key].raw_callout != change.original
                or not change.reason.strip() or not pair or pair[1] == "?"):
            raise InputError("CORRECTION_INVALID: check ID, original, corrected pair and reason.")
        seen.add(key)
        current[key] = current[key].model_copy(update=dict(
            raw_callout=change.corrected, target_detail=pair[1], target_sheet=pair[2]))
    return edits.changes, list(current.values())


def _context(doc, requested, indexes, edits):
    sheets = {}
    for page in doc.pages:
        if page.sheet_id:
            sheets.setdefault(page.sheet_id, []).append(page.page_number)
    return PDFContext(
        symbol_model=doc.symbol_model, symbol_threshold=doc.symbol_threshold,
        symbol_reviews=[s for p in doc.pages for s in p.symbols],
        file=doc.file, sha256=doc.sha256, pages_total=len(doc.pages),
        pages_with_text=sum(bool(p.lines) for p in doc.pages),
        pages_identified=sum(bool(p.sheet_id) for p in doc.pages),
        review_candidates=sum(a.review_candidate for p in doc.pages for a in p.annotations),
        register_requested=requested, requested_indexes=indexes, corrections=edits,
        locations={r.reference_id:r.location for r in doc.references}, sheet_pages=sheets,
        page_warnings={str(p.page_number):p.warnings for p in doc.pages if p.warnings})


def _review_text(doc, context, report):
    lines = ["# PDF review · " + _escape(doc.file), "",
             f"Text on **{context.pages_with_text}/{context.pages_total}** pages · "
             f"Identified **{context.pages_identified}/{context.pages_total}** sheets · "
             f"**{context.review_candidates}** native markup candidates", "",
             "Only supported text patterns are checked. Scans, flattened markups and "
             "unrecognized symbols may be missing. Verify coverage against the original.", ""]
    if doc.symbol_model:
        stacks=[s for s in context.symbol_reviews if not s.elevation]
        accepted = sum(s.accepted for s in stacks)
        lines += [f"Stacked symbols · **{accepted}** retained out of {len(stacks)} pairs.",
                  "S identifiers are visual candidates. A slash joins the two printed rows. "
                  "Check the source and rejected pairs in extraction.json before relying on the list.", ""]
        if doc.elevations:
            arrows=[s for s in context.symbol_reviews if s.elevation and s.accepted]
            lines += [f"## Elevation references ({len(arrows)})","",
                      "Directions follow the displayed page. Check each arrow against the number inside its tab or outside the tip.",
                      "", "| Page | Evidence | Printed pair | Direction | Head |","|---|---|---|---|---|"]
            for s in arrows:
                mode="relative contrast" if s.elevation.contrast_normalized else s.elevation.head_shape
                if s.elevation.compact_method:
                    mode+=" compact "+s.elevation.compact_method
                if s.elevation.visual_score is not None:
                    mode+=f" {s.elevation.visual_score:.4f}"
                lines.append(f"| {s.page_number} | {s.reference_id} | {_escape(s.upper+'/'+s.lower)} | {s.elevation.direction} | {mode} |")
            lines.append("")
        pending = [(p,s) for p in doc.pages for s in p.symbols if s.review_reason]
        if pending:
            lines += [f"## Manual review queue ({len(pending)})", "",
                      "These pairs are excluded from verdicts. Verify them on the original sheet.", "",
                      "| Page | Source | Candidate | Score | Left, top | Reason |",
                      "|---|---|---|---:|---|---|"]
            for p,s in pending:
                score=s.patch_score if s.review_reason=="PATCH_REVIEW" and s.patch_score is not None else s.score
                x,y = s.view_bbox[:2]
                lines.append(f"| {p.page_number} | {_escape(p.sheet_id or '?')} | "
                             f"{_escape(s.upper+'/'+s.lower)} | {score:.3f} | "
                             f"{x:.1%}, {y:.1%} | {s.review_reason} {s.elevation.direction if s.elevation else ''} |")
            lines.append("")
    risers = [span for p in doc.pages for i,(_,_,span) in enumerate(riser_hints(p),1)
              if f"P{p.page_number:03d}-H{i:03d}" not in doc.review_actions]
    if risers:
        lines += ["## Riser text for review", "",
                  "Aligned text only. These triples were excluded from the automatic checks.", ""]
        for span in risers:
            x,y=span.view_bbox[:2]
            lines.append(f"- PDF page {span.page_number} · {_escape(span.text)} · {x:.1%} left, {y:.1%} top")
        lines.append("")
    if report is None:
        lines += ["> **NOT_CHECKED** · No unambiguous sheet ID. Review extraction.json.", ""]
    else:
        lines += [" · ".join(f"**{key}** {v}" for key,v in report.summary.items()), "",
                  "## Reference locations", "",
                  "| ID | Source | PDF text | Location on displayed page | Rule |",
                  "|---|---|---|---|---|"]
        for finding in report.results:
            pos = context.locations[finding.reference_id]
            x,y = pos.view_bbox[:2]
            lines.append(f"| {finding.reference_id} | {_escape(finding.source_sheet)} | "
                         f"{_escape(pos.text)} | PDF page {pos.page_number}, "
                         f"{x:.1%} from left, {y:.1%} from top | {finding.code} |")
    if context.corrections:
        lines += ["", "## Manual transcriptions", ""]
        for edit in context.corrections:
            lines.append(f"- {edit.reference_id} · {_escape(edit.original)} → "
                         f"{_escape(edit.corrected)} · {_escape(edit.reason)}")
    lines += ["", "## Coverage and native markups", ""]
    for page in doc.pages:
        lines.append(f"- PDF page {page.page_number} · {_escape(page.sheet_id or 'Unidentified')} "
                     f"· {len(page.details)} indexed details · "
                     + (", ".join(page.warnings) or "No parser warnings"))
        for note in page.annotations:
            if note.review_candidate:
                area = ("highlight region" if note.target_bbox else
                        "leader tip" if note.leader_tip else "target unknown")
                lines.append(f"  - {note.subtype} ({area}) · {_escape(note.contents)}")
    lines += ["", "Open extraction.json for source boxes, fragments and annotation geometry.",
              "", "Source SHA-256 " + doc.sha256, ""]
    if report:
        lines.append(markdown(report))
    return "\n".join(lines) + "\n"


def check_pdf(doc: Extraction, *, complete_register: bool = False, complete_indexes=(),
              corrections: str | Path | None = None) -> Review:
    if not isinstance(complete_register, bool) or isinstance(complete_indexes, str):
        raise InputError("Supply a boolean and a sequence of sheet IDs.")
    indexes = sorted({sheet_key(key) for key in complete_indexes})
    edits, reviewed = _edits(doc,corrections)
    context = _context(doc,complete_register,indexes,edits)
    unknown = set(indexes) - set(context.sheet_pages)
    if unknown:
        raise InputError("Unknown complete index: " + ", ".join(sorted(unknown)))
    gaps = context.pages_identified != context.pages_total or any(
        set(p.warnings).intersection({"VERIFY_CORNER_ID","VERIFY_OCR_ID","NO_TEXT"}) for p in doc.pages)
    warnings = ["VERIFY_SYMBOL_CANDIDATES" if doc.symbol_model else "PDF_TEXT_SCOPE_ONLY"]
    if doc.review_digest:
        warnings.append("MANUAL_REVIEW_APPLIED")
    if gaps:
        warnings.append("REGISTER_COVERAGE_GAP")
    if context.page_warnings:
        warnings.append("REVIEW_PAGE_WARNINGS")
    usable = [p for p in doc.pages if p.sheet_id]
    complete = set()
    for p in usable:
        if p.sheet_id in indexes:
            if len(context.sheet_pages[p.sheet_id]) != 1 or not p.details or p.warnings:
                warnings.append("INDEX_NOT_CONFIRMED_" + p.sheet_id)
            else:
                complete.add(p.sheet_id)
    def references(rows):
        return _csv("reference_id source_sheet target_sheet target_detail raw_callout",
                    [(r.reference_id,r.source_sheet,r.target_sheet,r.target_detail,r.raw_callout)
                     for r in rows])

    files = {
        "extraction.json": doc.model_dump_json(indent=2) + "\n",
        "sheets.csv": _csv("sheet_id title revision detail_index_complete",
                           [(p.sheet_id,p.title,p.revision,str(p.sheet_id in complete).lower())
                            for p in usable]),
        "details.csv": _csv("sheet_id detail_id title",
                            [(p.sheet_id,d.detail_id,d.title) for p in usable for d in p.details]),
        "references.csv": references(reviewed),
    }
    if edits:
        warnings.append("MANUAL_TRANSCRIPTIONS")
        files["references-original.csv"] = references(doc.references)
        files["corrections.json"] = ReviewEdits(sha256=doc.sha256,changes=edits).model_dump_json(indent=2)+"\n"
    report = None
    if usable:
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            for key, value in files.items():
                if key.endswith(".csv"):
                    (base/key).write_bytes(value.encode())
            reg = load_register(base/"sheets.csv",base/"details.csv",
                                complete_register=complete_register and not gaps)
            checked = check_references(reg,load_references(base/"references.csv"))
        result = dict(checked)
        if doc.elevations:
            result["scope"] = "Explicit text, stacked symbols and cardinal elevation arrows. Verify legends and source locations."
        elif doc.symbol_model:
            result["scope"] = "Explicit text and proposed stacked references. Review symbol locations manually."
        else:
            result.pop("scope")
        result["warnings"] = checked.warnings + warnings
        report = PDFReport(**result,pdf=context)
        files["report.json"] = report.model_dump_json(indent=2) + "\n"
    files["report.md"] = _review_text(doc,context,report)
    return Review(report=report,files=files)
