"""Regressions found in the 2026-10 bug bash (qa/BUGS.md)."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import _isolate  # noqa: E402,F401

from desk_engine import outputs as OU  # noqa: E402
import desk_mock.outputs_desk as OD  # noqa: E402


class EffectsCatalogueCached(unittest.TestCase):
    """BB-04: every editor open asked the engine CLI for the effects catalogue (~3 s Python start each time)."""

    def test_real_catalogue_is_fetched_once(self):
        o = OU.Outputs(tempfile.mkdtemp(), history=None)
        calls = []

        def cli(args, timeout=600):
            calls.append(args)
            return dict(effects=[dict(id="pop-words")])

        with mock.patch.object(o, "real", return_value=True), mock.patch.object(o, "_cli", side_effect=cli):
            a = o.effects()
            b = o.effects()
        self.assertEqual(a, b)
        self.assertEqual(a["engine"], "real")
        self.assertEqual(len(calls), 1)

    def test_a_failure_is_not_cached(self):
        o = OU.Outputs(tempfile.mkdtemp(), history=None)
        with mock.patch.object(o, "real", return_value=True), mock.patch.object(o, "_cli", side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError):
                o.effects()
        with mock.patch.object(o, "real", return_value=True), \
                mock.patch.object(o, "_cli", return_value=dict(effects=[dict(id="a")])):
            self.assertEqual(o.effects()["engine"], "real")


class NoFakeEngineFallback(unittest.TestCase):
    """Mock-in-product: a vstudio that does not import used to start the in-memory demo engine silently."""

    def test_import_error_is_not_turned_into_a_mock_engine(self):
        import server
        from desk_engine.common import EventBus
        env = {k: v for k, v in os.environ.items() if k != "DESK_ENGINE_MOCK"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.dict(sys.modules, {"desk_engine.real": None}):
            with self.assertRaises(ImportError):
                server.make_engine(tempfile.mkdtemp(), EventBus())

    def test_mock_engine_only_when_asked(self):
        import server
        from desk_engine.common import EventBus
        with mock.patch.dict(os.environ, {"DESK_ENGINE_MOCK": "1", "DESK_MOCK_STEP": "0.01"}):
            eng, _ = server.make_engine(tempfile.mkdtemp(), EventBus())
        self.assertEqual(eng.mode, "mock")
        eng.shutdown()

    def test_the_test_engine_lives_in_tests_only(self):
        """M8: the fake engine is a test fixture (engine/tests/fixtures/desk_mock), not product code."""
        import server
        from desk_engine.common import EventBus
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.assertFalse(os.path.exists(os.path.join(here, "desk_engine", "mock.py")))
        with mock.patch.dict(os.environ, {"DESK_ENGINE_MOCK": "1", "DESK_MOCK_STEP": "0.01"}):
            eng, _ = server.make_engine(tempfile.mkdtemp(), EventBus())
        self.assertEqual(type(eng).__module__, "desk_mock.engine")
        eng.shutdown()
        for f in os.listdir(os.path.join(here, "desk_engine")):
            if f.endswith(".py"):
                with open(os.path.join(here, "desk_engine", f), encoding="utf-8") as fh:
                    src = fh.read()
                self.assertNotIn("DESK_MOCK", src, f)
                self.assertNotIn("_mock_", src, f)

    def test_a_packaged_layout_cannot_start_the_test_engine(self):
        """The packaged app ships engine/ without tests/: DESK_ENGINE_MOCK=1 fails the start, nothing fake runs."""
        import shutil
        import subprocess
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        pkg = tempfile.mkdtemp()
        shutil.copy(os.path.join(here, "server.py"), pkg)
        shutil.copytree(os.path.join(here, "desk_engine"), os.path.join(pkg, "desk_engine"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        env = dict(os.environ, DESK_TOKEN="t" * 40, DESK_DATA_DIR=tempfile.mkdtemp(), DESK_ENGINE_MOCK="1")
        p = subprocess.run([sys.executable, os.path.join(pkg, "server.py")], env=env, capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL)
        first = p.stdout.strip().splitlines()[0]
        import json
        doc = json.loads(first)
        self.assertFalse(doc["ready"])
        self.assertIn("test engine is not part of this build", doc["error"])


class DefaultWatchOnlyWhenPresent(unittest.TestCase):
    def test_missing_default_folder_is_not_listed(self):
        from desk_engine import history as H
        env = {k: v for k, v in os.environ.items() if k != "DESK_HISTORY_WATCH"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(H, "DEFAULT_WATCH", ["/nonexistent/reelfold-demos", tempfile.gettempdir()]):
            got = H.History(tempfile.mkdtemp(), registry=None).default_watch()
        self.assertEqual(got, [tempfile.gettempdir()])


class ResumeAfterInboxAnswer(unittest.TestCase):
    """Answering a project's last open question in the Inbox continues its run (it only did in the week plan)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        open(os.path.join(self.d, "project.yaml"), "w").write("name: p\nrecipe: talkinghead\n")

    def runner(self, entries, items):
        class Cli:
            def json(self_, args, timeout=None):
                return dict(entries=entries) if args[0] == "inbox" else dict(items=items)

        class R:
            python, env = "py", {}

            def sibling(self_, mod):
                return Cli()
        return R()

    def resume(self, entries, items):
        from desk_engine import pilot
        calls = []
        r = pilot.resume_after_answer(self.runner(entries, items), self.d, spawner=lambda *a, **k: calls.append(k["args"]) or {})
        return r, calls

    def test_last_answer_resumes_the_run(self):
        _, calls = self.resume([], [dict(id="a", state="done"), dict(id="b", state="waiting", waiting=["publish"])])
        self.assertEqual(calls, [["py", "-m", "vstudio.project", "resume", "--dir", self.d, "--json-events"]])

    def test_nothing_runs_while_she_still_has_a_question(self):
        _, calls = self.resume([dict(project=self.d, id="publish", item="b")], [dict(id="b", state="waiting")])
        self.assertEqual(calls, [])

    def test_nothing_runs_when_finished_or_already_running(self):
        self.assertEqual(self.resume([], [dict(id="a", state="done"), dict(id="b", state="failed")])[1], [])
        self.assertEqual(self.resume([], [dict(id="a", state="running"), dict(id="b", state="planned")])[1], [])

    def test_only_projects(self):
        from desk_engine import pilot
        self.assertIsNone(pilot.resume_after_answer(self.runner([], [dict(state="planned")]), tempfile.mkdtemp()))

    def test_the_continuing_run_counts_as_background_work(self):
        # the desk restarts the sidecar after a download only when idle: an answered project being continued (its run
        # not started yet) counts, from the answer until resume_after_answer is done (/api/health background)
        import threading
        from desk_engine import inbox as IB
        gate, seen = threading.Event(), []

        class Fake(IB.Inbox):
            def __init__(self):
                pass

            def _forget_engine(self):
                pass

            def _resume(self, dirs):
                seen.append(IB.background())
                gate.wait(5)

        before = IB.background()
        Fake().resume(["/x"])
        self.assertEqual(IB.background(), before + 1)             # counted before the thread runs
        gate.set()
        for _ in range(100):
            if IB.background() == before:
                break
            threading.Event().wait(0.02)
        self.assertEqual((seen, IB.background()), ([before + 1], before))


