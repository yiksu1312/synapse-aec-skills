import csv
import importlib.util
import json
import shutil
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from synapse_aec import InputError
from synapse_aec.cli import main
from synapse_aec.pdf import extract_pdf
from synapse_aec.pdf.head_review import blocked, feedback, fields_ok, memory
from synapse_aec.pdf.paths import Views, follow, reviewed_start
from synapse_aec.pdf.regions import scan

ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "examples/pdf/raster-heads.pdf"
CEDAR = ROOT / "examples/pdf/cedar.pdf"
AREA = [80, 226, 760, 380]
HAVE = all(
    importlib.util.find_spec(n) for n in ("pypdfium2", "pdfminer", "pypdf", "numpy", "cv2", "PIL")
)


class Provenance(unittest.TestCase):
    def test_fields(self):
        form = dict(sheet="LA-105", left="01", up="", right="3B", down="")
        self.assertTrue(fields_ok(form))
        for changes in [dict(sheet=""), dict(up="3/4"), dict(down="<>"), dict(left="", right="")]:
            self.assertFalse(fields_ok({**form, **changes}))


@unittest.skipUnless(HAVE, "requires viewer and locate")
class Reader(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "decisions.json"
        self.adapter = self.folder / "adapter.json"

    def review(self):
        result, _ = scan(PDF, 1, AREA, transcribe=True)
        result["marks"] = {"V001": "confirm", "V002": "reject"}
        result["edits"] = {"V001": dict(result["heads"][0]["suggestion"], sheet="L7-4")}
        self.path.write_text(json.dumps(result))
        return result

    def test_flattened_courtyard(self):
        with patch("synapse_aec.pdf.extract.read_lines", side_effect=AssertionError):
            v, _ = scan(PDF, 1, AREA, strict=True)
        self.assertTrue(v["review_only"])
        self.assertFalse(v["suppressed"])
        self.assertEqual({r["suggestion"]["sheet"] for r in v["heads"]}, {"L5-1", "L5-2", "L9-9"})
        a = next(q for q in v["heads"] if q["suggestion"]["sheet"] == "L5-1")
        self.assertEqual(a["suggestion"], dict(sheet="L5-1", up="1", left="12", right="14", down="7"))
        self.assertNotIn("references", v)

    @unittest.skipUnless(shutil.which("tesseract"), "optional Tesseract")
    def test_dual(self):
        v, _ = scan(PDF, 1, AREA, second_ocr=True)
        self.assertTrue(any(q["alternative_sheet"] for q in v["heads"]))

    def test_labels_without_learning(self):
        self.review()
        result = feedback(PDF, self.path)
        self.assertEqual(set(result), {"labels.jsonl"})
        records = [json.loads(v) for v in result["labels.jsonl"].splitlines()]
        self.assertEqual(len(records), 2)
        self.assertTrue(all("vector" not in r for r in records))
        self.assertIsNone(records[1]["fields"])

    def test_incremental(self):
        self.review()
        original = feedback(PDF, self.path, "demo-1")
        self.adapter.write_text(original["adapter.json"])
        adapted, _ = scan(PDF, 1, AREA, adapter=self.adapter, strict=True)
        self.assertEqual([v["id"] for v in adapted["suppressed"]], ["V002"])
        self.assertEqual(adapted["heads"][0]["suggestion"]["sheet"], "L7-4")
        self.assertEqual(adapted["heads"][1]["origin"], "synthetic_mlp")
        adapted["marks"] = {"V003": "confirm"}
        self.path.write_text(json.dumps(adapted))
        result = feedback(PDF, self.path, "demo-2", self.adapter)
        self.assertEqual(len(json.loads(result["adapter.json"])["items"]), 3)
        self.assertEqual(self.adapter.read_text(), original["adapter.json"])
        adapted["marks"] = {"V001": "confirm"}
        self.path.write_text(json.dumps(adapted))
        with self.assertRaises(InputError):
            feedback(PDF, self.path, "demo-2", self.adapter)

    def test_tamper(self):
        r = self.review()
        r["heads"][0]["view_bbox"][0] += 0.01
        self.path.write_text(json.dumps(r))
        with self.assertRaises(InputError):
            feedback(PDF, self.path, "demo-1")

    def test_blocked_and_invalid(self):
        r = self.review()
        with patch("synapse_aec.pdf.head_review.blocked", return_value={sha256(r["sha256"].encode()).hexdigest()}):
            with self.assertRaises(InputError):
                feedback(PDF, self.path, "demo-1")
        with self.assertRaises(InputError):
            feedback(PDF, self.path, " ")
        r["marks"]["V999"] = "confirm"
        self.path.write_text(json.dumps(r))
        with self.assertRaises(InputError):
            feedback(PDF, self.path)

    def test_bad_memory(self):
        self.review()
        data = json.loads(feedback(PDF, self.path, "demo-1")["adapter.json"])
        data["items"][0]["vector"] = "bad%"
        self.adapter.write_text(json.dumps(data))
        with self.assertRaises(InputError):
            memory(self.adapter)

    def test_cli(self):
        self.review()
        cmd = [
            "learn-heads",
            "--pdf",
            str(PDF),
            "--review",
            str(self.path),
            "--out-dir",
            str(self.folder / "out"),
        ]
        self.assertEqual(main(cmd), 0)
        self.assertEqual(main(cmd), 1)


@unittest.skipUnless(HAVE, "requires viewer and locate")
class Traversal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = extract_pdf(CEDAR, elevations=True)
        cls.views = Views.model_validate_json(CEDAR.with_suffix(".views.json").read_bytes())
        cls.ref = "P001-E001"

    def test_scoped(self):
        edges = follow(self.doc, self.ref, self.views)["edges"]
        self.assertEqual(
            [(e["sheet"], e["detail"], e["target_page"]) for e in edges],
            [("L5-1", "1", 2), ("L-701", "2", 3)],
        )
        self.assertEqual(edges[1]["parent"], self.ref)
        self.assertEqual(follow(self.doc, self.ref)["edges"][0]["state"], "matched_no_scope")
        self.assertEqual(follow(self.doc, "P002-R002")["edges"][0]["state"], "sheet_unresolved")

    def test_guard(self):
        with self.assertRaises(InputError):
            follow(self.doc, self.ref, self.views.model_copy(update=dict(sha256="0" * 64)))
        for box in ([0.0, 0.0, 1.0, 1.0], [0.8, 0.3, 0.7, 0.4], [0.0, 0.0, 0.1, 0.2]):
            view = self.views.views[0].model_copy(update=dict(box=box))
            with self.assertRaises(InputError):
                follow(self.doc, self.ref, self.views.model_copy(update=dict(views=[view])))

    def test_cycle(self):
        refs = [
            r.model_copy(update=dict(target_sheet="L5-1", target_detail="1"))
            if r.reference_id == "P002-R001"
            else r
            for r in self.doc.references
        ]
        doc = self.doc.model_copy(update=dict(references=refs))
        self.assertEqual(follow(doc, self.ref, self.views)["edges"][-1]["state"], "cycle")

    def test_reviewed_start(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.json"
            report, _ = scan(CEDAR, 1, [310, 265, 480, 420], transcribe=True, corners=True)
            report["marks"] = {"V001": "confirm"}
            path.write_text(json.dumps(report))
            labels = path.with_suffix(".jsonl")
            labels.write_text(feedback(CEDAR, path)["labels.jsonl"])
            doc = reviewed_start(self.doc, "V001.up", labels)
            self.assertEqual(follow(doc, "V001.up", self.views)["edges"][-1]["target_page"], 3)
            with self.assertRaises(InputError):
                reviewed_start(self.doc, "V001.right", labels)
            with self.assertRaises(InputError):
                reviewed_start(self.doc.model_copy(update=dict(sha256="0" * 64)), "V001.up", labels)

    def test_duplicates(self):
        pages = list(self.doc.pages)
        pages[2] = pages[2].model_copy(update=dict(sheet_id="L5-1"))
        self.assertEqual(
            follow(self.doc.model_copy(update=dict(pages=pages)), self.ref)["edges"][0]["state"],
            "ambiguous_sheet",
        )
        pages[1] = pages[1].model_copy(update=dict(details=pages[1].details * 2))
        pages[2] = self.doc.pages[2]
        self.assertEqual(
            follow(self.doc.model_copy(update=dict(pages=pages)), self.ref)["edges"][0]["state"],
            "ambiguous_detail",
        )
