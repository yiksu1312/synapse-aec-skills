"""These tests use only the synthetic examples distributed with the wheel."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError
from synapse_aec import InputError
from synapse_aec.cli import main
from synapse_aec.pdf import extract_pdf, check_pdf, trace_references
from synapse_aec.pdf.feedback import Decisions, apply_decisions, candidates, fingerprint
from synapse_aec.pdf.geometry import project
from synapse_aec.pdf.models import Extraction
from synapse_aec.pdf.viewer import payload, render_viewer
from tests.test_checks import ROOT

EXAMPLES = ROOT / "examples/pdf"
SAMPLE = EXAMPLES / "harbor.pdf"
CONFIRM = dict(id="P001-R002", action="confirm")
MANUAL = dict(id="M-1", action="add", page=1, value="3/L-501",
              box=[.1,.2,.3,.4], note="Visible on the plan")
available = all(importlib.util.find_spec(p) for p in
                ("pypdf","pdfminer","reportlab","pypdfium2","numpy","PIL"))


def batch(doc,*events):
    return Decisions(schema_version="decisions-1", sha256=doc.sha256,
                     extraction=fingerprint(doc), items=list(events))


def reviewed(result):
    return Extraction.model_validate_json(result.files["extraction.json"])


@unittest.skipUnless(available,"Install viewer and dev extras")
class FeedbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = extract_pdf(SAMPLE,second_look=True)
        cls.site = extract_pdf(EXAMPLES/"site-0009.pdf",second_look=True)

    def test_schema(self):
        self.assertEqual(Decisions.model_json_schema(),
                         json.loads((ROOT/"schemas/decisions.schema.json").read_bytes()))

    def test_confirmation_does_not_repair_missing_detail(self):
        before = self.doc.model_dump_json()
        run = apply_decisions(self.doc,batch(self.doc,CONFIRM),complete_register=True,
                              complete_indexes=["L-501"])
        self.assertEqual(run.report.summary,{"PASS":3,"FAIL":2,"UNKNOWN":2})
        self.assertEqual(before,self.doc.model_dump_json())
        self.assertNotIn("review-labels.jsonl",run.files)
        self.assertIn("MANUAL_REVIEW_APPLIED",run.report.warnings)
        self.assertEqual(reviewed(run).review_digest,json.loads(run.files["audit.json"])["decision_sha256"])

    def test_stale_wrong_and_repeat(self):
        original = batch(self.doc,CONFIRM)
        for field in ["extraction","sha256"]:
            with self.assertRaises(InputError):
                apply_decisions(self.doc,original.model_copy(update={field:"0"*64}))
        with self.assertRaises(InputError):
            apply_decisions(self.doc.model_copy(update={"file":"changed.pdf"}),original)
        altered = reviewed(apply_decisions(self.doc,original))
        with self.assertRaises(InputError):
            apply_decisions(altered,batch(altered,CONFIRM))

    def test_bad_batches(self):
        for items in [[],[CONFIRM,CONFIRM],[dict(CONFIRM,id="P001-R999")],
                      [dict(CONFIRM,id="P001-R004")],[dict(CONFIRM,action="reject")],
                      [dict(CONFIRM,page=2)],[dict(CONFIRM,value="3/L-501")],
                      [dict(CONFIRM,action="correct",value="7/L-501",note="x")]]:
            with self.subTest(items=items),self.assertRaises(InputError):
                apply_decisions(self.doc,batch(self.doc,*items))

    def test_malformed_input(self):
        for change in [dict(id="bad"),dict(id="../a"),dict(action="ok"),dict(page=True),
                       dict(note="a"*401),dict(other="x")]:
            with self.subTest(change=change),self.assertRaises(ValidationError):
                batch(self.doc,dict(CONFIRM,**change))

    def test_manual_validation(self):
        for change in [dict(page=6),dict(page=0),dict(id="P001-R123"),dict(note=" "),
                       dict(box=[0,0,0,1]),dict(box=[0,.5,1,.4]),dict(box=[0,0,1,1.1]),
                       dict(box=[.1,.5,float("nan"),1]),dict(box=[1,2,3]),
                       dict(value="foo"),dict(value="3/l-501"),dict(value="?/L-501")]:
            with self.subTest(change=change),self.assertRaises(InputError):
                apply_decisions(self.doc,batch(self.doc,dict(MANUAL,**change)))
        with self.assertRaises(InputError):
            apply_decisions(self.doc,batch(self.doc,MANUAL,dict(MANUAL,id="M-2")))

    def test_rotation_round_trip(self):
        for angle in (0,90,180,270):
            first=self.doc.pages[0].model_copy(update={"rotation":angle,"cropbox":[5,10,680,390]})
            doc=self.doc.model_copy(update={"pages":[first,*self.doc.pages[1:]]})
            changed=reviewed(apply_decisions(doc,batch(doc,MANUAL)))
            item=next(m for m in trace_references(changed,"L-501","3").matches if m.evidence_id=="M-1")
            self.assertEqual(item.kind,"manual")
            for a,b in zip(project(item.bbox,first.cropbox,angle),MANUAL["box"],strict=True):
                self.assertAlmostEqual(a,b)

    def test_rejection_and_correction(self):
        events=[dict(CONFIRM,action="reject",note="Legend"),
                dict(id="P001-R004",action="correct",value="5/L-501",note="Review")]
        result=apply_decisions(self.doc,batch(self.doc,*events))
        doc=reviewed(result)
        self.assertFalse(trace_references(doc,"L-501","7").matches)
        self.assertEqual(len(trace_references(doc,"L-501","5").matches),2)
        self.assertEqual(doc.references[2].location.text,"?/L-501")
        self.assertEqual(json.loads(result.files["audit.json"])["events"][1]["after"],"5/L-501")

    def test_labels_explicit_and_sparse(self):
        b=batch(self.doc,dict(CONFIRM,action="reject",note="Private text"),
                dict(id="P001-R003",action="defer"),MANUAL)
        with self.assertRaises(InputError):
            apply_decisions(self.doc,b,training_rights="   ")
        run=apply_decisions(self.doc,b,training_rights="Synthetic example")
        text=run.files["review-labels.jsonl"]
        rows=list(map(json.loads,text.splitlines()))
        self.assertEqual([r["is_reference"] for r in rows],[False,True])
        self.assertNotIn("Private text",text)
        self.assertNotIn(self.doc.file,text)
        self.assertIsNone(rows[0]["pair"])

    def test_visual_hints_only(self):
        baseline=extract_pdf(EXAMPLES/"site-0009.pdf",symbols=True)
        self.assertEqual(self.site.references,baseline.references)
        self.assertEqual(check_pdf(self.site).report.results,check_pdf(baseline).report.results)
        self.assertIn("PATCH_REVIEW",candidates(self.site)[1].values())
        self.assertNotIn("PATCH_REVIEW",candidates(baseline)[1].values())

    def test_pending_transitions(self):
        refs,pending=candidates(self.site)
        key=next(k for k in pending if pending[k]=="PATCH_REVIEW")
        ref=refs[key]
        for mode in ["confirm","reject","defer"]:
            doc=reviewed(apply_decisions(self.site,batch(self.site,dict(id=key,action=mode,note="Check"))))
            lookup=trace_references(doc,ref.target_sheet,ref.target_detail)
            self.assertEqual(key in {m.evidence_id for m in lookup.pending},mode=="defer")
            self.assertEqual(key in {r.reference_id for r in doc.references},mode=="confirm")

    def test_riser_review(self):
        from reportlab.pdfgen.canvas import Canvas
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"r.pdf"
            pdf=Canvas(str(path),pagesize=(600,400))
            pdf.setFont("Helvetica",10)
            pdf.drawString(50,340,"SHEET: T2.1.4")
            for y,word in [(230,"S101A"),(216,"3"),(202,"T6.1.1"),(188,"RISER")]:
                pdf.drawCentredString(200,y,word)
            pdf.showPage()
            pdf.save()
            doc=extract_pdf(path,symbols=True)
        key=next(iter(candidates(doc)[1]))
        for action in ("reject","confirm"):
            edited=reviewed(apply_decisions(doc,batch(doc,dict(id=key,action=action,note="Fixture"))))
            tr=trace_references(edited,"T6.1.1","3")
            self.assertFalse(tr.pending)
            self.assertEqual(bool(tr.matches),action=="confirm")

    def test_viewer_budget_and_source(self):
        for width in (500,3201):
            with self.assertRaises(InputError):
                render_viewer(self.doc,SAMPLE,None,width)
        with self.assertRaises(InputError):
            render_viewer(self.site,SAMPLE,None)
        with patch("synapse_aec.pdf.viewer.MAX_DATA",1),self.assertRaises(InputError):
            render_viewer(self.doc,SAMPLE,None,600)

    def test_safe_render(self):
        name="</script><img src=x>"
        edited=self.doc.model_copy(update={"file":name})
        html=render_viewer(edited,SAMPLE,None,600)
        self.assertNotIn(name,html)
        self.assertIn("default-src 'none'",html)
        self.assertIn(fingerprint(edited),html)
        self.assertEqual(len(payload(edited,None)["rows"]),7)

    def test_cli_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp,patch("builtins.print"):
            folder=Path(tmp)
            inp=folder/"first"
            out=folder/"reviewed"
            self.assertEqual(main(["check-pdf","--pdf",str(SAMPLE),"--viewer","--render-width","600",
                                   "--second-look","--out-dir",str(inp)]),0)
            path=inp/"extraction.json"
            decisions=folder/"decisions.json"
            decisions.write_text(batch(self.doc,CONFIRM).model_dump_json())
            args=["apply-review","--decisions",str(decisions),"--extraction",str(path),"--out-dir",str(out)]
            self.assertEqual(main(args),0)
            self.assertTrue((out/"audit.json").exists())
            self.assertFalse((out/"review-labels.jsonl").exists())
            self.assertNotEqual(main(args),0)

    def test_grid_exclusion_requires_both_neighbors_and_four_rows(self):
        from synapse_aec.pdf.second import in_table
        from synapse_aec.pdf.symbols import Pair
        from synapse_aec.pdf.models import Span
        def cell(x,y):
            return Span(page_number=1,bbox=[x-8,y-5,x+8,y+5],view_bbox=[0,0,1,1],text="B3")
        multi = [cell(x,100-i*20) for i in range(4) for x in [50,100,150]]
        page=self.doc.pages[0]
        for j in range(3):
            pair=Pair(multi[3*j+1],multi[3*j+4],100,90-20*j,10)
            self.assertTrue(in_table(pair,page.model_copy(update={"lines":multi})))
            for cells in [multi[:9],multi[1:],multi[::3],[multi[1],multi[4]]]:
                self.assertFalse(in_table(pair,page.model_copy(update={"lines":cells})))

    def test_grid_filter_does_not_change_auto_or_first_queue(self):
        import numpy as np
        from synapse_aec.pdf.second import add_hints
        tag=self.site.pages[0].symbols[0]
        tags=[tag.model_copy(update={"accepted":False,"review_reason":reason,"reference_id":None})
              for reason in ["BELOW_THRESHOLD",None]]
        tags.append(tag.model_copy(update={"accepted":True}))
        with patch("synapse_aec.pdf.second.in_table",return_value=True), \
             patch("synapse_aec.pdf.second.patch",return_value=np.zeros(784)), \
             patch("synapse_aec.pdf.second.score_patches",return_value=np.ones(3)):
            hints=add_hints(tags,[None]*3,None,None)
        self.assertEqual(hints[0].review_reason,"BELOW_THRESHOLD")
        self.assertEqual(hints[1].patch_exclusion,"TABLE_GRID")
        self.assertIsNone(hints[1].review_reason)
        self.assertTrue(hints[2].accepted)
