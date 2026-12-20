"""Directional evidence, negative controls, replay and human decisions."""
import tempfile
from pathlib import Path
from random import Random
import unittest
from unittest.mock import patch

from synapse_aec import InputError
from synapse_aec.cli import main
from synapse_aec.pdf import check_pdf,extract_pdf,trace_references
from synapse_aec.pdf.elevations import Token, _resolve, enhance_elevations
from synapse_aec.pdf.feedback import apply_decisions, candidates, fingerprint
from synapse_aec.pdf.geometry import project
from synapse_aec.pdf.models import Extraction
from synapse_aec.pdf.viewer import payload
from tests.test_feedback import available, batch, reviewed
from tests.test_checks import ROOT

PDF=ROOT/"examples/pdf/elevations.pdf"


@unittest.skipUnless(available,"Install viewer and dev extras")
class Elevations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc=extract_pdf(PDF,elevations=True,second_look=True)

    def test_directions_and_ids(self):
        p=self.doc.pages[0]
        expected={("L-501","right"):"2",("L-501","down"):"7",
                  ("L-501","left"):"4",("L-501","up"):"1",
                  ("L-502","up"):"1",("L-502","right"):"2",
                  ("L-502","down"):"3",("L-502","left"):"4",("L-999","right"):"1"}
        tags=[s for s in p.symbols if s.elevation]
        self.assertEqual({(s.lower,s.elevation.direction):s.upper for s in tags},expected)
        self.assertEqual(len(tags),9)
        self.assertEqual(len({tuple(s.elevation.head_box) for s in tags}),3)
        self.assertEqual(len({tuple(s.elevation.detail_box) for s in tags}),9)
        self.assertEqual({s.reference_id for s in tags},{r.reference_id for r in self.doc.references})
        self.assertTrue(all(s.reference_id.startswith("P001-E") for s in tags))

    def test_off_by_default_and_immutable_replay(self):
        base=extract_pdf(PDF,second_look=True)
        self.assertFalse(base.elevations)
        self.assertFalse(base.references)
        self.assertEqual(enhance_elevations(base,PDF.read_bytes()),self.doc)
        self.assertFalse(base.references)
        self.assertNotEqual(fingerprint(base),fingerprint(self.doc))
        with self.assertRaises(InputError):
            enhance_elevations(base,PDF.read_bytes()+b" ")
        with self.assertRaises(InputError):
            enhance_elevations(self.doc,PDF.read_bytes())

    def test_coverage(self):
        partial=check_pdf(self.doc)
        self.assertNotIn("FAIL",{r.status for r in partial.report.results})
        full=check_pdf(self.doc,complete_register=True,complete_indexes=["L-501","L-502"])
        self.assertEqual([r.code for r in full.report.results if r.status=="FAIL"],
                         ["DETAIL_MISSING","SHEET_MISSING"])
        self.assertEqual(sum(r.status=="PASS" for r in full.report.results),7)
        self.assertIn("7/L-501 | down",full.files["report.md"])
        self.assertIn("Stacked symbols · **0**",full.files["report.md"])

    def test_trace_and_payload(self):
        hit,=trace_references(self.doc,"L-501","7").matches
        self.assertEqual((hit.kind,hit.direction),("elevation","down"))
        data=payload(self.doc,None)
        self.assertEqual(next(r for r in data["rows"] if r["id"]==hit.evidence_id)["direction"],"down")

    def test_human_rejection_does_not_remove_siblings(self):
        event=dict(id="P001-E002",action="reject",note="printed example")
        new=reviewed(apply_decisions(self.doc,batch(self.doc,event)))
        self.assertEqual(len(new.references),8)
        self.assertFalse(trace_references(new,"L-501","7").matches)
        self.assertEqual(len(trace_references(new,"L-501","2").matches),1)

    def test_manual_correction_keeps_geometry_and_original(self):
        event=dict(id="P001-E002",action="correct",note="manual transcription",value="3/L-501")
        new=reviewed(apply_decisions(self.doc,batch(self.doc,event)))
        revised,=trace_references(new,"L-501","3").matches
        self.assertEqual((revised.kind,revised.direction),("manual","down"))
        self.assertEqual(trace_references(self.doc,"L-501","7").matches[0].view_bbox,revised.view_bbox)

    def test_all_rotations(self):
        from benchmarks.stress_elevations import build
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"test.pdf"
            gold=build(path,0)
            d=extract_pdf(path,elevations=True)
        self.assertEqual({p.rotation for p in d.pages},{0,90,180,270})
        for p in d.pages:
            tags=[s for s in p.symbols if s.elevation]
            self.assertEqual({(s.elevation.direction,s.upper,s.lower) for s in tags},gold[p.page_number][-1])
            for s in tags:
                for a,b in zip(project(s.bbox,p.cropbox,p.rotation),s.view_bbox):
                    self.assertAlmostEqual(a,b,places=7)

    def make_case(self,style,caption=None):
        from benchmarks.stress_elevations import draw
        from reportlab.pdfgen.canvas import Canvas
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"one.pdf"
            c=Canvas(str(p),pagesize=(430,270),invariant=1)
            if style=="thin":
                rng=Random(56)
                with patch.object(rng,"choice",side_effect=[.35,"Helvetica"]):
                    draw(c,140,130,18,"L-501",{0:"8"},"faint",rng)
            else:
                draw(c,140,130,18,"L-501",{0:"8"},style,Random(56))
            c.setFont("Helvetica",10)
            if caption:
                c.drawString(209,126,caption)
            c.drawString(290,12,"SHEET: L-101")
            c.showPage()
            c.save()
            return extract_pdf(p,elevations=True)

    def test_no_pair_from_plain_diamond_opposite_or_grid(self):
        for style in ("plain","diamond","opposite","grid"):
            with self.subTest(style=style):
                self.assertFalse(any(s.elevation for s in self.make_case(style).pages[0].symbols))

    def test_legend_and_thin_low_contrast_do_not_enter_rules(self):
        for doc,why in ((self.make_case("solid","ELEVATIONS"),"POSSIBLE_LEGEND"),
                        (self.make_case("thin"),"ELEVATION_WEAK")):
            refs,pending=candidates(doc)
            self.assertFalse(doc.references)
            self.assertIn("SYMBOL_REVIEW_PENDING",doc.pages[0].warnings)
            key,=pending
            self.assertEqual(pending[key],why)
            self.assertEqual(trace_references(doc,"L-501","8").pending[0].direction,"right")
            new=reviewed(apply_decisions(doc,batch(doc,dict(id=key,action="confirm"))))
            self.assertNotIn("SYMBOL_REVIEW_PENDING",new.pages[0].warnings)
            self.assertEqual(new.references[0].reference_id,key)

    def test_ambiguous_number_and_adjacent_centreline(self):
        def token(text,x,y):
            span=self.doc.pages[0].lines[0].model_copy(update=dict(text=text))
            return Token(span,x,y,5,9)
        num=token("4",25,0)
        l,c=token("L",30,3),token("C",34,4)
        self.assertIsNone(_resolve([num,l],[num,l],0,0,14,0))
        self.assertIsNone(_resolve([num,token("5",29,1)],[],0,0,14,0))
        self.assertEqual(_resolve([num,l],[num,l,c],0,0,14,0),num)

    def test_limit_and_render_failure(self):
        with patch("synapse_aec.pdf.elevations.MAX_HEADS",0):
            self.assertIn("ELEVATION_PAIR_LIMIT",extract_pdf(PDF,elevations=True).pages[0].warnings)
        with patch("synapse_aec.pdf.elevations.pixels",side_effect=RuntimeError):
            self.assertIn("ELEVATION_RENDER_FAILED",extract_pdf(PDF,elevations=True).pages[0].warnings)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(main(["check-pdf","--pdf",str(PDF),"--elevations","--out-dir",tmp]),0)
            doc=Extraction.model_validate_json((Path(tmp)/"extraction.json").read_bytes())
            self.assertTrue(doc.elevations and doc.symbol_model)
            self.assertEqual(len(doc.references),9)

    def test_schedule_overlap_and_shared_legend(self):
        from benchmarks.stress_elevations import draw
        from reportlab.pdfgen.canvas import Canvas
        for mode in ("legend","clutter"):
            with tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp)/"guards.pdf"
                c=Canvas(str(p),pagesize=(430,270),invariant=1)
                draw(c,150,130,18,"L-501",{1:"1",3:"2"},"solid",Random(56))
                c.setFont("Helvetica",8)
                if mode=="legend":
                    # Only the upper arm is within the heading's search region.
                    c.drawCentredString(150,177,"LEGEND")
                else:
                    c.drawCentredString(150,138,"A2")
                c.showPage()
                c.save()
                doc=extract_pdf(p,elevations=True)
                self.assertFalse(doc.references)
                tags=[s for s in doc.pages[0].symbols if s.elevation]
                if mode=="legend":
                    self.assertEqual([s.review_reason for s in tags],["POSSIBLE_LEGEND"]*2)
                else:
                    self.assertFalse(tags)

    def test_clean_faint_uses_local_contrast(self):
        d=self.make_case("faint")
        r,=d.references
        t,=[s for s in d.pages[0].symbols if s.elevation]
        self.assertTrue(t.elevation.contrast_normalized)
        self.assertEqual(t.elevation.head_shape,"circle")
        self.assertEqual(r.raw_callout,"8/L-501")
        self.assertTrue(payload(d,None)["rows"][0]["normalized"])
        self.assertFalse(self.make_case("faint","ELEVATIONS").references)

    def test_mixed_elevation_set(self):
        d=extract_pdf(PDF.with_name("mixed-elevations.pdf"),elevations=True,second_look=True)
        self.assertEqual(len(d.references),9)
        tags=[s for s in d.pages[0].symbols if s.elevation]
        self.assertEqual(sum(s.elevation.contrast_normalized for s in tags),4)
        rect=[s for s in tags if s.elevation.head_shape=="rectangle"]
        self.assertEqual({s.upper:s.elevation.direction for s in rect},
                         {"1":"up","2":"right","3":"left","4":"down"})
        self.assertTrue(all(s.elevation.fill is None for s in rect))
        hit,=trace_references(d,"L-502","3").matches
        self.assertEqual((hit.head_shape,hit.direction),("rectangle","left"))
        self.assertEqual(sum(r["shape"]=="rectangle" for r in payload(d,None)["rows"]),4)
        report=check_pdf(d,complete_register=True,complete_indexes=["L-501","L-502"])
        self.assertEqual(sum(r.status=="FAIL" for r in report.report.results),2)
        self.assertIn("3/L-502 | left | rectangle",report.files["report.md"])

    def test_rectangles_all_rotations_and_distractors(self):
        from benchmarks.stress_tabs import build
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"tab.pdf"
            gold=build(path,1)
            d=extract_pdf(path,elevations=True)
        self.assertEqual({p.rotation for p in d.pages},{0,90,180,270})
        for p in d.pages:
            observed=[(s.elevation.direction,s.upper,s.lower,s.elevation.head_shape)
                      for s in p.symbols if s.elevation]
            self.assertCountEqual(observed,list(gold[p.page_number][-1]))

    def test_no_tab_when_crowded_or_ambiguous(self):
        from benchmarks.stress_tabs import rectangle
        from reportlab.pdfgen.canvas import Canvas
        for x,y in [(172,130),(140,119)]:
            with tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp)/"crowded.pdf"
                c=Canvas(str(p),pagesize=(430,270),invariant=1)
                rectangle(c,140,130,20,20,"A-4",{0:"2"},9,1,"standard",.7)
                c.setFont("Helvetica",8)
                c.drawCentredString(x,y-3,"3")
                c.showPage()
                c.save()
                self.assertFalse(extract_pdf(p,elevations=True).references)

    def test_fingerprint_legacy_and_shape_tamper(self):
        from hashlib import sha256
        old=self.doc.model_copy(update={"schema_version":"pdf-0.4.0"})
        raw=old.model_dump_json(exclude={"pages":{"__all__":{"symbols":{"__all__":{
            "elevation":{"head_shape","contrast_normalized","compact_method","visual_score"}}}}}})
        self.assertEqual(fingerprint(Extraction.model_validate_json(raw)),sha256(raw.encode()).hexdigest())
        new=self.doc.model_copy(deep=True)
        tag=next(s for s in new.pages[0].symbols if s.elevation)
        tag.elevation.head_box[0]+=.001
        self.assertNotEqual(fingerprint(new),fingerprint(self.doc))

    def test_merged_tokens_use_original_glyph_boxes(self):
        from benchmarks.stress_tabs import rectangle
        from reportlab.pdfgen.canvas import Canvas
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"compact.pdf"
            c=Canvas(str(path),pagesize=(430,270),invariant=1)
            rectangle(c,155,128,11,11,"A5-3",{0:"9",2:"7",1:"8",3:"6"},9,1,"square",.5)
            c.showPage()
            c.save()
            doc=extract_pdf(path,elevations=True)
        self.assertIn("7 A5-3 9",[s.text for s in doc.pages[0].lines])
        tags=[s for s in doc.pages[0].symbols if s.elevation]
        self.assertEqual({s.upper for s in tags},{"6","7","8","9"})
        self.assertTrue(all(s.lower=="A5-3" for s in tags))
        for tag in tags:
            a,b,u,v=tag.elevation.sheet_box
            self.assertAlmostEqual((a+u)*430/2,155,places=3)
            self.assertLess((u-a)*430,20)

    def test_never_invent_boundaries_in_merged_sheet_number(self):
        from synapse_aec.pdf.elevations import separate_tab_lines
        from synapse_aec.pdf.text import Line
        base=self.doc.pages[0]
        for text in ["14A5-316","A5-319","DETAIL A5-3","2 A5-3 6 4"]:
            span=base.lines[0].model_copy(update={"text":text})
            self.assertIsNone(separate_tab_lines([Line(span,[span.bbox]*len(text))],base.cropbox,base.rotation))

    def test_two_annotation_labels_mark_a_legend(self):
        from benchmarks.stress_elevations import draw
        from reportlab.pdfgen.canvas import Canvas
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"legend.pdf"
            c=Canvas(str(p),pagesize=(430,270),invariant=1)
            draw(c,140,130,18,"L-501",{k:"1" for k in range(4)},"solid",Random(56))
            c.setFont("Helvetica",10)
            c.drawString(273,148,"ELEVATION NUMBER")
            c.drawString(273,105,"SHEET NUMBER")
            c.showPage()
            c.save()
            d=extract_pdf(p,elevations=True)
        self.assertFalse(d.references)
        self.assertEqual(list(candidates(d)[1].values()),["POSSIBLE_LEGEND"]*4)
