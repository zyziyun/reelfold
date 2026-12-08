"""Keep subprocess creation safe in the engine's multi-threaded runs.

The batch runner runs stages on a thread pool, and stages both use numpy and start ffmpeg / Python children. CPython
starts a child with ``fork()`` (``_posixsubprocess``), which runs every ``pthread_atfork`` handler in the forking
thread. OpenBLAS registers one (``blas_thread_shutdown_``) that joins its worker threads; when another thread is in a
BLAS call at that moment the join never returns, the forking thread keeps the GIL, and the whole run freezes with 0%
CPU (dogfood 2026-12-08: a vlog sat at "Cut 15%" for 31 minutes). With one BLAS thread OpenBLAS starts no worker
threads, so its fork handler has nothing to join.

:func:`apply` sets ``OPENBLAS_NUM_THREADS`` (and its older alias ``GOTO_NUM_THREADS``) to 1 in ``os.environ``. It runs
when ``vstudio`` is imported, before numpy loads in the engine process, and every child inherits it. The desk app sets
the same variables for the engine sidecar (``engineProcessEnv``). ``VSTUDIO_BLAS_THREADS=<n>`` opts back into n BLAS
threads for a single-threaded script that wants them.

Accelerate (vecLib), the BLAS of NumPy 2 wheels on macOS 14+, registers no fork handler and is left alone. OpenMP is
left alone too: torch / onnxruntime stages need their threads, and the observed hang was OpenBLAS's handler.

Python's own ``multiprocessing`` must never ``fork`` such a process either: :func:`mp_context` is the ``spawn``
context (the macOS default; Linux still forks by default before Python 3.14).
"""
import os

BLAS_VARS = ("OPENBLAS_NUM_THREADS", "GOTO_NUM_THREADS")


def blas_threads(env=None):
    """The BLAS thread count the engine runs with: ``VSTUDIO_BLAS_THREADS`` when it is a positive number, else 1."""
    env = os.environ if env is None else env
    v = str(env.get("VSTUDIO_BLAS_THREADS") or "").strip()
    return v if v.isdigit() and int(v) > 0 else "1"


def apply(env=None):
    """Set the fork-safe BLAS thread count in ``env`` (default ``os.environ``). -> the variables set."""
    env = os.environ if env is None else env
    n = blas_threads(env)
    for k in BLAS_VARS:
        env[k] = n
    return {k: n for k in BLAS_VARS}


def mp_context():
    """The ``multiprocessing`` context for worker pools: ``spawn``, never ``fork`` of a threaded process."""
    import multiprocessing
    return multiprocessing.get_context("spawn")
