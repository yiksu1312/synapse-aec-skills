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
