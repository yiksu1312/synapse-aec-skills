import csv
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from synapse_aec import InputError
from tests.test_checks import ROOT

PDF = all(importlib.util.find_spec(name) for name in ("pypdf", "pdfminer", "reportlab"))
if PDF:
    from scripts.make_drawings import make
    from synapse_aec.pdf import extract_pdf, check_pdf
    from synapse_aec.pdf.geometry import project, unproject


@unittest.skipUnless(PDF, "PDF test dependencies not installed")
class PDFTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name) / "PDF set"
        make(cls.base)
        cls.gold = json.loads((ROOT / "examples/pdf/expected.json").read_bytes())

    def read(self, key):
        return extract_pdf(self.base / (key + ".pdf"))

    def test_labeled_harbor(self):
        doc = self.read("harbor")
        self.assertEqual([p.sheet_id for p in doc.pages], self.gold["harbor"]["sheets"])
        self.assertEqual([r.raw_callout for r in doc.references],
                         [item[0] for item in self.gold["harbor"]["callouts"]])
        self.assertEqual([d.detail_id for p in doc.pages for d in p.details], ["3","5","2","3"])
        self.assertEqual(doc.pages[0].revision, "B")
        self.assertEqual(doc.pages[1].title, "Planting Plan")
        self.assertEqual(doc.references[1].location.page_number, 1)
        self.assertAlmostEqual(doc.references[1].location.bbox[0], 608, places=1)
        self.assertEqual(doc, self.read("harbor"))

    def test_annotation_separation(self):
        doc = self.read("harbor")
        notes = doc.pages[0].annotations
        self.assertEqual([a.subtype for a in notes], self.gold["harbor"]["annotations"])
        self.assertEqual([a.review_candidate for a in notes], [True]*4 + [False]*2)
        self.assertIsNone(notes[0].target_bbox)
        self.assertEqual(notes[1].leader_tip, [350,370])
        self.assertIsNone(notes[1].target_bbox)
        self.assertEqual(notes[2].target_bbox, [606,331,684,349])
        self.assertIsNone(notes[3].target_bbox)
        self.assertEqual(len(notes[3].ink_paths), 1)
        self.assertNotIn("Confirm 7/L-501", " ".join(x.text for x in doc.pages[0].lines))

    def test_geometry_round_trip(self):
        for angle in (0,90,180,270):
            for box in ([40,30,580,390], [-12,4,715,883]):
                raw = [110,100,140,180]
                view = project(raw, box, angle)
                restored = unproject(view, box, angle)
                for a,b in zip(raw,restored):
                    self.assertAlmostEqual(a,b)

    def test_rotated_crop_and_raw_coordinates(self):
        doc = self.read("rotated")
        self.assertEqual(len(doc.references),4)
        for page,ref in zip(doc.pages,doc.references):
            self.assertEqual(page.cropbox, self.gold["rotated"]["crop"])
            self.assertEqual(page.annotations[0].bbox, self.gold["rotated"]["note_rect"])
            self.assertEqual(ref.raw_callout,"03/L-501")
            x,y = self.gold["rotated"]["callout_anchor"]
            x0,y0,x1,y1 = ref.location.bbox
            self.assertAlmostEqual(x,x0)
            self.assertTrue(y0 < y < y1)
            self.assertTrue(all(0 <= v <= 1 for v in ref.location.view_bbox))
        for a,b in zip(doc.pages[0].annotations[0].view_bbox,[70/360,60/540,90/360,80/540]):
            self.assertAlmostEqual(a,b)

    def test_fragmented_text_and_false_positives(self):
        doc = self.read("fragments")
        self.assertEqual([r.raw_callout for r in doc.references],self.gold["fragments"]["matches"])
        self.assertEqual(doc.references[0].target_detail,"03")
        self.assertEqual(len(doc.pages[0].unresolved),1)
        self.assertIn("UNRESOLVED_FRAGMENT", doc.pages[0].warnings)

    def test_partial_scan_blocks_absence(self):
        doc = self.read("mixed")
        self.assertEqual([p.page_number for p in doc.pages if "NO_TEXT" in p.warnings],
                         self.gold["mixed"]["missing_text_pages"])
        result = check_pdf(doc, complete_register=True)
        self.assertFalse(result.report.complete_register)
        self.assertIn("REGISTER_COVERAGE_GAP", result.report.warnings)
        self.assertEqual(result.report.results[0].code,"REGISTER_INCOMPLETE")

    def test_ambiguous_source_no_false_assurance(self):
        doc = self.read("ambiguous")
        self.assertIsNone(doc.pages[0].sheet_id)
        self.assertEqual([p.page_number for p in doc.pages if "AMBIGUOUS_TITLE_BLOCK" in p.warnings],
                         self.gold["ambiguous"]["ambiguous_pages"])
        self.assertEqual(len(doc.pages[0].sheet_candidates),2)
        self.assertIsNone(check_pdf(doc).report)

    def test_no_automatic_completeness(self):
        doc = self.read("harbor")
        self.assertEqual(check_pdf(doc).report.summary,dict(PASS=3,FAIL=0,UNKNOWN=4))
        self.assertEqual(check_pdf(doc, complete_register=True).report.summary,
                         dict(PASS=3,FAIL=1,UNKNOWN=3))
        self.assertEqual(check_pdf(doc, complete_indexes=["l-501"]).report.summary,
                         dict(PASS=3,FAIL=1,UNKNOWN=3))

    def test_m1_round_trip(self):
        from synapse_aec import load_references, load_register, check_references
        doc = self.read("harbor")
        result = check_pdf(doc,complete_register=True,complete_indexes=["L-501"])
        self.assertEqual(result.report.summary,dict(PASS=3,FAIL=2,UNKNOWN=2))
        self.assertEqual([[x.raw_callout,x.code] for x in result.report.results],
                         self.gold["harbor"]["callouts"])
        folder = self.base / "replay"
        folder.mkdir()
        for name,content in result.files.items():
            (folder/name).write_bytes(content.encode())
        reg = load_register(folder/"sheets.csv",folder/"details.csv",complete_register=True)
        replay = check_references(reg, load_references(folder/"references.csv"))
        self.assertEqual(replay.results, result.report.results)
        self.assertEqual(replay.inputs,result.report.inputs)
        self.assertEqual(json.loads(result.files["report.json"])["pdf"]["locations"]["P001-R002"]["page_number"],1)
        self.assertIn("PDF page 1",result.files["report.md"])

    def test_bad_files(self):
        for name, reason in [("encrypted","ENCRYPTED"),("damaged","INVALID_PDF")]:
            with self.assertRaisesRegex(InputError, reason):
                self.read(name)

    def test_caps(self):
        with self.assertRaisesRegex(InputError,"PAGE_LIMIT"):
            extract_pdf(self.base/"harbor.pdf",max_pages=2)
        with self.assertRaisesRegex(InputError,"SIZE_LIMIT"):
            extract_pdf(self.base/"harbor.pdf",max_bytes=30)

    def test_invalid_completeness_flag(self):
        with self.assertRaisesRegex(InputError,"L-999"):
            check_pdf(self.read("harbor"),complete_indexes=["L-999"])

    def test_manual_correction_preserves_original(self):
        doc = self.read("harbor")
        old = check_pdf(doc)
        update = {"sha256": doc.sha256, "changes": [
            {"reference_id": "P001-R004", "original": "?/L-501",
             "corrected": "5/L-501", "reason": "Synthetic replay test"}]}
        path = self.base / "review.json"
        path.write_text(json.dumps(update))
        run = check_pdf(doc,corrections=path)
        self.assertEqual(run.files["references-original.csv"],old.files["references.csv"])
        self.assertEqual(run.files["extraction.json"],old.files["extraction.json"])
        self.assertEqual(run.report.results[3].code,"REF_FOUND")
        self.assertIn("Synthetic replay test", run.files["report.md"])
        self.assertEqual(run.report.pdf.locations["P001-R004"].text,"?/L-501")
        self.assertEqual(run.report.pdf.corrections[0].corrected,"5/L-501")
        for field,bad in [("reference_id","P999-R001"), ("original","3/L-501"),
                          ("corrected","3/L-501 or 7/L-501")]:
            wrong = dict(update,changes=[dict(update["changes"][0], **{field:bad})])
            path.write_text(json.dumps(wrong))
            with self.assertRaisesRegex(InputError,"CORRECTION"):
                check_pdf(doc,corrections=path)
        path.write_text(json.dumps(dict(update,sha256="0"*64)))
        with self.assertRaisesRegex(InputError,"CORRECTION"):
            check_pdf(doc,corrections=path)

    def test_schema_snapshots(self):
        from synapse_aec.pdf.models import Extraction, PDFReport
        for model in (Extraction, PDFReport):
            path = ROOT/"schemas"/(model.__name__.lower()+".schema.json")
            self.assertEqual(json.loads(path.read_bytes()),model.model_json_schema())

    def test_duplicate_sheet_and_mixed_coverage(self):
        from pypdf import PdfReader, PdfWriter
        w = PdfWriter()
        p = PdfReader(self.base/"harbor.pdf")
        for i in (0,2,2):
            w.add_page(p.pages[i])
        w.add_page(PdfReader(self.base/"ambiguous.pdf").pages[0])
        path = self.base/"duplicates.pdf"
        w.write(path)
        doc = extract_pdf(path)
        result = check_pdf(doc, complete_register=True,complete_indexes=["L-501"])
        self.assertEqual(result.report.results[0].code, "AMBIGUOUS_SHEET")
        self.assertEqual(result.report.results[-1].code, "SOURCE_UNRESOLVED")
        self.assertFalse(result.report.complete_register)
        self.assertEqual(result.report.pdf.sheet_pages["L-501"],[2,3])

    def test_missing_text_parser(self):
        from unittest.mock import patch
        with patch("synapse_aec.pdf.extract.read_lines", side_effect=ValueError()):
            doc = self.read("harbor")
        self.assertIsNone(check_pdf(doc).report)
        self.assertIn("TEXT_EXTRACTION_FAILED",doc.pages[0].warnings)
        self.assertEqual(len(doc.pages[0].annotations),6)

    def test_cli(self):
        dest = self.base / "cli reports"
        args = ["synapse-aec","check-pdf","--pdf",self.base/"harbor.pdf","--out-dir",dest,
                "--complete-index","L-501","--complete-register","--fail-on-findings"]
        proc = subprocess.run(args, capture_output=True,timeout=20)
        self.assertEqual(proc.returncode,3,proc.stderr)
        self.assertIn(b"UNKNOWN 2",proc.stdout)
        self.assertTrue((dest/"extraction.json").exists())
        self.assertEqual(subprocess.run(args,capture_output=True,timeout=20).returncode,1)
        with (dest/"references.csv").open(encoding="utf-8") as fp:
            self.assertEqual(len(list(csv.DictReader(fp))),7)

    def test_unusable_cli_retains_evidence(self):
        dest = self.base/"no-sheets"
        proc = subprocess.run(["synapse-aec","check-pdf","--pdf",self.base/"ambiguous.pdf",
                               "--out-dir",dest],capture_output=True,timeout=20)
        self.assertEqual(proc.returncode,4,proc.stderr)
        self.assertFalse((dest/"report.json").exists())
        self.assertTrue((dest/"extraction.json").exists())
        self.assertIn(b"NOT_CHECKED", (dest/"report.md").read_bytes())
