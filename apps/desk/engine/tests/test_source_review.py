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

    def wait_screen(self):
        limit = time.monotonic() + 15
        while self.api.screening and time.monotonic() < limit:
            time.sleep(.02)
        self.assertFalse(self.api.screening)
        self.batch = self.api.get()["batches"][0]

    def test_attach_checked_range_and_reject_stale_selection(self):
        other = self.batch["rows"][1]
        ref = dict(batch=self.batch["id"], row=other["id"], index=0, stamp=other["versions"][0]["stamp"])
        edit = dict(at=3, start=3, op="insert", trimIn=.1, trimOut=.6, path=self.extra)
        for change in (dict(stamp="changed"), dict(index=2), dict(transcript="old")):
            with self.assertRaises(BadRequest):
                self.act("note", clip=dict(ref=dict(ref, **change)), **edit)
        self.act("note", clip=dict(ref=ref), **edit)
        self.assertEqual(self.batch["rows"][0]["state"], "open")
        self.act("note", 1, at=0, op="cut", start=0, end=.2)
        self.act("submit", 1)
        self.wait()
        self.assertEqual(len(self.batch["rows"][1]["versions"]), 2)
        self.act("note", clip=dict(ref=ref), replace=self.batch["rows"][0]["notes"][0]["id"], text="Updated", **edit)
        self.act("submit")
        row = self.wait()
        self.assertEqual(row["state"], "done", row)
        self.assertAlmostEqual(row["versions"][-1]["duration"], 6.5, delta=.06)

    def test_separated_range_in_a_silent_clip_has_sound(self):
        import subprocess
        self.act("note", at=0, op="separate", start=0, end=6)
        self.act("submit")
        row = self.wait()
        v = row["versions"][-1]
        ref = dict(batch=self.batch["id"], row=row["id"], index=1, stamp=v["stamp"])
        self.act("note", 1, at=.5, start=.5, op="insert", trimIn=2, trimOut=3, path=v["path"], clip=dict(ref=ref))
        self.act("submit", 1)
        self.wait()
        path = self.batch["rows"][1]["versions"][-1]["path"]
        audio = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", "0.7",
                                         "-i", path, "-t", "0.5", "-f", "s16le", "-"])
        self.assertGreater(max(memoryview(audio).cast("h")), 100)

    def test_export_range_retains_split_audio_and_never_replaces_files(self):
        from pathlib import Path
        self.act("note", at=0, op="separate", start=0, end=6)
        self.act("submit")
        row = self.wait()
        span = dict(batch=self.batch["id"], row=row["id"], index=1, stamp=row["versions"][1]["stamp"],
                    text="../Market: a/b", start=1.5, end=3)
        def export(**changes):
            return self.api.update(dict(action="exportRange", directory=self.root, span=dict(span, **changes)))["files"]
        with self.assertRaises(BadRequest):
            export(end=1)
        with self.assertRaises(BadRequest):
            export(stamp="changed")
        full, _ = export(start=0, end=6)
        self.assertAlmostEqual(media.probe(full)["duration"], 6, delta=.06)
        first, sound = export()
        self.assertAlmostEqual(media.probe(first)["duration"], 1.5, delta=.06)
        self.assertTrue(media.probe(sound)["has_audio"])
        self.assertFalse(media.probe(first)["has_audio"])
        Path(first).unlink()
        mixed = export()
        self.assertNotEqual(sound, mixed[1])
        self.assertFalse(Path(first).exists())
        self.assertTrue(Path(sound).exists())
        self.assertEqual(Path(mixed[0]).parent, Path(self.root))
        self.assertEqual(self.api.background(), 0)
        self.assertEqual(len(self.api.get()["batches"][0]["rows"][0]["versions"]), 2)

    def test_multi_cut_original_branches_and_soft_removal(self):
        from desk_engine.source_intent import cut_ranges
        text = "第十三秒到十五秒删，然后第二十七秒到二十三秒删，第四分半到第五分钟删"
        self.assertEqual(cut_ranges(text, 1799.1), [(13, 15), (23, 27), (270, 300)])
        self.assertFalse(cut_ranges("不要删1秒到2秒和3秒到4秒", 6))
        self.assertFalse(cut_ranges("1秒到2秒加速，3秒到4秒删", 6))
        self.act("note", at=1, op="ai", text="删1秒到1.5秒和4秒到4.5秒")
        self.assertEqual(len(self.batch["rows"][0]["notes"]), 2)
        self.act("submit")
        row = self.wait()
        self.assertAlmostEqual(row["versions"][1]["duration"], 5, delta=.06)
        self.act("restart")
        self.act("retain", start=.5, end=1)
        self.act("submit")
        first = self.wait()
        self.assertEqual(first["error"], "overcut")
        self.assertEqual(first["selected"], 0)
        self.act("note", op="cut", at=0, replace=first["notes"][0]["id"], start=0, end=.3)
        with self.assertRaises(BadRequest):
            self.act("submit", confirmCut=first["cutKey"])
        self.act("submit")
        self.act("submit", confirmCut=self.wait()["cutKey"])
        row = self.wait()
        self.assertEqual([v.get("parent") for v in row["versions"]], [None, 0, 0])
        self.act("discardVersion", version=2)
        self.assertEqual(self.batch["rows"][0]["selected"], 1)
        self.assertTrue(os.path.isfile(row["versions"][2]["path"]))
        with self.assertRaises(BadRequest):
            self.act("restore", version=2)
        self.act("undoDiscard", version=2)
        self.act("restore", version=2)
        self.act("restore", version=0)
        self.assertEqual(self.batch["rows"][0]["selected"], 0)

    def test_only_empty_legacy_failed_mov_scans_are_retried_once(self):
        from desk_engine.source_review import needs_scan
        scan = dict(state="failed", hints=[])
        row = dict(state="open", versions=[dict(path="take.MOV", scan=scan)])
        self.assertTrue(needs_scan(row))
        scan.update(audioChecked=True)
        self.assertFalse(needs_scan(row))
        scan.update(audioChecked=False, state="ready")
        self.assertFalse(needs_scan(row))
        scan.update(state="failed", hints=[dict(id="saved")])
        self.assertFalse(needs_scan(row))

    def test_unsupported_first_audio_track_uses_stereo_for_review_and_render(self):
        from desk_engine import source_evidence, source_screen
        path = os.path.join(self.root, "two-tracks.mov")
        media.run(["ffmpeg", "-i", self.path, "-map", "0:v", "-map", "0:a", "-map", "0:a",
                   "-c:v", "copy", "-c:a:0", "pcm_s16le", "-c:a:1", "aac", "-ac", "2", path])
        # Preserve the second AAC track and make only the first sample description unknown.
        from pathlib import Path
        raw = Path(path).read_bytes()
        pos = raw.index(b"sowt", raw.index(b"stsd", raw.index(b"soun")))
        Path(path).write_bytes(raw[:pos] + b"zzzz" + raw[pos+4:])
        meta = source_edits.review_info(path)
        self.assertEqual((meta["audio_index"], meta["acodec"]), (1, "aac"))
        src = source_edits.inspect(path)
        with patch.object(source_evidence, "transcript", return_value=("silent", [])) as asr:
            source_screen.screen(src, lambda: False, lambda hints: None)
            self.assertEqual(asr.call_args.args[-1], 1)
        self.assertAlmostEqual(src["analysis"]["audioSeconds"], 6, delta=.08)
        for op in [dict(op="brightness", start=0, end=1, value=10),
                   dict(op="denoise", start=0, end=6, value=7), dict(op="separate", start=0, end=6)]:
            out = os.path.join(self.root, op["op"]+".mp4")
            source_edits.render(src, [op], out)
            audio = out.replace(".mp4", ".m4a") if op["op"] == "separate" else out
            self.assertTrue(media.probe(audio)["has_audio"])

    def test_corrected_transcript_is_versioned_and_local(self):
        from desk_engine import source_evidence as local
        lines = local.text_review([[0, 2, "Visit Nise"], [2, 3, "Nice"]], 6)
        with patch.object(local, "transcript", return_value=("ready", lines)):
            self.act("screen", enabled=True)
            self.wait_screen()
        source = self.batch["rows"][0]["versions"][0]
        key = source["scan"]["analysis"]["transcript"]
        request = dict(batch=self.batch["id"], round=self.batch["round"], row=self.batch["rows"][0]["id"],
                       stamp=source["stamp"], index=0, key=key, original="Visit Nise")
        with patch("vstudio.local_ollama.choose", return_value="offline"), patch(
                "vstudio.local_ollama.request", return_value={"message": {"content": "Visit Nice"}}) as ask:
            reply = self.api.story(request, proofread=True)
            self.assertNotIn("images", str(ask.call_args))
            self.assertEqual(reply["text"], "Visit Nice")
            with self.assertRaises(BadRequest):
                self.api.story(dict(request, key="stale"), proofread=True)
            ask.assert_called_once()
        self.assertNotIn("corrections", source)
        self.act("correctText", key=key, index=0, original="Visit Nise", text="Visit Nice", stamp=source["stamp"])
        self.assertEqual(self.api.transcript(key), lines)
        self.assertEqual(self.batch["rows"][0]["versions"][0]["corrections"]["0"]["text"], "Visit Nice")
        self.act("correctText", key=key, index=0, original="Visit Nise", text="", stamp=source["stamp"])
        self.assertEqual(self.batch["rows"][0]["versions"][0]["corrections"], {})

    def test_repair_only_one_frame_and_preserve_audio_and_neighbours(self):
        import cv2
        from desk_engine.source_intent import frame_repair
        src = self.batch["rows"][0]["versions"][0]
        for words, op in [("这一帧调亮", "brightness"), ("这帧太亮", "brightness"), ("这帧降噪", "smooth"),
                          ("这一帧的左边有手", "crop")]:
            result = frame_repair(dict(text=words, at=1.505), src)
            self.assertEqual((result["op"], result["start"], result["end"]), (op, 1.5, 46/30))
        self.assertIsNone(frame_repair(dict(text="不要给这帧调暗", at=1), src))
        self.act("note", at=1.505, op="ai", text="这帧调亮")
        note = self.batch["rows"][0]["notes"][0]
        self.assertEqual(note["proposal"]["value"], 15)
        self.act("choice", note=note["id"], choice="accept")
        self.act("note", at=3, op="smooth", start=3, end=91/30)
        self.act("submit")
        result = self.wait()
        self.assertEqual(result["state"], "done")
        path = result["versions"][-1]["path"]
        self.assertTrue(media.probe(path)["has_audio"])
        original, edited = cv2.VideoCapture(self.path), cv2.VideoCapture(path)
        try:
            self.assertEqual(edited.get(cv2.CAP_PROP_FRAME_COUNT), 180)
            for i in [44,45,46,89,91]:
                original.set(cv2.CAP_PROP_POS_FRAMES, i)
                edited.set(cv2.CAP_PROP_POS_FRAMES, i)
                a, b = original.read()[1], edited.read()[1]
                if i == 45:
                    self.assertGreater(b.mean()-a.mean(), 6)
                else:
                    self.assertLess(cv2.absdiff(a,b).mean(), 4)
        finally:
            original.release()
            edited.release()

    def test_missing_hand_assets_skip_optional_runtime_before_import(self):
        from desk_engine import source_advice
        import builtins
        original_import = builtins.__import__
        def checked_import(name, *args, **kwargs):
            if name.startswith("mediapipe"):
                self.fail("Incomplete installations must not initialize the native SDK")
            return original_import(name, *args, **kwargs)
        with patch("importlib.util.find_spec", return_value=Mock(origin=os.path.join(self.root, "__init__.py"))), \
                patch("builtins.__import__", side_effect=checked_import):
            self.assertIsNone(source_advice.hand_detector())

    def test_hand_crop_is_local_and_never_guesses_an_edge_for_a_frame(self):
        from types import SimpleNamespace
        from desk_engine import source_advice, source_intent
        points = [SimpleNamespace(x=.02,y=.4), SimpleNamespace(x=.18,y=.7)]
        self.assertEqual(source_advice.hand_edge(points), ("left", 20))
        points[1].x = .48
        self.assertIsNone(source_advice.hand_edge(points))
        edits = []
        source_advice.hand_hints([(1, "left", 20), (2, "left", 20)], [0,.03,.067,.1], .1,
                                 lambda at, why, **kw: edits.append(kw))
        self.assertEqual(edits, [dict(op="crop", side="left", value=20, start=.03, end=.067)])
        self.assertIsNone(source_intent.suggest(dict(at=1, text="这一帧有手"), 7))
        self.assertEqual(source_intent.suggest(dict(at=1, text="整个视频降噪"), 7)["op"], "denoise")
        self.assertEqual(source_intent.suggest(dict(at=1, text="画面降噪"), 7)["op"], "smooth")

    def test_review_advice_with_faces_stays_local_and_bounded(self):
        import numpy as np
        from desk_engine import source_advice
        scan = dict(state="ready", hints=[], analysis=dict(windows=[
            dict(start=10, end=20, faceDetected=True, db=-25, backgroundDb=-30)]))
        self.assertTrue(source_advice.supplemental(scan, 445))
        self.assertEqual(scan["hints"][0]["edit"], dict(op="denoise", start=10, end=20, value=7))
        scan["hints"].clear()
        self.assertFalse(source_advice.supplemental(scan, 445))
        self.assertFalse(scan["hints"])
        times = np.arange(60*445)/60
        data = np.tile([105., 90., 2., 0., 35.], (len(times), 1))
        data[24001,0] = 38
        data[110:150,2] = 15
        evidence = dict(times=times, signals=data, audio=[])
        edits = []
        source_advice.visual(evidence, 445, lambda at, why, **kw: edits.append(kw))
        self.assertEqual(edits[0], dict(op="brightness", value=20, start=24001/60, end=24002/60))
        self.assertEqual(edits[1]["value"], .75)
        self.assertFalse(any(e["op"] == "cut" for e in edits))

    def test_local_transcript_is_lazy_and_annotations_do_not_replace_speech(self):
        from desk_engine import source_evidence as local
        lines = local.text_review([[0, 2, "Built in 1927"], [2, 3, "um"]], 6)
        self.assertTrue(lines[0]["fact"] and lines[1]["repeat"])
        with patch.object(local, "transcript", return_value=("ready", lines)):
            self.act("screen", enabled=True)
            self.wait_screen()
        source = self.batch["rows"][0]["versions"][0]
        report = source["scan"]["analysis"]
        self.assertEqual(report["frames"], 180)
        self.assertAlmostEqual(report["audioSeconds"], 6, delta=.08)
        self.assertNotIn("1927", str(report))
        key = report["transcript"]
        self.act("annotate", key=key, index=0, original=lines[0]["text"], text="Check the plaque")
        self.assertEqual(self.api.transcript(key), lines)
        with self.assertRaises(BadRequest):
            self.api.transcript("../other")
        self.assertEqual(self.batch["rows"][0]["versions"][0]["annotations"]["0"]["text"], "Check the plaque")

    def test_story_uses_the_right_clip_without_mutating_speech_or_edits(self):
        import json
        from desk_engine import source_evidence as local
        from vstudio import local_ollama
        lines = local.text_review([[0, 3, "This building has a long history"]], 6)
        with patch.object(local, "transcript", return_value=("ready", lines)):
            self.act("screen", enabled=True)
            self.wait_screen()
        row = self.batch["rows"][0]
        v = row["versions"][0]
        key = v["scan"]["analysis"]["transcript"]
        self.assertEqual(v["scan"]["analysis"]["windows"][0]["frames"], 180)
        self.act("annotate", key=key, index=0, original=lines[0]["text"], text="See plaque")
        brief = dict(topic="Walking tour", context="Visitors", references="Plaque")
        request = dict(batch=self.batch["id"], round=self.batch["round"], row=row["id"],
                       stamp=v["stamp"], at=1, language="en", brief=brief)
        response = dict(narration="Look up.", check="When was it built?", reason="Keep speech", choice="none")
        with patch.object(local_ollama, "choose", return_value="installed"), patch.object(
                local_ollama, "request", return_value={"message": {"content": json.dumps(response)}}) as call:
            draft = self.api.story(request)
            msg = call.call_args.args[1]["messages"][1]
            self.assertNotIn("images", msg)
            self.assertNotIn(self.root, msg["content"])
            data = json.loads(msg["content"])
            self.assertEqual(data["nearby"][0]["context"], "See plaque")
            self.assertEqual(data["brief"], brief)
            self.assertEqual(data["window"]["frames"], 180)
            self.assertEqual(draft["choice"], "none")
            call.return_value = {"message": {"content": json.dumps(dict(response, choice="cut"))}}
            with self.assertRaises(BadRequest):
                self.api.story(request)
        self.assertNotIn("story", self.api.get()["batches"][0]["rows"][0]["versions"][0])
        self.act("story", stamp=v["stamp"], at=1, brief=brief, text=draft["narration"])
        self.act("story", stamp=v["stamp"], at=1, brief=brief, text="")
        self.assertEqual(self.batch["rows"][0]["versions"][0]["story"], [dict(at=1, text="Look up.")])
        self.assertEqual(self.batch["rows"][0]["notes"], [])
        self.assertNotIn("story", self.batch["rows"][1]["versions"][0])
        self.assertEqual(self.api.transcript(key), lines)
        with self.assertRaises(BadRequest):
            self.act("story", stamp="old", at=1, brief=brief, text="stale")
        self.act("story", stamp=v["stamp"], at=1, brief=brief, text="", remove=True)
        self.assertFalse(self.batch["rows"][0]["versions"][0]["story"])

    def test_protect_rhythmic_background_and_choose_an_unobstructed_motion_window(self):
        import numpy as np
        from desk_engine import source_evidence as local, source_screen
        times = np.arange(300)/30
        data = np.tile([110., 50., 2., 0., 35.], (len(times), 1))
        envelope = np.ones(50)*.02
        envelope[::25] = 1
        audio = [dict(envelope=envelope, seconds=1, db=-30, rumble=0, peak=.2) for _ in range(10)]
        evidence = dict(times=times, signals=data, audio=audio, checks=0, asr="ready")
        report = local.summarize(evidence, 10)
        self.assertTrue(report["pulses"][0]["possibleMusic"])
        self.assertEqual(list(local.pacing(evidence, 10)), [])
        samples = [(t, None) for t in (1, 2, 6, 7)]
        result = source_screen._accent(["center"]*4, samples, data[:,1], data[:,0], data[:,2],
                                       30, 10, times, [(0, 4)])
        self.assertEqual(result[0], 6.5)

    def test_every_frame_and_multiple_local_defects(self):
        import numpy as np
        from desk_engine import source_evidence as local
        from desk_engine.source_screen import screen
        path = os.path.join(self.root, "three.mp4")
        media.run(["ffmpeg", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=3",
                   "-vf", "drawbox=color=black:t=fill:enable='between(n,11,20)+between(n,61,70)'",
                   *media.delivery_args(audio=False), path])
        src = source_edits.inspect(path)
        with patch("vstudio.face_privacy.detector", return_value=object()), patch(
                "vstudio.face_privacy.detect", return_value=[]) as detect:
            hints, _ = screen(src, lambda: False, lambda h: None)
        self.assertEqual((src["analysis"]["frames"], detect.call_count), (90, 30))
        cuts = [h["edit"] for h in hints if h["edit"]["op"] == "cut"]
        self.assertEqual([(round(c["start"]*30), round(c["end"]*30)) for c in cuts], [(11, 21), (61, 71)])
        times = np.arange(180*30)/30
        data = np.tile([110., 50., 2., 0., 35.], (len(times), 1))
        data[:450, 2] = 50
        evidence = dict(times=times, signals=data, audio=[])
        self.assertEqual(list(local.pacing(evidence, 180)), [(15.3, 179.7)])
        evidence["lines"] = [dict(start=22, end=31)]
        intervals = list(local.pacing(evidence, 180))
        self.assertTrue(all(b <= 22 or a >= 31 for a, b in intervals))
        envelope = np.zeros(50)
        envelope[::25] = 1
        self.assertEqual(local.beat([dict(envelope=envelope)]*10), 120)

    def test_long_screening_groups_and_whole_clip_pacing(self):
        from desk_engine import source_screen
        import numpy as np
        samples = [(i, np.zeros((28, 48, 3), dtype=np.uint8)) for i in range(39)]
        config = {"vision": "edit", "tasks": {"output_edit": {"provider": "codex"}}}
        def answer(*args, **kw):
            return {"provider": "codex", "model": "chosen",
                    "json": {"pace": "speed", "edges": ["center"] * len(kw["images"])}}
        with patch("vstudio.llm._routes_file", return_value=config), patch(
                "vstudio.llm.complete", side_effect=answer) as complete:
            review = {}
            updates = []
            _, labels = source_screen._check_frames(
                samples, lambda: False, review=review,
                on_progress=lambda: updates.append((review["sampled"], review["total"])))
            self.assertEqual(updates, [(16, 39), (32, 39)])
            self.assertEqual(len(labels), 39)
            self.assertEqual(complete.call_count, 3)
            self.assertEqual(review["pace"], "speed")
            source = dict(source_edits.inspect(self.path), duration=9)
            hints, _ = source_screen.screen(source, lambda: False, lambda h: None)
            self.assertFalse(any(h["scope"] == "clip" and h["edit"]["op"] == "speed" for h in hints))

    def test_single_frame_request_keeps_neighbors_and_waits_for_submission(self):
        import cv2
        from desk_engine.source_intent import frame_cut
        source = self.batch["rows"][0]["versions"][0]
        self.assertIsNone(frame_cut(dict(at=1, text="不要删除这一帧"), source))
        self.assertIsNone(frame_cut(dict(at=1, text="删除这一帧", scope="clip"), source))
        self.assertIsNone(frame_cut(dict(at=1, text="delete this frame"), dict(source, kind="photo")))
        self.assertAlmostEqual(frame_cut(dict(at=6, text="delete this frame"), source)["start"], 179 / 30)
        self.act("note", at=1.505, op="ai", text="把这一帧给它截掉")
        row = self.batch["rows"][0]
        self.assertEqual(row["state"], "open")
        self.assertEqual(len(row["versions"]), 1)
        self.assertEqual(row["notes"][0]["proposal"], {"op": "cut", "start": 1.5, "end": 46/30})
        self.act("submit")
        result = self.wait()
        self.assertEqual(result["state"], "done")
        original = cv2.VideoCapture(self.path)
        edited = cv2.VideoCapture(result["versions"][-1]["path"])
        try:
            self.assertEqual(edited.get(cv2.CAP_PROP_FRAME_COUNT), 179)
            for before, after in ((44, 44), (46, 45), (90, 89)):
                original.set(cv2.CAP_PROP_POS_FRAMES, before)
                edited.set(cv2.CAP_PROP_POS_FRAMES, after)
                self.assertLess(cv2.absdiff(original.read()[1], edited.read()[1]).mean(), 4)
        finally:
            original.release()
            edited.release()

    def test_retain_and_photo_brightness(self):
        from PIL import Image
        import cv2
        self.act("retain", start=1.5, end=4)
        self.assertEqual(len(self.batch["rows"][0]["notes"]), 2)
        self.act("submit")
        row = self.wait()
        self.assertEqual(row["error"], "overcut")
        self.act("submit", confirmCut=row["cutKey"])
        row = self.wait()
        self.assertAlmostEqual(row["versions"][-1]["duration"], 2.5, delta=.06)
        for value in (25, -25):
            path = os.path.join(self.root, f"gray{value}.png")
            Image.new("RGB", (240, 160), (120, 120, 120)).save(path)
            self.act("add", paths=[path])
            self.act("note", -1, at=0, start=0, end=3, op="brightness", value=value)
            self.act("submit", -1, duration=.5)
            self.wait()
            cap = cv2.VideoCapture(self.batch["rows"][-1]["versions"][-1]["path"])
            try:
                self.assertAlmostEqual(float(cap.read()[1].mean()), 120*(1+value/100), delta=6)
            finally:
                cap.release()

    def test_import_counts_are_independent_and_clear_after_read(self):
        from concurrent.futures import ThreadPoolExecutor
        real = source_edits.inspect
        release = threading.Event()

        def inspect(path):
            if path == self.extra:
                release.wait(10)
            return real(path)

        with patch.object(source_edits, "inspect", side_effect=inspect), ThreadPoolExecutor(1) as pool:
            task = pool.submit(self.api.update, dict(action="new", paths=[self.path, self.path, self.extra],
                                                     progressId="new-batch"))
            try:
                until = time.monotonic() + 8
                while self.api.read_count("new-batch") == 0 and time.monotonic() < until:
                    time.sleep(.025)
                self.assertEqual(self.api.read_count("new-batch"), 1)
                self.assertEqual(self.api.read_count("other"), 0)
            finally:
                release.set()
            self.assertEqual(len(task.result()["batches"][0]["rows"]), 2)
            self.assertEqual(self.api.read_count("new-batch"), 0)

    def test_home_progress_only_returns_counts_for_the_requested_batch(self):
        batch_id = self.batch["id"]
        self.act("keep")
        self.act("reject", 1)
        self.api.update(dict(action="new", paths=[self.extra]))
        self.api.history.reset_mock()
        self.assertEqual(self.api.progress(batch_id), dict(round=1, total=2, seen=2, working=False))
        self.assertEqual(self.api.progress("missing"), dict(round=1, total=1, seen=0, working=False))
        self.api.history.allow_media.assert_not_called()

    def test_large_batch_screens_and_edits_last_video_without_merging(self):
        import cv2
        from PIL import Image
        photos = []
        for i in range(201):
            path = os.path.join(self.root, f"frame{i}.png")
            Image.new("RGB", (36, 36), "blue" if i == 200 else "green").save(path)
            photos.append(path)
        paths = [self.path, *photos, self.extra]
        self.batch = self.api.update(dict(action="new", paths=paths + [self.path]))["batches"][0]
        self.assertEqual([r["versions"][0]["path"] for r in self.batch["rows"]], paths)
        self.act("screen", enabled=True)
        self.wait_screen()
        rows = self.batch["rows"]
        for row in (rows[0], rows[-1]):
            self.assertEqual(row["versions"][0]["scan"]["state"], "ready")
        self.act("note", -1, at=.5, op="photo", paths=photos, start=.5, value=1)
        self.act("submit", -1)
        self.wait()
        rows = Reviews(self.root, Mock()).get()["batches"][0]["rows"]
        self.assertEqual(len(rows), len(paths))
        self.assertTrue(all(r["state"] == "open" and len(r["versions"]) == 1 for r in rows[:-1]))
        self.assertEqual(rows[-1]["state"], "done")
        result = rows[-1]["versions"][-1]
        self.assertNotEqual(result["path"], self.extra)
        self.assertAlmostEqual(result["duration"], 2, delta=.06)
        self.assertEqual(len(result["edits"][0]["photos"]), len(photos))
        # Decode the hold. The final tile is blue, the other 200 are green on a red source.
        cap = cv2.VideoCapture(result["path"])
        try:
            cap.set(cv2.CAP_PROP_POS_MSEC, 1100)
            ok, frame = cap.read()
            self.assertTrue(ok)
            self.assertTrue((frame[:, :, 0] > 170).any())
            self.assertTrue((frame[:, :, 1] > 100).any())
        finally:
            cap.release()
        self.assertAlmostEqual(media.probe(self.extra)["duration"], 1, delta=.06)

    def test_invalid_selection_does_not_change_the_batch(self):
        for paths in ([], self.path, [self.extra, None]):
            with self.assertRaises(BadRequest):
                self.act("add", paths=paths)
        self.assertEqual(self.api.get()["batches"][0], self.batch)

    def test_screen_queue_keeps_candidates_out_of_the_render_list(self):
        from desk_engine import source_screen
        started, release = threading.Event(), threading.Event()
        hint = dict(id="one", reason="edge", at=2, edit=dict(op="crop", side="right", start=1, end=3, value=20))
        other = dict(id="two", reason="soft", at=.2, edit=dict(op="cut", start=0, end=.5))

        def scan(source, stopped, publish):
            if source["path"] == self.extra:
                return [other], False
            source.update(checkingModel="camera:8b", sampled=1, total=3)
            publish([hint, other])
            started.set()
            release.wait(5)
            publish([hint, other])
            return [hint, other], True

        with patch.object(source_screen, "screen", side_effect=scan) as check, patch.object(source_edits, "render") as render:
            self.act("screen", enabled=True)
            self.assertTrue(started.wait(5))
            self.assertEqual(self.api.get()["batches"][0]["rows"][0]["notes"], [])
            self.assertEqual(self.api.get()["batches"][0]["rows"][0]["versions"][0]["scan"]["progress"],
                             dict(model="camera:8b", sampled=1, total=3))
            self.act("dismiss", hint="two")
            self.act("note", at=2, op="crop", start=1, end=3, side="right", value=35, hint="one")
            release.set()
            self.wait_screen()
            self.assertEqual(check.call_count, 2)
            render.assert_not_called()
        first, second = self.batch["rows"]
        self.assertEqual(first["versions"][0]["scan"]["hints"], [])
        self.assertNotIn("progress", first["versions"][0]["scan"])
        self.assertEqual(first["notes"][0]["origin"], "edge")
        self.assertEqual(first["notes"][0]["value"], 35)
        self.assertEqual(second["versions"][0]["scan"]["hints"], [other])
        with self.assertRaises(BadRequest):
            self.act("note", hint="one", at=2, op="cut", start=0, end=2)
        self.act("keep", 1)
        self.act("submit")
        result = self.wait()["versions"][-1]
        self.assertEqual(len(result["edits"]), 1)
        self.assertNotIn("scan", result)
        self.assertEqual(len(self.batch["rows"][1]["versions"]), 1)

    def test_partial_scan_does_not_duplicate_edits_on_restart(self):
        hint = dict(id="visible", reason="soft", at=.2, edit=dict(op="cut", start=0, end=.5))
        self.api.data["batches"][0]["rows"][0]["versions"][0]["scan"] = dict(
            state="checking", hints=[hint], consumed=["dismissed"])
        self.api.save()
        self.api = Reviews(self.root, Mock())
        self.act("note", at=.2, hint="visible", **hint["edit"])
        scan = self.batch["rows"][0]["versions"][0]["scan"]
        self.assertEqual(scan["state"], "ready")
        self.assertEqual(scan["hints"], [])
        self.assertEqual(len(self.batch["rows"][0]["notes"]), 1)

    def test_screen_discard_late_results_after_keep(self):
        started, release = threading.Event(), threading.Event()
        def scan(source, stopped, publish):
            started.set()
            release.wait(5)
            return [dict(id="stale")], True
        with patch("desk_engine.source_screen.screen", side_effect=scan):
            self.act("screen", enabled=True)
            self.assertTrue(started.wait(5))
            self.act("keep")
            self.act("screen", enabled=False)
            release.set()
            self.wait_screen()
        for row in self.batch["rows"]:
            self.assertNotIn("scan", row["versions"][0])
            self.assertEqual(row["notes"], [])

    def test_motion_and_pattern_are_optional_only_on_stable_details(self):
        import numpy as np
        from desk_engine import source_screen
        from desk_engine.source_review import describe
        rng = np.random.default_rng(16)
        frame = rng.integers(30, 200, (180, 320, 3), dtype=np.uint8)
        source = source_edits.inspect(self.path)

        def check(labels, change=False):
            def frames(*_):
                for i in range(180):
                    yield frame if i != 34 or not change else frame // 2
                yield [i/30 for i in range(180)]
            with patch("desk_engine.source_evidence.frames", frames), patch.object(
                    source_screen, "_check_frames", return_value=("codex", labels)):
                hints, _ = source_screen.screen(source, lambda: False, lambda items: None)
                return hints

        for labels in [["ne", "sw", None, None, None], ["ne", "ne", "left", None, None]]:
            self.assertEqual(check(labels), [])
        pop, = check(["pattern", "pattern", None, None, None], True)
        self.assertEqual(pop["reason"], "exposure")
        self.assertEqual(pop["edit"], dict(op="brightness", start=34/30, end=35/30, value=20))
        hint, = check(["pattern"] * 5)
        self.assertEqual(hint["edit"]["op"], "triptych")
        hint, = check(["ne"] * 5)
        self.assertEqual(hint["edit"]["motion"], "ne")
        self.assertEqual(hint["edit"]["value"], 8)
        source["scan"] = dict(hints=[hint])
        for at, match in [(5, False), (hint["at"], True)]:
            n = dict(id="note", text="帮我想一下有没有适合的动画效果", at=at, op="ai")
            describe(n, 6, source)
            self.assertEqual("proposal" in n, match)
            with patch("vstudio.llm.complete") as llm:
                self.assertIsNone(source_edits.prepare([n], source))
                llm.assert_not_called()
        n["choice"] = "both"
        self.assertEqual(source_edits.prepare([n], source), [hint["edit"]])

    def test_local_style_checks_use_only_one_quiet_pair_and_respect_opt_out(self):
        from desk_engine import source_screen
        samples = [(i+.5, i) for i in range(5)]
        stats = ([100]*75, [100]*75, [1]*75, 15, 5)
        stats[2][4] = 15
        stats[2][19] = 10
        with patch.object(source_screen, "_model", return_value="local"), patch.object(
                source_screen, "_classify", return_value="center") as ask:
            at, _, edit = source_screen._local_accent(samples, "local", lambda: False, stats)
            self.assertEqual((at, edit["motion"]), (3, "push"))
            self.assertEqual([call.args[0] for call in ask.call_args_list], [2, 3])
            ask.reset_mock()
            self.assertIsNone(source_screen._local_accent(samples, "other", lambda: False, stats))
            self.assertIsNone(source_screen._local_accent(samples, "local", lambda: True, stats))
            ask.assert_not_called()
            ask.side_effect = ["se", "pattern"]
            self.assertIsNone(source_screen._local_accent(samples, "local", lambda: False, stats))

    def test_spoken_corner_directions_and_insertions_stay_anchored(self):
        from desk_engine.source_review import describe
        with patch("vstudio.llm.complete") as llm:
            for words, key in [("向左上靠近", "nw"), ("往右上角慢慢靠近", "ne"),
                               ("朝左下角靠近", "sw"), ("向右下靠近", "se")]:
                note = dict(id="n", at=2, op="ai", text=f"这里把画面慢慢{words}一点")
                describe(note, 6)
                self.assertEqual(note["proposal"], dict(op="tilt", motion=key, start=2, end=5, value=12))
                self.assertIsNone(source_edits.prepare([note], dict(duration=6)))
                self.assertTrue(note["review"])
            llm.assert_not_called()

    def test_composite_requests_do_not_turn_into_cuts_speed_or_zoom(self):
        source = source_edits.inspect(self.path)
        with patch("vstudio.llm.complete") as llm:
            for text in ["把人抠出来放大三倍，从右下角依次出现", "把代码图抠出来放大", "左侧邮箱裁掉",
                         "右下角做个蒙版贴在下一段", "这里和下一条做对比", "放大震惊表情", "剪贴画磨皮",
                         "穿插一小段视频", "加一小段视频并加速", "插一小段 vlog", "向左上靠近再往右下靠近",
                         "从角落放大", "三屏加暖色", "三屏再去掉开头", "放大三倍",
                         "cut out the person and zoom", "hide email from clipboard", "blur code and zoom"]:
                n = dict(id="n", at=1, text=text, op="ai")
                self.assertIsNone(source_edits.suggest(n, 6))
                self.assertIsNone(source_edits.prepare([n], source))
                self.assertTrue(n["review"])
                self.assertNotIn("proposal", n)
            llm.assert_not_called()

    def test_repeat_strips_color_and_corner_zooms_render_on_both_axes(self):
        import cv2
        import numpy as np
        for direction, motion in zip(["左上角", "右上角", "左下角", "右下角", "中心"],
                                     ["nw", "ne", "sw", "se", "push"]):
            s = source_edits.suggest(dict(at=0, text="从" + direction + "放大"), 6)
            self.assertEqual(s["motion"], motion)
        for turn in (0, 1):
            source = dict(source_edits.inspect(self.path), turns=turn)
            notes = [dict(id=str(i), at=0, op="ai", text=t) for i, t in enumerate(
                ["0到1秒三屏", "1到2秒加暖色滤镜", "2到3秒从右下角放大", "3到4秒左上角推进", "4到5秒右上角推进", "5到6秒左下角推进"])]
            ops = source_edits.prepare(notes, source)
            self.assertEqual([o["op"] for o in ops], ["triptych", "warm"] + ["tilt"]*4)
            out = os.path.join(self.root, f"out{turn}.mp4")
            source_edits.render(source, ops, out)
            cap = cv2.VideoCapture(out)
            try:
                self.assertEqual(cap.get(cv2.CAP_PROP_FRAME_COUNT), 180)
                ok, frame = cap.read()
                self.assertTrue(ok)
                if turn:
                    frame = frame.transpose(1, 0, 2)
                self.assertEqual(frame.shape, (180, 320, 3))
                for start in [108, 216]:
                    self.assertLess(np.mean(cv2.absdiff(frame[:, 8:96], frame[:, start+8:start+96])), 6)
            finally:
                cap.release()

    def test_horizon_accepts_both_opencv_segment_layouts(self):
        import numpy as np
        from desk_engine.source_quality import correction

        frame = np.zeros((180, 320), np.uint8)
        lines = np.array([[14, 40, 306, 55], [14, 120, 306, 135]], dtype=np.int32)
        for shape in [(2, 4), (2, 1, 4)]:
            with self.subTest(shape=shape), patch("cv2.HoughLinesP", return_value=lines.reshape(shape)):
                self.assertAlmostEqual(correction(frame), -3, delta=.5)
        for result in [None, lines[:0], lines[:1]]:
            with patch("cv2.HoughLinesP", return_value=result):
                self.assertIsNone(correction(frame))

    def test_quality_signals_require_agreement_and_texture(self):
        import numpy as np
        import cv2
        from desk_engine.source_quality import correction, inspect_samples

        def lines(dy, other=True):
            gray = np.full((180, 320), 90, np.uint8)
            cv2.line(gray, (14, 40), (306, 40+dy), 210, 2)
            if other:
                cv2.line(gray, (14, 120), (306, 120+dy), 210, 2)
            return gray

        self.assertAlmostEqual(correction(lines(15)), -3, delta=.5)
        self.assertAlmostEqual(correction(lines(-15)), 3, delta=.5)
        self.assertIsNone(correction(lines(15, False)))
        self.assertIsNone(correction(lines(0)))
        self.assertIsNone(correction(lines(50)))

        def check(frames):
            results = []
            inspect_samples([(i+.5, cv2.cvtColor(f, cv2.COLOR_GRAY2RGB)) for i, f in enumerate(frames)],
                            1, len(frames), lambda at, why, **e: results.append((why, e)))
            return results

        level = lines(15)
        self.assertEqual(check([level]*4)[0][0], "horizon")
        self.assertFalse(check([level, lines(0), level]))
        blank = np.full_like(level, 90)
        bright = blank.copy()
        bright[:55] = np.tile(np.arange(225, 245, dtype=np.uint8), 16)
        clipped = bright.copy()
        clipped[:55] = 255
        self.assertFalse(check([clipped]*3))
        self.assertFalse(check([blank, bright, blank]))
        self.assertEqual(check([blank, bright, bright, blank]),
                         [("lights", dict(op="highlights", value=30, start=1, end=3))])

    def test_quality_proposals_use_measured_angles_and_preserve_negation(self):
        from desk_engine.source_review import describe
        source = source_edits.inspect(self.path)
        for text in ("扶正后转一圈", "按水平线保持直立", "这段慢慢扶正", "扶正时放大再缩小"):
            n = dict(at=1, id="a", op="ai", text=text)
            describe(n, 6, source)
            self.assertNotIn("proposal", n)
        source["scan"] = dict(hints=[dict(reason="horizon", edit=dict(op="level", value=-2.5, start=0, end=6))])
        for text, motion in [("全片扶正后转一圈", "spin"), ("按水平线保持直立", "straight"),
                             ("慢慢扶正", "settle"), ("扶正时放大再缩小", "levelPulse")]:
            n = dict(at=1, id="a", op="ai", text=text)
            describe(n, 6, source)
            self.assertEqual(n["proposal"]["motion"], motion)
            self.assertEqual(n["proposal"]["value"], -2.5)
            self.assertEqual(n["proposal"]["start"], 0 if text.startswith("全片") else 1)
            self.assertIsNone(source_edits.prepare([n], source))
            n["choice"] = "accept"
            self.assertEqual(source_edits.prepare([n], source), [n["proposal"]])
        for text in ("不要扶正", "转两圈", "暖色调加黑白", "提高高光", "扶正再剪掉开头", "这块压高光再转一圈"):
            n = dict(at=1, id="a", op="ai", text=text)
            with patch("vstudio.llm.complete") as llm:
                self.assertIsNone(source_edits.prepare([n], source))
                llm.assert_not_called()
            self.assertNotIn("proposal", n)
        for text, op, value in [("全片逆时针旋转两度", "level", -2), ("全片顺时针旋转2.5度", "level", 2.5),
                                ("全片压高光百分之二十", "highlights", 20), ("窗户的白亮得刺眼", "highlights", 30),
                                ("去掉色彩", "mono", None), ("分成三个一样的格子", "triptych", None)]:
            p = source_edits.suggest(dict(at=1, text=text), 6)
            self.assertEqual((p["op"], p.get("value")), (op, value))
        with self.assertRaises(BadRequest):
            source_edits.timeline(source, [dict(op=op, start=0, end=1) for op in ("mono", "cool")])

    def test_model_and_manual_edits_share_the_validator_but_not_file_access(self):
        from desk_engine import source_proposals as model
        from desk_engine.source_timeline import MOTIONS, OPS
        n = dict(text="Rotate 2 degrees then spin", op="ai", at=1, id="a")
        for op in OPS:
            for motion in MOTIONS.get(op, ("none",)):
                raw = dict(id="a", op=op, start=1, end=4, value=2, motion=motion, side="left", animate=True)
                if op == "separate":
                    raw.update(start=0, end=6)
                with patch("vstudio.llm.complete", return_value={"json": {"edits": [raw]}}):
                    proposal, = source_edits.plan([n], 6)
                if op in ("photo", "insert"):
                    self.assertNotIn("clip", proposal)
                    self.assertNotIn("photos", proposal)
                    with self.assertRaises(BadRequest):
                        source_edits.decision(proposal, 6)
                else:
                    self.assertEqual(proposal, source_edits.decision(raw, 6))
        for bad in [dict(op="level", value=16), dict(op="level", motion="spin"), dict(op="level", value=2),
                    dict(op="highlights", value=71), dict(op="photo", photos=["other"]), dict(op="insert", path="x"),
                    dict(op="crop", side="center"), dict(op="tilt", motion="custom")]:
            with self.assertRaises(BadRequest):
                model.proposal(dict(n, text="try something"), dict(raw, **bad), 6)
        with self.assertRaises(BadRequest):
            model.proposal(dict(n, text="窗户亮得刺眼"), dict(raw, op="freeze", motion="push"), 6)
        for op in ("insert", "photo"):
            note = dict(n, text="show a memory here")
            m = dict(raw, op=op)
            with patch("vstudio.llm.complete", return_value={"json": {"edits": [m]}}):
                self.assertIsNone(source_edits.prepare([note], dict(duration=6)))
                self.assertEqual(note["request"]["op"], op)
                self.assertNotIn("proposal", note)

    def test_decode_spins_and_leveling_across_speed_and_freeze(self):
        import cv2
        import numpy as np
        path = os.path.join(self.root, "neutral.mp4")
        media.run(["ffmpeg", "-f", "lavfi", "-i", "color=0xc0c0c0:s=320x180:r=30:d=6",
                   *media.delivery_args(audio=False), path])
        for turns in (0, 1):
            source = dict(source_edits.inspect(path), turns=turns)
            notes = [dict(op="level", start=0, end=2, value=-3, motion="spin"),
                     dict(op="level", start=2, end=4, value=5, motion="spinBack"),
                     dict(op="level", start=4, end=5, value=2, motion="levelPulse"),
                     dict(op="level", start=5, end=6, value=-2, motion="straight"),
                     dict(op="speed", start=1, end=2, value=2),
                     dict(op="freeze", start=3.1, value=.5)]
            dest = os.path.join(self.root, f"turns{turns}.mp4")
            source_edits.render(source, [source_edits.decision(n, 6) for n in notes], dest)
            cap = cv2.VideoCapture(dest)
            try:
                self.assertEqual(cap.get(cv2.CAP_PROP_FRAME_COUNT), 180)
                for i in range(180):
                    ok, frame = cap.read()
                    self.assertTrue(ok)
                    self.assertEqual(frame.shape[:2], (320, 180) if turns else (180, 320))
                    self.assertGreater(np.min(frame), 150, (i, turns))
            finally:
                cap.release()

    def test_decode_highlights_and_color_looks(self):
        import cv2
        path = os.path.join(self.root, "white.mp4")
        media.run(["ffmpeg", "-f", "lavfi", "-i", "color=0xf5f5f5:s=320x180:r=30:d=6",
                   "-vf", "drawbox=x=0:y=0:w=100:h=180:color=0x505050:t=fill",
                   *media.delivery_args(audio=False), path])
        source = source_edits.inspect(path)
        notes = [dict(op=op, start=i+1, end=i+2) for i, op in enumerate(("highlights", "cool", "warm", "mono"))]
        dest = os.path.join(self.root, "graded.mp4")
        source_edits.render(source, [source_edits.decision(n, 6) for n in notes], dest)
        cap = cv2.VideoCapture(dest)
        try:
            samples = []
            for i in range(5):
                cap.set(cv2.CAP_PROP_POS_FRAMES, 15+30*i)
                samples.append(cap.read()[1].astype(float))
            base, dim, cool, warm, mono = samples
            self.assertLess(dim[80, 160].mean(), base[80, 160].mean()-6)
            self.assertAlmostEqual(dim[80, 50].mean(), base[80, 50].mean(), delta=3)
            self.assertGreater(cool[80, 50, 0], cool[80, 50, 2])
            self.assertLess(warm[80, 50, 0], warm[80, 50, 2])
            self.assertLess(abs(mono[80, 50, 0]-mono[80, 50, 2]), 4)
        finally:
            cap.release()

    def test_ollama_edge_output_is_strict_and_one_frame_per_call(self):
        import numpy as np
        from desk_engine import source_screen
        frame = np.zeros((64, 64, 3), np.uint8)
        for word, side in [("NO", None), ("RIGHT.", "right"), ("left", "left")]:
            with patch.object(source_screen, "_local", return_value={"message": {"content": word}}) as fetch:
                self.assertEqual(source_screen._obstruction(frame, "camera:8b", lambda: False), side)
                fetch.assert_called_once()
                self.assertEqual(len(fetch.call_args.args[1]["messages"][0]["images"]), 1)
        with patch.object(source_screen, "_local", return_value={"message": {"content": "cut right"}}):
            with self.assertRaises(ValueError):
                source_screen._obstruction(frame, "camera:8b", lambda: False)

    def test_pinned_local_screen_never_falls_back_to_cloud_or_another_model(self):
        from desk_engine import source_screen
        config = {"vision": "ollama", "visionModel": "missing:8b", "models": {"ollama": "writer:4b"},
                  "ollamaModels": ["missing:8b", "other:2b"]}
        with patch("vstudio.llm._routes_file", return_value=config), patch("vstudio.llm.complete") as cloud, patch.object(
                source_screen, "_local", return_value={"models": [{"name": "other:2b", "size": 2000000000}]}) as fetch:
            source = source_edits.inspect(self.path)
            _, vision = source_screen.screen(source, lambda: False, lambda items: None)
            self.assertFalse(vision)
            self.assertTrue(source["localRequested"])
            fetch.assert_called_once_with("tags")
            cloud.assert_not_called()

    def test_screen_real_signal_checks_and_local_model_guard(self):
        from desk_engine import source_screen
        file = os.path.join(self.root, "noisy.mp4")
        media.run(["ffmpeg", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=4", "-f", "lavfi", "-i",
                   "sine=frequency=55:duration=4", *media.delivery_args(), file])
        fake = dict(name="qwen3-vl:cloud", size=500_000_000, capabilities=["vision"])
        with patch.object(source_screen, "_local", return_value={"models": [fake]}) as request:
            hints, vision = source_screen.screen(source_edits.inspect(file), lambda: False, lambda items: None)
            request.assert_not_called()
            with patch("vstudio.llm._routes_file", return_value={"vision": "ollama"}):
                self.assertIsNone(source_screen._model())
            request.assert_called_once_with("tags")
        self.assertFalse(vision)
        self.assertTrue(any(h["reason"] == "rumble" and h["edit"]["op"] == "denoise" and h["scope"] == "clip" for h in hints))
        with patch.object(source_screen, "_model", return_value="vision"), patch.object(
                source_screen, "_obstruction", side_effect=["right", "right", None, "left", None]):
            hints, vision = source_screen.screen(source_edits.inspect(self.path), lambda: False, lambda items: None)
        self.assertTrue(vision)
        edges = [h for h in hints if h["reason"] == "edge"]
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]["edit"]["side"], "right")
        self.assertEqual(edges[0]["scope"], "point")
        self.assertLess(edges[0]["edit"]["start"], edges[0]["at"])
        self.assertGreater(edges[0]["edit"]["end"], edges[0]["at"])

    def test_frame_sharing_is_opt_in_limited_to_selected_clis_and_temporary(self):
        from desk_engine import source_screen
        config = {"tasks": {"output_edit": {"provider": "codex", "model": "chosen",
                  "fallback": ["openai", {"provider": "claude-code", "model": "other"}]}}}
        source = source_edits.inspect(self.path)
        paths = []

        def answer(task, system, prompt, **opts):
            self.assertEqual(task, "output_edit")
            self.assertEqual(opts["provider"], "codex")
            self.assertEqual(opts["model"], "chosen")
            self.assertEqual(opts["fallback"], [{"provider": "claude-code", "model": "other"}])
            self.assertNotIn(self.path, prompt)
            paths.extend(opts["images"])
            self.assertTrue(2 <= len(paths) <= 12)
            self.assertTrue(all(os.path.isfile(p) and p.endswith(".jpg") for p in paths))
            return {"provider": "claude-code", "json": {"edges": ["left"] * len(paths)}}

        with patch("vstudio.llm._routes_file", return_value=config), patch(
                "vstudio.llm.complete", side_effect=answer) as complete, patch.object(source_screen, "_local") as local:
            def check():
                return source_screen.screen(source, lambda: False, lambda items: None)
            self.assertFalse(check()[1])
            complete.assert_not_called()
            config["vision"] = "edit"
            with patch.dict(os.environ, {"VSTUDIO_LLM_NO_CLI": "1"}):
                self.assertFalse(check()[1])
            complete.assert_not_called()
            with patch.dict(os.environ, {"VSTUDIO_LLM_NO_CLI": "0"}):
                hints, vision = check()
                self.assertTrue(vision)
                self.assertEqual(source["checkedBy"], "claude-code")
                self.assertTrue(any(h["reason"] == "edgeAll" for h in hints))
                self.assertFalse(any(os.path.exists(p) for p in paths))
                config["tasks"]["output_edit"]["provider"] = "openai"
                self.assertFalse(check()[1])
            complete.assert_called_once()
            local.assert_not_called()

    def test_bad_vision_reply_keeps_local_hints_and_never_uses_ollama(self):
        from desk_engine import source_screen
        config = {"vision": "edit", "tasks": {"output_edit": {"provider": "claude-code"}}}
        with patch("vstudio.llm._routes_file", return_value=config), patch(
                "vstudio.llm.complete", return_value={"json": {"edges": ["bogus"]}}), patch.object(
                source_screen, "_local") as local:
            hints, vision = source_screen.screen(source_edits.inspect(self.extra), lambda: False, lambda items: None)
            self.assertFalse(vision)
            local.assert_not_called()

    def test_photo_checks_without_auto_apply_and_video_inset(self):
        import cv2
        from PIL import Image
        photo = os.path.join(self.root, "photo.png")
        Image.new("RGB", (480, 270), "navy").save(photo)
        self.act("add", paths=[photo])
        self.act("keep")
        self.act("keep", 1)
        with patch("desk_engine.source_screen._check_frames", return_value=("codex", ["left"])):
            self.act("screen", 2, enabled=True)
            self.wait_screen()
        row = self.batch["rows"][2]
        check = row["versions"][0]["scan"]
        self.assertEqual(check["provider"], "codex")
        self.assertFalse(row["notes"])
        edge = next(h for h in check["hints"] if h["reason"] == "edge")
        self.act("note", 2, at=0, hint=edge["id"], **edge["edit"])
        self.act("note", 2, at=0, start=0, end=3, op="level", value=2)
        self.act("note", 2, at=0, start=0, end=3, op="warm")
        self.act("note", 2, at=0, start=0, op="insert", side="left", path=self.extra)
        with self.assertRaises(BadRequest):
            self.act("note", 2, at=0, start=0, op="insert", path=self.path)
        self.act("submit", 2, duration=1.6)
        self.wait()
        result = self.batch["rows"][2]["versions"][-1]
        self.assertAlmostEqual(result["duration"], 1.6, delta=.04)
        self.assertEqual(result["edits"][0]["end"], 1.6)
        c = cv2.VideoCapture(result["path"])
        try:
            self.assertGreater(int(c.read()[1][134, 86, 2]), 155)
            c.set(1, 38)
            self.assertLess(int(c.read()[1][134, 86, 2]), 85)
        finally:
            c.release()
        self.assertFalse(media.probe(result["path"])["has_audio"])

    def test_video_before_photo_offers_both_directions(self):
        from PIL import Image
        photo = os.path.join(self.root, "detail.png")
        Image.new("RGB", (480, 270), "navy").save(photo)
        self.act("add", paths=[photo])
        self.act("keep", 1)
        def pair(source, samples, stopped):
            return samples[0][0], source["pictures"][0]
        with patch("desk_engine.source_pairs.companion", side_effect=pair):
            self.act("screen", 0, enabled=True)
            self.wait_screen()
        def hints(i):
            return [h["reason"] for h in self.batch["rows"][i]["versions"][0]["scan"]["hints"]]
        self.assertIn("detail", hints(0))
        self.assertIn("inset", hints(2))
        self.act("reject", 0)
        self.assertNotIn("inset", hints(2))

    def test_optional_pair_vision_route_can_choose_or_veto(self):
        import numpy as np
        from desk_engine.source_pairs import review_pair
        rgb = np.zeros((180, 320, 3), dtype=np.uint8)
        with patch("desk_engine.source_pairs.poster", return_value=rgb), patch(
                "desk_engine.source_screen._classify", return_value="skip") as local, patch(
                "desk_engine.source_screen._check_frames", return_value=("codex", ["left"])) as cli:
            self.assertEqual(review_pair(rgb, {}, lambda: False, "local-vision"), "skip")
            cli.assert_not_called()
            self.assertEqual(review_pair(rgb, {}, lambda: False, None), "left")
            local.assert_called_once()
            self.assertEqual(cli.call_args.args[0][0][1].shape, (320, 640, 3))

    def test_visual_pair_and_unrelated_photo(self):
        from desk_engine.source_pairs import features, match
        import numpy as np
        rng = np.random.default_rng(16)
        sample = rng.integers(0, 256, (200, 320, 3), dtype=np.uint8)
        f = features(sample)
        self.assertGreater(match(f, features(np.roll(sample, 5, axis=1))), 10)
        self.assertEqual(match(f, features(np.zeros_like(sample))), 0)
        self.assertEqual(match(f, features(rng.integers(0, 256, sample.shape, dtype=np.uint8))), 0)

    def test_mixed_review_posters_submission_and_rotation(self):
        from PIL import Image
        photo = os.path.join(self.root, "portrait.JPG")
        Image.new("RGB", (121, 251), "green").save(photo)
        self.act("add", paths=[self.path, photo, photo, self.path + ".jpg"])
        self.assertEqual(len(self.batch["rows"]), 3)
        self.assertEqual(len(self.batch["skipped"]), 1)
        original = self.batch["rows"][2]["versions"][0]
        self.assertEqual(original["kind"], "photo")
        self.assertEqual(original["duration"], 3)
        self.assertTrue(os.path.isfile(original["poster"]))
        for bad in [dict(motion="spin"), dict(duration=0), dict(turns=4)]:
            with self.assertRaises(BadRequest):
                self.act("configure", 2, **bad)
        self.act("configure", 2, motion="pulse", duration=1.5, turns=1)
        self.assertFalse(self.api.background())
        self.act("submit", 2)
        self.act("configure", turns=3)
        self.act("submit")
        result = self.wait()["versions"][-1]
        self.assertEqual((result["width"], result["height"]), (180, 320))
        version = self.batch["rows"][2]["versions"][-1]
        self.assertEqual((version["width"], version["height"]), (250, 120))
        self.assertAlmostEqual(version["duration"], 1.5, delta=.04)
        with self.assertRaises(BadRequest):
            self.act("restore", 2, version=0)
        self.act("recut", 2)
        self.assertEqual(self.batch["rows"][2]["turns"], 1)
        self.act("configure", 2, motion="still", turns=0)
        with self.assertRaises(BadRequest):
            self.act("submit", 2, duration=-2)
        self.act("submit", 2, duration=2)
        self.wait()
        self.assertAlmostEqual(self.batch["rows"][2]["versions"][-1]["duration"], 2, delta=.04)
        self.act("restore", 2, version=1)
        self.act("recut", 2)
        self.assertEqual(self.batch["rows"][2]["versions"][0]["duration"], 1.5)

    def test_reject_restore_and_archive_completed_batches(self):
        import zipfile
        from pathlib import Path
        self.act("note", at=1, op="cut", start=0, end=1)
        self.act("reject")
        self.act("undoReject")
        self.assertEqual(len(self.batch["rows"][0]["notes"]), 1)
        self.act("submit")
        self.wait()
        self.act("reject", 1)
        self.act("next")
        self.assertEqual(self.batch["rows"][1]["state"], "rejected")
        self.act("keep")
        first = self.batch
        second = self.api.update(dict(action="new", paths=[self.extra, self.path]))["batches"][0]
        self.batch = second
        req = {"action": "archive", "batches": [first["id"], second["id"]], "continue": True, "directory": self.root}
        with self.assertRaises(BadRequest):
            self.api.update(req)
        self.act("keep")
        self.act("reject", 1)
        data = self.api.update(req)
        self.assertEqual(data["batches"][0]["id"], data["nextBatch"])
        rows = data["batches"][0]["rows"]
        self.assertEqual(len(rows), 2)
        with zipfile.ZipFile(Path(data["archived"]) / "Originals.zip") as z:
            self.assertEqual(z.read("Originals/001-002/portrait.mp4"), Path(self.extra).read_bytes())
            self.assertEqual(z.read("Originals/002-002/take.mp4"), Path(self.path).read_bytes())
        self.assertAlmostEqual(rows[0]["versions"][0]["duration"], 5, delta=.05)
        for r in rows:
            self.assertEqual(r["state"], "open")
            self.assertTrue(Path(r["versions"][0]["path"]).is_file())
        Path(self.extra).touch()
        with self.assertRaises(BadRequest):
            self.api.update(req)
        self.assertEqual(len(list(Path(self.root).glob("Reelfold-*"))), 1)

    def test_whole_clip_warning_does_not_remove_anything(self):
        from desk_engine import source_screen
        path = os.path.join(self.root, "blank.mp4")
        media.run(["ffmpeg", "-f", "lavfi", "-i", "color=black:s=180x320:r=24:d=2",
                   *media.delivery_args(audio=False), path])
        with patch.object(source_screen, "_model", return_value=None):
            hints, _ = source_screen.screen(source_edits.inspect(path), lambda: False, lambda items: None)
        self.assertEqual(hints[0]["edit"]["op"], "reject")
        with patch.object(source_screen, "_model", return_value="vision"), patch.object(
                source_screen, "_obstruction", return_value="left"):
            hints, _ = source_screen.screen(source_edits.inspect(self.path), lambda: False, lambda items: None)
        self.assertTrue(any(h["reason"] == "blocked" and h["scope"] == "clip" for h in hints))
        crop = next(h for h in hints if h["reason"] == "edgeAll")
        self.assertEqual(crop["scope"], "clip")
        self.assertEqual(crop["edit"], dict(op="crop", start=0, end=6, side="left", value=25))
        self.assertTrue(0 < crop["at"] < 6)
        self.assertEqual(self.batch["rows"][0]["state"], "open")

    def test_finished_review_snapshots_resume_and_preserve_the_cover(self):
        import cv2
        import numpy as np
        from pathlib import Path
        cover = os.path.join(self.root, "cover.jpg")
        cv2.imwrite(cover, np.full((180, 320, 3), 255, np.uint8))
        args = ("a" * 12, "main", self.path, "A day away", cover)
        result = self.api.from_output(*args)
        self.batch = result["batches"][0]
        self.assertEqual(self.batch["id"], result["nextBatch"])
        self.assertEqual(self.api.from_output(*args)["nextBatch"], self.batch["id"])
        self.act("note", at=1, op="cut", start=0, end=1)
        self.act("note", at=2, op="speed", start=0, end=6, value=2)
        Path(self.path).write_bytes(Path(self.extra).read_bytes())
        Path(cover).unlink()
        self.act("submit")
        row = self.wait()
        self.assertEqual(row["state"], "done", row)
        version = row["versions"][-1]
        self.assertAlmostEqual(version["duration"], 2.5, delta=.06)
        cap = cv2.VideoCapture(version["path"])
        try:
            self.assertGreater(cap.read()[1].mean(), 245)
            self.assertLess(cap.read()[1].mean(), 180)
        finally:
            cap.release()
        request = dict(batch=self.batch["id"], row=row["id"], round=1, path=version["path"])
        with self.assertRaises(BadRequest):
            self.api.open_editor(dict(request, path=self.path), Mock())
        imports = Mock()
        self.api.open_editor(request, imports)
        imports.start.call_args.kwargs["reviewed"]("b" * 12, "new", self.extra)
        self.assertEqual(self.api.open_editor(request, imports)["clip"], "new")
        imports.start.assert_called_once()

    def test_plain_split_preserves_streams_and_silent_sources_stay_silent(self):
        def digest(path, stream):
            return media.run(["ffmpeg", "-v", "error", "-i", path, "-map", stream, "-c", "copy",
                              "-f", "hash", "-"], capture=True).stdout_text
        self.act("note", at=4, op="separate", start=0, end=6)
        self.act("submit")
        row = self.wait()
        self.assertEqual(row["state"], "done", row)
        version = row["versions"][-1]
        self.assertEqual(digest(version["path"], "0:v:0"), digest(self.path, "0:v:0"))
        self.assertEqual(digest(version["track"]["path"], "0:a:0"), digest(self.path, "0:a:0"))
        self.act("note", 1, op="speed", at=0, start=0, end=1, value=2)
        self.act("submit", 1)
        self.wait()
        silent = self.batch["rows"][1]
        self.assertEqual(silent["state"], "done", silent)
        self.assertFalse(silent["versions"][-1]["hasAudio"])
        self.act("revise", 1)
        self.act("note", 1, op="ai", at=0, text="音画分离")
        self.act("submit", 1)
        self.wait()
        self.assertEqual(self.batch["rows"][1]["error"], "noAudio")

    def test_detach_and_retime_follow_cuts_holds_and_subsequent_passes(self):
        from pathlib import Path
        from desk_engine.source_archive import checked
        original = Path(self.path).read_bytes()
        self.act("note", at=4, op="ai", text="整片四倍")
        self.act("note", at=2, op="ai", text="把音频跟视频分离")
        self.act("note", at=1, op="cut", start=0, end=1)
        self.act("note", at=2, op="speed", start=1, end=2, value=.5)
        self.act("note", at=3, op="freeze", start=3, value=1)
        row = self.batch["rows"][0]
        self.assertEqual(len(row["versions"]), 1)
        self.assertEqual(row["notes"][1]["scope"], "clip")
        self.act("submit")
        row = self.wait()
        self.assertEqual(row["state"], "done", row)
        version = row["versions"][-1]
        self.assertFalse(media.probe(version["path"])["has_audio"])
        self.assertAlmostEqual(version["duration"], 4, delta=.06)
        track = media.probe(str(checked(version["track"])))
        self.assertTrue(track["has_audio"])
        self.assertFalse(track["has_video"])
        self.assertAlmostEqual(track["duration"], 4, delta=.06)
        # 0–2 s is slowed down, 2–2.25 s is 4x, 2.25–3.25 s is held.
        import subprocess
        import numpy as np
        samples = np.frombuffer(subprocess.check_output([
            media.ffmpeg_bin(), "-v", "error", "-i", version["track"]["path"],
            "-ac", "1", "-ar", "8000", "-f", "f32le", "-"]), dtype="<f4")
        for start in (4000, 27200):
            window = samples[start:start + 3200]
            self.assertGreater(np.max(np.abs(window)), .01)
            self.assertAlmostEqual(np.argmax(np.abs(np.fft.rfft(window))) * 8000 / len(window), 600, delta=5)
        self.assertLess(np.max(np.abs(samples[20000:24000])), .001)
        self.act("revise")
        self.act("note", at=0, op="speed", start=0, end=version["duration"], value=2)
        self.act("submit")
        row = self.wait()
        self.assertEqual(row["state"], "done", row)
        self.act("reject", 1)
        data = self.api.update({"action": "archive", "batches": [self.batch["id"]],
                                "continue": True, "directory": self.root})
        adopted = data["batches"][0]["rows"][0]["versions"][0]
        video = checked(adopted)
        audio = checked(adopted["track"])
        self.assertEqual(video.with_suffix(".m4a"), audio)
        self.assertAlmostEqual(media.probe(str(audio))["duration"], 2, delta=.06)
        self.assertFalse(media.probe(str(video))["has_audio"])
        self.assertEqual(Path(self.path).read_bytes(), original)

    def test_speed_defaults_and_separation_guards(self):
        with self.assertRaises(BadRequest):
            self.act("note", 1, at=0, op="separate", start=0, end=1)
        with self.assertRaises(BadRequest):
            self.act("note", at=0, op="separate", start=1, end=6)
        for text in ("音画分离", "detach audio", "séparer le son"):
            self.assertEqual(source_edits.unambiguous(dict(at=2, text=text), 6),
                             dict(op="separate", start=0, end=6))
        for text in ("不要音画分离", "分离音轨并加速", "do not detach audio", "整片音量调到两倍", "整片放大四倍"):
            self.assertIsNone(source_edits.unambiguous(dict(at=2, text=text), 6))
        self.act("note", at=0, op="separate", start=0, end=6)
        for value in (2, 4):
            self.act("note", at=2, op="speed", start=0, end=6, value=value)
        self.act("submit")
        row = self.wait()
        self.assertEqual(row["error"], "conflict")
        self.assertEqual(row["detail"], "2, 3")

    def test_whole_clip_and_point_edits_share_one_pass(self):
        self.act("note", at=4, op="ai", scope="clip", text="降低背景噪音")
        self.act("note", at=2, op="ai", text="定格三秒")
        first, second = self.batch["rows"][0]["notes"]
        self.assertEqual(first["proposal"], dict(op="denoise", start=0, end=6, value=12))
        self.assertEqual(first["scope"], "clip")
        self.assertEqual(second["proposal"]["start"], 2)
        self.act("submit")
        row = self.wait()
        self.assertEqual(row["state"], "done")
        self.assertAlmostEqual(row["versions"][1]["duration"], 9, delta=.15)
        self.assertEqual(row["versions"][1]["notes"][0]["scope"], "clip")
        self.assertEqual(len(self.batch["rows"][1]["versions"]), 1)

    def test_whole_clip_inference_and_explicit_scope(self):
        self.act("note", at=4, op="ai", text="整个片子右边裁掉百分之十五")
        self.act("note", at=3, op="ai", text="整片加速到2倍速")
        self.act("note", at=1, op="ai", text="降噪", scope="point")
        self.act("note", at=3, op="ai", scope="clip", text="第1秒到2秒去闪烁")
        crop, speed, local, conflict = self.batch["rows"][0]["notes"]
        self.assertEqual(crop["scope"], "clip")
        self.assertEqual(crop["proposal"], dict(op="crop", start=0, end=6, side="right", value=15))
        self.assertEqual(speed["proposal"], dict(op="speed", start=0, end=6, value=2))
        self.assertEqual(local["proposal"]["start"], 1)
        self.assertTrue(conflict["review"])
        self.assertNotIn("proposal", conflict)
        self.act("submit")
        self.assertEqual(self.wait()["error"], "clarify")
        note = dict(id="one", op="ai", at=4, text="More energy", scope="clip")
        edit = dict(id="one", op="speed", start=4, end=5, value=1.5)
        with patch("vstudio.llm.complete", return_value={"json": {"edits": [edit]}}):
            self.assertEqual(source_edits.plan([note], 6), [dict(op="speed", start=0, end=6, value=1.5)])

    def mic(self, name):
        from vstudio.create import store
        from pathlib import Path
        directory = Path(store.recordings_root()) / (os.path.basename(self.root) + "-" + name)
        directory.mkdir(parents=True)
        (directory / "session.json").write_text("{}")
        (directory / "mic.webm").write_bytes(b"synthetic fixture")
        return str(directory)

    def test_voice_slots_survive_switching_and_cancel_without_resurrection(self):
        started, release = threading.Event(), threading.Event()

        def recognize(_, directory):
            started.set()
            release.wait(10)
            return dict(text="右侧裁掉百分之十" if directory.endswith("one") else "定格三秒")

        self.api.dictate = Mock(side_effect=recognize)
        with patch.object(source_edits, "render") as render:
            try:
                first = self.mic("one")
                self.act("voice", at=4, scope="clip", text="整片", session_dir=first)
                self.assertTrue(started.wait(3))
                self.act("voice", at=4, scope="clip", session_dir=first)
                self.act("note", at=1, op="cut", start=0, end=1)
                self.act("voice", 1, at=.5, scope="point", session_dir=self.mic("two"))
                self.act("voice", at=3, session_dir=self.mic("cancel"))
                self.act("remove", note=self.batch["rows"][0]["notes"][-1]["id"])
                notes = self.batch["rows"][0]["notes"]
                self.assertEqual(len(notes), 2)
                self.assertEqual(notes[0]["voice"], "running")
                self.assertEqual(self.batch["rows"][1]["notes"][0]["voice"], "queued")
            finally:
                release.set()
            row = self.wait()
            self.assertEqual([n["id"] for n in row["notes"]], [n["id"] for n in notes])
            self.assertEqual(row["notes"][0]["text"], "整片 右侧裁掉百分之十")
            self.assertEqual(row["notes"][0]["proposal"], dict(op="crop", start=0, end=6, side="right", value=10))
            self.assertEqual(self.batch["rows"][1]["notes"][0]["proposal"]["start"], .5)
            self.assertEqual(self.api.dictate.call_count, 2)
            render.assert_not_called()

    def test_late_voice_cannot_replace_newer_edits(self):
        started, release = threading.Event(), threading.Event()

        def recognize(*args):
            started.set()
            release.wait(10)
            return dict(text="定格三秒")

        self.api.dictate = recognize
        self.act("note", at=2, op="ai", text="降噪")
        original = self.batch["rows"][0]["notes"][0]
        try:
            self.act("voice", at=2, replace=original["id"], session_dir=self.mic("replace"))
            self.assertTrue(started.wait(3))
            note = self.batch["rows"][0]["notes"][0]
            self.act("remove", note=note["id"])
            self.act("note", at=1, op="ai", text="去闪烁")
        finally:
            release.set()
        notes = self.wait()["notes"]
        self.assertEqual(notes[0], original)
        self.assertEqual(notes[1]["text"], "去闪烁")

    def test_submit_with_voice_waits_for_own_words_only(self):
        started, release = threading.Event(), threading.Event()

        def recognize(*args):
            started.set()
            release.wait(20)
            return dict(text="定格三秒")

        self.api.dictate = recognize
        try:
            self.act("voice", at=2, session_dir=self.mic("slow"))
            self.assertTrue(started.wait(3))
            self.act("submit")
            self.act("note", 1, op="freeze", at=.5, start=.5, value=1)
            self.act("submit", 1)
            limit = time.monotonic() + 15
            while self.api.active and time.monotonic() < limit:
                time.sleep(.05)
            first, second = self.api.get()["batches"][0]["rows"]
            self.assertEqual(first["state"], "queued")
            self.assertEqual(second["state"], "done")
        finally:
            release.set()
        first = self.wait()
        self.assertEqual(first["state"], "done")
        self.assertAlmostEqual(first["versions"][1]["duration"], 9, delta=.15)

    def test_voice_failure_can_retry_after_restart(self):
        self.api.dictate = Mock(return_value=dict(text=" "))
        self.act("voice", at=2, session_dir=self.mic("retry"))
        note = self.wait()["notes"][0]
        self.assertEqual(note["voice"], "silence")
        with self.assertRaises(BadRequest):
            self.act("submit")
        self.api = Reviews(self.root, Mock(), Mock(side_effect=[OSError(), dict(text="定格三秒")]))
        self.act("retryVoice", note=note["id"])
        self.assertEqual(self.wait()["notes"][0]["voice"], "failed")
        self.act("retryVoice", note=note["id"])
        result = self.wait()["notes"]
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["id"], note["id"])
        self.assertEqual(result[0]["proposal"]["start"], 2)

    def test_submitted_voice_failure_stops_only_its_clip(self):
        release = threading.Event()
        self.api.dictate = Mock(side_effect=lambda *_: (release.wait(5), dict(text=" "))[1])
        try:
            self.act("voice", at=1, session_dir=self.mic("silent"))
            self.act("submit")
        finally:
            release.set()
        row = self.wait()
        self.assertEqual(row["error"], "speech")
        self.assertEqual(len(row["versions"]), 1)
        self.api.dictate = Mock(return_value=dict(text="定格三秒"))
        self.act("retryVoice", note=row["notes"][0]["id"])
        row = self.wait()
        self.assertEqual(row["state"], "open")
        self.assertIsNone(row["error"])
        self.assertEqual(row["notes"][0]["proposal"]["start"], 1)

    def test_resume_queued_voice_before_render_after_restart(self):
        with patch("threading.Thread.start"):
            self.act("voice", at=3, session_dir=self.mic("restart"))
            self.act("submit")
        self.api = Reviews(self.root, Mock(), Mock(return_value=dict(text="定格三秒")))
        row = self.wait()
        self.assertEqual(row["state"], "done")
        self.assertEqual(row["versions"][1]["edits"][0]["start"], 3)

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
        self.assertEqual(row["error"], "overcut")
        self.act("submit", confirmCut=row["cutKey"])
        row = self.wait()
        self.assertEqual(len(row["versions"]), 3, row)
        self.assertAlmostEqual(row["versions"][-1]["duration"], 6, delta=.12)
        self.assertAlmostEqual(media.probe(result["path"])["duration"], 15, delta=.08)
        self.assertAlmostEqual(media.probe(self.path)["duration"], 6, delta=.08)

    def test_two_notes_on_one_frame_share_scene_detection(self):
        notes = [dict(id=str(i), at=2, op="ai", text=t) for i, t in enumerate(
            ("这个场景变快一点", "这个场景降噪"))]
        with patch.object(source_edits, "scene_hint", return_value=[1, 3]) as detect:
            self.assertIsNone(source_edits.prepare(notes, dict(duration=6)))
        self.assertEqual(detect.call_count, 1)
        self.assertEqual([n["proposal"]["op"] for n in notes], ["speed", "denoise"])

    def test_scene_at_pause_uses_both_nearby_cuts(self):
        path = os.path.join(self.root, "shots.mp4")
        media.run(["ffmpeg", "-f", "lavfi", "-i",
                   "color=black:s=320x180:d=2[a];color=white:s=320x180:d=4[b];"
                   "color=black:s=320x180:d=2[c];[a][b][c]concat=n=3:v=1:a=0",
                   *media.delivery_args(audio=False), path])
        self.assertEqual(source_edits.scene_hint(source_edits.inspect(path), 3), [2, 6])

    def test_native_4k_master_with_range_edits_and_animated_overlay(self):
        from desk_engine.source_timeline import image
        from desk_engine.source_intent import suggest
        from PIL import Image
        note = suggest(dict(at=0, text="0秒到1秒帧融合"), 3)
        self.assertEqual((note["op"], note["start"], note["end"]), ("blend", 0, 1))
        png = os.path.join(self.root, "art.png")
        Image.new("RGB", (240, 180), "orange").save(png)
        for w, h in [(3840, 2160), (2160, 3840)]:
            path = os.path.join(self.root, f"source-{w}.mp4")
            out = os.path.join(self.root, f"master-{w}.mp4")
            media.run(["ffmpeg", "-f", "lavfi", "-i", f"color=blue:s={w}x{h}:r=10:d=1",
                       "-f", "lavfi", "-i", "sine=frequency=600:duration=1",
                       *media.delivery_args(preset="ultrafast"), path])
            edits = [dict(op="blend", start=.1, end=.5), dict(op="cut", start=.5, end=.6),
                     dict(op="photo", start=.6, value=.3, side="left", animate=True, photos=[image(png)]),
                     dict(op="speed", start=.6, end=1, value=2)]
            _, result = source_edits.render(source_edits.inspect(path), edits, out)
            self.assertEqual((result["display_w"], result["display_h"]), (w, h))
            from desk_engine.source_archive import export_range
            selected, = export_range(source_edits.inspect(path), .2, .8, "excerpt", self.root)
            info = media.probe(selected)
            self.assertEqual((info["display_w"], info["display_h"]), (w,h))
            self.assertAlmostEqual(info["duration"], .6, delta=.08)
            self.assertTrue(result["has_audio"])
            self.assertAlmostEqual(result["duration"], 1, delta=.06)

    def test_full_denoise_keeps_video_packets_and_changes_audio(self):
        def digest(path, stream):
            return media.run(["ffmpeg", "-v", "error", "-i", path, "-map", stream, "-c", "copy",
                              "-f", "hash", "-"], capture=True).stdout_text.strip()
        self.act("note", at=0, op="denoise", start=0, end=6)
        self.act("submit")
        row = self.wait()
        self.assertEqual(row["state"], "done")
        version = row["versions"][-1]
        self.assertAlmostEqual(version["duration"], 6, delta=.08)
        self.assertEqual(digest(self.path, "0:v"), digest(version["path"], "0:v"))
        self.assertNotEqual(digest(self.path, "0:a"), digest(version["path"], "0:a"))

    def test_render_pushes_completion_without_repeating_probes(self):
        from desk_engine.common import EventBus
        self.api.bus = bus = EventBus()
        events = bus.subscribe()
        self.act("note", op="freeze", at=1, start=1, value=1)
        with patch.object(media, "probe", wraps=media.probe) as probe:
            self.act("submit")
            row = self.wait()
            self.assertEqual(row["state"], "done")
            self.assertEqual(probe.call_count, 2)
        event = events.get(timeout=1)
        self.assertEqual(event["type"], "source-review")
        latest = events.get(timeout=1)
        self.assertEqual(latest["revision"], self.api.get()["revision"])
        with patch.object(self.api.history, "allow_media") as allow:
            self.assertIsNone(self.api.get(str(latest["revision"])))
            allow.assert_not_called()
        self.assertEqual(self.api.get(str(event["revision"]))["batches"][0]["rows"][0], row)

    def test_identical_local_frames_keep_their_times(self):
        from desk_engine import source_screen
        path = os.path.join(self.root, "still.mp4")
        media.run(["ffmpeg", "-f", "lavfi", "-i", "color=blue:s=320x180:r=30:d=6",
                   *media.delivery_args(audio=False), path])
        source = source_edits.inspect(path)
        with patch.object(source_screen, "_model", return_value="vision"), patch.object(
                source_screen, "_obstruction", return_value="left") as check:
            hints, ok = source_screen.screen(source, lambda: False, lambda items: None)
        self.assertTrue(ok)
        self.assertEqual(check.call_count, 1)
        self.assertGreater(source["sampled"], 2)
        self.assertTrue(any(h["reason"] == "edgeAll" and h["edit"]["end"] == 6 for h in hints))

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
        self.assertEqual(self.batch["rows"][1]["error"], "overcut")
        self.act("submit", 1, confirmCut=self.batch["rows"][1]["cutKey"])
        self.wait()
        self.assertEqual(self.batch["rows"][1]["state"], "done")

    def test_conflict_marks_only_involved_notes_and_defers_render(self):
        self.act("note", at=0, op="denoise", start=0, end=6)
        self.act("note", at=2, op="cut", start=1, end=3)
        self.act("note", at=2, op="speed", start=2, end=4, value=2)
        with patch.object(source_edits, "render") as render:
            self.act("submit")
            row = self.wait()
            self.assertEqual((row["error"], row["detail"]), ("conflict", "2, 3"))
            self.assertEqual([bool(n.get("review")) for n in row["notes"]], [False, True, True])
            render.assert_not_called()
        self.act("remove", note=row["notes"][1]["id"])
        self.act("submit")
        result = self.wait()["versions"][-1]
        self.assertAlmostEqual(result["duration"], 5, delta=.06)
        self.assertFalse(any(n.get("review") for n in result["notes"]))

    def test_restart_resumes_local_work_without_repeating_model_calls(self):
        self.act("note", at=1, op="cut", start=0, end=1)
        self.act("note", 1, at=.5, op="ai", text="this looks too long")
        for i, row in enumerate(self.api.data["batches"][0]["rows"]):
            row.update(state="running" if i else "queued", queued=i)
        self.api.save()
        with patch("vstudio.llm.complete") as model:
            self.api = Reviews(self.root, Mock())
            self.assertEqual(self.wait()["state"], "done")
            self.assertEqual(self.batch["rows"][1]["error"], "interrupted")
            model.assert_not_called()

    def test_pending_attachment_is_not_sent_to_the_model(self):
        self.act("note", at=1, op="ai", text="这里放一张照片")
        with patch("vstudio.llm.complete") as model:
            self.act("submit")
            row = self.wait()
            self.assertTrue(row["notes"][0]["review"])
            self.assertEqual(row["error"], "clarify")
            model.assert_not_called()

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
            model.return_value = {"json": {"edits": [dict(edit, op="tilt", motion="rotate")]}}
            self.assertEqual(source_edits.plan(notes, 60), [dict(op="tilt", motion="tilt", start=0, end=13, value=12)])
            for bad in [dict(end=61), dict(op="insert", clip=self.path), dict(op="unclear"), dict(id="b")]:
                model.return_value = {"json": {"edits": [dict(edit, **bad)]}}
                with self.assertRaises(BadRequest):
                    source_edits.plan(notes, 60)
        with self.assertRaises(BadRequest):
            source_edits.timeline(dict(duration=60), [edit, dict(edit, start=10, end=20)])

    def test_explicit_and_implicit_minutes(self):
        for text in ("剪掉1分20秒到90秒", "删掉一分二十秒到三十秒", "剪掉01:20到01:30",
                     "删除第80到90秒", "剪掉1分20秒到1分30秒"):
            self.assertEqual(source_edits.suggest(dict(at=95, text=text), 180),
                             dict(op="cut", start=80, end=90), text)
        self.assertEqual(source_edits.suggest(dict(at=95, text="剪掉1:20.5–1:30"), 180)["start"], 80.5)
        self.assertEqual(source_edits.unambiguous(dict(at=50, text="这个场景拉长十秒", scene=[47, 54]), 180),
                         dict(op="extend", start=47, end=54, value=10))

    def test_deferred_proposals_and_branch(self):
        with patch.object(source_edits, "render") as render, patch.object(source_edits, "scene_hint") as scan:
            self.act("note", at=2, op="ai", text="这个镜头快一点")
            n = self.batch["rows"][0]["notes"][0]
            self.assertEqual(n["proposal"]["value"], 1.25)
            self.act("choice", note=n["id"], choice="original")
            scan.assert_not_called()
            scan.return_value = [1, 4]
            self.act("submit")
            row = self.wait()
            self.assertEqual(row["error"], "clarify")
            self.assertEqual(row["notes"][0]["proposal"]["start"], 1)
            self.assertEqual(row["notes"][0]["proposal"]["end"], 4)
            render.assert_not_called()
        self.act("choice", note=n["id"], choice="both")
        self.act("submit")
        row = self.wait()
        self.assertEqual(row["state"], "done")
        self.assertEqual(len(row["versions"][1]["edits"]), 1)
        self.assertEqual(row["versions"][1]["notes"][0]["text"], n["text"])
        self.assertEqual(self.batch["rows"][1]["state"], "open")
        self.act("restore", version=0)
        self.act("revise")
        self.act("note", at=1, op="ai", text="从开始到现在删掉")
        self.act("submit")
        v = self.wait()["versions"][2]
        self.assertEqual(v["parent"], 0)
        self.assertAlmostEqual(v["duration"], 5, delta=.06)

    def test_photo_motion_layers_and_repair(self):
        from PIL import Image
        photo = os.path.join(self.root, "pic.png")
        Image.new("RGB", (110, 150), "red").save(photo)
        self.act("note", at=0, op="ai", text="整个视频降噪")
        self.act("note", at=0, op="crop", start=0, end=2, side="left", value=15)
        self.act("note", at=0, op="speed", start=0, end=2, value=2)
        self.act("note", at=0, op="tilt", motion="rotate", start=0, end=2)
        self.act("note", at=2, op="ai", text="这里停一下延长三秒钟，放大再缩小")
        self.act("note", at=3, op="photo", paths=[photo]*3, start=3, value=3)
        self.act("note", at=4, op="deflicker", start=4, end=5)
        self.act("note", at=5, op="insert", path=self.extra, start=5, trimIn=.1, trimOut=.6)
        self.act("submit")
        row = self.wait()
        self.assertEqual(row["state"], "done", row)
        self.assertAlmostEqual(row["versions"][1]["duration"], 11.5, delta=.08)
        self.act("recut", cutInstead=6)
        self.assertEqual(self.batch["rows"][0]["notes"][6]["op"], "cut")
        self.act("submit")
        self.assertAlmostEqual(self.wait()["versions"][2]["duration"], 10.5, delta=.08)


if __name__ == "__main__":
    unittest.main()
