import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.test_checks import DEMO, ROOT


class CLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "报告 folder"
        self.common = ["--sheets", DEMO / "sheets.csv", "--details", DEMO / "details.csv"]
        self.args = ["check-references", *self.common, "--references", DEMO / "references.csv",
                     "--out-dir", self.base]

    def cli(self, code, *args):
        proc = subprocess.run(["synapse-aec", *args], cwd=self.base.parent,
                              capture_output=True, timeout=20)
        self.assertEqual(proc.returncode, code, proc.stderr)
        self.assertNotIn(b"Traceback", proc.stderr)
        return proc

    def test_register(self):
        path = self.base / "register.json"
        self.cli(0, "register", *self.common, "--out", path)
        data = json.loads(path.read_bytes())
        self.assertEqual(len(data["sheets"]), 5)
        self.assertEqual(len(data["details"]), 4)
        self.assertFalse(data["complete_register"])

    def test_module_entry_point(self):
        proc = subprocess.run([sys.executable, "-m", "synapse_aec", *self.args],
                              capture_output=True, cwd=self.base.parent, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(b"PASS 3 | FAIL 1 | UNKNOWN 3", proc.stdout)

    def test_no_references_cli(self):
        refs = self.base.parent / "empty.csv"
        refs.write_bytes((DEMO / "references.csv").read_bytes().splitlines()[0])
        self.args[-3] = refs
        proc = self.cli(0, *self.args, "--fail-on-findings")
        self.assertIn(b"NO_REFERENCES", proc.stdout)
        report = json.loads((self.base / "report.json").read_bytes())
        self.assertEqual(report["results"], [])
        self.assertEqual(report["warnings"], ["NO_REFERENCES"])

    def test_complete_and_repeat(self):
        self.cli(0, *self.args, "--complete-register")
        js, md = self.base / "report.json", self.base / "report.md"
        original = js.read_bytes(), md.read_bytes()
        data = json.loads(original[0])
        self.assertEqual(data["summary"], dict(PASS=3, FAIL=2, UNKNOWN=2))
        self.assertEqual(data["inputs"]["references"]["sha256"],
                         hashlib.sha256((DEMO / "references.csv").read_bytes()).hexdigest())
        self.assertNotIn(str(ROOT).encode(), original[0])
        self.assertIn(b"references.csv:3", original[1])
        self.cli(3, *self.args, "--complete-register", "--overwrite", "--fail-on-findings")
        self.assertEqual(original, (js.read_bytes(), md.read_bytes()))

    def test_existing_second_file(self):
        self.base.mkdir()
        path = self.base / "report.md"
        path.write_bytes(b"keep")
        self.cli(1, *self.args)
        self.assertEqual(path.read_bytes(), b"keep")
        self.assertFalse((self.base / "report.json").exists())

    def test_default(self):
        self.cli(0, *self.args)
        data = json.loads((self.base / "report.json").read_bytes())
        self.assertEqual(data["summary"], dict(PASS=3, FAIL=1, UNKNOWN=3))
        self.assertEqual(data["results"][2]["code"], "REGISTER_INCOMPLETE")

    def csv_report(self, rows, *flags):
        for table, data in (
            ("sheets", ["C-101,Grading,B,false", "S-201,Framing,B,false",
                        "M-101,Mechanical,A,false", "E-201,Power,B,false",
                        "P-101,Plumbing,A,false", "S-501,Footings,B,true",
                        "M-502,Supports,B,false"]),
            ("details", ["S-501,07,Equipment pad"]),
            ("references", [f"R{i},{row}" for i, row in enumerate(rows, 1)]),
        ):
            name = table + ".csv"
            header = (DEMO / name).read_text(encoding="utf8").splitlines()[0]
            (self.base.parent / name).write_text("\n".join([header, *data]), encoding="utf8")
        self.cli(0, "check-references", "--sheets", "sheets.csv", "--details", "details.csv",
                 "--references", "references.csv", "--out-dir", self.base, "--overwrite", *flags)
        md = (self.base / "report.md").read_text(encoding="utf8")
        return md.partition("| ID | Source |")[0], json.loads((self.base / "report.json").read_bytes())

    def test_shared_targets_across_disciplines(self):
        rows = ["M-101,S-501,7,7/S-501", "E-201,S-501,7,7/S-501",
                "P-101,M-502,1,1/M-502", "S-201,M-502,2,2/M-502",
                "C-101,E-601,2,2/E-601", "M-101,E-601,3,3/E-601"]
        partial, data = self.csv_report(rows)
        self.assertEqual(data["summary"], {"PASS": 0, "FAIL": 2, "UNKNOWN": 4})
        for term in ("7/S-501", "DETAIL_MISSING", "INDEX_INCOMPLETE", "REGISTER_INCOMPLETE"):
            self.assertIn(term, partial)
        complete, data = self.csv_report(rows, "--complete-register")
        self.assertEqual(data["summary"], {"PASS": 0, "FAIL": 4, "UNKNOWN": 2})
        self.assertIn("SHEET_MISSING", complete)
        self.assertNotIn("REGISTER_INCOMPLETE", complete)
        self.assertEqual(complete, self.csv_report(rows[::-1], "--complete-register")[0])

    def test_distinct_sources_and_exact_detail_ids(self):
        heading, data = self.csv_report([
            "C-101,S-501,7,7/S-501", "c-101,S-501,7,7/S-501",
            "M-101,S-501,07,07/S-501", "S-201,S-501,07,07/S-501",
            "P-101,S-501,007,007/S-501", "E-201,S-501,7,07/S-501",
        ])
        self.assertEqual(data["summary"], {"PASS": 2, "FAIL": 3, "UNKNOWN": 1})
        self.assertNotIn("S-501", heading)

    def test_shared_targets_are_bounded_and_keep_evidence(self):
        rows = [f"{s},C-50{n},2,2/C-50{n}"
                for n in range(6) for s in ("P-101", "E-201")]
        rows += [f"{s},C-505,9,9/C-505" for s in ("S-201", "M-101", "m-101")]
        heading, data = self.csv_report(rows)
        self.assertIn("5 of 6", heading)
        self.assertIn("C-505 · 4 source sheets · E-201, M-101, P-101 (+1 more)", heading)
        self.assertNotIn("C-504", heading)
        self.assertEqual(len(data["results"]), len(rows))
        self.assertIn("C-504", (self.base / "report.md").read_text(encoding="utf8"))

    def test_unknown_only(self):
        refs = self.base.parent / "partial.csv"
        rows = (DEMO / "references.csv").read_bytes().splitlines()
        refs.write_bytes(b"\n".join([rows[0], rows[3]]))
        self.args[-3] = refs
        self.cli(0, *self.args, "--fail-on-findings")
        self.assertIn(b"REGISTER_INCOMPLETE", (self.base / "report.md").read_bytes())

    def test_input_error(self):
        self.cli(2, "register")
        self.cli(2, *self.args, "--complete")
        bad = self.base.parent / "bad.csv"
        bad.write_bytes(b"no,fields")
        self.args[-3] = bad
        self.assertIn(b"bad.csv:1", self.cli(2, *self.args).stderr)
        self.assertFalse(self.base.exists())

    def test_protect_input(self):
        path = self.base.parent / "source.csv"
        original = (DEMO / "sheets.csv").read_bytes()
        path.write_bytes(original)
        self.common[1] = path
        self.cli(2, "register", *self.common, "--out", path, "--overwrite")
        self.assertEqual(original, path.read_bytes())
