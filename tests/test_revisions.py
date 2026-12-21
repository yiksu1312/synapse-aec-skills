"""The comparison is optional and cannot change the current issue's assessment."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path


class Revisions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.before = self.root / "old" / "report.json"

    def issue(self, folder, rows, details="1", *args, code=0, complete="true"):
        p = self.root
        (p / "s.csv").write_text(
            "sheet_id,title,revision,detail_index_complete\n"
            f"M-1,Plan,{folder},false\nP-1,Plumbing,A,false\nS-5,Supports,{folder},{complete}\n",
            encoding="utf8")
        (p / "d.csv").write_text("sheet_id,detail_id,title\n" +
            "".join(f"S-5,{k},Support\n" for k in details.split()), encoding="utf8")
        (p / "r.csv").write_text(
            "reference_id,source_sheet,target_sheet,target_detail,raw_callout\n" +
            "".join(f"{ref},{src},{sheet},{det},{det}/{sheet}\n"
                    for ref, src, sheet, det in rows), encoding="utf8")
        result = subprocess.run(["synapse-aec", "check-references", "--sheets", "s.csv",
            "--details", "d.csv", "--references", "r.csv", "--out-dir", folder, *args],
            cwd=p, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)
        return p / folder

    def compare(self, rows, details="1", *args, **kw):
        return self.issue("current", rows, details, "--previous-report", self.before,
                          *args, **kw)

    def test_changes_and_json_compatibility(self):
        rows = [("a", "M-1", "S-5", "1"), ("b", "M-1", "S-5", "2"),
                ("c", "P-1", "S-5", "3"), ("d", "M-1", "S-5", "4")]
        self.issue("old", rows)
        old = self.before.read_bytes()
        current = rows[:3][::-1] + [("e", "P-1", "S-5", "1")]
        out = self.compare(current, "2", "--fail-on-findings", code=3)
        md = (out / "report.md").read_text(encoding="utf8")
        for ref, change in [("a", "New failure"), ("b", "Resolved"),
                            ("c", "Still failing"), ("d", "Not listed"), ("e", "New failure")]:
            self.assertIn(f"| {ref} | {change} |", md)
        self.assertIn("## Shared targets", md)
        self.assertIn("## Revision comparison", md)
        self.assertEqual(old, self.before.read_bytes())
        result = (out / "report.json").read_bytes()
        self.issue("current", current, "2", "--overwrite")
        self.assertEqual(result, (out / "report.json").read_bytes())
        self.assertNotIn("## Revision comparison", (out / "report.md").read_text(encoding="utf8"))

    def test_changed_identity_and_coverage(self):
        self.issue("old", [("A", "M-1", "S-5", "07"), ("B", "P-1", "S-5", "7"),
                           ("C", "M-1", "A-9", "1"), ("D", "M-1", "Z-8", "6")],
                   "1", "--complete-register")
        out = self.compare([("A", "M-1", "S-5", "7"), ("B", "M-1", "S-5", "7"),
                            ("C", "M-1", "S-5", "1"), ("D", "M-1", "Z-8", "6")], "1 7")
        md = (out / "report.md").read_text(encoding="utf8")
        for ref in "ABCD":
            self.assertIn(f"| {ref} | Review |", md)
        self.assertNotIn("| Resolved |", md)
        self.assertIn("07/S-5", md)
        self.assertIn("REGISTER_INCOMPLETE", md)

    def test_old_report_and_empty_issue(self):
        self.issue("old", [("<x>|", "M-1", "S-5", "9")])
        data = json.loads(self.before.read_bytes())
        data["tool_version"] = "0.10.2a4"
        self.before.write_text(json.dumps(data), encoding="utf8")
        out = self.compare([])
        md = (out / "report.md").read_text(encoding="utf8")
        self.assertIn("NO_REFERENCES", md)
        self.assertIn("| &#60;x&#62;&#124; | Not listed |", md)
        self.assertNotIn("<x>", md)
        self.assertNotIn("| Resolved |", md)

    def test_review_coverage_and_stable_pass(self):
        rows = [("ok", "M-1", "S-5", "1"), ("u", "P-1", "Z-8", "1")]
        self.issue("old", rows)
        out = self.compare(rows, "1", "--complete-register")
        md = (out / "report.md").read_text(encoding="utf8")
        self.assertIn("Register completeness changed", md)
        self.assertIn("| u | Review |", md)
        self.assertIn("FAIL SHEET_MISSING", md)
        self.assertNotIn("| ok |", md.split("## Revision comparison")[1].split("## ")[0])
        out = self.compare([("other", "M-1", "S-5", "1")], "1", "--overwrite")
        self.assertIn("No reference IDs overlap", (out / "report.md").read_text(encoding="utf8"))

    def test_no_data_and_new_match(self):
        self.issue("old", [])
        out = self.compare([])
        self.assertIn("No comparison possible", (out / "report.md").read_text(encoding="utf8"))
        rows = [("r", "M-1", "S-5", "1")]
        self.issue("old", rows, "2", "--overwrite", complete="false")
        md = (self.compare(rows, "1", "--overwrite") / "report.md").read_text(encoding="utf8")
        self.assertIn("| r | Now matched |", md)
        self.assertNotIn("| Resolved |", md)

    def test_invalid_or_overwritten_baseline(self):
        rows = [("A", "M-1", "S-5", "2")]
        self.issue("old", rows)
        raw = self.before.read_bytes()
        self.issue("old", rows, "2", "--previous-report", self.before, "--overwrite", code=2)
        self.assertEqual(self.before.read_bytes(), raw)
        data = json.loads(raw)
        bad = json.dumps(dict(data, summary={})).encode()
        dup = dict(data, results=data["results"] * 2, summary={"PASS": 0, "UNKNOWN": 0, "FAIL": 2})
        dup["inputs"]["references"]["rows"] = 2
        for invalid in [bad, b"{}", b"{", raw.replace(b'"0.1"', b'"9.9"', 1),
                        b'{"summary": {},' + raw[1:], json.dumps(dup).encode()]:
            self.before.write_bytes(invalid)
            self.assertFalse(self.compare(rows, code=2).exists())
        self.before.unlink()
        self.assertFalse(self.compare(rows, code=2).exists())
