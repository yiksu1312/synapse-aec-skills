"""Pin the offline supplement, including all zero-output pages."""

import subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Supplement(unittest.TestCase):
    def test_queue_preserves_baseline(self):
        import numpy as np
        from copy import deepcopy
        from synapse_aec.pdf.focus_plus import supplemental

        image = np.zeros((100, 100), np.uint8)
        r = dict(
            sha256="test",
            page=1,
            heads=[
                dict(
                    id="one",
                    priority=False,
                    shape="circle",
                    view_bbox=[0.3, 0.3, 0.7, 0.7],
                ),
                dict(id="two", priority=True, shape="rectangle"),
            ],
        )
        frozen = deepcopy(r)
        self.assertEqual(supplemental(r, image)["ids"], ["two"])
        self.assertEqual(r, frozen)
