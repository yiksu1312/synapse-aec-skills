# Contributing

Use a fresh Python 3.12 environment and run `python scripts/ci.py` from a clean checkout. This creates two temporary environments, runs the public tests, checks the wheel and exercises the installed commands. On Linux install Tesseract with English data for the optional OCR check. Package installation needs access to a Python package index or an equivalent local cache.

For a change, stage only the intended public files. Regenerate the manifest with `python scripts/verify_release.py --write` and stage `release-manifest.json`. Review the staged diff before running CI. Keep new examples synthetic and describe both false alarms and misses. Flag any effect on license or data provenance.

Never send actual project sheets, exported HTML, private filenames, annotations, credentials or unredacted logs. Use [security guidance](SECURITY.md) for sensitive reports.