if __name__ == "__main__":
    unittest.main()


class InboxPollIsCheap(unittest.TestCase):
    """BB-19: every /api/inbox poll started a `vstudio.project inbox` CLI (1.5-4.5 s of CPU while idle)."""

    class Hist:
        def list(self, archived=False):
            return dict(items=[])

        def allow_media(self, paths):
            pass

    class Runner:
        def __init__(self):
            self.calls = []

        def sibling(self, mod):
            runner = self

            class S:
                def json(self, args, timeout=None, **kw):
                    runner.calls.append((mod, args))
                    return {}

                def text(self, args, timeout=None, **kw):
                    runner.calls.append((mod, args))
                    return ""
            return S()

    def test_pilot_exit_invalidates_a_pending_publish_snapshot(self):
        from desk_engine import inbox as IB
        from vstudio.project import inbox as PI
        ib = IB.Inbox(tempfile.mkdtemp(), self.Hist(), self.Runner(), "real")
        row = dict(kind="project", id="new", pilot={"started": 1}, live=dict(state="running"))
        with mock.patch.object(PI, "inbox", side_effect=[dict(entries=[dict(kind="publish")]), dict(entries=[])]) as read:
            self.assertTrue(ib._engine_inbox([row])["entries"])
            row["live"]["heartbeat"] = 2
            self.assertTrue(ib._engine_inbox([row])["entries"])
            row.pop("pilot")
            row["live"]["state"] = "done"
            self.assertEqual(ib._engine_inbox([row])["entries"], [])
            self.assertEqual(read.call_count, 2)

    def test_engine_inbox_is_read_in_process_and_cached(self):
        from desk_engine import inbox as IB
        from vstudio.project import inbox as PI
        runner = self.Runner()
        ib = IB.Inbox(tempfile.mkdtemp(), self.Hist(), runner, "real")
        reads = []

        def fake_inbox(projects=None):
            reads.append(1)
            return dict(entries=[], groups=[], counts={}, total=0, errors=[])
        with mock.patch.object(PI, "inbox", side_effect=fake_inbox):
            self.assertTrue(ib.real())
            for _ in range(5):
                ib.list()
            self.assertEqual(len(reads), 1)
            ib.undo(["0" * 16])                       # an answer / undo reads it again
            ib.list()
            self.assertEqual(len(reads), 2)
        self.assertEqual(runner.calls, [], "no CLI is started to list or probe the inbox")


