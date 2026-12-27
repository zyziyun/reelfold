"""Dogfood 2026-12-08 F3: a run that hangs is found and can be ended.

* the watchdog marks a frozen run (dead heartbeat, live process) or one without progress for longer than its step may
  take as failed with code ``stalled`` (the row shows Stuck with Try again / Report, never a frozen time left)
* Stop ends the run even when it ignores SIGINT / SIGTERM (a native deadlock never runs Python's handler): SIGINT,
  then SIGTERM, then SIGKILL to its whole process group
* a run whose process died without a word is failed, never "running"; a stopped one is stopped
* Try again on a stuck run ends the old process first and really starts the new one
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import _isolate  # noqa: E402,F401

from desk_engine import pilot as PI  # noqa: E402
from desk_engine import proc as PR  # noqa: E402
from desk_engine import watchdog as WD  # noqa: E402
from desk_engine.common import Registry, read_json, write_json  # noqa: E402
from desk_engine.history import History  # noqa: E402

PY = sys.executable
# a run that cannot be interrupted: SIGINT and SIGTERM ignored, a grandchild in its group (like ffmpeg)
WEDGED = textwrap.dedent("""
    import signal, subprocess, sys, time
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    print("grandchild", g.pid, flush=True)
    time.sleep(600)
""")


def project(root, name="p1"):
    d = os.path.join(root, name)
    os.makedirs(os.path.join(d, "state"))
    with open(os.path.join(d, "project.yaml"), "w") as f:
        f.write(f"name: {name}\nrecipe: vlog\n")
    return d


def status(d, **kw):
    os.makedirs(os.path.join(d, ".vstudio"), exist_ok=True)
    rec = dict(status="running", heartbeat=time.time(), pid=os.getpid(), host=socket.gethostname(), started=time.time())
    rec.update(kw)
    with open(os.path.join(d, ".vstudio", "status.json"), "w") as f:
        json.dump(rec, f)


def touch(path, at):
    with open(path, "a"):
        pass
    os.utime(path, (at, at))


def wait_for(cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


def alive(pid):
    if os.name == "nt":        # os.kill(pid, 0) would END the process on Windows
        return PR.pid_alive(pid)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:                       # a zombie (exited, not yet reaped by its new parent) is gone for our purpose
        out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        return bool(out) and not out.startswith("Z")
    except OSError:
        return True


def kill_group(pid):
    """SIGKILL the run and what it started: its process group on POSIX, ``taskkill /T /F`` on Windows."""
    if hasattr(os, "killpg"):
        try:
            os.killpg(pid, 9)
        except OSError:
            pass
    else:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)


class WatchdogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.d = project(self.tmp)
        self.t0 = time.time() - 3 * 3600
        self.rec = dict(pid=os.getpid(), started=self.t0, exit=None)

    def test_dead_heartbeat_of_a_live_run_is_frozen(self):
        now = time.time()
        status(self.d, heartbeat=now - WD.FROZEN_S - 30, stage="s001:cut", started=self.t0)
        touch(os.path.join(self.d, PI.LOG), now - 60)       # even a recent log line: the interpreter itself is wedged
        s = WD.stall(self.d, self.rec, now=now)
        self.assertEqual((s["kind"], s["stage"]), ("frozen", "s001:cut"))
        self.assertGreaterEqual(s["minutes"], 8)

    def test_fresh_heartbeat_and_recent_log_is_fine(self):
        now = time.time()
        status(self.d, heartbeat=now - 10, stage="s001:cut", started=self.t0)
        touch(os.path.join(self.d, PI.LOG), now - 120)
        self.assertIsNone(WD.stall(self.d, self.rec, now=now))

    def test_no_progress_limit_follows_the_step(self):
        now = time.time()
        touch(os.path.join(self.d, PI.LOG), now - 40 * 60)
        status(self.d, heartbeat=now - 5, stage="s001:cut", started=self.t0)
        self.assertEqual(WD.stall(self.d, self.rec, now=now)["kind"], "no-progress")   # cut: 30 min
        status(self.d, heartbeat=now - 5, stage="s001:render", started=self.t0)
        self.assertIsNone(WD.stall(self.d, self.rec, now=now))                         # render: 120 min
        status(self.d, heartbeat=now - 5, stage="s001:cut, s002:export", started=self.t0)
        self.assertIsNone(WD.stall(self.d, self.rec, now=now))                         # the slowest running step
        touch(os.path.join(self.d, PI.LOG), now - 125 * 60)
        self.assertEqual(WD.stall(self.d, self.rec, now=now)["kind"], "no-progress")
        status(self.d, heartbeat=now - 5, stage="s001:asr", started=self.t0)
        touch(os.path.join(self.d, PI.LOG), now - 45 * 60)
        self.assertIsNone(WD.stall(self.d, self.rec, now=now))                         # transcribe: 60 min

    def test_the_model_turns_count_as_progress(self):
        now = time.time()
        touch(os.path.join(self.d, PI.LOG), now - 50 * 60)
        touch(os.path.join(self.d, "desk-agent.jsonl"), now - 30)
        self.assertIsNone(WD.stall(self.d, self.rec, now=now))

    def test_a_run_parked_at_a_question_is_quiet_on_purpose(self):
        now = time.time()
        touch(os.path.join(self.d, PI.LOG), now - 5 * 3600)
        status(self.d, status="waiting", heartbeat=now - 5 * 3600)
        self.assertIsNone(WD.stall(self.d, self.rec, now=now))

    def test_scale(self):
        with mock.patch.dict(os.environ, {"DESK_STALL_SCALE": "0.001"}):
            self.assertAlmostEqual(WD.stage_limit("s001:cut"), 1.8)
        with mock.patch.dict(os.environ, {"DESK_STALL_SCALE": "nope"}):
            self.assertEqual(WD.stage_limit("x:render"), 120 * 60)


class StuckRowTest(unittest.TestCase):
    """The row of a stuck run: failed with code stalled (Try again / Report), never In progress with a frozen ETA."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.d = project(self.tmp)
        data = os.path.join(self.tmp, "desk")
        self.hist = History(data, Registry(data))
        self.hist.set_watch([self.tmp])

    def test_stuck_run_is_a_failure_with_its_step(self):
        now = time.time()
        write_json(os.path.join(self.d, PI.REC), dict(pid=os.getpid(), started=now - 3600, offset=0, exit=None))
        status(self.d, heartbeat=now - 31 * 60, stage="s001:cut", started=now - 3600, eta=600, progress=0.15)
        f = PI.failure(self.d)
        self.assertEqual((f["code"], f["stage"], f["params"]["kind"]), ("stalled", "s001:cut", "frozen"))
        row = next(r for r in self.hist.list()["items"] if r["dir"] == self.d)
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["failure"]["code"], "stalled")
        self.assertNotIn("pilot", row)                     # not "running"
        self.assertNotEqual((row.get("live") or {}).get("state"), "running")

    def test_a_stopped_run_is_not_reported_stuck(self):
        now = time.time()
        write_json(os.path.join(self.d, PI.REC), dict(pid=os.getpid(), started=now - 3600, offset=0, exit=None,
                                                      stopped=now - 60))
        status(self.d, heartbeat=now - 31 * 60, stage="s001:cut", started=now - 3600)
        self.assertIsNone(PI.failure(self.d))


