from hashlib import sha256
from types import SimpleNamespace
import json
import unittest

from scripts.demo import DIGEST, SAMPLE, simulated_decision
from synapse_aec.pdf.head_review import blocked, fingerprint
from tests.test_checks import ROOT


class Alpha(unittest.TestCase):
    def test_known_sample(self):
        self.assertEqual(sha256(SAMPLE.read_bytes()).hexdigest(), DIGEST)

    def test_demo_does_not_correct_other_drawings(self):
        with self.assertRaises(ValueError):
            simulated_decision(SimpleNamespace(sha256="0" * 64))

    def test_exclusions(self):
        self.assertEqual(len(blocked()), 41)
        self.assertTrue(all(len(bytes.fromhex(entry)) == 32 for entry in blocked()))
        self.assertNotIn(fingerprint(DIGEST), blocked())

    def test_historical_scope(self):
        data = json.loads((ROOT / "benchmarks/summary.json").read_bytes())
        combined = [sum(pair) for pair in zip(data["first_plus"], data["second_plus"])]
        self.assertEqual(combined, [42, 0, 8])
        self.assertEqual(data["rotated_plus"], [0, 0, 5])
