import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from synapse_aec import InputError
from synapse_aec.pdf import check_pdf, extract_pdf, trace_references

from tests.test_checks import ROOT

available = all(importlib.util.find_spec(k) for k in
                ("pypdf","pdfminer","reportlab","pypdfium2","numpy"))


@unittest.skipUnless(available,"Install symbols and dev extras")
class TraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo = extract_pdf(ROOT/"examples/pdf/site-0009.pdf",symbols=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def make(self, titles=(), legend=False, code="A501"):
        from reportlab.pdfgen.canvas import Canvas
        out = self.base/"trace.pdf"
        pdf = Canvas(str(out),pagesize=(600,400),invariant=1)
        pdf.setFont("Helvetica",10)
        for x,y,label in titles:
            pdf.drawCentredString(x,y,label)
        if legend:
            pdf.drawCentredString(100,255,"SYMBOL LEGEND")
        for x in (100,300):
            pdf.circle(x,200,20)
            pdf.line(x-20,200,x+20,200)
            pdf.setFont("Helvetica",11)
            pdf.drawCentredString(x,203,"7")
            pdf.setFont("Helvetica",9)
            pdf.drawCentredString(x,189,code)
        pdf.showPage()
        pdf.save()
        return extract_pdf(out,symbols=True)

    def test_standard_labels_and_units(self):
        for value,expected in [("602-1","602-1"),("M 602-1","M602-1")]:
            pg = self.make([(550,38,"FLH STANDARD"),(550,23,value)]).pages[0]
            self.assertEqual((pg.sheet_id,pg.sheet_method),(expected,"flh_standard"))

    def test_numeric_noise_not_promoted(self):
        for rows in [[(550,23,"602-1")],[(550,38,"FLH STANDARD"),(550,23,"12/2024")],
                     [(150,38,"FLH STANDARD"),(150,23,"602-1")]]:
            self.assertIsNone(self.make(rows).pages[0].sheet_id)

    def test_conflicting_standard_numbers(self):
        p = self.make([(550,48,"FLH STANDARD"),(550,33,"602-1"),(550,20,"602-2")]).pages[0]
        self.assertIsNone(p.sheet_id)
        self.assertIn("AMBIGUOUS_TITLE_BLOCK",p.warnings)

    def test_multilevel_and_letter_suffix(self):
        for key in ["T7.1.1","MD2.1.A"]:
            doc = self.make([(550,20,key)],code=key)
            self.assertEqual(doc.pages[0].sheet_id,key)
            self.assertEqual(len(doc.pages[0].symbols),2)

    def test_legend_review_is_local(self):
        doc = self.make([(50,360,"SHEET: L-101")],legend=True)
        trace = trace_references(doc,"a501","7")
        self.assertEqual(len(trace.matches),1)
        self.assertEqual(len(trace.pending),1)
        self.assertEqual(trace.pending[0].reason,"POSSIBLE_LEGEND")
        self.assertLess(trace.pending[0].view_bbox[0],trace.matches[0].view_bbox[0])
        review = check_pdf(doc)
        self.assertEqual(len(review.report.results),1)
        self.assertIn("POSSIBLE_LEGEND",review.files["report.md"])

    def test_preserve_repeated_occurrences(self):
        doc = self.make()
        trace = trace_references(doc,"A501","7")
        self.assertEqual(len(trace.matches),2)
        self.assertEqual(len(set(r.evidence_id for r in trace.matches)),2)
        self.assertTrue(all(r.provisional_source for r in trace.matches))
        self.assertFalse(trace_references(doc,"A501","07").matches)

    def test_prior_miss_enters_review_only(self):
        tr = trace_references(self.demo,"l-612","05")
        self.assertFalse(tr.matches)
        self.assertEqual([(r.page_number,r.reason) for r in tr.pending],[(1,"BELOW_THRESHOLD")])
        self.assertFalse(trace_references(self.demo,"L-612","5").pending)
        self.assertEqual(len(check_pdf(self.demo).report.results),44)
        self.assertIn("05/L-612",check_pdf(self.demo).files["report.md"])

    def test_full_token_match_and_hash_bound_corrections(self):
        doc = extract_pdf(ROOT/"examples/pdf/harbor.pdf")
        self.assertEqual(trace_references(doc,"L-501","7").target_pages,[3])
        path=self.base/"changes.json"
        r=next(r for r in doc.references if r.target_detail=="7" and r.target_sheet=="L-501")
        patch_data=dict(sha256=doc.sha256,changes=[dict(reference_id=r.reference_id,
                        original=r.raw_callout,corrected="07/L-501",reason="Read original")])
        path.write_text(json.dumps(patch_data))
        tr=trace_references(doc,"L-501","07",corrections=path)
        self.assertEqual(tr.matches[0].kind,"manual")
        self.assertEqual(tr.matches[0].bbox,r.location.bbox)
        self.assertFalse(trace_references(doc,"L-501","07").matches)
        with self.assertRaises(InputError):
            trace_references(self.demo,"L-501","07",corrections=path)

    def test_invalid_or_ambiguous_keys(self):
        for sheet,detail in [("L-612","?"),("L-612",""),("A501/7","1"),("A501","*")]:
            with self.assertRaises(InputError):
                trace_references(self.demo,sheet,detail)

    def test_cli_round_trip_and_no_overwrite(self):
        source = self.base/"extraction.json"
        source.write_bytes(self.demo.model_dump_json().encode())
        dest=self.base/"out"
        args=["synapse-aec","trace-references","--extraction",str(source),
              "--sheet","L-612","--detail","05","--out-dir",str(dest)]
        subprocess.run(args,check=True,capture_output=True)
        raw=(dest/"trace.json").read_bytes()
        self.assertEqual(len(json.loads(raw)["pending"]),1)
        self.assertEqual(subprocess.run(args,capture_output=True).returncode,1)
        self.assertEqual((dest/"trace.json").read_bytes(),raw)
        source.write_bytes(b"{}")
        self.assertEqual(subprocess.run(args[:-1]+[str(self.base/"new")],capture_output=True).returncode,2)

    def test_duplicate_page_identity_rejected(self):
        bad=self.demo.model_copy(update={"pages":self.demo.pages[:1]*2})
        with self.assertRaises(InputError):
            trace_references(bad,"A501","8")

    def test_inline_dotted_id_and_partial_exclusion(self):
        from reportlab.pdfgen.canvas import Canvas
        file=self.base/"inline.pdf"
        c=Canvas(str(file))
        c.drawString(50,600,"See 4/T7.1.1 and 4/T7.1.10 plus 4/T7.1.1.4")
        c.showPage()
        c.save()
        doc=extract_pdf(file)
        self.assertEqual([r.raw_callout for r in doc.references],["4/T7.1.1","4/T7.1.10"])
        self.assertEqual(len(trace_references(doc,"T7.1.1","4").matches),1)

    def test_title_ocr_is_opt_in_and_blocks_full_register(self):
        from reportlab.pdfgen.canvas import Canvas
        from synapse_aec.pdf.models import Span
        p=self.base/"empty.pdf"
        c=Canvas(str(p))
        c.showPage()
        c.save()
        self.assertFalse(extract_pdf(p).pages[0].sheet_id)
        with patch("synapse_aec.pdf.ocr.shutil.which",return_value=None):
            with self.assertRaises(InputError):
                extract_pdf(p,ocr_titles=True)
        candidate=Span(text="A501",page_number=1,bbox=[1.,1.,2.,2.],view_bbox=[.9,.9,.94,.94])
        with patch("synapse_aec.pdf.ocr.shutil.which",return_value="tesseract"), \
             patch("synapse_aec.pdf.ocr.read_corner",return_value=[candidate]):
            doc=extract_pdf(p,ocr_titles=True)
            self.assertEqual(doc.pages[0].sheet_method,"ocr_corner")
            self.assertIn("VERIFY_OCR_ID",doc.pages[0].warnings)
            self.assertFalse(check_pdf(doc,complete_register=True).report.complete_register)
            self.assertFalse(doc.pages[0].lines)
            self.assertFalse(doc.references)
        with patch("synapse_aec.pdf.ocr.shutil.which",return_value="tesseract"), \
             patch("synapse_aec.pdf.ocr.read_corner",return_value=[candidate,candidate]):
            self.assertIsNone(extract_pdf(p,ocr_titles=True).pages[0].sheet_id)

    def test_ocr_confidence_size_and_bounds(self):
        from synapse_aec.pdf.ocr import candidates
        row="5\t1\t1\t1\t1\t1\t100\t105\t120\t44\t88.0\tL-101"
        page=self.demo.pages[0]
        good,=candidates(page,row,600,300)
        self.assertAlmostEqual(good.view_bbox[1],.935)
        for invalid in (row.replace("88.0","26"),row.replace("44","4"),
                        row.replace("120","650"),row.replace("L-101","2026")):
            self.assertFalse(candidates(page,invalid,600,300))

    def test_ocr_timeout_keeps_page_unresolved(self):
        from reportlab.pdfgen.canvas import Canvas
        file=self.base/"blank.pdf"
        c=Canvas(str(file))
        c.showPage()
        c.save()
        with patch("synapse_aec.pdf.ocr.shutil.which",return_value="tesseract"), \
             patch("synapse_aec.pdf.ocr.read_corner",side_effect=subprocess.TimeoutExpired("tesseract",12)):
            doc=extract_pdf(file,ocr_titles=True)
        self.assertIn("OCR_TITLE_FAILED",doc.pages[0].warnings)
        self.assertIsNone(doc.pages[0].sheet_id)

    def test_full_match_on_destination_is_separate(self):
        doc=self.make([(60,360,"SHEET: A501")])
        result=trace_references(doc,"A501","7")
        self.assertEqual(len(result.same_sheet),2)
        self.assertEqual(result.target_pages,[1])
        self.assertFalse(result.matches)

    def test_riser_with_room_is_review_only(self):
        from reportlab.pdfgen.canvas import Canvas
        file=self.base/"riser.pdf"
        pdf=Canvas(str(file),pagesize=(600,400))
        pdf.setFont("Helvetica",10)
        pdf.drawString(50,340,"SHEET: T2.1.4")
        for y,word in [(230,"S101A"),(216,"3"),(202,"T6.1.1"),(188,"RISER")]:
            pdf.drawCentredString(200,y,word)
        pdf.showPage()
        pdf.save()
        doc=extract_pdf(file,symbols=True)
        trace=trace_references(doc,"T6.1.1","3")
        self.assertFalse(trace.matches)
        self.assertEqual([r.reason for r in trace.pending],["RISER_TEXT"])
        self.assertIn("3/T6.1.1",check_pdf(doc).files["report.md"])
        self.assertFalse(trace_references(doc,"T6.1.1","S101A").pending)

    def test_trace_schema_matches_snapshot(self):
        from synapse_aec.pdf.trace import Trace
        self.assertEqual(Trace.model_json_schema(),
                         json.loads((ROOT/"schemas/trace.schema.json").read_bytes()))
