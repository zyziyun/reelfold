import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIB = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "lib"))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import _isolate  # noqa: E402,F401

from desk_engine.caption_delivery import caption_delivery  # noqa: E402
from desk_engine.caption_terms import caption_terms  # noqa: E402
from desk_engine import outputs as OU  # noqa: E402
from desk_engine.common import BadRequest, Registry  # noqa: E402
from desk_engine.history import History  # noqa: E402

HAVE = bool(shutil.which("ffmpeg")) and os.path.isdir(os.path.join(LIB, "vstudio", "project"))


@unittest.skipUnless(HAVE, "ffmpeg and the real engine")
class CaptionTermsTest(unittest.TestCase):
    def setUp(self):
        from vstudio.project import outputs, works
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        watch = os.path.join(root.name, "demos")
        self.d = os.path.join(watch, "terms")
        os.makedirs(os.path.join(self.d, "final"))
        env = mock.patch.dict(os.environ, {"DESK_HISTORY_WATCH": watch, "VSTUDIO_DEFAULT_PERSONA": "1",
                                           "VSTUDIO_HOME": os.path.join(root.name, "home")})
        env.start()
        self.addCleanup(env.stop)
        master = os.path.join(root.name, "master.mp4")
        audio = (["-f", "lavfi", "-i", "sine=frequency=660:duration=3", "-c:a", "aac"]
                 if self._testMethodName.startswith("test_audition") else [])
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=360x480:rate=25:duration=3", *audio,
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", master], check=True)
        cues = os.path.join(root.name, "cues.json")
        with open(cues, "w", encoding="utf-8") as f:
            json.dump(dict(cues=[dict(start=.2, end=1.8, text="rak is not rak", alt="Hello"),
                                 dict(start=1.9, end=2.8, text="从新桥镇走过一座新桥", alt="Bridge")]), f)
        self.a, self.b, self.c = ["final/" + n + ".mp4" for n in ("A_one", "B_two", "C_three")]
        for oid in (self.a, self.b, self.c):
            shutil.copyfile(master, os.path.join(self.d, oid))
            outputs.register_master(self.d, oid, master, cues)
        works.adopt(self.d)
        self.other = os.path.join(watch, "other")
        os.makedirs(os.path.join(self.other, "final"))
        shutil.copyfile(master, os.path.join(self.other, self.a))
        outputs.register_master(self.other, self.a, master, cues)
        works.adopt(self.other)
        data = os.path.join(root.name, "desk")
        history = History(data, Registry(data))
        self.o = OU.Outputs(data, history, runner=object())
        self.item = next(r["id"] for r in history.list()["items"] if r["dir"] == self.d)
        self.out = outputs

    def request(self, action="find", rows=None, term="rak", replacement="RAG"):
        return caption_terms(self.o, self.item, dict(action=action, term=term, replacement=replacement, rows=rows))

    def text(self, oid, index=0):
        return self.out.show(self.d, oid)["captions"][index]["text"]

    def test_select_reopen_export_and_undo(self):
        from vstudio.project import outrender
        from vstudio.subs import srt_read
        self.out.edit(self.d, self.a, dict(op="caption_style", style=dict(position="top")))
        hits = self.request()["matches"]
        self.assertEqual(len(hits), 6)
        self.assertFalse(self.request(term="RAK")["matches"])
        steps = self.request("apply", hits[:4:2])["steps"]
        self.assertEqual(len(steps), 2)
        self.assertEqual(self.text(self.a), "RAG is not rak")
        self.assertEqual(self.text(self.b), "RAG is not rak")
        self.assertEqual(self.text(self.c), "rak is not rak")
        self.assertEqual(self.out.show(self.other, self.a)["captions"][0]["text"], "rak is not rak")
        self.assertEqual(self.out.show(self.d, self.a)["state"]["captions"]["style"]["position"], "top")
        result = outrender.render(self.d, self.a, quality="final")
        tracks = result["targets"][0]["sidecars"]
        cue = srt_read(next(t["file"] for t in tracks if t["format"] == "srt"))[0]
        self.assertEqual((cue.text, cue.start, cue.end), ("RAG is not rak", .2, 1.8))
        self.request("undo", steps)
        self.assertEqual(len(self.request()["matches"]), 6)
        self.assertEqual(self.text(self.a), "rak is not rak")

    def test_stale_selection_and_undo_are_all_or_nothing(self):
        hits = self.request()["matches"]
        self.out.edit(self.d, self.b, dict(op="caption_remove", cue="0"))
        with self.assertRaises(BadRequest):
            self.request("apply", hits)
        self.assertEqual(self.text(self.a), "rak is not rak")
        hits = self.request()["matches"]
        self.assertEqual(len(hits), 4)
        steps = self.request("apply", hits)["steps"]
        self.out.edit(self.d, self.c, dict(op="caption_style", style=dict(position="top")))
        with self.assertRaises(BadRequest):
            self.request("undo", steps)
        self.assertEqual(self.text(self.a), "RAG is not RAG")

    def test_partial_words_require_opt_in_at_search_and_apply(self):
        self.assertFalse(self.request(term="ak")["matches"])
        self.assertFalse(self.request(term="ra")["matches"])
        request = dict(action="find", term="ak", partial=True)
        hits = caption_terms(self.o, self.item, request)["matches"]
        self.assertEqual(len(hits), 6)
        self.assertIsNone(hits[0]["audio"])
        with self.assertRaises(BadRequest):
            self.request("apply", hits[:1], "ak", "ag")
        caption_terms(self.o, self.item, dict(request, action="apply", rows=hits[:1], replacement="ag"))
        self.assertEqual(self.text(self.a), "rag is not rak")
        self.assertEqual(len(self.request(term="新桥")["matches"]), 6)

    def test_complete_phrase_in_context(self):
        hits = self.request(term="新桥镇")["matches"]
        self.assertEqual(len(hits), 3)
        self.request("apply", hits[:1], "新桥镇", "辛桥镇")
        self.assertEqual(self.text(self.a, 1), "从辛桥镇走过一座新桥")
        self.assertEqual(self.text(self.b, 1), "从新桥镇走过一座新桥")

    def test_delivery_matches_the_edit_and_never_reuses_a_stale_translation(self):
        def request(**body):
            return caption_delivery(self.o, self.item, "A_one", body)

        folder = Path(self.d).parent / "delivery"
        folder.mkdir()
        preview = request()
        self.assertEqual(preview["total"], 2)
        self.assertEqual(preview["gaps"], [])
        full = request(directory=str(folder), revision=preview["revision"])
        original = {Path(p): Path(p).read_bytes() for p in full["files"]}
        self.assertEqual(len(original), 5)
        self.out.edit(self.d, self.a, [dict(op="caption_text", cue="0", text="New text", force=True),
                                      dict(op="speed", value=2)])
        stale = request(directory=str(folder), revision=preview["revision"])
        self.assertTrue(stale["changed"])
        self.assertEqual(len(list(folder.iterdir())), 1)
        self.assertEqual(stale["gaps"], ["00:00:00.100"])
        new = request(directory=str(folder), revision=stale["revision"])
        files = {Path(p).name: Path(p).read_text(encoding="utf-8") for p in new["files"]}
        self.assertEqual(len(files), 5)
        self.assertNotIn("Hello", "".join(files.values()))
        self.assertIn("New text", files["A_one.source.srt"])
        self.assertIn("00:00:00,950", files["A_one.translation.PARTIAL_1_missing.srt"])
        self.assertIn("Bridge", files["A_one.bi.PARTIAL_1_missing.srt"])
        self.out.edit(self.d, self.a, dict(op="caption_remove", cue="1"))
        missing = request()
        self.assertEqual(missing["total"], 1)
        saved = request(directory=str(folder), revision=missing["revision"])
        self.assertEqual({Path(p).suffix for p in saved["files"]}, {".srt", ".vtt"})
        self.assertEqual(len(saved["files"]), 2)
        self.assertTrue(all(p.read_bytes() == data for p, data in original.items()))

    def test_delivery_omits_trimmed_captions_and_checks_the_destination(self):
        self.out.edit(self.d, self.a, dict(op="trim", start=1.85, snap=False))
        preview = caption_delivery(self.o, self.item, "A_one", {})
        self.assertEqual(preview["total"], 1)
        self.assertEqual(preview["gaps"], [])
        for directory in ("", "relative", os.path.join(self.d, "absent")):
            with self.assertRaises(BadRequest):
                caption_delivery(self.o, self.item, "A_one", dict(directory=directory, revision=preview["revision"]))

    def test_preview_is_bound_to_project_and_silent_media_cannot_be_auditioned(self):
        other = next(r["id"] for r in self.o.history.list()["items"] if r["dir"] == self.other)
        a = caption_delivery(self.o, self.item, "A_one", {})
        b = caption_delivery(self.o, other, "A_one", {})
        self.assertNotEqual(a["revision"], b["revision"])
        self.assertEqual(a["samples"], [])
        with self.assertRaises(BadRequest):
            caption_delivery(self.o, self.item, "A_one", dict(sample=0, revision=a["revision"]))

    def test_audition_uses_only_retained_source_audio_and_rejects_stale_requests(self):
        import base64
        import numpy as np
        root = Path(self.d).parents[1]
        cues = root / "cues.json"
        doc = json.loads(cues.read_text(encoding="utf-8"))
        doc["cues"].insert(1, dict(start=1.8, end=1.88, text="Here", alt="ici"))
        cues.write_text(json.dumps(doc), encoding="utf-8")
        self.out.edit(self.d, self.a, dict(op="trim", start=.8, snap=False))

        def request(**body):
            return caption_delivery(self.o, self.item, "A_one", body)

        a = request()
        self.assertAlmostEqual(a["samples"][0]["start"], .8)
        self.assertEqual(len(a["samples"]), 3, a)
        self.assertEqual(a["samples"][2]["at"], "00:00:01.100")
        self.assertEqual([x["alt"] for x in a["samples"]], ["Hello", "ici", "Bridge"])
        for i, duration in enumerate((1, .08, .9)):
            result = request(sample=i, revision=a["revision"])
            pcm = np.frombuffer(base64.b64decode(result["pcm"]), dtype="<f4")
            self.assertEqual(len(pcm), round(result["rate"] * duration))
            self.assertGreater(np.max(np.abs(pcm)), .03)
        for invalid in (-1, 3, True, "0"):
            with self.assertRaises(BadRequest):
                request(sample=invalid, revision=a["revision"])
        doc["cues"][1]["alt"] = "là"
        cues.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaises(BadRequest):
            request(sample=1, revision=a["revision"])
