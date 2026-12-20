"""Release checks. No third-party drawing is needed."""

from pathlib import Path
import json, csv
from hashlib import sha256
from tempfile import TemporaryDirectory
import unittest
from tests.test_m29 import ROOT, HAVE, CEDAR
from synapse_aec import InputError
from synapse_aec.pdf.head_review import blocked

W = ROOT / "examples/pdf/willow.pdf"
PNG = ROOT / "examples/low31.png"


@unittest.skipUnless(HAVE, "requires vision extras")
class Evaluation31(unittest.TestCase):
    def test_oos_warning(self):
        from synapse_aec.pdf.raster31 import image_review

        r = image_review(PNG, 108)
        self.assertEqual(
            {v["suggestion"]["sheet"] for v in r["heads"]}, {"L2.45", "S-8"}
        )
        self.assertTrue(r["review_only"])
        self.assertIn("Closed set", r["warning"])
        with self.assertRaises(InputError):
            image_review(PNG, 400)
        with self.assertRaises(InputError):
            image_review(W, 108)

    def test_focus_export(self):
        from synapse_aec.pdf.focus import focused, export

        v, _ = focused(W, 1, [73, 227, 782, 356])
        self.assertEqual(v["priority_count"], 3)
        self.assertEqual(
            [q["suggestion"]["sheet"] for q in v["heads"]], ["A7.1.4", "L-502", "L5-2"]
        )
        labels = export(W, dict(v, marks={"V002": "confirm"}))
        self.assertEqual(json.loads(labels["labels.jsonl"])["fields"]["up"], "E1")
        with self.assertRaises(InputError):
            export(W, dict(v, policy_sha256="a" * 64, marks={"V002": "confirm"}))

    def test_deferred(self):
        from synapse_aec.pdf.frame31 import report

        frame = report(CEDAR, 2)
        self.assertEqual(len([r for r in frame["frames"] if not r["defer"]]), 2)
        self.assertTrue(frame["review_only"])
        self.assertNotIn("views", frame)
        with self.assertRaises(InputError):
            report(CEDAR, 0)
        summary = json.loads((ROOT / "benchmarks/summary.json").read_bytes())
        self.assertEqual(sum(q["fn"] for q in summary["views"]), 16)
