"""Without an AI model, the rule planner reads a version request for an international platform ("TikTok version",
"a Shorts version", "Reels version") the way it reads the Douyin one, each in its own platform's 9:16 profile."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolate  # noqa: E402,F401

from desk_engine import outputs as OU  # noqa: E402

DOC = dict(words=[dict(w="hello", t=0.2, te=0.6), dict(w="world", t=0.7, te=1.1)], duration=4.0, caps={})


def targets(prompt):
    r = OU.propose(DOC, prompt)
    return [x["op"]["target"] for x in r["proposals"] if x["op"]["op"] == "export_add"], r


class RuleVersionsTest(unittest.TestCase):
    def test_international_platforms(self):
        self.assertEqual(targets("TikTok version")[0], ["tiktok:vertical"])
        self.assertEqual(targets("export a TikTok 9:16 version")[0], ["tiktok:vertical"])   # the editor's chip
        self.assertEqual(targets("a Shorts version")[0], ["youtube-shorts:vertical"])
        self.assertEqual(targets("Reels version")[0], ["instagram:reels"])

    def test_douyin_and_a_bare_shape_unchanged(self):
        self.assertEqual(targets("Douyin version")[0], ["9:16"])
        self.assertEqual(targets("出抖音版")[0], ["9:16"])
        self.assertEqual(targets("a 9:16 version")[0], ["9:16"])
        self.assertEqual(targets("make it shorter")[0], [])

    def test_why_and_help_are_international(self):
        _, r = targets("TikTok version")
        self.assertEqual(r["proposals"][0]["why"]["code"], "why-douyin")
        self.assertIn("TikTok", r["proposals"][0]["why"]["message"])
        _, r = targets("qwerty")
        self.assertIn("TikTok version", r["warnings"][0]["message"])


if __name__ == "__main__":
    unittest.main()
