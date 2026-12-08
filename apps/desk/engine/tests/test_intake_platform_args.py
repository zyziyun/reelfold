"""The composer's platform chip reaches the engine's planner as platform ids (``plan --platforms``), and her request
reaches it in her own words: no "（发布到：YouTube、TikTok）" hint (dogfood 2026-12-08 F4: the YouTube Shorts chip was
written as "YouTube" and planned a 16:9 master; the Chinese hint leaked into English requests)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import _isolate  # noqa: E402,F401

from desk_engine import intake as IN  # noqa: E402


class Capture(IN.Intake):
    def _run(self, pid, args, timeout):
        self.args = list(args)
        return dict(id=pid, prompt=args[args.index("--prompt") + 1], projects=[])


class PlatformArgsTest(unittest.TestCase):
    def setUp(self):
        self.it = Capture(tempfile.mkdtemp(prefix="plat-args-"), None, None, "real")

    def plan(self, prompt, platforms, lang="en"):
        self.it._set("p1", id="p1", state="running", prompt=prompt, platforms=platforms, lang=IN.ui_lang(lang))
        self.it._engine_plan("p1", prompt, ["/tmp/take.mp4"])
        return self.it.args

    def test_chip_platforms_are_ids_and_the_request_is_untouched(self):
        a = self.plan("Edit this talking-head video", ["youtube-shorts", "tiktok"])
        self.assertEqual(a[a.index("--prompt") + 1], "Edit this talking-head video")
        i = a.index("--platforms")
        self.assertEqual(a[i + 1:i + 3], ["youtube-shorts", "tiktok"])
        self.assertFalse(any("发布到" in x for x in a))

    def test_every_vertical_chip_keeps_its_id(self):
        for chip in (["youtube-shorts"], ["tiktok"], ["instagram"], ["xiaohongshu:vertical"], ["douyin"]):
            a = self.plan("把这段录屏切成竖屏短片", chip, "zh-CN")
            self.assertEqual(a[a.index("--platforms") + 1], chip[0])

    def test_no_chip_no_platform_flag(self):
        self.assertNotIn("--platforms", self.plan("Make a vlog", None))


if __name__ == "__main__":
    unittest.main()
