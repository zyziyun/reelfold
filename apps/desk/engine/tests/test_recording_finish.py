"""A recording's Finish, against the real engine (this monorepo's lib/, real ffmpeg, the fake transcriber): the take
the editor opened is finished in place. Its transcript gives the captions (nothing is transcribed again, no new
project), a landscape take gets a 9:16 version for Shorts / TikTok while YouTube keeps the 16:9 take, one final render
of each, and the recording is marked finished: one row, Ready to post, counted once in Publish's queue (the raw take
before Finish is never counted)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import _isolate  # noqa: E402,F401

from desk_engine import outputs as OU  # noqa: E402
from desk_engine.calendar import Calendar  # noqa: E402
from desk_engine.caps import CliRunner  # noqa: E402
from desk_engine.common import BadRequest, Registry  # noqa: E402
from desk_engine.create import CreateApi  # noqa: E402
from desk_engine.history import History  # noqa: E402

TESTS = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.environ.get("VSTUDIO_ENGINE_PATH") or os.path.abspath(os.path.join(TESTS, "..", "..", "..", ".."))
HAVE = os.path.isdir(os.path.join(ENGINE, "lib", "vstudio", "project")) and shutil.which("ffmpeg")


def session(root, name, seconds, size="320x180"):
    d = os.path.join(root, "recordings", name)
    os.makedirs(d)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=24:duration={seconds}",
                    "-c:v", "libvpx-vp9", "-b:v", "200k", "-deadline", "realtime", os.path.join(d, "camera.webm")], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=220:duration={seconds}",
                    "-c:a", "libopus", os.path.join(d, "mic.webm")], check=True)
    with open(os.path.join(d, "session.json"), "w") as f:
        json.dump(dict(id=name, slug="recording", title="My take", script=[], studio=False,
                       tracks=dict(camera=dict(file="camera.webm", start_ms=0), mic=dict(file="mic.webm", start_ms=0))), f)
    with open(os.path.join(d, "takes.json"), "w") as f:
        json.dump([], f)
    return d


class FinishOpsTest(unittest.TestCase):
    """The edit Finish applies, without media."""

    def doc(self, w=1920, h=1080, **kw):
        d = dict(mode="flattened", words=[dict(w="hi", t=0.1, te=0.4)], captions=[], exports=[],
                 caps=dict(caption_add=True, burned_captions=False), files=[dict(w=w, h=h)], recording=dict(screen=False))
        d.update(kw)
        return d

    def test_landscape_take_gets_one_vertical_version_for_shorts_and_tiktok(self):
        ops = OU.finish_ops(self.doc(), ["youtube", "youtube-shorts", "tiktok"])
        self.assertEqual(ops[0], dict(op="caption_add", from_transcript=True))
        self.assertEqual(ops[1], dict(op="caption_placement", mode="none"))
        ex = [o for o in ops if o["op"] == "export_add"]
        self.assertEqual(len(ex), 1)                                 # YouTube is the take itself; one 9:16 for both
        self.assertEqual(ex[0]["target"], "youtube-shorts:vertical")
        self.assertEqual(ex[0]["layout"], "auto")                    # a camera take is reframed

    def test_screen_recording_keeps_the_whole_frame(self):
        ops = OU.finish_ops(self.doc(recording=dict(screen=True)), ["tiktok"])
        self.assertEqual([o["layout"] for o in ops if o["op"] == "export_add"], ["band"])

    def test_portrait_take_gets_a_16_9_for_youtube_with_the_whole_frame(self):
        ops = OU.finish_ops(self.doc(w=1080, h=1920), ["youtube", "tiktok"])
        self.assertEqual([(o["target"], o["layout"]) for o in ops if o["op"] == "export_add"], [("youtube:horizontal", "band")])

    def test_nothing_twice(self):
        d = self.doc(captions=[dict(id="a1", added=True)], exports=[dict(target="tiktok:vertical")])
        self.assertEqual(OU.finish_ops(d, ["youtube", "tiktok", "instagram"]), [])
        self.assertEqual(OU.finish_ops(self.doc(words=[]), []), [])   # no speech: no captions to add


@unittest.skipUnless(HAVE, "engine repo or ffmpeg not found")
class FinishRealTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        home = os.path.join(self.root, "home")
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.path.join(ENGINE, "lib"), TESTS]),
                   VSTUDIO_OUTPUT_TRANSCRIBER="_fake_asr:words", VSTUDIO_HOME=home)
        for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "VSTUDIO_LLM_PROVIDER"):
            env.pop(k, None)
        self.patch = mock.patch.dict(os.environ, {"DESK_HISTORY_WATCH": os.path.join(self.root, "none"), "VSTUDIO_HOME": home})
        self.patch.start()
        self.take = session(home, "20261010-140200-recording", 4)
        data = os.path.join(self.root, "desk")
        self.h = History(data, Registry(data))
        self.o = OU.Outputs(data, self.h, CliRunner(sys.executable, env))
        self.env = env
        self.cal = Calendar(data, self.h, self.o)

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.root, True)

    def row(self, item):
        return next(r for r in self.h.list()["items"] if r["id"] == item)

    def test_finish_in_place(self):
        out = subprocess.run([sys.executable, "-m", "vstudio.create", "--json", "record", "ingest", self.take, "--target", "edit"],
                             env=self.env, capture_output=True, text=True, check=True)
        res = CreateApi(self.root, None)._after_ingest(json.loads(out.stdout))
        item, clip = res["item"], res["clip"]
        self.assertTrue(self.row(item)["recording_source"])          # the raw take: Ready to make
        self.assertNotIn(item, [q["item"] for q in self.cal.list()["queue"]])   # and not a clip ready to go
        n_before = len(self.h.list()["items"])
        r = self.o.finish(item, clip, ["youtube", "youtube-shorts", "tiktok"])
        self.assertTrue(r["finished"])
        self.assertEqual({t["target"] for t in r["targets"]}, {"primary", "youtube-shorts:vertical"})
        self.assertEqual(len(self.h.list()["items"]), n_before)      # no second project
        doc = self.o.show(item, clip)
        self.assertTrue(doc["recording"]["finished"])
        self.assertEqual([c["text"] for c in doc["captions"]], ["hello world again"])
        self.assertFalse(self.row(item)["recording_source"])         # one row, made
        cl = self.o.clips(item)["clips"][0]
        self.assertEqual(sorted(f["aspect"] for f in cl["files"]), ["16:9", "9:16"])
        self.assertLess(cl["duration"], doc["duration"])             # the list says the edited length
        self.assertEqual([q["item"] for q in self.cal.list()["queue"]], [item])  # counted once
        # finished again (the editor's button after more edits): nothing added twice
        again = self.o.finish(item, clip, ["youtube", "tiktok"])
        self.assertEqual(again["ops"], [])

    def test_only_a_recording(self):
        with self.assertRaises((BadRequest, KeyError)):
            self.o.finish("000000000000", "recording", [])


if __name__ == "__main__":
    unittest.main()
