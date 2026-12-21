# SYNAPSE AEC Skills

[中文](README.zh-CN.md) · [Public Alpha 0.10.2a5](docs/alpha.md) · [Downloads](https://github.com/yiksu1312/synapse-aec-skills/releases/tag/v0.10.2a5) · [CI](https://github.com/yiksu1312/synapse-aec-skills/actions/workflows/alpha.yml)

Find a detail reference in a drawing, check it against the visible sheet, save a correction and trace every extracted reference to that detail. Six skill guides work with one local Python CLI.

**For human-assisted review only.** Independent blind review is pending on 8 of 8 pages and all 310 candidates. A green result describes the supplied records. Missing markers, incomplete registers and stale PDF text can hide errors. A qualified reviewer must check the original sheets before making decisions.

![Correcting 8/L-501 to 3/L-501 on the plan and opening the detail on page two](docs/review-en.gif)

## Compare two drawing issues

Run `check-references` on the current CSVs with a fresh output folder. Add `--previous-report previous/report.json` for the same project with stable reference IDs. In `report.md`, see which references still fail, which now match and which sheets share a problem. Missing or reassigned IDs never count as fixes. [Example and limits](docs/alpha.md)

## Viewer language

The three offline viewers start in English the first time. Select **中文** or **English** in the header. The next time you open a viewer, it uses your last choice wherever the browser shares local storage. The preference stores only the language code. Export your review before closing.

If the browser blocks or clears local storage, the viewer starts in English and the switch still works. Some browsers isolate local files, so you may need to select a language once per file. After upgrading, regenerate the HTML in a new output folder to use this feature.

## Try a two-page drawing

Use Python 3.12 from the root of the downloaded source or Git checkout. The fictional [drawing](examples/pdf/review-lab.pdf) shows **3/L-501** on page one. Its stale text layer says **8/L-501**. The demo simulates a correction on this exact file and checks that the destination is page two.

~~~sh
python -m venv .venv
~~~

| Shell | Activate |
|---|---|
| PowerShell | `.\.venv\Scripts\Activate.ps1` |
| bash / zsh | `source .venv/bin/activate` |

~~~sh
python -m pip install -c constraints.txt ".[viewer,locate]"
python scripts/demo.py build/review-lab
~~~

Open `build/review-lab/initial/review.html` to inspect the visible mark. Compare `initial/report.json` (one UNKNOWN) with `reviewed/report.json` (one PASS) inside the run folder. The reverse lookup in `trace/trace.json` should link page two to one source on page one. Use a new folder on every run. For a real review export your own decisions and use [apply-drawing-review](skills/apply-drawing-review/SKILL.md).

## Inspect elevation markers

~~~sh
synapse-aec locate-heads --focus-plus --pdf examples/pdf/willow.pdf --page 1 --region 73 227 782 356 --out-dir build/focus
~~~

Open `build/focus/locations.html` and switch to all candidates. The experimental Plus list lives in `priority-plus.json` under `ids`. It leaves the original priority flags in the HTML and JSON intact. Compare IDs and check the rest of the page manually. A shape match gives no assurance that its text or direction was read correctly. Remove the example region for a whole-page pass.

## Skill guides

Follow the linked files directly or copy the desired skill directories into your host's skill directory. Keep the installed CLI on PATH. The wheel also installs guides and fixtures under `share/synapse-aec` inside the environment.

| Guide | Task |
|---|---|
| [check-sheet-references](skills/check-sheet-references/SKILL.md) | Check CSV registers and see which sheets share a missing target or need the same index, even across disciplines. |
| [review-drawing-pdf](skills/review-drawing-pdf/SKILL.md) | Inspect each reference on the original drawing in a local viewer. |
| [apply-drawing-review](skills/apply-drawing-review/SKILL.md) | Import review decisions and rerun the checks. |
| [trace-drawing-references](skills/trace-drawing-references/SKILL.md) | Find the sheets that refer to a detail. |
| [audit-pdf-links](skills/audit-pdf-links/SKILL.md) | Check where links in the PDF lead. |
| [check-elevation-references](skills/check-elevation-references/SKILL.md) | Locate elevation markers and check their references. |

## What the numbers cover

The real-sheet counts use model-assisted reference labels, sometimes called silver labels. Independent human review is **0/8 pages and 0/310 candidates**. The examples and tests are public. The real drawings, crops and full evaluation records are excluded. The eight development pages were replayed for 0.10.2a2. This interface update uses the same seven models.

| Scope | Observed result | Caveat |
|---|---|---|
| 8 development pages | 310 proposals with 32 matches, 278 extras and 1 miss. Priority had 32/3/1 and Plus had 32/1/1 in the same order. | One deferred center differed from the archived coordinates by 0.84 PDF point in both baseline and Alpha. Counts were unchanged. |
| 7 additional pages across 6 projects | Plus matched 42 of 42 suggestions and found 42 of 50 labels (84%). | First batch 18/25 already seen, frozen second batch 24/25. The pooled result is descriptive. One inn sheet yielded 13/20 with overprinted text and grid lines. |
| Rotated square stress page | Plus found 0/5. With this variant the combined count becomes 42/55. | No suggestions, so precision is undefined. Ordinary rectangles still need a new holdout. |
| View boundaries | 31/47 found, one extra. | All 16 open boundaries were missed. |
| Historical joint field checks | Compact 33/34 and 7/8 on another set. Larger regression groups 173/199 and 58/62. | Some sets overlap. Crop shifts affect results. |
| Synthetic low-resolution crops | 4,331/5,020 joint hits with 162 missed markers and 608 extras. | Same generator family. The reader assumes 108, 144 or 180 dpi, A/L/S sheet prefixes, five layouts and detail numbers 1–35. |

See [selected aggregate counts](benchmarks/summary.json) in true positive, false positive, false negative order. Whole-page matching pairs same-shape centers on the same page by increasing distance below five PDF points, at most once each. These scores cannot establish project-wide accuracy or code compliance.

## Data and distribution

Installation may need network access. Processing runs locally. Viewer files can embed whole pages even for a region. Protect exports like the input and obtain permission before training. The CLI works without Tesseract for the examples above. English OCR needs a separate Tesseract installation.

The project code and seven bundled parameter files use [Apache-2.0](LICENSE). Keep [NOTICE](NOTICE) and [third-party credits](THIRD_PARTY.md), including Blacktown City Council under CC BY 3.0 AU. [Release manifest](release-manifest.json) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changes](CHANGELOG.md) · [Roadmap](ROADMAP.md)
