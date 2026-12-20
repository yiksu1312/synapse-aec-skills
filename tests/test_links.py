"""Local jumps are evidence, never automatic findings."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from synapse_aec import InputError
from synapse_aec.cli import main
from synapse_aec.pdf import check_pdf, extract_pdf
from synapse_aec.pdf.links import audit_links, link_regions, link_markdown, overlap, _destination, _hint
from synapse_aec.pdf.models import Span
from synapse_aec.registry import sheet_key
from tests.test_checks import ROOT

SAMPLE = ROOT/"examples/pdf/link-audit.pdf"
available = all(importlib.util.find_spec(k) for k in ("pypdf","pdfminer","reportlab"))


class GeometryTests(unittest.TestCase):
    def test_overlap(self):
        box = [0,0,1,1]
        self.assertEqual(overlap(box,[.1,.1,.2,.2]),1)
        self.assertEqual(overlap(box,[.5,0,1.5,1]),.5)
        for other in (None, [], [0,0,0,0], [1,0,2,1], [0,0,float("nan"),1]):
            self.assertEqual(overlap(box,other),0)

    def test_go_to(self):
        ref=SimpleNamespace(idnum=22,generation=1)
        for jump in [{"/Dest":[ref,"/Fit"]},{"/A":{"/S":"/GoTo","/D":[ref,"/XYZ",0,0,0]}}]:
            self.assertEqual(_destination(jump,{(22,1):4}),(4,"INTERNAL"))
            self.assertEqual(_destination(jump,{(22,0):2})[1],"INVALID_DESTINATION")

    def test_inert_actions(self):
        for kind in ["/GoToR","/JavaScript","/Launch","/URI","/SubmitForm"]:
            self.assertEqual(_destination({"/A":{"/S":kind}},{}),(None,"NONLOCAL_OR_UNSUPPORTED"))
        self.assertEqual(_destination({"/Dest":"named"}, {})[1],"NAMED_DESTINATION")
        self.assertEqual(_destination({}, {})[1],"NO_DESTINATION")
        self.assertEqual(_destination({"/A":{},"/Dest":[]}, {})[1],"AMBIGUOUS_ACTION")

    def test_identifiers(self):
        self.assertEqual(sheet_key("L7\xad05"),"L7-05")
        self.assertNotEqual(sheet_key("L705"),"L7-05")
        self.assertEqual(sheet_key("L7-05"),"L7-05")


@unittest.skipUnless(available,"Needs PDF and dev extras")
class LinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc=extract_pdf(SAMPLE)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)

    def test_find_wrong_page_even_when_detail_exists(self):
        report=check_pdf(self.doc,complete_register=True,complete_indexes=["L-501","L-502"]).report
        self.assertEqual(report.summary,{"PASS":3,"FAIL":0,"UNKNOWN":1})
        result=audit_links(self.doc,SAMPLE)
        self.assertEqual(result["summary"],{"SHEET_AGREES":2,"POSSIBLE_CONFLICT":1,
                                            "REVIEW_SOURCE":1,"UNPAIRED":2})
        self.assertIn("2/L-501 | 3 | L-502 | POSSIBLE_CONFLICT",link_markdown(result))
        self.assertEqual(result["links"][3]["printed_pair"],"?/L-502")
        self.assertEqual(report,check_pdf(self.doc,complete_register=True,
                                           complete_indexes=["L-501","L-502"]).report)

    def test_source_identity(self):
        with self.assertRaises(InputError):
            link_regions(self.doc,ROOT/"examples/pdf/harbor.pdf")
        page=self.doc.pages[0].model_copy(update={"rotation":90})
        changed=self.doc.model_copy(update={"pages":[page,*self.doc.pages[1:]]})
        with self.assertRaises(InputError):
            link_regions(changed,SAMPLE)

    def test_repeated_or_provisional_target(self):
        for change in [{"sheet_method":"ocr_corner"},{"sheet_id":"L-501"},{"sheet_id":None}]:
            page=self.doc.pages[2].model_copy(update=change)
            d=self.doc.model_copy(update={"pages":[*self.doc.pages[:2],page]})
            self.assertEqual(audit_links(d,SAMPLE)["links"][1]["status"],"REVIEW_TARGET")

    def test_multiple_references(self):
        r=self.doc.references[0].model_copy(update={"reference_id":"P001-R999"})
        d=self.doc.model_copy(update={"references":[*self.doc.references,r]})
        self.assertEqual(audit_links(d,SAMPLE)["links"][0]["status"],"MULTIPLE")

    def test_selective_parse(self):
        d=extract_pdf(SAMPLE,source_pages={1})
        self.assertEqual(len(d.pages),3)
        self.assertEqual(d.references,self.doc.references)
        self.assertIn("PAGE_NOT_SAMPLED",d.pages[1].warnings)
        self.assertFalse(check_pdf(d,complete_register=True).report.complete_register)
        self.assertEqual(audit_links(d,SAMPLE)["links"][0]["status"],"REVIEW_TARGET")
        for values in (set(),{0},{True},{4},{1.5},[1]):
            with self.assertRaises(InputError):
                extract_pdf(SAMPLE,source_pages=values)
        with self.assertRaises(InputError):
            extract_pdf(SAMPLE,source_pages={2},ocr_titles=True)

    def test_duplicate_ink_and_repeated_digits(self):
        from reportlab.pdfgen.canvas import Canvas
        path=self.root/"overprint.pdf"
        c=Canvas(str(path),invariant=1)
        for _ in range(2):
            c.drawString(30,300,"14/A702")
            c.drawString(30,270,"11/A111")
        c.drawString(30,240,"11/A111")
        c.save()
        doc=extract_pdf(path)
        self.assertEqual([r.raw_callout for r in doc.references],["14/A702","11/A111","11/A111"])

    def test_soft_separator_keeps_original_evidence(self):
        from synapse_aec.pdf.text import Line,parse_lines
        text="3\xa0/\xa0L7\xad05"
        span=Span(text=text,page_number=1,bbox=[10,10,80,20],view_bbox=[.1,.8,.8,.9])
        flags=set()
        _,found=parse_lines([Line(span,[[10,10,80,20]]*len(text))],[0,0,100,100],0,1,flags)
        self.assertIn("VERIFY_ENCODED_SEPARATOR",flags)
        self.assertEqual(found[0].target_sheet,"L7-05")
        self.assertEqual(found[0].location.text,text)

    def test_small_region_hints(self):
        def make(text,x,y):
            return Span(text=text,page_number=1,bbox=[0,0,1,1],
                        view_bbox=[x,y,x+.024,y+.02])
        def inspect(lines,box=(.1,.1,.21,.22)):
            p=self.doc.pages[0].model_copy(update={"lines":lines})
            return _hint(p,box)
        self.assertEqual(inspect([make("1 / E-2.1",.12,.12)])["pair"],"1/E-2.1")
        self.assertEqual(inspect([make("A101",.11,.12),make("4",.16,.12)])["method"],"ALIGNED")
        self.assertEqual(inspect([make("DETAIL /",.11,.12),make("A S3.1",.15,.12)])["method"],"FRAGMENTS")
        self.assertIsNone(inspect([make("A S3.1",.15,.12)]))
        self.assertIsNone(inspect([make("A101",.11,.12),make("4",.16,.12),make("3",.15,.12)]))
        self.assertIsNone(inspect([make("1 / E-2.1",.12,.12)],[0,0,1,1]))

    def test_cli(self):
        saved=self.root/"extraction.json"
        saved.write_text(self.doc.model_dump_json())
        out=self.root/"audited"
        args=["audit-links","--pdf",str(SAMPLE),"--extraction",str(saved),"--out-dir",str(out)]
        with patch("builtins.print"):
            self.assertEqual(main(args),0)
            before=(out/"links.json").read_bytes()
            self.assertEqual(json.loads(before)["summary"]["POSSIBLE_CONFLICT"],1)
            self.assertEqual(main(args),1)
            self.assertEqual(before,(out/"links.json").read_bytes())
            saved.write_text("{}")
            self.assertEqual(main([*args[:-1],str(self.root/"bad")]),2)

    @unittest.skipUnless(importlib.util.find_spec("pypdfium2") and importlib.util.find_spec("numpy"),"symbols")
    def test_empty_ink_is_review_only(self):
        from reportlab.pdfgen.canvas import Canvas
        path=self.root/"invisible.pdf"
        c=Canvas(str(path),pagesize=(500,400),invariant=1)
        c.drawString(60,330,"SHEET: A101")
        c.drawString(60,300,"3/A501")
        c.setFillColorRGB(1,1,1)
        c.drawString(60,120,"2/A501")
        c.save()
        d=extract_pdf(path)
        self.assertNotIn("ink",audit_links(d,path))
        out=audit_links(d,path,check_ink=True)
        self.assertEqual(len(d.references),2)
        self.assertEqual(out["ink"]["assessed"],2)
        self.assertEqual([i["reason"] for i in out["ink"]["issues"]],["BLANK_RENDER"])
        self.assertIn("P001-R002",link_markdown(out))

    def test_real_uri_is_not_opened_or_repeated(self):
        from reportlab.pdfgen.canvas import Canvas
        path=self.root/"link.pdf"
        c=Canvas(str(path),invariant=1)
        c.drawString(60,330,"SHEET: A101")
        c.linkURL("https://example.invalid/sensitive",(10,20,30,40))
        c.save()
        result=audit_links(extract_pdf(path),path)
        self.assertEqual(result["summary"],{"NONLOCAL_OR_UNSUPPORTED":1})
        self.assertNotIn("sensitive",json.dumps(result))

    def test_rotated_direct_link(self):
        from pypdf import PdfReader, PdfWriter
        path=self.root/"rotated.pdf"
        writer=PdfWriter(clone_from=PdfReader(SAMPLE))
        writer.pages[0].rotate(90)
        writer.write(path)
        result=audit_links(extract_pdf(path),path)
        self.assertEqual(result["summary"]["POSSIBLE_CONFLICT"],1)
        self.assertEqual(result["links"][1]["destination"],3)

    def test_hint_cannot_promote_reference(self):
        from reportlab.pdfgen.canvas import Canvas
        path=self.root/"hint.pdf"
        c=Canvas(str(path),pagesize=(500,400),invariant=1)
        c.drawString(60,330,"SHEET: A101")
        c.drawString(50,100,"A202")
        c.drawString(95,100,"3")
        c.linkRect("","jump",(47,96,110,116),thickness=0)
        c.showPage()
        c.bookmarkPage("jump")
        c.drawString(60,330,"SHEET: A202")
        c.save()
        d=extract_pdf(path)
        result=audit_links(d,path)
        self.assertEqual(result["links"][0]["hint"]["pair"],"3/A202")
        self.assertEqual(result["links"][0]["status"],"REVIEW_HINT")
        self.assertEqual(d.references,[])
