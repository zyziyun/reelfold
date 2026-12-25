import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import _isolate  # noqa: E402,F401
from desk_engine.source_review import Reviews
from desk_engine import source_edits
from desk_engine.common import BadRequest
from vstudio import media


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = temp.name
        self.api = Reviews(self.root, Mock())
        self.path = os.path.join(self.root, "take.mp4")
        self.extra = os.path.join(self.root, "portrait.mp4")
        media.run(["ffmpeg", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=6",
                   "-f", "lavfi", "-i", "sine=frequency=600:duration=6", *media.delivery_args(), self.path])
        media.run(["ffmpeg", "-f", "lavfi", "-i", "color=red:s=180x320:r=24:d=1",
                   *media.delivery_args(audio=False), self.extra])
        self.batch = self.api.update(dict(action="new", paths=[self.path, self.extra]))["batches"][0]

    def act(self, action, i=0, **kw):
        b = self.batch
        self.batch = self.api.update(dict(action=action, row=b["rows"][i]["id"], batch=b["id"],
                                          round=b["round"], **kw))["batches"][0]

    def wait(self):
        limit = time.monotonic() + 40
        while self.api.background() and time.monotonic() < limit:
            time.sleep(.05)
        self.assertFalse(self.api.background())
        self.batch = self.api.get()["batches"][0]
        return self.batch["rows"][0]

    def test_batch_versions_and_clock(self):
        self.act("note", at=1, op="cut", start=0, end=1)
        self.act("note", at=2, op="speed", start=1, end=3, value=2)
        self.act("note", at=3, op="insert", start=3, path=self.extra)
        self.act("note", at=4, op="extend", start=3, end=4, value=10)
        self.act("note", at=5, op="tilt", start=4, end=6)
        self.act("submit")
        self.act("keep", 1)
        row = self.wait()
        self.assertEqual(row["state"], "done", row)
        result = row["versions"][-1]
        self.assertAlmostEqual(result["duration"], 15, delta=.08)
        self.assertEqual(result["mapping"][0], dict(offset=0, start=1, rate=2, inserted=False))
        self.assertTrue(result["mapping"][1]["inserted"])
        # No shift from the cut or speed change. The red portrait now starts at output second 1.
        import subprocess
        rgb = subprocess.check_output([media.ffmpeg_bin(), "-v", "error", "-ss", "1.5", "-i", result["path"],
                                       "-frames:v", "1", "-vf", "crop=10:10,scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
        self.assertGreater(rgb[0], 220)
        self.assertLess(max(rgb[1:]), 30)
        self.api = Reviews(self.root, Mock())
        self.act("next")
        self.act("note", at=9, op="cut", start=0, end=9)
        self.act("submit")
        row = self.wait()
        self.assertEqual(len(row["versions"]), 3, row)
        self.assertAlmostEqual(row["versions"][-1]["duration"], 6, delta=.12)
        self.assertAlmostEqual(media.probe(result["path"])["duration"], 15, delta=.08)
        self.assertAlmostEqual(media.probe(self.path)["duration"], 6, delta=.08)

    def test_scene_at_pause_uses_both_nearby_cuts(self):
        path = os.path.join(self.root, "shots.mp4")
        media.run(["ffmpeg", "-f", "lavfi", "-i",
                   "color=black:s=320x180:d=2[a];color=white:s=320x180:d=4[b];"
                   "color=black:s=320x180:d=2[c];[a][b][c]concat=n=3:v=1:a=0",
                   *media.delivery_args(audio=False), path])
        self.assertEqual(source_edits.scene_hint(source_edits.inspect(path), 3), [2, 6])

    def test_queue_and_failure_recovery(self):
        entered, release = threading.Event(), threading.Event()
        real = source_edits.render

        def slow(*args):
            entered.set()
            release.wait(5)
            return real(*args)

        with patch.object(source_edits, "render", slow):
            self.act("note", op="cut", at=1, start=0, end=1)
            self.act("submit")
            self.assertTrue(entered.wait(5))
            self.act("note", 1, op="cut", at=1, start=0, end=1)
            self.act("submit", 1)
            self.assertEqual([r["state"] for r in self.batch["rows"]], ["running", "queued"])
            with self.assertRaises(BadRequest):
                self.act("submit")
            with self.assertRaises(BadRequest):
                self.act("next")
            release.set()
            self.assertEqual(self.wait()["state"], "done")
        failed = self.batch["rows"][1]
        self.assertEqual(failed["state"], "failed")
        self.act("note", 1, replace=failed["notes"][0]["id"], at=.5, op="cut", start=0, end=.5)
        self.act("submit", 1)
        self.wait()
        self.assertEqual(self.batch["rows"][1]["state"], "done")

    def test_explicit_times_override_model_drift(self):
        for text, a, b in [("从第七十五秒到第八十秒拉长十秒", 75, 80),
                           ("从一百一十秒到一百一十五秒拉长十秒", 110, 115),
                           ("Extend by 10 seconds from 1.5 to 9 seconds", 1.5, 9)]:
            wrong = dict(op="extend", start=75, end=85, value=5)
            source_edits.anchor(dict(text=text, at=75), wrong)
            self.assertEqual((wrong["start"], wrong["end"], wrong["value"]), (a, b, 10))
        edit = dict(op="cut", start=0, end=20)
        source_edits.anchor(dict(text="删除从开头到现在", at=13), edit)
        self.assertEqual(edit["end"], 13)

    def test_ai_no_media_or_paths_and_invalid_results(self):
        notes = [dict(id="a", op="ai", text="Trim the first part", at=13)]
        edit = dict(id="a", op="cut", start=0, end=13, value=0)
        with patch("vstudio.llm.complete", return_value={"json": {"edits": [edit]}}) as model:
            self.assertEqual(source_edits.plan(notes, 60), [dict(op="cut", start=0, end=13)])
            self.assertNotIn(self.root, str(model.call_args))
            for bad in [dict(end=61), dict(op="insert", clip=self.path), dict(op="unclear"), dict(id="b")]:
                model.return_value = {"json": {"edits": [dict(edit, **bad)]}}
                with self.assertRaises(BadRequest):
                    source_edits.plan(notes, 60)
        with self.assertRaises(BadRequest):
            source_edits.timeline(dict(duration=60), [edit, dict(edit, start=10, end=20)])


if __name__ == "__main__":
    unittest.main()
