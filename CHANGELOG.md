# Changelog

## 0.10.2a5 · Revision comparison and shared targets

- Compare CSV reference checks with an earlier report using stable IDs. Only a FAIL that becomes PASS on the same source and target counts as resolved.
- Highlight missing targets and incomplete indexes shared by multiple sheets. The JSON format and current issue exit codes stay the same.
- Keep the six existing skills, PDF processing and blind review materials unchanged in scope.

## 0.10.2a4 · Remember viewer language

- Start in English on first use. Save the last language selected in the browser for all three viewers sharing that storage area.
- Fall back to English if the preference is missing, invalid or inaccessible. Language switching remains available when storage is blocked.
- Added offline browser checks for reloads, reopening files, switching between viewers and storage restrictions.

## 0.10.2a3 · Bilingual viewers

- All three offline viewers open in English. Switch to Chinese or back without reloading the page.
- Keep drafts, filters, review decisions and view selections while switching. Both languages export the same JSON format.
- Added installed-wheel checks for all three pages and offline browser tests at desktop and mobile widths. Updated both walkthroughs.
- Existing HTML files keep the interface embedded when they were created. Regenerate a review in a new output directory to get the language control.

## 0.10.2a2 · Public Alpha

- Prepared a distributable repository from 0.10.1 with six guides, seven unchanged parameter files, schemas and fictional inputs.
- Added a reproducible correction and reverse-lookup demo, bilingual documentation and a viewer recording.
- Replaced private evaluation dependencies with selected historical aggregates in the public checks. The public suite has 181 tests. It omits 20 tests tied to internal material and adds four packaging and scope checks.
- Expanded evaluation exclusions to 41 fingerprints and retained the training attribution. Added independent source and wheel verification on Windows and Linux.
- Experimental Plus remains a separate list. Independent human review is pending. See [limitations](README.md#what-the-numbers-cover).
