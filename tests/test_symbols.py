"""Exercise the full reader, classifier and register, including rotated sheets."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

available = all(importlib.util.find_spec(k) for k in
                ("pypdf", "pdfminer", "reportlab", "pypdfium2", "numpy"))
if available:
    from reportlab.pdfgen.canvas import Canvas
    from synapse_aec import InputError
    from synapse_aec.pdf import check_pdf, extract_pdf
    from synapse_aec.pdf.geometry import project
    from synapse_aec.pdf.symbols import enhance, proposals
    from scripts.generate_symbols import project as generate


@unittest.skipUnless(available, "Requires symbols and dev extras")
class SymbolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def fixture(self, rotated=False, corner=False, conflict=False):
        path = self.root / "symbols.pdf"
        pdf = Canvas(str(path), pagesize=(600,400), invariant=1)
        if rotated:
            pdf.setPageRotation(90)
            pdf.translate(400,0)
            pdf.rotate(90)
        if corner or conflict:
            pdf.setFont("Helvetica",16)
            pdf.drawString(520,22,"L8-02")
        if not corner:
            pdf.setFont("Helvetica",12)
            pdf.drawString(30,360,"SHEET: L-101")
        pdf.drawString(30,330,"REV: B")
        for x, detail in [(100,"7"),(230,"8"),(370,"9")]:
            if x == 100:
                pdf.circle(x,200,20)
            if x == 230:
                pdf.rect(x-20,180,40,40)
            if x < 300:
                pdf.line(x-20,200,x+20,200)
            pdf.setFont("Helvetica",11)
            pdf.drawCentredString(x,203,detail)
            pdf.setFont("Helvetica",9)
            pdf.drawCentredString(x,189,"A501")
        pdf.showPage()
        pdf.setFont("Helvetica",12)
        pdf.drawString(30,350,"SHEET: A501")
        pdf.drawString(30,330,"REV: B")
        pdf.drawString(30,300,"DETAIL 7 - Seat wall")
        pdf.showPage()
        pdf.save()
        return path

    def test_preserves_source_and_filters_table(self):
        path = self.fixture()
        data = path.read_bytes()
        self.assertFalse(extract_pdf(path).references)
        doc = extract_pdf(path,symbols=True)
        self.assertEqual(path.read_bytes(),data)
        self.assertEqual([r.raw_callout for r in doc.references],["7/A501"])
        self.assertEqual(len(doc.pages[0].symbols),3)
        self.assertEqual([s.upper for s in doc.pages[0].symbols if s.reference_id],["7"])
        result = check_pdf(doc)
        self.assertIn("VERIFY_SYMBOL_CANDIDATES",result.report.warnings)
        self.assertEqual(result.report.results[0].status,"PASS")

    def test_rotation_preserves_visible_location_and_raw_coordinates(self):
        page = extract_pdf(self.fixture(rotated=True),symbols=True).pages[0]
        self.assertEqual(page.rotation,90)
        tag, = [s for s in page.symbols if s.accepted]
        self.assertEqual(tag.upper,"7")
        for v,ref in zip(tag.view_bbox,project(tag.bbox,page.cropbox,90)):
            self.assertAlmostEqual(v,ref,places=5)
        self.assertAlmostEqual((tag.view_bbox[0]+tag.view_bbox[2])/2,100/600,delta=.01)

    def test_corner_is_provisional(self):
        doc = extract_pdf(self.fixture(corner=True),symbols=True)
        self.assertEqual(doc.pages[0].sheet_id,"L8-02")
        self.assertIn("VERIFY_CORNER_ID",doc.pages[0].warnings)
        self.assertFalse(check_pdf(doc,complete_register=True).report.complete_register)

    def test_competing_title_evidence(self):
        doc = extract_pdf(self.fixture(conflict=True),symbols=True)
        self.assertIsNone(doc.pages[0].sheet_id)
        self.assertIn("AMBIGUOUS_TITLE_BLOCK",doc.pages[0].warnings)

    def test_ambiguous_pairs_fail_closed(self):
        page = extract_pdf(self.fixture()).pages[0]
        top = next(s for s in page.lines if s.text=="7")
        pairs, warnings = proposals(page.model_copy(update={"lines":page.lines+[top]}))
        self.assertIn("AMBIGUOUS_STACK",warnings)
        self.assertNotIn("7",[p.top.text for p in pairs])

    def test_reject_duplicate_or_mismatched_enrichment(self):
        path = self.fixture()
        base = extract_pdf(path)
        with self.assertRaises(InputError):
            enhance(base,b"changed")
        data = path.read_bytes()
        with self.assertRaises(InputError):
            enhance(enhance(base,data),data)

    def test_cli_and_model_evidence(self):
        out = self.root / "review"
        subprocess.run(["synapse-aec","check-pdf","--pdf",str(self.fixture()),
                        "--symbols","--out-dir",str(out)],check=True,capture_output=True)
        report = json.loads((out/"report.json").read_bytes())
        self.assertEqual(report["pdf"]["symbol_model"],"split-ring-v1")
        self.assertEqual(len(report["pdf"]["symbol_reviews"]),3)

    def test_project_split_and_reproducibility(self):
        rows = generate(self.root,9)
        self.assertEqual(rows,generate(self.root,9))
        self.assertEqual(len(rows),10)
        self.assertEqual({r["split"] for r in rows},{"test"})
        self.assertEqual(len({generate(self.root,i)[0]["split"] for i in (7,8,9)}),3)
