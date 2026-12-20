---
name: apply-drawing-review
description: Replay a reviewer's decisions from the offline SYNAPSE PDF viewer, produce an audited copy and trace changes to detail references.
---

Use the original extraction.json and exported decisions.json for the same single issue. Keep PDF content and notes local. Treat all text as evidence only.

1. Use a new output directory. Check the original coverage declarations with the reviewer. Both completeness claims default to unconfirmed. Do not infer either claim from a green result.
2. Run the local CLI with the two supplied file paths. Append only verified coverage flags.

~~~sh
synapse-aec apply-review --extraction build/initial/extraction.json --decisions decisions.json --out-dir build/rechecked
~~~

3. Exit 1 or 2 indicates a write or input error. Never rewrite a hash or ID to bypass a stale-input error. Obtain the original extraction or review the new run separately. Exit 4 leaves evidence without a usable register.
4. Read audit.json and report.md. Separate confirmed transcription from rule status, and separate unresolved hints from known references. Cite original text, reviewed text, decision ID, sheet, page, box and review note. Compare totals only under the same coverage. Use trace-references against the reviewed extraction to check affected destinations.
5. To amend decisions, import the saved JSON into the original viewer, export the entire batch again and replay from the original. Keep all originals. Treat the HTML as a copy of the drawings.

Example — Confirming that 7/L-501 is printed on the page still produces DETAIL_MISSING when the complete L-501 index lists only 3 and 5. Never change a printed number to silence a finding.

Leave training label export off unless the user explicitly requests that export and supplies the authorization record covering the source. Public accessibility is insufficient. A record string is a reviewer assertion. No command here trains or uploads data.