class EditorOpenWithoutCli(unittest.TestCase):
    """BB-18: opening a clip started `output list` + `output show` CLIs (6-8 s cold); now read in process."""

    def test_list_and_show_are_read_in_process(self):
        from vstudio.project import outputs as O
        o = OU.Outputs(tempfile.mkdtemp(), history=None)
        with mock.patch.object(o, "_cli", side_effect=AssertionError("no CLI")), \
                mock.patch.object(O, "list_outputs", return_value=dict(outputs=[dict(id="final/a.mp4", file="/x/a.mp4")])), \
                mock.patch.object(O, "show", return_value=dict(output=dict(id="final/a.mp4"), state={})):
            self.assertEqual(o._read("list", "/x")["outputs"][0]["id"], "final/a.mp4")
            self.assertEqual(o._read("show", "/x", "final/a.mp4")["output"]["id"], "final/a.mp4")

    def test_a_refusal_is_the_same_engine_message(self):
        from vstudio.project import outputs as O
        o = OU.Outputs(tempfile.mkdtemp(), history=None)
        with mock.patch.object(O, "show", side_effect=O.OutputError("no-output", "no output x", "没有 x", id="x")):
            with self.assertRaises(OU.EngineMessage) as cm:
                o._read("show", "/x", "x")
        self.assertEqual((cm.exception.doc["code"], cm.exception.doc["params"]), ("no-output", {"id": "x"}))


