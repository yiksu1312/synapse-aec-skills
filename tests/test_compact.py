"""Full PDF, legacy review and visual-model release checks."""
from hashlib import sha256
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

from synapse_aec import InputError
from synapse_aec.pdf import extract_pdf,trace_references
from synapse_aec.pdf.feedback import fingerprint
from synapse_aec.pdf.models import Extraction
from synapse_aec.pdf.viewer import payload
from tests.test_feedback import available
from tests.test_checks import ROOT

DEMO=ROOT/'examples/pdf/compact-elevations.pdf'


def arms(doc):
    return [s for p in doc.pages for s in p.symbols if s.elevation]


@unittest.skipUnless(available,'Install viewer and dev extras')
class CompactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc=extract_pdf(DEMO,elevations=True)

    def test_real_glyph_positions(self):
        self.assertIn('12L5-114',[l.text for l in self.doc.pages[0].lines])
        tags=arms(self.doc)
        self.assertEqual(len(tags),9)
        self.assertEqual({(s.upper,s.elevation.direction) for s in tags if s.lower=='L5-1'},
                         {('12','left'),('14','right'),('7','down'),('1','up')})
        for s in tags:
            e=s.elevation
            self.assertTrue(s.accepted)
            self.assertEqual(e.compact_method,'vision')
            self.assertGreaterEqual(e.visual_score,.975)
            if s.lower=='L5-1':
                a,b,u,v=e.sheet_box
                self.assertAlmostEqual((a+u)*420,150,places=2)
                self.assertLess((u-a)*840,26)

    def test_modes(self):
        with patch('synapse_aec.pdf.compact.weights',side_effect=AssertionError):
            self.assertFalse(arms(extract_pdf(DEMO)))
            legacy=extract_pdf(DEMO,elevations=True,compact='off')
            geometry=extract_pdf(DEMO,elevations=True,compact='geometry')
        self.assertFalse(any(t.elevation.compact_method for t in arms(legacy)))
        self.assertTrue(any(t.elevation.compact_method=='geometry' for t in arms(geometry)))
        self.assertTrue(all(t.elevation.visual_score is None for t in arms(geometry)))
        self.assertTrue(any(not t.accepted for t in arms(geometry)))
        self.assertNotEqual(fingerprint(geometry),fingerprint(self.doc))
        with self.assertRaises(InputError):
            extract_pdf(DEMO,elevations=True,compact='unknown')

    def test_review_and_reject(self):
        for score,expected in [(.85,9),(.01,0)]:
            with patch('synapse_aec.pdf.compact.visual_score',return_value=score):
                d=extract_pdf(DEMO,elevations=True)
            self.assertEqual(len(arms(d)),expected)
            self.assertFalse(d.references)
            self.assertTrue(all(s.review_reason=='ELEVATION_WEAK' for s in arms(d)))

    def test_evidence_survives_trace_and_review(self):
        t=trace_references(self.doc,'L5-1','12').matches[0]
        self.assertEqual(t.compact_method,'vision')
        self.assertEqual(t.direction,'left')
        row=next(r for r in payload(self.doc,None)['rows'] if r['detail']=='12')
        self.assertEqual(row['visual'],t.visual_score)
        self.assertEqual(row['compact'],'vision')
        raw=self.doc.model_dump()
        raw['pages'][0]['symbols'][0]['elevation']['visual_score']=.5
        other=Extraction.model_validate(raw)
        self.assertNotEqual(fingerprint(other),fingerprint(self.doc))

    def test_legacy_digest(self):
        old=extract_pdf(DEMO.with_name('mixed-elevations.pdf'),elevations=True,compact='off')
        old=old.model_copy(update={'schema_version':'pdf-0.5.0','tool_version':'0.5.0'})
        skip={'elevation':{'compact_method','visual_score'}}
        raw=old.model_dump_json(exclude={'pages':{'__all__':{'symbols':{'__all__':skip}}}})
        self.assertEqual(fingerprint(Extraction.model_validate_json(raw)),sha256(raw.encode()).hexdigest())

    def test_one_direction_without_suffix_anchor(self):
        from reportlab.pdfgen.canvas import Canvas
        from benchmarks.stress_compact import draw
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.pdf'
            c=Canvas(str(path),pagesize=(460,200))
            draw(c,100,100,11,'B4-7',{0:'12'},size=.92)
            draw(c,320,100,11,'B4-7',{0:'12',1:'2'},size=.92)
            c.showPage()
            c.save()
            doc=extract_pdf(path,elevations=True)
        self.assertEqual([l.text for l in doc.pages[0].lines].count('B4-712'),2)
        self.assertEqual(sorted(s.upper for s in arms(doc)),['12','2'])
        self.assertTrue(all(s.elevation.sheet_box[0]>.5 for s in arms(doc)))

    def test_legend_policy(self):
        from reportlab.pdfgen.canvas import Canvas
        from benchmarks.stress_compact import draw
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.pdf'
            c=Canvas(str(path),pagesize=(2200,1000))
            for heading,x in [('LEGEND',800),('FINISH LEGEND',600),('FINISH LEGEND',800)]:
                c.setFont('Helvetica',10)
                c.drawCentredString(x,590,heading)
                draw(c,600,500,11,'B4-7',{1:'2'},size=.9)
                c.showPage()
            c.save()
            doc=extract_pdf(path,elevations=True)
        self.assertEqual([s.review_reason for s in arms(doc)],['POSSIBLE_LEGEND','POSSIBLE_LEGEND',None])

    def test_model_artifact(self):
        from importlib.resources import files
        from synapse_aec.pdf.compact import weights
        m=weights()
        self.assertEqual([a.shape for a in m[:6]],[(364,48),(48,),(48,16),(16,),(16,1),(1,)])
        meta=json.loads((ROOT/'benchmarks/m27/training.json').read_text())
        raw=files('synapse_aec.pdf').joinpath('compact.npz').read_bytes()
        self.assertEqual(sha256(raw).hexdigest(),meta['sha256'])
        self.assertEqual(float(m[-1]),meta['cutoff'])

    def test_decoys(self):
        from benchmarks.stress_compact import run
        got=run(0)['vision']
        self.assertEqual(got['decoys'],160)
        self.assertEqual(got['extra_auto'],0)
        self.assertGreater(got['auto'],.80*got['labels'])
