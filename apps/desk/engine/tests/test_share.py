"""Share for review (desk side): the dialog options (clips, versions, privacy warnings incl. desk-side privacy
stickers), the build job (folder + zip, no local paths in the page), the privacy ack gate, feedback import ->
Inbox items (approve / change), answering (approve -> the clip shows approved), Undo, and the routes."""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIB = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "lib"))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import _isolate  # noqa: E402,F401

from desk_engine import outputs as OU  # noqa: E402
from desk_mock.outputs_desk import DeskOutputs  # noqa: E402
from desk_engine.common import BadRequest, EventBus, Registry  # noqa: E402
from desk_engine.history import History  # noqa: E402
from desk_engine.inbox import Inbox  # noqa: E402
from desk_engine.share import Share  # noqa: E402

HAVE = bool(shutil.which("ffmpeg")) and os.path.isdir(os.path.join(LIB, "vstudio", "project"))
POST = "# 发布文案\n\n## A_one.mp4\n\nOne title\n\nBody one.\n\n#tag\n\n## B_two.mp4\n\nTwo title\n\nBody two.\n"


def _clip(path, duration=1):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=180x240:rate=25:duration={duration}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}", "-shortest", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", path], check=True)


def code_of(share, rows, who="Mia"):
    raw = json.dumps(dict(k="rf", v=1, s=share, n=who, t="2026-10-07T10:00:00Z", c=rows), ensure_ascii=False)
    return "RFB1." + base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