class LaunchVideoInbox(unittest.TestCase):
    """Found while capturing the launch video: an engine filler question read as a bare "So" checkbox with its
    before / after words dropped, and a project waiting at a checkpoint was listed twice."""

    def test_an_engine_cut_reads_as_a_cut_with_its_sentence(self):
        from desk_engine import inbox_labels as L
        o = L.engine_option(dict(id=3, kind="filler", text="So", t0=12.4, t1=12.7, before="thanks for all the posts.",
                                 after="today we look at RAG"), default=None)
        self.assertEqual((o["label"]["code"], o["label"]["params"]["word"]), ("inbox.opt.cutWord", "So"))
        self.assertEqual(o["quote"], "…thanks for all the posts ⟨So⟩ today we look at RAG…")
        self.assertEqual((o["id"], o["secs"], o["kind"]), ("3", -0.3, "filler"))
        zh = L.engine_option(dict(id=1, text="那个", t0=1.0, t1=1.4, before="我们今天", after="讲一下"))
        self.assertEqual(zh["quote"], "…我们今天⟨那个⟩讲一下…")
        plain = L.engine_option(dict(id="a", labels=dict(en="Hook A", zh="开头 A")))
        self.assertEqual(plain["label"]["code"], "inbox.opt.engine")             # labelled options are unchanged

    def test_a_waiting_run_is_listed_once(self):
        from desk_engine import inbox as IB
        from vstudio.project import inbox as PI
        d = tempfile.mkdtemp()

        class Hist:
            def list(self, archived=False):
                return dict(items=[dict(id="p1", dir=d, name="P", kind="project", live=dict(
                    needs_you=True, heartbeat=1.0, message="checkpoint: filler"))])

            def allow_media(self, paths):
                pass
        ib = IB.Inbox(tempfile.mkdtemp(), Hist(), InboxPollIsCheap.Runner(), "real")
        entry = dict(project=d, id="filler", item="01", kind="filler-confirm", options=[
            dict(id=1, text="So", t0=1, t1=1.2, before="a", after="b")])
        with mock.patch.object(PI, "inbox", return_value=dict(entries=[entry])):
            items = ib.list()["items"]
        self.assertEqual([i["source"] for i in items], ["engine"])
        self.assertEqual(items[0]["options"][0]["label"]["code"], "inbox.opt.cutWord")


class ClipTargets(unittest.TestCase):
    """A goal video's English cut is for YouTube, its Chinese cut for 小红书 / B站: the clip page's schedule offers the
    project's own platforms (``targets``), never every account she has."""

    def test_targets_are_the_project_s_platforms(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "project.yaml"), "w", encoding="utf-8") as f:
            f.write("params:\n  platforms: [xiaohongshu:vertical, bilibili]\nitems:\n- id: a-zh\n  params: {}\n"
                    "- id: b\n  params: {platforms: [youtube-shorts]}\n")
        self.assertEqual(OU._targets(d, "a-zh"), ["xiaohongshu", "bilibili"])
        self.assertEqual(OU._targets(d, "b/final"), ["youtube-shorts"])
        self.assertEqual(OU._targets(tempfile.mkdtemp(), "x"), [])


class AutopilotStepsAreNotHers(unittest.TestCase):
    """Her goal on autopilot: a project parked at its layout check while its run still renders showed "Take a look"
    in Needs you (an empty page, nothing to look at) - the run answers that check itself when it ends."""

    def test_a_checkpoint_of_a_running_autopilot_project_is_not_an_item(self):
        from desk_engine import inbox as IB
        from desk_engine import pilot
        from vstudio.project import inbox as PI
        d = tempfile.mkdtemp()
        auto = [True]

        class Hist:
            def list(self, archived=False):
                return dict(items=[dict(id="p1", dir=d, name="P", kind="project", autopilot=auto[0])])

            def allow_media(self, paths):
                pass
        ib = IB.Inbox(tempfile.mkdtemp(), Hist(), InboxPollIsCheap.Runner(), "real")
        entry = dict(project=d, id="layout", item="01", kind="review", options=[])
        with mock.patch.object(PI, "inbox", return_value=dict(entries=[entry])):
            with mock.patch.object(pilot, "running", return_value=dict(started=1.0)):
                self.assertEqual(ib.list()["items"], [])
                ib._forget_engine()
                auto[0] = False                                    # ask me first: hers at once
                self.assertEqual([i["kind"] for i in ib.list()["items"]], ["review"])
            ib._forget_engine()
            auto[0] = True
            with mock.patch.object(pilot, "running", return_value=None):   # the run ended and left it to her
                self.assertEqual([i["kind"] for i in ib.list()["items"]], ["review"])


