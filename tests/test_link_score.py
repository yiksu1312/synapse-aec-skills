import unittest
from types import SimpleNamespace
from unittest.mock import patch

from benchmarks.score_links import assign, score


class MatchingTests(unittest.TestCase):
    def test_maximum_matching(self):
        self.assertEqual(assign({1:["a","b"],2:["a"]},set()),{1:"b",2:"a"})
        self.assertEqual(assign({1:["a","b"],2:["a"]},{"b"}),{1:"a"})

    def test_no_double_credit(self):
        ref=SimpleNamespace(target_sheet="A101",target_detail="1",
                            location=SimpleNamespace(page_number=1,view_bbox=[0,0,1,1]))
        labels=[dict(page=1,object=i,label="1/A101",style="inline") for i in [1,2]]
        links=[dict(page=1,object=i,box=[0,0,1,1]) for i in [1,2]]
        with patch("benchmarks.score_links.candidates",return_value=({"r":ref},{})):
            self.assertEqual([r["outcome"] for r in score(None,labels,links)],["automatic","missed"])
            with self.assertRaises(ValueError):
                list(score(None,labels,links[:1]))
        with patch("benchmarks.score_links.candidates",return_value=({"r":ref,"q":ref},{"q":"hint"})):
            self.assertEqual([r["outcome"] for r in score(None,labels,links)],["automatic","pending"])
