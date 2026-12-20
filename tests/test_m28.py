import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from hashlib import sha256

from synapse_aec import InputError
from synapse_aec.cli import main
from synapse_aec.pdf import extract_pdf
from synapse_aec.pdf.regions import scan
from synapse_aec.pdf.locator import locate
from tests.test_checks import ROOT
from tests.test_feedback import available


DEMO=ROOT/'examples/pdf/raster-heads.pdf'
AREA=[80,226,760,380]

@unittest.skipUnless(available,'Install viewer and dev extras')
class ReadTests(unittest.TestCase):
    def test_monospace_overhang(self):
        from benchmarks.stress_compact import draw
        from reportlab.pdfgen.canvas import Canvas
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'wide.pdf'
            c=Canvas(str(p),pagesize=(500,220))
            draw(c,180,110,12,'L6-1',{0:'4',1:'3',2:'2',3:'1'},size=.95,font='Courier')
            draw(c,366,110,12,'L6-2',{1:'2'},size=.95,font='Courier',shape='cell')
            c.showPage()
            c.save()
            doc=extract_pdf(p,elevations=True)
        self.assertEqual(sorted((s.upper,s.lower) for s in doc.pages[0].symbols if s.elevation and s.accepted),
                         [(str(i),'L6-1') for i in range(1,5)])

    def test_legend_pair(self):
        from benchmarks.stress_elevations import draw
        from reportlab.pdfgen.canvas import Canvas
        from random import Random
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'legend.pdf'
            c=Canvas(str(p),pagesize=(480,200))
            draw(c,90,100,16,'A301',{1:'3'},'solid',Random(13))
            draw(c,304,100,16,'A302',{1:'4'},'solid',Random(13))
            c.setFont('Helvetica',8)
            c.drawString(144,154,'DETAIL NUMBER')
            c.drawString(144,131,'SHEET NUMBER')
            c.drawString(356,132,'DETAIL NUMBER')
            c.showPage()
            c.save()
            d=extract_pdf(p,elevations=True)
        self.assertEqual({s.lower:s.review_reason for s in d.pages[0].symbols if s.elevation},
                         {'A301':'POSSIBLE_LEGEND','A302':None})

@unittest.skipUnless(available and importlib.util.find_spec('cv2'),'Install viewer, locate and dev')
class ImageOnly(unittest.TestCase):
    def test_image_only(self):
        d=extract_pdf(DEMO,elevations=True)
        self.assertFalse(d.pages[0].lines)
        self.assertFalse(d.references)
        with patch('synapse_aec.pdf.extract.read_lines',side_effect=AssertionError):
            result,_=scan(DEMO,1,AREA)
        self.assertTrue(result['review_only'])
        self.assertFalse(result['truncated'])
        self.assertEqual(result['sha256'],sha256(DEMO.read_bytes()).hexdigest())
        centers=[]
        for t in result['heads']:
            self.assertEqual(t['status'],'review_only')
            self.assertNotIn('sheet',t)
            self.assertNotIn('detail',t)
            a,b,u,v=t['view_bbox']
            self.assertTrue(0<=a<u<=1 and 0<=b<v<=1)
            centers.append((a+u)*420)
        self.assertEqual(len(centers),3)
        for a,b in zip(sorted(centers),[150,420,690]):
            self.assertLess(abs(a-b),6)

    def test_empty_and_invalid(self):
        import numpy as np
        self.assertFalse(locate(np.zeros((120,240),'uint8'),2))
        for arr in (np.ones((18,18)),np.ones((10,10,3),'uint8')):
            with self.assertRaises(InputError):
                locate(arr,2)

    def test_bad_roi(self):
        for args in [(0,None),(2,None),(1,[-1,1,45,46]),(1,[0,0,1,1]),(1,[1,1,400,float('nan')])]:
            with self.assertRaises(InputError):
                scan(DEMO,*args)

    def test_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd=['locate-heads','--pdf',str(DEMO),'--page','1','--out-dir',tmp,'--region',*map(str,AREA)]
            self.assertEqual(main(cmd),0)
            raw=(Path(tmp)/'locations.json').read_bytes()
            self.assertTrue(json.loads(raw)['review_only'])
            viewer=(Path(tmp)/'locations.html').read_text()
            self.assertNotIn('__DATA__',viewer)
            self.assertNotIn('__PAGE__',viewer)
            self.assertIn('data:image/png;base64,',viewer)
            self.assertEqual(main(cmd),1)
            self.assertEqual((Path(tmp)/'locations.json').read_bytes(),raw)

    def test_model_identity(self):
        from importlib.resources import files
        info=json.loads((ROOT/'benchmarks/m28/locator-training.json').read_text())
        data=files('synapse_aec.pdf').joinpath('locator.npz').read_bytes()
        self.assertEqual(sha256(data).hexdigest(),info['sha256'])

    def test_optional_search_preserves_base(self):
        from synapse_aec.pdf.corners import supplement
        from benchmarks.stress_locator import scene
        im,z,_=scene(1285)
        base=locate(im,z,methods=True)
        joined=supplement(im,z,base)
        self.assertEqual(joined[:len(base)],base)
        self.assertTrue(all(h[-1]=='corners' for h in joined[len(base):]))
        result,_=scan(DEMO,1,AREA,corners=True)
        self.assertTrue(result['corner_search'] and result['review_only'])
        self.assertGreaterEqual(len(result['heads']),3)

    def test_determinism(self):
        from benchmarks.stress_locator import scene
        im,z,gold=scene(1162)
        self.assertEqual(locate(im,z),locate(im,z))