class _Runs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.d = project(self.tmp)
        self.procs = []
        # a run queue of its own: runs of other test modules (and a 1-slot limit on a small CI runner) must not put
        # this test's run in line
        q = mock.patch.object(PI, "QUEUE", PI.RunQueue())
        q.start()
        self.addCleanup(q.stop)

    def tearDown(self):
        for pid in self.procs:                             # only what this test started
            if pid:
                kill_group(pid)

    def start(self, code):
        rec = PI._start(PY, dict(os.environ), self.d, args=[PY, "-c", code])
        self.procs.append(rec["pid"])
        return rec


class StopTest(_Runs):
    def grandchild(self):
        def pid():
            with open(os.path.join(self.d, PI.LOG), encoding="utf-8", errors="replace") as f:
                for ln in f:
                    if ln.startswith("grandchild "):
                        return int(ln.split()[1])
            return None
        self.assertTrue(wait_for(lambda: pid() is not None))
        return pid()

    def test_stop_ends_a_run_that_ignores_sigint_and_sigterm(self):
        rec = self.start(WEDGED)
        g = self.grandchild()
        with mock.patch.object(PI, "STOP_GRACE_S", 0.5), mock.patch.object(PI, "TERM_GRACE_S", 0.5):
            r = PI.stop(self.d)
            self.assertEqual(r["stopped"], "running")
            self.assertTrue(wait_for(lambda: not alive(rec["pid"]), 10), "Stop did not end the run")
        self.assertTrue(wait_for(lambda: not alive(g), 10), "its ffmpeg-like child kept running")
        self.assertTrue(wait_for(lambda: (read_json(os.path.join(self.d, PI.REC), {}) or {}).get("exit") is not None))
        cur = read_json(os.path.join(self.d, PI.REC), {})
        self.assertTrue(cur["stopped"])
        self.assertEqual(cur["stopped_by"], "you")
        self.assertIsNone(PI.running(self.d))
        self.assertIsNone(PI.failure(self.d))              # stopped by her: Try again, not a failure
        self.assertTrue(PI.stopped(self.d))

    def test_a_run_killed_without_a_word_is_failed(self):
        rec = self.start("import time; print('working', flush=True); time.sleep(600)")
        self.assertTrue(wait_for(lambda: os.path.getsize(os.path.join(self.d, PI.LOG)) > 0))
        kill_group(rec["pid"])                             # a crash / kill -9 / the OS ending it
        self.assertTrue(wait_for(lambda: PI.running(self.d) is None))
        f = PI.failure(self.d)
        self.assertIsNotNone(f)
        self.assertEqual(f["state"], "failed")

    def test_a_run_gone_while_the_desk_was_closed_is_failed(self):
        p = subprocess.Popen([PY, "-c", "print('working', flush=True)"], stdout=open(os.path.join(self.d, PI.LOG), "a"))
        p.wait()                                           # no record of its exit: the desk was not there to see it
        write_json(os.path.join(self.d, PI.REC), dict(pid=p.pid, started=time.time() - 60, offset=0, exit=None))
        status(self.d, pid=p.pid, heartbeat=time.time() - 60)
        f = PI.failure(self.d)
        self.assertEqual(f["state"], "failed")
        self.assertIsNone(PI.running(self.d))

    def test_a_frozen_run_is_ended_and_stays_stuck(self):
        """A wedged interpreter never comes back: the desk ends it (its run slot frees up for the next project) and the
        row keeps saying Stuck, not a crash."""
        done = []
        rec = PI._start(PY, dict(os.environ), self.d, args=[PY, "-c", WEDGED], done=lambda: done.append(1))
        self.procs.append(rec["pid"])
        status(self.d, pid=rec["pid"], heartbeat=rec["started"], stage="s001:cut", started=rec["started"])
        time.sleep(1.2)
        with mock.patch.object(WD, "FROZEN_S", 1):
            self.assertEqual(PI.failure(self.d)["code"], "stalled")
        self.assertTrue(wait_for(lambda: not alive(rec["pid"]), 15), "the frozen run was left running")
        self.assertTrue(wait_for(lambda: done == [1]), "its run slot was not freed")
        f = PI.failure(self.d)
        self.assertEqual((f["code"], f["params"]["kind"], f["stage"]), ("stalled", "frozen", "s001:cut"))
        self.assertIsNone(PI.running(self.d))

    def test_try_again_on_a_stuck_run_ends_it_and_starts_the_new_one(self):
        # Use the real queue lifecycle: the watchdog may finish before Try again. Adding an active slot after
        # failure() would resurrect that finished run's slot and make spawn() return an already-running placeholder.
        old = PI.spawn(PY, dict(os.environ), self.d, args=[PY, "-c", "import time; time.sleep(600)"])
        self.procs.append(old["pid"])
        self.assertIsNotNone(old["pid"])
        status(self.d, pid=old["pid"], heartbeat=old["started"], stage="s001:cut", started=old["started"])
        time.sleep(1.2)                                    # its heartbeat is now older than FROZEN_S (1 s here)
        with mock.patch.object(WD, "FROZEN_S", 1):
            self.assertEqual(PI.failure(self.d)["code"], "stalled")
            new = PI.spawn(PY, dict(os.environ), self.d, args=[PY, "-c", "import time; time.sleep(600)"])
        self.procs.append(new["pid"])
        self.assertFalse(alive(old["pid"]))
        self.assertNotEqual(new["pid"], old["pid"])
        self.assertTrue(alive(new["pid"]))
        self.assertEqual(read_json(os.path.join(self.d, PI.REC), {})["pid"], new["pid"])

    def test_retry_after_exit_record_waits_for_queue_release(self):
        # The child has exited and the record is final, but its waiter still owns the slot.
        entered, release = threading.Event(), threading.Event()
        real_done = PI.QUEUE.done

        def slow_done(rd):
            entered.set()
            release.wait(5)
            real_done(rd)

        with mock.patch.object(PI.QUEUE, "done", side_effect=slow_done):
            old = PI.spawn(PY, dict(os.environ), self.d, args=[PY, "-c", "pass"])
            self.assertTrue(entered.wait(5))
            self.assertIsNotNone(read_json(os.path.join(self.d, PI.REC), {})["exit"])
            waiter = PI._WAITERS[os.path.realpath(self.d)]
            join = waiter.join

            def finish(timeout):
                release.set()
                join(timeout)

            try:
                with mock.patch.object(waiter, "join", side_effect=finish):
                    new = PI.spawn(PY, dict(os.environ), self.d, args=[PY, "-c", "import time; time.sleep(600)"])
                self.procs.append(new["pid"])
                self.assertIsNotNone(new["pid"])
                self.assertNotEqual(old["pid"], new["pid"])
                self.assertTrue(alive(new["pid"]))
            finally:
                release.set()
                join(5)

    def test_old_cleanup_does_not_release_the_restarted_runs_slot(self):
        old = PI.spawn(PY, dict(os.environ), self.d, args=[PY, "-c", "import time; time.sleep(600)"])
        self.procs.append(old["pid"])
        rd = os.path.realpath(self.d)
        old_waiter = PI._WAITERS[rd]
        new = {}

        def restart_after_reaping():
            old_waiter.join(10)
            self.assertFalse(old_waiter.is_alive())
            if not new:
                new.update(PI.spawn(PY, dict(os.environ), self.d,
                                    args=[PY, "-c", "import time; time.sleep(600)"]))
                self.procs.append(new["pid"])
            return False

        # A retry starts after the old waiter's done() frees its slot, before the watchdog's end_run returns.
        waiter = mock.Mock()
        waiter.is_alive.side_effect = restart_after_reaping
        with mock.patch.dict(PI._WAITERS, {rd: waiter}):
            self.assertTrue(PI.end_run(self.d))
            self.assertFalse(alive(old["pid"]))
            self.assertTrue(alive(new["pid"]))
            self.assertEqual(read_json(os.path.join(self.d, PI.REC), {})["pid"], new["pid"])
            self.assertIn(rd, PI.QUEUE.active)

    def test_delayed_watchdog_does_not_end_the_restarted_run(self):
        old = PI.spawn(PY, dict(os.environ), self.d, args=[PY, "-c", "import time; time.sleep(600)"])
        self.procs.append(old["pid"])
        status(self.d, pid=old["pid"], heartbeat=old["started"], stage="s001:cut", started=old["started"])
        time.sleep(1.2)
        threads = []
        thread = PI.threading.Thread

        def deferred_watchdog(*args, **kwargs):
            if kwargs.get("name") == "desk-end-stuck":
                threads.append(kwargs)
                return mock.Mock()
            return thread(*args, **kwargs)

        with mock.patch.object(PI.threading, "Thread", side_effect=deferred_watchdog), \
                mock.patch.object(WD, "FROZEN_S", 1):
            self.assertEqual(PI.failure(self.d)["code"], "stalled")
            new = PI.spawn(PY, dict(os.environ), self.d, args=[PY, "-c", "import time; time.sleep(600)"])
            self.procs.append(new["pid"])
        self.assertEqual(len(threads), 1)
        delayed = threads[0]
        delayed["target"](*delayed.get("args", ()), **delayed.get("kwargs", {}))
        self.assertFalse(alive(old["pid"]))
        self.assertTrue(alive(new["pid"]))
        self.assertEqual(read_json(os.path.join(self.d, PI.REC), {})["pid"], new["pid"])
        self.assertIn(os.path.realpath(self.d), PI.QUEUE.active)


