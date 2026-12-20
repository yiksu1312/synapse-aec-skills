"""Regression tests for the opt-in reader and human-approved view map."""

import csv
import json
import unittest
from hashlib import sha256
from tempfile import TemporaryDirectory
from unittest.mock import patch

from synapse_aec import InputError
from synapse_aec.pdf import extract_pdf
from synapse_aec.pdf.head_review import feedback, blocked
from synapse_aec.pdf.paths import Views, follow
from synapse_aec.pdf.regions import scan
from synapse_aec.pdf.views import suggest_views
from tests.test_m29 import ROOT, CEDAR, HAVE

WILLOW = ROOT / "examples/pdf/willow.pdf"
@unittest.skipUnless(HAVE, "requires viewer and locate")
class Adaptive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("synapse_aec.pdf.extract.read_lines", side_effect=AssertionError):
            cls.data, _ = scan(WILLOW, 1, [73, 227, 782, 356], adaptive=True)
        cls.doc = extract_pdf(CEDAR, elevations=True)

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        from pathlib import Path

        self.file = Path(folder.name) / "review.json"

    def test_raster_all_fields(self):
        from pypdf import PdfReader

        self.assertFalse(PdfReader(WILLOW).pages[0].extract_text().strip())
        self.assertTrue(self.data["review_only"])
        self.assertEqual(self.data["schema_version"], "head-locations-3")
        self.assertEqual(self.data["local_dpi"], 432)
        self.assertEqual(len(self.data["heads"]), 3)
        expected = {
            "A7.1.4": ["66", "26", "68", "28"],
            "L-502": ["E1", "E2", "E3", "E4"],
            "L5-2": ["1", "2", "3", "4"],
        }
        for h in self.data["heads"]:
            v = h["suggestion"]
            self.assertEqual(set(v), set(h["field_scores"]))
            self.assertEqual(
                [v[k] for k in ("up", "right", "down", "left")],
                expected.pop(v["sheet"]),
            )
        self.assertFalse(expected)

    def test_no_implicit_training(self):
        self.file.write_text(
            json.dumps(dict(self.data, marks={"V001": "confirm", "V002": "pending"}))
        )
        out = feedback(WILLOW, self.file)
        self.assertEqual(set(out), {"labels.jsonl"})
        row = json.loads(out["labels.jsonl"])
        self.assertEqual(row["glyph_sha256"], self.data["glyph_sha256"])
        self.assertEqual(row["id"], "V001")

    def test_replay_rejects_forged_reader(self):
        self.file.write_text(
            json.dumps(
                dict(self.data, glyph_sha256="f" * 64, marks={"V001": "confirm"})
            )
        )
        with self.assertRaises(InputError):
            feedback(WILLOW, self.file, "WILLOW")

    def test_feedback_rights(self):
        self.file.write_text(json.dumps(dict(self.data, marks={"V002": "confirm"})))
        with patch(
            "synapse_aec.pdf.head_review.blocked",
            return_value={sha256(self.data["sha256"].encode()).hexdigest()}
        ):
            with self.assertRaises(InputError):
                feedback(WILLOW, self.file, "WILLOW")
        result = feedback(WILLOW, self.file, "SYNAPSE-WILLOW-ORIGINAL")
        self.assertEqual(len(json.loads(result["adapter.json"])["items"]), 1)

    def test_proposals_are_not_approvals(self):
        self.file.write_text(self.doc.model_dump_json())
        out = suggest_views(CEDAR, self.file, [])
        q = json.loads(out["proposals.json"])
        self.assertEqual(
            [(v["page"], v["detail"]) for v in q["views"]], [(2, "1"), (2, "3")]
        )
        self.assertEqual(
            q["skipped"], [dict(page=3, detail="2", reason="no_unique_frame")]
        )
        self.assertNotIn("__PAYLOAD__", out["views.html"])
        with self.assertRaises(ValueError):
            Views.model_validate(q)
        approved = Views(sha256=q["sha256"], views=q["views"][:1])
        edges = follow(self.doc, "P001-E001", approved)["edges"]
        self.assertEqual([e["sheet"] for e in edges], ["L5-1", "L-701"])
        self.assertEqual(edges[-1]["state"], "matched_no_scope")

    def test_wrong_source_or_page(self):
        self.file.write_text(self.doc.model_dump_json())
        for pdf, pages in [(WILLOW, [1]), (CEDAR, [0]), (CEDAR, [4])]:
            with self.assertRaises(InputError):
                suggest_views(pdf, self.file, pages)