class EnglishTranscriptWords(unittest.TestCase):
    """Recording the desk on an English take: a cut's words, a pop word and a quoted phrase read "posts.Hi" or
    were not found, the desk's joiner only spaced two letters / digits."""
    W = [dict(w=x, t=i * 0.5, te=i * 0.5 + 0.4) for i, x in enumerate(
        ["Thanks", "for", "the", "posts.", "Hi", "everyone.", "So", "basically,", "the", "idea"])]

    def test_said_words_keep_their_spaces(self):
        self.assertEqual(OD._join(self.W[3:9]), "posts. Hi everyone. So basically, the")
        self.assertEqual(OD._join([dict(w="我们"), dict(w="讲"), dict(w="RAG"), dict(w="。")]), "我们讲RAG。")
        cut = OD.word_cut(self.W, dict(words=[3, 5]))
        self.assertEqual(cut["said"], "posts. Hi everyone.")

    def test_pop_word_and_quoted_phrase(self):
        r = OD.propose(dict(words=self.W, duration=5.0), "pop", dict(range=[1.5, 2.9]))
        self.assertEqual(r["proposals"][0]["op"]["params"]["text"], "posts. Hi")
        self.assertEqual(OD._find_word(self.W, "So basically"), (3.0, 3.9))
        zh = [dict(w=x, t=i * 0.5, te=i * 0.5 + 0.4) for i, x in enumerate(["我们", "今天", "讲一下", "检索增强生成", "的", "原理"])]
        r = OD.propose(dict(words=zh, duration=3.0), "弹", dict(range=[0.0, 2.9]))
        self.assertEqual(r["proposals"][0]["op"]["params"]["text"], "我们今天讲一下")


class RealAppRecording(unittest.TestCase):
    """Found while recording the real app with the real engine: a run's stale "needs you" status listed a second
    "A decision is waiting" item, and two answers in a row started two runs (the second one "busy")."""

    def test_a_project_s_stale_needs_you_is_not_an_item(self):
        from desk_engine import inbox as IB
        from vstudio.project import inbox as PI
        d = tempfile.mkdtemp()

        class Hist:
            def list(self, archived=False):
                return dict(items=[dict(id="p1", dir=d, name="P", kind="project", live=dict(
                    needs_you=True, heartbeat=1.0, message="checkpoint: filler"))])

            def allow_media(self, paths):
                pass
        ib = IB.Inbox(tempfile.mkdtemp(), Hist(), InboxPollIsCheap.Runner(), "real")
        with mock.patch.object(PI, "inbox", return_value=dict(entries=[])):    # every question answered
            self.assertEqual(ib.list()["items"], [])
        ib._forget_engine()
        with mock.patch.object(PI, "inbox", side_effect=RuntimeError("engine down")):
            self.assertEqual([i["source"] for i in ib.list()["items"]], ["live"])   # no engine: the status says so

    def test_two_answers_in_a_row_start_one_run(self):
        import threading
        from desk_engine import pilot
        d = tempfile.mkdtemp()
        open(os.path.join(d, "project.yaml"), "w").write("name: p\n")

        class Cli:
            def json(self_, args, timeout=None):
                return dict(entries=[]) if args[0] == "inbox" else dict(items=[dict(id="a", state="planned")])

        class R:
            python, env = "py", {}

            def sibling(self_, mod):
                return Cli()
        calls = []

        def spawner(*a, **k):
            time.sleep(0.2)
            calls.append(k["args"])
            rec = dict(pid=os.getpid(), started=time.time(), exit=None)
            with open(os.path.join(d, pilot.REC), "w") as f:
                json.dump(rec, f)
            return rec
        ts = [threading.Thread(target=pilot.resume_after_answer, args=(R(), d), kwargs=dict(spawner=spawner))
              for _ in range(2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(len(calls), 1)
