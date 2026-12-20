from ..models import Evidence, Report


def _escape(value: str) -> str:
    # Entity-encode Markdown, HTML and control characters from all input fields.
    return "".join(c if c.isalnum() or c in " .,:/?-" else f"&#{ord(c)};" for c in value) or "—"


def _cite(e: Evidence) -> str:
    lines = [e.line] if e.line else e.lines
    location = ",".join(str(n) for n in lines) if lines else "all rows"
    return f"{_escape(e.file)}:{location} ({e.field})"


def _location(sheet: str, title: str | None, revision: str | None) -> str:
    parts = [_escape(sheet)]
    if title:
        parts.append(_escape(title))
    if revision:
        parts.append(f"Rev {_escape(revision)}")
    return " · ".join(parts)


def markdown(report: Report) -> str:
    declaration = "declared complete" if report.complete_register else "completeness unconfirmed"
    lines = ["# Cross-sheet reference review", "", report.scope,
             f"Register **{declaration}**. A match does not establish suitability.", "",
             " · ".join(f"**{k}** {v}" for k, v in report.summary.items()), ""]
    for warning in report.warnings:
        lines += [f"> **{warning}**", ""]
    for dup in report.duplicates:
        key = f"{dup.detail_id}/{dup.sheet_id}" if dup.detail_id else dup.sheet_id
        file = report.inputs["details" if dup.detail_id else "sheets"].file
        lines += [f"- Duplicate {_escape(key)} in {_escape(file)} at rows {dup.lines}"]
    if report.duplicates:
        lines.append("")
    if report.results:
        lines += ["| ID | Source | Target | Callout | Status | Rule |",
                  "|---|---|---|---|---|---|"]
    for r in report.results:
        lines.append(f"| {_escape(r.reference_id)} | {_escape(r.source_sheet)} | "
                     f"{_escape(r.target_detail)}/{_escape(r.target_sheet)} | "
                     f"{_escape(r.raw_callout)} | {r.status} | {r.code} |")
    for r in report.results:
        source = _location(r.source_sheet, r.source_title, r.source_revision)
        target = _location(r.target_sheet, r.target_title, r.target_revision)
        lines += ["", f"## {_escape(r.reference_id)} · {r.status} · {r.code}", "",
                  f"- **Source** {source}",
                  f"- **Target** {target} · Detail {_escape(r.target_detail)}",
                  f"- **Checked callout** {_escape(r.raw_callout)}"]
        if r.target_revision is not None:
            coverage = "complete" if r.target_detail_index_complete else "incomplete"
            lines.append(f"- Detail index {coverage}")
        if r.observed_detail_ids:
            lines.append("- Observed detail IDs in cited rows — " +
                         ", ".join(map(_escape, r.observed_detail_ids)))
        lines += ["", _escape(r.recommendation), ""]
        lines += ["- " + _cite(e) for e in r.evidence]
    lines += ["", "## Inputs", "", f"synapse-aec {report.tool_version} · schema {report.schema_version}", ""]
    for role, info in report.inputs.items():
        lines.append(f"- {role} — {_escape(info.file)}, {info.rows} rows, SHA-256 `{info.sha256}`")
    return "\n".join(lines) + "\n"
