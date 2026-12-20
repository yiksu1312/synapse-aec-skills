"""Run the documented example without relying on a current working directory."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_checks import DEMO, ROOT


class SkillExample(unittest.TestCase):
    def test_documented_command(self):
        skill = ROOT / "skills" / "check-sheet-references" / "SKILL.md"
        text = skill.read_text(encoding="utf-8")
        self.assertIn("name: check-sheet-references", text)
        args = ["synapse-aec", "check-references", "--sheets", "examples/harbor-park/sheets.csv",
                "--details", "examples/harbor-park/details.csv", "--references",
                "examples/harbor-park/references.csv", "--out-dir", "build/skill-demo"]
        self.assertIn("~~~sh\n" + " ".join(args) + "\n~~~", text)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            shutil.copytree(DEMO, folder / "examples" / "harbor-park")
            proc = subprocess.run(args, cwd=folder, capture_output=True, timeout=20)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = folder / "build" / "skill-demo"
            report = json.loads((out / "report.json").read_bytes())
            expected = json.loads((DEMO / "expected.json").read_bytes())["partial"]
            self.assertFalse(report["complete_register"])
            self.assertEqual({r["reference_id"]: [r["status"], r["code"]]
                              for r in report["results"]}, expected)
            self.assertIn(b"REGISTER_INCOMPLETE", (out / "report.md").read_bytes())
