"""Optional CSV report comparison. The current issue is always checked independently."""
import json
import re
from collections import Counter
from hashlib import sha256
from pathlib import Path

from ..adapters.csv_input import InputError
from ..models import Finding, Report
from ..registry import sheet_key
from . import _escape


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _load(path: Path) -> tuple[Report, str]:
    try:
        if not path.is_file():
            raise ValueError("not a file")
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
        if not isinstance(data, dict) or data.get("schema_version") != "0.1" or not data.get("tool_version"):
            raise ValueError("unsupported version")
        previous = Report.model_validate(data)
        counts = Counter(row.status for row in previous.results)
        if (set(previous.inputs) != {"sheets", "details", "references"}
                or any(f.rows < 0 or not re.fullmatch("[0-9a-f]{64}", f.sha256)
                       for f in previous.inputs.values())
                or previous.inputs["references"].rows != len(previous.results)
                or previous.summary != {k: counts[k] for k in ("PASS", "FAIL", "UNKNOWN")}):
            raise ValueError("inconsistent totals")
        seen = set()
        for row in previous.results:
            ref = row.reference_id
            if not ref or ref in seen or ref != row.raw.reference_id.strip():
                raise ValueError("invalid reference ID")
            seen.add(ref)
            if (row.line < 2 or not row.evidence
                    or row.requires_human_review != (row.status != "PASS")
                    or row.source_sheet != sheet_key(row.raw.source_sheet)
                    or row.target_sheet != sheet_key(row.raw.target_sheet)
                    or row.raw_callout != row.raw.raw_callout
                    or row.target_detail != row.raw.target_detail.strip()
                    or (row.status == "PASS") != (row.code == "REF_FOUND")
                    or (row.status == "FAIL") != (row.code in {"SHEET_MISSING", "DETAIL_MISSING"})):
                raise ValueError("inconsistent finding")
        return previous, sha256(raw).hexdigest()
    except (OSError, ValueError, RecursionError) as exc:
        raise InputError(f"{path.name}: expected a valid check-references report.json "
                         "with unique reference IDs and consistent results.") from exc


def _change(old: Finding | None, new: Finding | None) -> str:
    if new is None:
        return "Not listed"
    if old is None:
        return {"PASS": "Added", "FAIL": "New failure", "UNKNOWN": "Review"}[new.status]
    # A reused ID does not prove that an old problem was corrected.
    if (old.source_sheet, old.target_sheet, old.target_detail) != (
            new.source_sheet, new.target_sheet, new.target_detail):
        return "Review"
    if new.status == "UNKNOWN" or (old.status == "UNKNOWN" and new.status == "FAIL"):
        return "Review"
    if new.status == "FAIL":
        return "Still failing" if old.status == "FAIL" else "New failure"
    return {"FAIL": "Resolved", "UNKNOWN": "Now matched", "PASS": ""}[old.status]


def _cell(row: Finding | None) -> str:
    if row is None:
        return "—"
    target = f"{_escape(row.target_detail)}/{_escape(row.target_sheet)}"
    return f"{_escape(row.source_sheet)} → {target} · {row.status} {row.code} · line {row.line}"


def comparison(path: Path, report: Report) -> list[str]:
    previous, digest = _load(path)
    before = {r.reference_id: r for r in previous.results}
    after = {r.reference_id: r for r in report.results}
    lines = ["## Revision comparison", "",
             f"Baseline {_escape(path.name)} · SHA-256 `{digest}`", "",
             "Compare stable IDs from the same project. New failures may reflect better coverage. "
             "Only FAIL → PASS on the same source and target counts as resolved.", ""]
    if previous.complete_register != report.complete_register:
        lines += ["> Register completeness changed. Check the issue lists before drawing conclusions.", ""]
    if not before and not after:
        return lines + ["No references in either issue. No comparison possible.", ""]
    if before and after and before.keys().isdisjoint(after):
        lines += ["> No reference IDs overlap. Check the project and ID mapping.", ""]
    rows = []
    counts = Counter()
    for ref in sorted(before.keys() | after.keys()):
        old, new = before.get(ref), after.get(ref)
        change = _change(old, new)
        if change:
            counts[change] += 1
            rows.append(f"| {_escape(ref)} | {change} | {_cell(old)} | {_cell(new)} |")
    if not rows:
        return lines + ["No changes or open findings in the supplied references.", ""]
    order = ("New failure", "Still failing", "Resolved", "Review", "Not listed", "Added", "Now matched")
    lines += [" · ".join(f"**{k}** {counts[k]}" for k in order if counts[k]), "",
              "| ID | Change | Previous | Current |", "|---|---|---|---|"]
    return lines + rows + [""]
