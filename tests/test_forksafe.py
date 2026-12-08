"""vstudio.forksafe: a threaded engine run never deadlocks in OpenBLAS's fork handler (dogfood 2026-12-08 F3)."""
import os
import subprocess
import sys
import textwrap

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")

# the hang's pattern: stage threads multiply matrices while other stage threads start subprocesses (fork)
PATTERN = textwrap.dedent("""
    import sys, threading, subprocess, time
    {prelude}
    import numpy as np
    a = np.random.rand(256, 256)
    stop = time.time() + {seconds}
    n = dict(mm=0, sp=0)
    def mm():
        while time.time() < stop:
            a @ a
            n["mm"] += 1
    def sp():
        while time.time() < stop:
            subprocess.run([sys.executable, "-c", "pass"])
            n["sp"] += 1
    ts = [threading.Thread(target=f, daemon=True) for f in (mm, mm, mm, sp, sp, sp)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    print("ok", n["mm"], n["sp"], flush=True)
""")


def _env(**kw):
    env = {k: v for k, v in os.environ.items() if k not in ("OPENBLAS_NUM_THREADS", "GOTO_NUM_THREADS",
                                                              "VSTUDIO_BLAS_THREADS")}
    env["PYTHONPATH"] = LIB + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env.update(kw)
    return env


def _py(code, env, timeout=60):
    return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=timeout)


def _openblas():
    try:
        import numpy as np
    except ImportError:
        return False
    try:
        cfg = np.show_config(mode="dicts")
        return "openblas" in str(cfg.get("Build Dependencies", {}).get("blas", {})).lower()
    except Exception:  # noqa: BLE001  (an old numpy without mode=)
        return "openblas" in str(getattr(np, "__config__", "")).lower()


def test_import_sets_one_blas_thread_before_numpy():
    r = _py("import vstudio, os; print(os.environ['OPENBLAS_NUM_THREADS'], os.environ['GOTO_NUM_THREADS'])",
            _env(OPENBLAS_NUM_THREADS="8"))
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["1", "1"]                # a shell's 8 would bring the deadlock back


def test_blas_threads_opt_in():
    from vstudio import forksafe
    assert forksafe.blas_threads({"VSTUDIO_BLAS_THREADS": "4"}) == "4"
    assert forksafe.blas_threads({"VSTUDIO_BLAS_THREADS": "0"}) == "1"
    assert forksafe.blas_threads({"VSTUDIO_BLAS_THREADS": "many"}) == "1"
    env = {}
    assert forksafe.apply(env) == {"OPENBLAS_NUM_THREADS": "1", "GOTO_NUM_THREADS": "1"}
    assert env["OPENBLAS_NUM_THREADS"] == "1"


def test_children_inherit_the_setting():
    r = _py("import vstudio, subprocess, sys; print(subprocess.run([sys.executable, '-c', "
            "'import os; print(os.environ.get(\"OPENBLAS_NUM_THREADS\"))'], capture_output=True, text=True).stdout)",
            _env(OPENBLAS_NUM_THREADS="6"))
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "1"


def test_worker_pools_spawn_never_fork():
    from vstudio import forksafe
    assert forksafe.mp_context().get_start_method() == "spawn"
    # every multiprocessing pool in the engine and the workflows goes through it
    for rel in ("lib/vstudio/cinefx.py", "workflows/talkinghead/scripts/vertical/retouch_video.py"):
        src = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        assert "mp_context().Pool(" in src and "from multiprocessing import Pool" not in src, rel
    for base in ("lib", "workflows", "apps/desk/engine/desk_engine"):
        for d, _dirs, files in os.walk(os.path.join(ROOT, base)):
            for f in files:
                if not f.endswith(".py"):
                    continue
                src = open(os.path.join(d, f), encoding="utf-8", errors="replace").read()
                rel = os.path.relpath(os.path.join(d, f), ROOT)
                assert "os.fork(" not in src, rel
                assert "ProcessPoolExecutor(" not in src or "mp_context" in src, rel


@pytest.mark.skipif(not _openblas(), reason="numpy here does not use OpenBLAS (Accelerate has no fork handler)")
def test_threaded_matmul_and_subprocess_finish_with_vstudio_loaded():
    """The engine's pattern, with vstudio imported first (as `python -m vstudio.project run` does): it must finish.
    Without the fix the same script hangs within seconds on an OpenBLAS numpy (see the opt-in control below)."""
    r = _py(PATTERN.format(prelude="import vstudio", seconds=4), _env(), timeout=90)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("ok")


@pytest.mark.skipif(not (_openblas() and os.environ.get("VSTUDIO_TEST_DEADLOCK_CONTROL")),
                    reason="control run: hangs on purpose; set VSTUDIO_TEST_DEADLOCK_CONTROL=1")
def test_control_without_the_fix_deadlocks():
    with pytest.raises(subprocess.TimeoutExpired):
        _py(PATTERN.format(prelude="", seconds=4), _env(OPENBLAS_NUM_THREADS="4"), timeout=45)