@unittest.skipUnless(HAVE, "ffmpeg + the engine lib are needed")
class ShareTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.watch = os.path.join(self.root, "demos")
        self.d = os.path.join(self.watch, "week12")
        os.makedirs(os.path.join(self.d, "final"))
        for n in ("A_one", "B_two"):
            _clip(os.path.join(self.d, "final", f"{n}.mp4"))
        with open(os.path.join(self.d, "final", "post.md"), "w", encoding="utf-8") as f:
            f.write(POST)
        self.env = mock.patch.dict(os.environ, {"DESK_HISTORY_WATCH": self.watch,
                                                "VSTUDIO_HOME": os.path.join(self.root, "home")})
        self.env.start()
        data = os.path.join(self.root, "desk")
        self.bus = EventBus()
        self.h = History(data, Registry(data))
        self.o = DeskOutputs(data, self.h)
        self.inbox = Inbox(data, self.h)
        self.s = Share(data, self.h, self.o, self.inbox, self.bus)
        self.item = next(r["id"] for r in self.h.list()["items"] if r["dir"] == self.d)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def _build(self, **b):
        j = self.s.start(self.item, dict(dict(quality="small"), **b))
        for _ in range(300):
            st = self.s.job(j["job"])
            if st["state"] != "running":
                return st
            time.sleep(0.05)
        self.fail("share job did not finish")

    def test_options_build_and_ack_gate(self):
        opt = self.s.options(self.item)
        self.assertEqual([c["id"] for c in opt["clips"]], ["A_one", "B_two"])
        self.assertEqual(opt["privacy"]["warnings"], [])
        st = self._build(clips=["B_two"], footer=False, expiry_note="Reply by Friday")
        self.assertEqual(st["state"], "done", st)
        r = st["result"]
        self.assertTrue(os.path.isfile(r["index"]) and os.path.isfile(r["zip"]))
        self.assertTrue(r["dir"].startswith(os.path.join(self.d, "review-links")))
        with open(r["json"], encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual([c["id"] for c in data["clips"]], ["clip-001"])
        self.assertIn("Two title", data["clips"][0]["caption"])
        self.assertFalse(data["footer"])
        self.assertEqual(data["expiry_note"], "Reply by Friday")
        with open(r["index"], encoding="utf-8") as f:
            self.assertNotIn(self.root, f.read())
        # a privacy sticker on a clip (the engine's output edit document) needs an ack before anything is shared
        from vstudio.project import outputs as EO
        from vstudio.project import works
        works.adopt(self.d)
        row = next(r for r in EO.list_outputs(self.d)["outputs"] if r["id"].endswith("A_one.mp4"))
        os.makedirs(row["edit_dir"], exist_ok=True)
        with open(os.path.join(row["edit_dir"], "edit.json"), "w") as f:
            json.dump(dict(version=EO.DOC_VERSION, steps=[], state=dict(effects=[dict(effect="privacy-sticker", start=0)])), f)
        opt = self.s.options(self.item)
        self.assertTrue(opt["privacy"]["needs_ack"])
        self.assertEqual(opt["privacy"]["warnings"][0]["code"], "masked-people")
        with self.assertRaises(Exception):
            self.s.start(self.item, dict(quality="small"))
        self.assertEqual(self._build(ack=True)["state"], "done")
        with self.assertRaises(Exception):
            self.s.start(self.item, dict(quality="8k"))

    def test_feedback_import_inbox_answer_and_undo(self):
        r = self._build()["result"]
        code = code_of(r["share"], [["A_one", "a", ""], ["B_two", "c", "0:01 too loud"]])
        imp = self.s.import_feedback(dict(text="Thanks!\n" + code))
        self.assertEqual((imp["items"], imp["duplicates"], imp["project"]), (2, 0, self.item))
        again = self.s.import_feedback(dict(text=code))
        self.assertEqual((again["items"], again["duplicates"]), (0, 2))
        items = {i["kind"]: i for i in self.inbox.list()["items"] if i["source"] == "feedback"}
        self.assertEqual(set(items), {"feedback-approve", "feedback-change"})
        ch = items["feedback-change"]
        self.assertEqual(ch["options"][0]["clip_id"], "B_two")
        self.assertEqual(ch["params"]["who"], "Mia")
        self.assertEqual(ch["text"], "0:01 too loud")
        chat = self.o.show(self.item, "B_two")["chat"]
        self.assertEqual((chat[-1]["status"], chat[-1]["text"]), ("note", "Mia: 0:01 too loud"))
        ap = items["feedback-approve"]
        self.inbox.answer([ap["key"]])
        a = next(c for c in self.o.clips(self.item)["clips"] if c["id"] == "A_one")
        self.assertEqual(a["state"], "approved")
        self.assertNotIn(ap["key"], [i["key"] for i in self.inbox.list()["items"]])
        self.inbox.undo([ap["key"]])
        a = next(c for c in self.o.clips(self.item)["clips"] if c["id"] == "A_one")
        self.assertEqual(a["state"], "done")
        self.assertIn(ap["key"], [i["key"] for i in self.inbox.list()["items"]])
        with self.assertRaises(OU.EngineMessage) as cm:
            self.s.import_feedback(dict(text="hello"))
        self.assertEqual(cm.exception.doc["code"], "bad-feedback")
        with self.assertRaises(OU.EngineMessage) as cm:
            self.s.import_feedback(dict(text=code_of("c" * 20, [["A_one", "a", ""]])))
        self.assertEqual(cm.exception.doc["code"], "unknown-share")

    def test_review_point_stays_on_shared_version(self):
        from desk_engine.share import _layer, _locate
        from vstudio.project import share
        r = self._build()["result"]
        point = dict(ms=350, version=0)
        code = code_of(r["share"], [["B_two", "c", "here", point]])
        self.assertEqual(self.s.import_feedback(dict(text=code))["items"], 1)
        full = share.parse_feedback(code)
        self.assertEqual(self.s.import_feedback(dict(text=json.dumps(full)))["duplicates"], 1)
        def option():
            return next(i for i in self.s.inbox_items() if i["kind"] == "feedback-change")["options"][0]
        preview = option()["file"]
        self.assertTrue(preview.startswith(r["dir"]))
        self.assertEqual(option()["at"], .35)
        repeated = self._build()["result"]
        self.assertNotEqual(repeated["dir"], r["dir"])
        self.assertEqual(option()["file"], preview)
        self._build(title="New cut")
        self.assertEqual(option()["file"], preview)
        stat = os.stat(preview)
        trace = dict(path=preview, stamp=f"{stat.st_size}/{stat.st_mtime_ns}", layers=[])
        for speed, time in [(1, 62), (2, 31)]:
            trace["layers"] = [_layer(dict(speed=speed, joins=[], segments=[[12, 80]]))]
            self.assertEqual(_locate(trace, time)["at"], 74)
        trace["layers"] = [_layer(dict(speed=1, joins=[dict(index=0, duration=1)], segments=[[0, 3], [8, 11]]))]
        self.assertIsNone(_locate(trace, 2.5))
        self.assertEqual(_locate(trace, 3)["at"], 9)
        for part in [dict(rate=0), dict(rate=1, inserted=True)]:
            trace["layers"] = [[dict(start=1, offset=0, **part)]]
            self.assertIsNone(_locate(trace, .5))
        os.rename(preview, preview + ".old")
        self.assertNotIn("file", option())
        self.assertEqual(option()["text"], "here")
        self.assertEqual(self.s.import_feedback(dict(text=code_of(r["share"], [
            ["B_two", "c", "here", dict(point, ms=600)]])))["items"], 1)
        with self.assertRaises(share.ShareError):
            share.parse_feedback(code_of(r["share"], [["B_two", "c", "bad", dict(point, ms=-1)]]))

    def test_multiple_times_are_one_request_on_their_own_versions(self):
        from vstudio.project import share
        from desk_engine.share import _stamp
        files = [os.path.join(self.d, "final", name + ".mp4") for name in ("A_one", "B_two")]
        sources = [dict(path=f, stamp=_stamp(f), layers=[]) for f in files]
        clip = dict(id="A_one", title="Story", versions=[dict(file=f, label="Video") for f in files],
                    ref=dict(desk_item=self.item, sources=sources))
        r = share.share(self.d, clips=[clip], quality="small")
        a, b = [dict(ms=350, version=i) for i in range(2)]
        def code(points):
            return code_of(r["share"], [["clip-001", "c", "one note", points]])

        for bad in [None, False, dict(a, ms=True), dict(a, version=-1), dict(a, ms=1.5)]:
            with self.assertRaises(OU.EngineMessage):
                self.s.import_feedback(dict(text=code([a, bad])))
        self.assertEqual(self.s.inbox_items(), [])
        points = [a, b, dict(a, ms=2000), dict(a, version=9)]
        self.assertEqual(self.s.import_feedback(dict(text=code([a, dict(a, ms=399), *points[1:]])))["items"], 1)
        full = share.parse_feedback(code(points))
        self.assertEqual(self.s.import_feedback(dict(text=json.dumps(full)))["duplicates"], 1)
        item, = self.s.inbox_items()
        opts = item["options"]
        self.assertEqual(len({o["id"] for o in opts}), 4)
        self.assertEqual([o["before"]["file"] for o in opts[:2]], files)
        self.assertNotEqual(opts[0]["file"], opts[1]["file"])
        self.assertNotEqual(opts[0]["version_label"], opts[1]["version_label"])
        self.assertTrue(all("file" not in o and not o.get("before") for o in opts[2:]))
        os.rename(opts[0]["file"], opts[0]["file"] + ".old")
        updated = self.s.inbox_items()[0]["options"]
        self.assertNotIn("file", updated[0])
        self.assertEqual(updated[1]["file"], opts[1]["file"])
        self.s._answered(item, {})
        self.assertEqual(self.s.inbox_items(), [])
        self.s._undone([item["key"]])
        self.assertEqual(self.s.inbox_items()[0]["options"], updated)
        self.assertEqual(self.s.import_feedback(dict(text=code(a)))["items"], 1)
        self.assertEqual(self.s.import_feedback(dict(text=code([a])))["duplicates"], 1)
        self.assertEqual(self.s.import_feedback(dict(text=code([])))["items"], 1)
        self.assertEqual(self.s.import_feedback(dict(text=code(None)))["duplicates"], 1)

    def _real_cut(self):
        from vstudio.project import works
        works.adopt(self.d)
        self.s.outputs = OU.Outputs(os.path.join(self.root, "desk"), self.h, runner=object())
        oid = "final/B_two.mp4"
        _clip(os.path.join(self.d, oid), 4)
        return oid

    def test_cold_and_cached_reads_never_fall_back_to_source(self):
        from vstudio.project import outputs, outrender
        oid = self._real_cut()
        self.s.outputs.clips(self.item)
        self.s.options(self.item)
        outputs.edit(self.d, oid, [dict(op="trim", start=2, snap=False)])
        with self.assertRaisesRegex(BadRequest, "Render"):
            self._build(clips=["B_two"])
        outrender.render(self.d, oid, quality="final")
        with mock.patch.object(self.s.outputs, "_read", side_effect=OSError("index unavailable")):
            with self.assertRaises(OU.EngineMessage):
                self._build(clips=["B_two"])
        self.assertFalse(os.path.exists(os.path.join(self.d, "review-links")))
        self.s.outputs.set_title(self.item, "B_two", "Public Cut")
        r = self._build(clips=["B_two"])["result"]
        with zipfile.ZipFile(r["zip"]) as z:
            self.assertFalse(any("B_two" in path for path in z.namelist()))
            for path in z.namelist():
                if path.endswith((".html", ".json", ".txt")):
                    self.assertNotIn(b"B_two", z.read(path))
        with open(r["json"], encoding="utf-8") as f:
            clip = json.load(f)["clips"][0]
        self.assertEqual((clip["id"], clip["title"]), ("clip-001", "Public Cut"))
        self.assertAlmostEqual(clip["versions"][0]["duration"], 2, delta=.06)
        _, doc = outputs._load(self.d, oid)
        with open(doc.path, "w", encoding="utf-8") as f:
            f.write("{")
        with self.assertRaises(OU.EngineMessage):
            self._build(clips=["B_two"])

    def test_edit_during_zip_leaves_no_review(self):
        from vstudio.project import outputs, share
        oid = self._real_cut()
        make_zip = share.zip_folder

        def change(*args):
            make_zip(*args)
            outputs.edit(self.d, oid, [dict(op="trim", start=.4, snap=False)])

        with mock.patch.object(share, "zip_folder", side_effect=change):
            job = self._build(clips=["B_two"])
        self.assertEqual(job["state"], "failed")
        self.assertIn("changed", job["error"]["message"])
        self.assertEqual(os.listdir(os.path.join(self.d, "review-links")), [])

    def test_approval_is_only_for_the_reviewed_cut(self):
        from vstudio.project import outputs, outrender, share
        oid = self._real_cut()

        def feedback():
            r = self._build(clips=["B_two"])["result"]
            self.s.import_feedback(dict(text=code_of(r["share"], [["clip-001", "a", ""]])))
            item = self.s.inbox_items()[0]
            option = item["options"][0]
            self.assertTrue(option["file"].startswith(r["dir"]))
            self.assertFalse(option["review_stale"])
            self.assertNotIn("at", option)
            return item["key"]

        old = feedback()
        outputs.edit(self.d, oid, [dict(op="trim", start=.6, snap=False), dict(op="speed", value=2)])
        outrender.render(self.d, oid, quality="final")
        self.assertTrue(self.s.inbox_items()[0]["options"][0]["review_stale"])
        self.inbox.answer([old])
        self.assertFalse(share.ready_marks(self.d))
        new = feedback()
        self.inbox.answer([new])
        share.reopen(self.d, old)
        self.assertIn("B_two", share.ready_marks(self.d))
        outputs.edit(self.d, oid, [dict(op="speed", value=1)])
        self.assertFalse(share.ready_marks(self.d))
        self.assertEqual(next(c for c in self.s.outputs.clips(self.item)["clips"] if c["id"] == "B_two")["state"], "done")

    def test_rendered_cut_and_original_survive_another_edit(self):
        from vstudio.project import outputs, outrender, works
        works.adopt(self.d)
        self.s.outputs = OU.Outputs(os.path.join(self.root, "desk"), self.h, runner=object())
        oid = "final/B_two.mp4"
        _clip(os.path.join(self.d, oid), 4)
        outputs.edit(self.d, oid, [dict(op="trim", start=.2, snap=False), dict(op="speed", value=2)])
        outrender.render(self.d, oid, quality="final")
        r = self._build(clips=["B_two"])["result"]
        outputs.edit(self.d, oid, [dict(op="speed", value=1)])
        outrender.render(self.d, oid, quality="final")
        self.s.import_feedback(dict(text=code_of(r["share"], [["B_two", "c", "here", dict(ms=100, version=0)]])))
        opt = self.s.inbox_items()[0]["options"][0]
        self.assertAlmostEqual(opt["at"], .1)
        self.assertAlmostEqual(opt["before"]["at"], .4)
        self.assertTrue(opt["before"]["file"].endswith("B_two.mp4"))
        self.assertTrue(opt["file"].startswith(r["dir"]))
        with open(r["json"], encoding="utf-8") as f:
            self.assertNotIn(self.root, f.read())

    def test_review_passes_follow_selected_parent_and_skip_inserts(self):
        import threading
        from types import SimpleNamespace
        from desk_engine.share import _stamp
        source = os.path.join(self.root, "private-take.mov")
        _clip(source, 5)
        # Import and listing may spell the same path differently (mixed separators on Windows).
        file = os.path.join(self.d, "final", ".", "A_one.mp4")
        versions = [dict(path=source, stamp=_stamp(source)),
                    dict(parent=0, mapping=[dict(offset=0, start=1, rate=2)]),
                    dict(parent=0, mapping=[]),
                    dict(parent=1, editor=dict(clip="A_one", file=file, item=self.item),
                         mapping=[dict(offset=0, start=.2, rate=1), dict(offset=.5, inserted=True, rate=1, start=0)])]
        self.s.reviews = SimpleNamespace(lock=threading.Lock(), data=dict(batches=[dict(rows=[dict(versions=versions)])]))
        result = self._build(clips=["A_one"])["result"]
        with open(result["json"], encoding="utf-8") as f:
            self.assertNotIn("private-take", f.read())
        versions[-1]["mapping"] = []
        for ms in (200, 600):
            code = code_of(result["share"], [["A_one", "c", str(ms), dict(ms=ms, version=0)]])
            self.s.import_feedback(dict(text=code))
        opts = {x["text"]: x["options"][0] for x in self.s.inbox_items()}
        self.assertEqual(opts["200"]["before"], dict(file=source, at=1.8))
        self.assertIsNone(opts["600"]["before"])
        os.rename(source, source + ".moved")
        self.assertFalse(any(x["options"][0].get("before") for x in self.s.inbox_items()))

    def test_routes(self):
        from desk_engine.app import Api
        from desk_mock import MockEngine, make_api
        data = os.path.join(self.root, "desk2")
        api = make_api(MockEngine(data, Registry(data), self.bus, step=0.01), self.bus, "t" * 40, [])
        item = next(r["id"] for r in api.history.list()["items"] if r["dir"] == self.d)
        opt = api.route("GET", f"/api/share/{item}", {}, None)
        self.assertEqual(len(opt["clips"]), 2)
        j = api.route("POST", f"/api/share/{item}", {}, dict(quality="small", zip=False))
        for _ in range(300):
            st = api.route("GET", f"/api/share-jobs/{j['job']}", {}, None)
            if st["state"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(st["state"], "done", st)
        self.assertIsNone(st["result"]["zip"])
        r = api.route("POST", "/api/feedback/import", {}, dict(text=code_of(st["result"]["share"], [["B_two", "c", "x"]])))
        self.assertEqual(r["items"], 1)
        self.assertTrue(any(i["kind"] == "feedback-change" for i in api.route("GET", "/api/inbox", {}, None)["items"]))


if __name__ == "__main__":
    unittest.main()
