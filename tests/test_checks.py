import json
import tempfile
import unittest
from pathlib import Path

from synapse_aec import InputError, check_references, load_references, load_register
from synapse_aec.models import Register, Report
from synapse_aec.reports import markdown

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "harbor-park"


class Checks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "中文 files"
        self.folder.mkdir()
        self.s, self.d, self.r = [
            self.folder / (name + ".csv") for name in ("sheets", "details", "references")
        ]
        for path in (self.s, self.d, self.r):
            path.write_bytes((DEMO / path.name).read_bytes())

    def report(self, complete=False):
        return check_references(load_register(self.s, self.d, complete_register=complete),
                                load_references(self.r))

    def one(self, row):
        self.r.write_text(self.r.read_text().splitlines()[0] + "\nR," + row + "\n",
                          encoding="utf-8")
        return self.report(True).results[0]

    def append(self, path, row):
        with path.open("a", encoding="utf-8") as file:
            file.write(row + "\n")

    def test_csv_summary_escapes_sources_and_is_opt_in(self):
        self.append(self.s, "<i>|,Test,A,false")
        self.append(self.r, "EX,<i>|,L-501,7,7/L-501")
        report = self.report()
        before = report.model_dump_json()
        normal = markdown(report)
        grouped = markdown(report, shared_targets=True)
        self.assertNotIn("## Shared targets", normal)
        self.assertIn("&#60;I&#62;&#124;", grouped.split("| ID |")[0])
        self.assertNotIn("<I>|", grouped)
        self.assertEqual(report.model_dump_json(), before)

    def test_gold(self):
        gold = json.loads((DEMO / "expected.json").read_text())
        for complete, mode in [(True, "complete"), (False, "partial")]:
            report = self.report(complete)
            self.assertEqual([r.reference_id for r in report.results], list(gold[mode]))
            self.assertEqual({r.reference_id: [r.status, r.code] for r in report.results},
                             gold[mode])
            self.assertEqual(report.summary, dict(PASS=3, FAIL=2 if complete else 1,
                                                  UNKNOWN=2 if complete else 3))
            for r in report.results:
                self.assertEqual(r.requires_human_review, r.status != "PASS")
                self.assertTrue(r.evidence and r.recommendation)
                self.assertIn(r.code, markdown(report))
            self.assertEqual(report, self.report(complete))

    def test_evidence(self):
        result = self.report(True).results[1]
        self.assertEqual(result.observed_detail_ids, ["3", "5"])
        self.assertIn(("references.csv", 3, "raw_callout"),
                      [(e.file, e.line, e.field) for e in result.evidence])
        self.assertIn(("sheets.csv", 4, "detail_index_complete"),
                      [(e.file, e.line, e.field) for e in result.evidence])
        self.assertIn([2, 3], [e.lines for e in result.evidence if e.file == "details.csv"])
        self.assertIn("L-101", result.recommendation)
        self.assertIn("L-501", result.recommendation)

    def test_identity(self):
        r = self.one(" l‑101 , l–501 ,3,3/L-501")
        self.assertEqual((r.code, r.target_sheet, r.raw.target_sheet),
                         ("REF_FOUND", "L-501", " l–501 "))
        self.assertEqual(self.one("L-101,L501,3,3/L501").code, "SHEET_MISSING")
        self.assertEqual(self.one("L-101,L-501,03,03/L-501").code, "DETAIL_MISSING")

    def test_duplicate_sheet(self):
        self.append(self.s, "l-501,Another revision,C,true")
        report = self.report(True)
        self.assertEqual([report.results[i].code for i in (0, 1, 5)], ["AMBIGUOUS_SHEET"]*3)
        self.assertEqual(report.results[4].code, "REF_FOUND")
        self.assertEqual(load_register(self.s, self.d).duplicates[0].lines, [4, 7])

    def test_ambiguous_source(self):
        self.append(self.s, "L-101,Same sheet,B,false")
        self.assertEqual(self.one("L-101,X,4,4/X").code, "AMBIGUOUS_SHEET")

    def test_duplicate_detail(self):
        self.append(self.d, "L-501,3,Duplicate")
        self.assertEqual(self.report().results[0].code, "AMBIGUOUS_DETAIL")
        self.assertEqual(self.report().results[4].code, "REF_FOUND")

    def test_partial_hit(self):
        self.assertEqual(self.one("L-201,L-502,2,2/L-502").code, "REF_FOUND")

    def test_placeholder_ids_do_not_prove_absence(self):
        for row in ["L-101,L-501,-,-/L-501", "L-101,...,3,3/...",
                    "L-101,L-501,__,__/L-501", "L-101,---,5,5/---"]:
            with self.subTest(row=row):
                result = self.one(row)
                self.assertEqual((result.status, result.code), ("UNKNOWN", "CALLOUT_UNRESOLVED"))

    def test_invalid_register_keys(self):
        for path, original, bad in [(self.s, b"L-101", b"---"), (self.d, b",3,", b",-,")]:
            with self.subTest(path=path):
                data = path.read_bytes()
                path.write_bytes(data.replace(original, bad, 1))
                with self.assertRaisesRegex(InputError, path.name + ":2"):
                    self.report(True)
                path.write_bytes(data)

    def test_actionable_locations(self):
        report = self.report(True)
        missing, absent = report.results[1:3]
        self.assertEqual(missing.source_title, "Layout Plan")
        self.assertEqual(missing.target_title, "Site Details")
        self.assertIsNone(absent.target_title)
        md = markdown(report)
        self.assertIn("L-101 · Layout Plan · Rev B", md)
        self.assertIn("L-501 · Site Details · Rev B", md)
        self.assertIn("L-201 · Planting Plan · Rev B", md)

    def test_no_title_guess_when_ambiguous(self):
        self.append(self.s, "L-501,Unissued copy,C,false")
        result = self.report(True).results[0]
        self.assertIsNone(result.target_title)
        self.assertIsNone(result.target_revision)

    def test_title_escaping(self):
        self.s.write_bytes(self.s.read_bytes().replace(b"Layout Plan", b"<script>plan</script>|X"))
        report = self.report()
        self.assertEqual(report.results[0].source_title, "<script>plan</script>|X")
        self.assertNotIn("<script>", markdown(report))
        self.assertNotIn("|X", markdown(report))

    def test_conflict_identifies_disputed_fields(self):
        result = self.one("L-101,L-501,3,7/A-501")
        self.assertEqual(result.code, "CALLOUT_CONFLICT")
        fields = {e.field for e in result.evidence if e.file == self.r.name and e.line == 2}
        self.assertEqual(fields, {"target_sheet", "target_detail", "raw_callout"})

    def test_unknown_revision(self):
        self.s.write_bytes(self.s.read_bytes().replace(b"Site Details,B", b"Site Details,"))
        self.assertEqual(self.report(True).results[0].code, "AMBIGUOUS_SHEET")

    def test_index_scope(self):
        self.d.write_bytes(self.d.read_bytes().splitlines()[0])
        report = self.report(True)
        self.assertEqual(report.results[0].code, "DETAIL_MISSING")
        self.assertEqual(report.results[3].code, "INDEX_INCOMPLETE")
        self.assertFalse(report.results[3].target_detail_index_complete)
        self.assertIn("Detail index incomplete", markdown(report))

    def test_empty_register(self):
        self.s.write_bytes(self.s.read_bytes().splitlines()[0])
        with self.assertRaisesRegex(InputError, "sheets.csv:1"):
            self.report(True)

    def test_repair_and_rerun(self):
        self.append(self.d, "L-501,7,Added detail")
        report = self.report(True)
        self.assertEqual(report.results[1].code, "REF_FOUND")
        self.assertEqual(report.summary, dict(PASS=4, FAIL=1, UNKNOWN=2))
        self.assertEqual(report.results[3].code, "INDEX_INCOMPLETE")

    def test_priority_and_conflicts(self):
        for row, code in [
            ("X,Y,3,4/Y", "SOURCE_UNRESOLVED"), (",L-501,3,3/L-501", "SOURCE_UNRESOLVED"),
            ("L-101,L-501,3,7/L-501", "CALLOUT_CONFLICT"),
            ("L-101,L-501,3,3/A-501", "CALLOUT_CONFLICT"),
            ("L-101,,3,3/L-501", "CALLOUT_UNRESOLVED"),
            ("L-101,L-501,,3/L-501", "CALLOUT_UNRESOLVED"),
            ("L-101,L-501,?,?/L-501", "CALLOUT_UNRESOLVED"),
            ("L-101,L-501,3,3/L-501 or 7/L-501", "CALLOUT_UNRESOLVED"),
        ]:
            with self.subTest(row=row):
                r = self.one(row)
                self.assertEqual((r.status, r.code), ("UNKNOWN", code))

    def test_bom_chinese_multiline(self):
        self.s.write_text(self.s.read_text().replace("Layout Plan", '"平面\n图"'),
                          encoding="utf-8-sig")
        reg = load_register(self.s, self.d)
        self.assertEqual(reg.sheets[0].title, self.s.read_bytes().decode("utf-8-sig").split('"')[1])
        self.assertEqual(reg.sheets[1].line, 4)
        self.assertEqual(self.report().results[0].status, "PASS")

    def test_invalid_inputs(self):
        for path, old, new, line in [
            (self.s, "false", "yes", 2), (self.r, "R07", "R01", 8),
            (self.d, "L-501", "L-999", 2), (self.d, "title", "note", 1),
            (self.s, "revision", "title", 1), (self.s, "L-101", "", 2),
            (self.d, "3,Bench Footing", "3", 2), (self.r, "R03", "", 4),
            (self.r, "R01", '"R01', 2),
        ]:
            with self.subTest(new=new, old=old):
                original = path.read_bytes()
                path.write_bytes(original.replace(old.encode(), new.encode(), 1))
                with self.assertRaisesRegex(InputError, f"{path.name}:{line}"):
                    self.report()
                path.write_bytes(original)

    def test_empty_files(self):
        for path in (self.s, self.d, self.r):
            orig = path.read_bytes()
            path.write_bytes(b"")
            with self.assertRaisesRegex(InputError, path.name + ":1"):
                self.report()
            path.write_bytes(orig)
        self.r.write_bytes(orig.splitlines()[0])
        report = self.report()
        self.assertIn("NO_REFERENCES", report.warnings)
        self.assertEqual(report.results, [])
        self.assertIn("NO_REFERENCES", markdown(report))

    def test_invalid_encoding(self):
        self.append(self.d, "L-501,8,Text")
        self.d.write_bytes(self.d.read_bytes().replace(b"Text", b"\xff"))
        with self.assertRaisesRegex(InputError, "details.csv:6"):
            self.report()

    def test_unsafe_text(self):
        self.one("L-101,L-501,3,<img src=x>|[link](https://example.com)")
        md = markdown(self.report())
        self.assertNotIn("<img", md)
        self.assertNotIn("[link](", md)

    def test_schema(self):
        for model in (Report, Register):
            path = ROOT / "schemas" / (model.__name__.lower() + ".schema.json")
            self.assertEqual(json.loads(path.read_text()), model.model_json_schema())
