"""Run the documented, fixed smoke scenarios using the installed CLI."""
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copytree
import sys

def smoke():
    with TemporaryDirectory() as folder:
        work = Path(folder)
        installed = Path(sys.prefix) / "share" / "synapse-aec"
        copytree(installed / "examples", work / "examples")
        skill_docs = list((installed / "skills").glob("*/SKILL.md"))
        if len(skill_docs) != 6:
            raise RuntimeError("Expected six installed skills")
        actions = [
            "check-references --sheets examples/harbor-park/sheets.csv --details examples/harbor-park/details.csv --references examples/harbor-park/references.csv --out-dir build/skill-demo",
            "check-pdf --pdf examples/pdf/harbor.pdf --out-dir build/pdf-review",
            "check-pdf --pdf examples/pdf/link-audit.pdf --second-look --out-dir build/link-source",
            "audit-links --pdf examples/pdf/link-audit.pdf --extraction build/link-source/extraction.json --out-dir build/jumps",
            "check-pdf --pdf examples/pdf/mixed-elevations.pdf --elevations --second-look --viewer --out-dir build/elevations",
            "locate-heads --pdf examples/pdf/raster-heads.pdf --page 1 --region 80 226 760 380 --out-dir build/scan",
            "locate-heads --adaptive --pdf examples/pdf/willow.pdf --page 1 --region 73 227 782 356 --out-dir build/willow",
            "locate-heads --focus-plus --pdf examples/pdf/willow.pdf --page 1 --region 73 227 782 356 --out-dir build/focus",
            "read-raster --png examples/low31.png --dpi 108 --out-dir build/low31",
            "check-pdf --symbols --pdf examples/pdf/site-0009.pdf --out-dir build/trace-input",
            "trace-references --extraction build/trace-input/extraction.json --sheet L-612 --detail 05 --out-dir build/trace-result",
            "check-pdf --pdf examples/pdf/cedar.pdf --elevations --out-dir build/cedar",
            "trace-path --extraction build/cedar/extraction.json --reference P001-E001 --views examples/pdf/cedar.views.json --out-dir build/cedar-path",
            "suggest-views --pdf examples/pdf/cedar.pdf --extraction build/cedar/extraction.json --out-dir build/frames",
            "frame-candidates --pdf examples/pdf/cedar.pdf --page 2 --out-dir build/frame31",
        ]
        for cmd in actions:
            subprocess.run([str(Path(sys.executable).parent / ("synapse-aec.exe" if sys.platform=="win32" else "synapse-aec")), *cmd.split()], cwd=work, check=True)
        subprocess.run([sys.executable, str(Path(__file__).resolve().with_name("demo.py")), str(work / "roundtrip")], cwd=work, check=True)
        for name in ("roundtrip/initial/review.html", "build/focus/locations.html", "build/frames/views.html"):
            html = (work / name).read_text(encoding="utf-8")
            if ('<html lang="en">' not in html or html.count('id="language"') != 1
                    or "__LANGUAGE_JS__" in html or "function bindLanguage(" not in html):
                raise RuntimeError(f"Missing bilingual UI in {name}")
        if os.environ.get("SYNAPSE_TEST_BROWSER") == "1":
            subprocess.run(["node", str(Path(__file__).resolve().with_name("check_language.cjs"))],
                           cwd=work, check=True)
        print(f"Installed smoke passed, {len(skill_docs)} skills, {len(actions)} CLI checks and simulated review")

if __name__ == "__main__":
    smoke()