def _openblas():
    try:
        import numpy as np
        return "openblas" in str(np.show_config(mode="dicts").get("Build Dependencies", {}).get("blas", {})).lower()
    except Exception:  # noqa: BLE001
        return False


HANG = textwrap.dedent("""
    import sys, threading, subprocess, time
    import numpy as np
    a = np.random.rand(256, 256)
    def mm():
        while True:
            a @ a
    def sp():
        while True:
            subprocess.run(["/usr/bin/true"])
    for f in (mm, mm, mm, sp, sp, sp):
        threading.Thread(target=f, daemon=True).start()
    while True:
        print("alive", flush=True)
        time.sleep(0.2)
""")


@unittest.skipUnless(_openblas() and os.environ.get("DESK_TEST_REAL_DEADLOCK"),
                     "real OpenBLAS fork deadlock: set DESK_TEST_REAL_DEADLOCK=1 on a numpy built with OpenBLAS")
class RealDeadlockTest(_Runs):
    """The dogfood hang itself, unfixed on purpose (4 BLAS threads): the watchdog sees it, Stop ends it."""

    def test_watchdog_and_stop_on_a_real_deadlock(self):
        env = dict(os.environ, OPENBLAS_NUM_THREADS="4")
        rec = PI._start(PY, env, self.d, args=[PY, "-c", HANG])
        self.procs.append(rec["pid"])
        log = os.path.join(self.d, PI.LOG)
        # deadlocked: the log stops growing while the process lives
        last, same_since = -1, time.time()
        end = time.time() + 60
        while time.time() < end:
            n = os.path.getsize(log)
            if n != last:
                last, same_since = n, time.time()
            elif time.time() - same_since > 3:
                break
            time.sleep(0.2)
        self.assertTrue(alive(rec["pid"]) and time.time() - same_since > 3, "did not deadlock this time")
        with mock.patch.dict(os.environ, {"DESK_STALL_SCALE": str(2.0 / WD.DEFAULT_LIMIT_S)}):
            f = PI.failure(self.d)
        self.assertEqual(f["code"], "stalled")
        with mock.patch.object(PI, "STOP_GRACE_S", 1.0), mock.patch.object(PI, "TERM_GRACE_S", 1.0):
            PI.stop(self.d)
            self.assertTrue(wait_for(lambda: not alive(rec["pid"]), 15))


if __name__ == "__main__":
    unittest.main()
