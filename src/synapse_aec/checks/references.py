import re

from ..models import Evidence, Finding, Reference, References, Register, Report, Rule, Status
from ..registry import Index, has_identifier, sheet_key

# Only compare the unambiguous, single-line detail/sheet format.
_PAIR = re.compile(r"([\w.-]+)[ \t\u00a0]*/[ \t\u00a0]*([\w.‐‑‒–—−\u00ad-]+)")


def _check(reg: Register, idx: Index, ref: Reference, filename: str) -> Finding:
    source, target, detail = ref.source_sheet, ref.target_sheet, ref.target_detail
    sheet_file = reg.inputs["sheets"].file
    detail_file = reg.inputs["details"].file
    evidence = [Evidence(file=filename, line=ref.line, field="raw_callout")]
    observed = []
    origin = sheet = None

    def finish(code: Rule, action: str) -> Finding:
        status: Status = "UNKNOWN"
        if code == "REF_FOUND":
            status = "PASS"
        elif code in {"DETAIL_MISSING", "SHEET_MISSING"}:
            status = "FAIL"
        return Finding(**dict(ref), evidence=evidence, observed_detail_ids=observed,
                       source_revision=origin.revision if origin else None,
                       target_revision=sheet.revision if sheet else None,
                       source_title=origin.title if origin else None,
                       target_title=sheet.title if sheet else None,
                       target_detail_index_complete=sheet.detail_index_complete if sheet else None,
                       status=status, code=code, requires_human_review=status != "PASS",
                       recommendation=action)

    def locate(key: str):
        rows = idx.sheets.get(key, [])
        if not rows:
            evidence.append(Evidence(file=sheet_file, field="sheet_id"))
        for s in rows:
            evidence.append(Evidence(file=sheet_file, field="sheet_id", line=s.line))
        return rows

    def ambiguous(rows):
        return len(rows) > 1 or rows[0].revision in {"", "?"}

    origins = locate(source)
    if not origins:
        return finish("SOURCE_UNRESOLVED", "Identify the source sheet in the issued register.")
    if ambiguous(origins):
        return finish("AMBIGUOUS_SHEET", f"Confirm the applicable source revision for {source}.")
    origin = origins[0]

    raw_pair = _PAIR.fullmatch(ref.raw_callout.strip())
    if not raw_pair or not all(has_identifier(part) for part in (target, detail, *raw_pair.groups())):
        return finish("CALLOUT_UNRESOLVED", f"Read the original callout on {source} and confirm both IDs.")
    conflicts = []
    if raw_pair[1] != detail:
        conflicts.append("target_detail")
    if sheet_key(raw_pair[2]) != target:
        conflicts.append("target_sheet")
    if conflicts:
        evidence.extend(Evidence(file=filename, line=ref.line, field=field) for field in conflicts)
        return finish("CALLOUT_CONFLICT", f"Reconcile the text on {source} with both target fields.")

    targets = locate(target)
    if not targets:
        if reg.complete_register:
            return finish("SHEET_MISSING", f"Verify the callout on {source} and the issue list for {target}.")
        return finish("REGISTER_INCOMPLETE", f"Obtain the full issue list before ruling out {target}.")
    if ambiguous(targets):
        return finish("AMBIGUOUS_SHEET", f"Confirm the applicable target revision for {target}.")

    sheet = targets[0]
    evidence.append(Evidence(file=sheet_file, line=sheet.line, field="detail_index_complete"))
    matches = idx.details.get((target, detail), [])
    checked = matches or idx.by_sheet.get(target, [])
    observed.extend(d.detail_id for d in checked)
    evidence.append(Evidence(file=detail_file, lines=[d.line for d in checked], field="detail_id"))
    if len(matches) > 1:
        return finish("AMBIGUOUS_DETAIL", f"Resolve duplicate entries for {detail}/{target}.")
    if matches:
        return finish("REF_FOUND", "One supplied entry matches. Verify design intent separately.")
    if sheet.detail_index_complete:
        return finish("DETAIL_MISSING", f"Check the callout on {source} and the issued detail list for {target}.")
    return finish("INDEX_INCOMPLETE", f"Obtain the full detail index for {target} and recheck {detail}.")


def check_references(register: Register, refs: References) -> Report:
    idx = Index.build(register.sheets, register.details)
    results = [_check(register, idx, ref, refs.info.file) for ref in refs.rows]
    counts = {"PASS": 0, "FAIL": 0, "UNKNOWN": 0}
    for result in results:
        counts[result.status] += 1
    warnings = [] if results else ["NO_REFERENCES"]
    if register.duplicates:
        warnings.append("DUPLICATE_KEYS")
    return Report(inputs={**register.inputs, "references": refs.info},
                  complete_register=register.complete_register, duplicates=register.duplicates,
                  summary=counts, results=results, warnings=warnings)
