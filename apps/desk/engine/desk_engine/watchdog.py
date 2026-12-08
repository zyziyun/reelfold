"""Is a project's run still alive in more than name? (dogfood 2026-12-08 F3: a vlog sat at "Cut 15%" for 31 min, the
process alive at 0% CPU, the time left frozen, nothing said it was stuck.)

Two signs, read from what the run already writes (never by signalling it):

* frozen - the run's own status heartbeat (``<project>/.vstudio/status.json``, written every 20 s by a thread of the
  run process while its batch runs) is older than ``FROZEN_S`` while that same process is alive. The heartbeat thread
  only stops when the whole interpreter is wedged (a deadlock holding the GIL), so this is never a slow step.
* no progress - nothing new in the run's log (``desk-pilot.log``: stage starts / ends, its output) or in the model
  CLIs' live pane (``desk-agent.jsonl``) for longer than the current step may plausibly take: ``STAGE_LIMITS_S`` by the
  kind of stage (render / export are generous, transcribing less, everything else 30 min).

``DESK_STALL_SCALE`` (a positive float, default 1) scales every limit (tests, a slow machine).
:func:`stall` -> None, or {kind: "frozen" | "no-progress", stage, idle_s, minutes}.
"""
import os
import re
import socket
import time

from .common import read_json

FROZEN_S = 8 * 60
STAGE_LIMITS_S = (
    ("render", re.compile(r"compose|render|reframe|export|encode|master|retouch|music|mix|fx|effect|hf|frames?|"
                          r"cover|matte|voice|tts|aigc|scene", re.I), 120 * 60),
    ("transcribe", re.compile(r"asr|extract|transcri|whisper|align|diar|listen", re.I), 60 * 60),
)
DEFAULT_LIMIT_S = 30 * 60


def scale():
    try:
        v = float(os.environ.get("DESK_STALL_SCALE") or 1)
    except ValueError:
        return 1.0
    return v if v > 0 else 1.0


def stage_limit(stage):
    """Seconds the step may run without any new log line: the slowest of the stages running now (one per clip)."""
    best = DEFAULT_LIMIT_S
    for part in str(stage or "").split(","):
        name = part.strip().split(":")[-1]
        for _kind, rx, lim in STAGE_LIMITS_S:
            if name and rx.search(name):
                best = max(best, lim)
                break
    return best * scale()


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def stall(d, rec, now=None, log_name="desk-pilot.log", agent_name="desk-agent.jsonl"):
    """The run recorded in ``rec`` (pilot.REC: {pid, started, ...}) of project ``d``, alive per the caller, is stuck ->
    the stall document above, else None."""
    now = now or time.time()
    pid = rec.get("pid")
    started = float(rec.get("started") or 0)
    live = read_json(os.path.join(d, ".vstudio", "status.json"), None)
    live = live if isinstance(live, dict) else {}
    stage = live.get("stage") if live.get("status") == "running" else None
    try:
        hb = float(live.get("heartbeat") or 0)
    except (TypeError, ValueError):
        hb = 0.0
    if live.get("status") == "running" and live.get("pid") == pid and live.get("host") in (None, socket.gethostname()) \
            and hb >= started - 1 and now - hb > FROZEN_S * scale():
        return dict(kind="frozen", stage=stage, idle_s=round(now - hb), minutes=max(1, round((now - hb) / 60)))
    if live.get("status") == "waiting" and live.get("pid") == pid:
        return None                                   # parked at a question: quiet on purpose
    last = max(started, _mtime(os.path.join(d, log_name)), _mtime(os.path.join(d, agent_name)))
    idle = now - last if last else 0
    if last and idle > stage_limit(stage):
        return dict(kind="no-progress", stage=stage, idle_s=round(idle), minutes=max(1, round(idle / 60)))
    return None
