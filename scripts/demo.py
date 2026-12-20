"""Replay a simulated correction on the two-sheet synthetic sample only."""
import json
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from synapse_aec.pdf.feedback import fingerprint
from synapse_aec.pdf.models import Extraction

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples/pdf/review-lab.pdf"
DIGEST = "b4bfd2f4fe1d9c80e24ba52e836a910b7e146c1e1aaafc8e2437fb5814bd87f2"


def simulated_decision(doc):
    if doc.sha256 != DIGEST:
        raise ValueError("Only the bundled fictional sample is allowed.")
    return dict(schema_version="decisions-1", sha256=doc.sha256, extraction=fingerprint(doc),
                items=[dict(id="P001-R001", action="correct", value="3/L-501",
                            note="Simulated review of the visible callout in the fictional sample.")])


def demo(out):
    if sha256(SAMPLE.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("The synthetic sample has changed.")
    out.mkdir(parents=True, exist_ok=False)
    initial, reviewed, trace = out / "initial", out / "reviewed", out / "trace"
    def cli(*args):
        subprocess.run([sys.executable, "-m", "synapse_aec", *args], check=True)
    cli("check-pdf", "--pdf", SAMPLE, "--viewer", "--out-dir", initial)
    source = initial / "extraction.json"
    doc = Extraction.model_validate_json(source.read_bytes())
    decisions = out / "decisions.json"
    decisions.write_text(json.dumps(simulated_decision(doc), indent=2), encoding="utf-8")
    cli("apply-review", "--extraction", source, "--decisions", decisions, "--out-dir", reviewed)
    cli("trace-references", "--extraction", reviewed / "extraction.json",
        "--sheet", "L-501", "--detail", "3", "--out-dir", trace)
    before, after = [json.loads((d/"report.json").read_bytes()) for d in (initial, reviewed)]
    result = json.loads((trace / "trace.json").read_bytes())
    if (before["summary"]["UNKNOWN"] != 1 or after["summary"]["PASS"] != 1
            or result["target_pages"] != [2] or [m["page_number"] for m in result["matches"]] != [1]):
        raise RuntimeError("Unexpected synthetic round trip")
    print("SIMULATED | 8/L-501 -> 3/L-501 | target page 2 | one source on page 1")


if __name__ == "__main__":
    demo(Path(sys.argv[1] if len(sys.argv) > 1 else "build/review-lab"))
