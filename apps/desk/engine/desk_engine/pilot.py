"""The pilot run the desk starts after 「开始」 (``python -m vstudio.project run --pilot 1 --json-events``), and how
it ended.

The child runs in its own session (it outlives the desk); stdout + stderr go to ``<project>/desk-pilot.log`` and
``<project>/desk-pilot.json`` records {pid, started, offset (log size at the start), exit, finished, provider}.
:func:`failure` reads both and answers None (running / fine / needs you) or a plain failure:

    (+ stage: the step that failed; a stage-fail event's own ``code`` / ``params`` win, e.g. tool-broken {tool,
    path, fix}; a Python crash inside a step is ``stage``, not ``engine``, which means the engine did not start)
    {state: "failed", code: tool-node | tool-ffmpeg | tool-voice | ai-login | ai-quota | ai-timeout | ai-missing | engine | disk
     | media | unknown, provider: claude-code | codex | anthropic | openai | None, error: short text without paths,
     at, + for tool-*: tool: "node" | "ffmpeg" | "voice", fix: "brew-reinstall-node" | "install-node" |
     "reinstall-app" | "install-ffmpeg" | "download-voice" (the app's free voice before its one-time download)}

tool-node: the Node.js that renders HyperFrames is missing, too old or broken (a Homebrew node whose dylibs were
upgraded away: ``dyld: Library not loaded ... Referenced from: .../node``). tool-ffmpeg: ffmpeg / ffprobe is missing,
broken or lacks a filter / bitstream filter the step needs.

The UI never shows ``error`` as the reason: it maps ``code`` to its own words (P0-3).
"""
import json
import os
import re
import subprocess
import threading
import time

from .common import _pid_alive, read_json, write_json

LOG = "desk-pilot.log"
REC = "desk-pilot.json"
# vstudio.project exit codes that are not failures: done, refused (over budget), paused, pilot review, busy, waiting
OK_EXIT = {0, 2, 3, 4, 6, 7}
# tasks the engine routes to a model during a run (vstudio.llm): a retry with another provider overrides each one
# (vstudio.llm.TASKS without "test")
TASKS = ("SEGMENT_PLAN", "PROOFREAD", "GLOSSARY", "COPY", "SCRIPT", "PLANNER", "INTAKE", "OUTPUT_EDIT")
PROVIDERS = ("claude-code", "codex", "anthropic", "openai")

_CODES = (
    # ffmpeg refused something the app asked for (a filter / encoder this build lacks): a bug in Reelfold, not her files
    ("app-bug", r"no such filter|filter not found|unknown encoder|encoder not found|unrecognized option|"
                r"option not found|error (initializing|reinitializing|parsing) (a )?filter|error applying option"),
    ("tool-node", r"node unavailable|referenced from:\s*\S*/node\b|library not loaded\S*.*\bnode\b|"
                  r"npx \(node\) not found|env: node: no such file|node(\.js)? \S* ?is too old"),
    ("tool-ffmpeg", r"ffmpeg not found|ffprobe not found|vstudio_ff(mpeg|probe)=\S* does not exist|"
                    r"ffmpeg lacks filter|lacks filter\(s\)|unknown bitstream filter|"
                    r"referenced from:\s*\S*/ff(mpeg|probe)\b|ff(mpeg|probe): (command )?not found"),
    # the free voice before its one-time download (vstudio.tts.VoiceNotDownloaded): the desk offers the download
    ("tool-voice", r"free (chinese )?voice is not downloaded"),
    # a paid service without its key ("No OpenAI key: OPENAI_API_KEY is not set ..."): named, never "log in again"
    ("ai-key-missing", r"\bno [a-z][\w .-]{1,30}? key: [a-z0-9_]+_api_key is not set|\b[a-z0-9]+_api_key is not set"),
    ("ai-login", r"\b401\b|auth-expired|not-logged-in|authenticat|not logged in|"
                 r"log ?in (again|required|expired)|session expired|token expired|"
                 r"unauthori[sz]ed|invalid (api )?key|invalid x-api-key|credential"),
    # the service does not serve her country / region (vstudio.llm failure_code region-blocked): another AI, not a retry
    ("ai-region", r"region-blocked|not (available|supported) in your (country|region)|location is not supported|"
                  r"unsupported_country"),
    ("ai-quota", r"\b429\b|rate.?limit|rate-limited|quota|usage limit|credit balance|insufficient_quota|overloaded"),
    ("ai-timeout", r"timed? ?out|timeout"),
    ("ai-missing", r"(claude|codex)\b.*(not found|no such file|not installed)|command not found|"
                   r"is not installed \(`[\w.-]+` not on path"),
    ("disk", r"no space left|disk full"),
    ("stage-gpu-stream", r"there is no stream\(gpu"),
    ("stage-flicker", r"render failed.*flicker|flicker: the whole picture"),
    ("stage-spec-invalid", r"could not convert string to float: .seconds.|script has no shots|script has no narration|(?:timeline|music)\.py[\s\S]*indexerror: list assignment index out of range"),
    ("engine", r"no module named|importerror|modulenotfounderror"),
    # only a real open / read error (never any line that merely says "ffmpeg")
    ("media", r"invalid data found|moov atom|could not open|no such file|error opening input|input/output error|"
              r"capture\.(clips|images)\.[^\n]*not found:"),
    ("engine", r"traceback \(most recent"),                  # any other Python crash
)
_CODES_ENGINE_START = r"no module named|importerror|modulenotfounderror"
# an error code a stage-fail event may carry (vstudio's runner: tool-missing, tool-broken, ...)
_ENGINE_CODE = re.compile(r"^(tool|stage|media|disk|ai|app)-[a-z0-9-]{2,40}$")
_PATH_RE = re.compile(r"(?:/(?:Users|home|private|var|tmp|Volumes|opt|Applications)/|[A-Za-z]:\\)[^\s'\"]*")


def classify(text):
    t = (text or "").lower()
    for code, rx in _CODES:
        if re.search(rx, t):
            return code
    return "unknown"


def tool_fix(code, text):
    """For a tool-* code: {tool, fix} (fix: a stable key the UI words; see the module doc); for ai-key-missing:
    {params: {service, fix: free-voice | add-key}}; else {}."""
    t = (text or "").lower()
    if code == "tool-node":
        brew = "homebrew" in t or "/cellar/" in t or "brew" in t
        return dict(tool="node", fix="brew-reinstall-node" if brew and "too old" not in t else "install-node")
    if code == "tool-ffmpeg":
        bundled = "reelfold.app" in t or "/runtime/ffmpeg" in t or "vstudio_ff" in t
        return dict(tool="ffmpeg", fix="reinstall-app" if bundled else "install-ffmpeg")
    if code == "tool-voice":
        return dict(tool="voice", fix="download-zh-voice" if "chinese voice" in t else "download-voice")
    if code == "ai-key-missing":
        try:
            from vstudio import proctail
            k = proctail.key_failure(text)
        except Exception:  # noqa: BLE001  (an older engine: the service by its env var)
            k = None
        if k:
            return dict(params=k["params"])
        m = re.search(r"\b([a-z0-9]+)_api_key is not set", t)
        return dict(params=dict(service=(m.group(1).title() if m else "API"), fix="add-key"))
    return {}


def provider_of(text):
    t = (text or "").lower()
    for k, p in (("claude", "claude-code"), ("codex", "codex"), ("anthropic", "anthropic"), ("openai", "openai")):
        if k in t:
            return p
    return None


def scrub(text, n=300):
    """One line, no absolute paths (they mean nothing to her and leak the folder layout)."""
    t = _PATH_RE.sub("…", " ".join(str(text or "").split()))
    return t[:n]


def _tail(path, offset=0, max_bytes=65536):
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            f.seek(max(offset, size - max_bytes))
            return f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []


def _events(lines):
    out = []
    for ln in lines:
        s = ln.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                ev = json.loads(s)
            except ValueError:
                continue
            if isinstance(ev, dict):
                out.append(ev)
    return out


def failure(d, now=None):
    """How the last pilot of project folder ``d`` ended: None, or the failure document above."""
    rec = read_json(os.path.join(d, REC), None)
    log = os.path.join(d, LOG)
    if not isinstance(rec, dict) and not os.path.exists(log):
        return None
    rec = rec if isinstance(rec, dict) else {}
    if rec.get("queued") and not rec.get("pid"):
        return None                                           # waiting in line: an older run's end is history
    if rec.get("stopped"):
        return None                                           # she stopped it (``stop``): not a failure
    if isinstance(rec.get("stalled"), dict):
        return rec["stalled"]                                 # the watchdog ended it (frozen): Stuck, Try again
    code = rec.get("exit")
    if code is None and rec.get("pid") and _alive(d, rec):
        return stuck(d, rec, now)                             # still running: None, or stuck (watchdog)
    lines = _tail(log, int(rec.get("offset") or 0))
    evs = _events(lines)
    end = next((e for e in reversed(evs) if e.get("event") == "project-end" or e.get("ok") is False), None)
    if code is None and end is not None:
        code = end.get("exit_code") if end.get("event") == "project-end" else 5
    if code is None:
        if not rec.get("pid") or not lines:
            return None                                       # no record of a run: nothing to say
        code = -1                                             # the child is gone without a word: it crashed
    if code in OK_EXIT:
        return None
    err, bad = None, None
    for e in reversed(evs):
        if e.get("ok") is False or e.get("error"):
            err = e.get("error") or e.get("message") or e.get("reason")
            if err:
                bad = e
                break
        if e.get("event") == "job-done" and e.get("state") == "failed" and e.get("reasons"):
            err = "\n".join(map(str, e["reasons"]))
            bad = e
            break
    if bad is not None and not bad.get("code") and err:
        # the CLI's closing {"ok": false, "error"} repeats the stage-fail before it: that one carries the engine's code
        # (a remake no model drew: ai-needs-model)
        same = next((e for e in reversed(evs) if e is not bad and e.get("code") and
                     str(e.get("error") or "")[:120] == str(err)[:120]), None)
        if same is not None:
            bad = same
    if not err:                                               # a traceback / CLI line on stderr
        err = next((ln.strip() for ln in reversed(lines) if ln.strip() and not ln.strip().startswith("{")), "")
    c = classify(err)
    extra = tool_fix(c, err)
    stage = (bad or {}).get("stage")
    if not stage and bad is not None:
        failed_stage = next((e for e in reversed(evs) if e.get("event") == "stage-fail"
                             and e.get("job") == bad.get("job")), None)
        stage = (failed_stage or {}).get("stage")
    ecode = (bad or {}).get("code") or ((bad or {}).get("error_info") or {}).get("code")
    if isinstance(ecode, str) and _ENGINE_CODE.match(ecode):
        # the engine said what failed (e.g. tool-missing / tool-broken {tool, path, fix}): its code wins
        c = ecode
        params = (bad or {}).get("params") or ((bad or {}).get("error_info") or {}).get("params")
        if isinstance(params, dict):
            extra = dict(extra, params={k: v for k, v in params.items() if isinstance(v, (str, int, float))})
    elif c in ("engine", "unknown") and stage and not re.search(_CODES_ENGINE_START, (err or "").lower()):
        c = "stage"            # a step crashed: the engine itself started fine ("Part of Reelfold didn't start" lies)
    out = dict(state="failed", code=c, provider=rec.get("provider") or provider_of(err),
               error=scrub(err), exit=code, at=rec.get("finished") or rec.get("started") or now or time.time(),
               **extra)
    if stage:
        out["stage"] = str(stage)
    a = rec.get("args")
    if isinstance(a, list) and "remake" in a:
        # a remake of a finished clip (its visuals, framing, copy) wrote aside: the clip's video is still the one it
        # had - the desk shows a notice on it, never a broken project
        out["remake"] = True
    return out


def running(d):
    """The pilot child the desk started is still going -> {started, provider}, else None."""
    rec = read_json(os.path.join(d, REC), None)
    if isinstance(rec, dict) and rec.get("exit") is None and rec.get("pid") and _alive(d, rec):
        return dict(started=rec.get("started"), provider=rec.get("provider"))
    return None


def stuck(d, rec=None, now=None):
    """The run of ``d`` is alive but stuck (``watchdog.stall``: frozen, or no progress for longer than its step may
    take) -> a failure document {state: failed, code: stalled, stage, params {minutes, kind}} (Try again kills it and
    goes on; the time left is never shown frozen), else None."""
    from . import watchdog
    if rec is None:
        rec = read_json(os.path.join(d, REC), None)
    if not isinstance(rec, dict) or rec.get("stopped"):
        return None                                           # she stopped it: stop() ends it, not a failure
    s = watchdog.stall(d, rec, now=now, log_name=LOG)
    if not s:
        return None
    out = dict(state="failed", code="stalled", provider=None, exit=None, at=now or time.time(),
               error=f"no progress for {s['minutes']} min", params=dict(minutes=s["minutes"], kind=s["kind"]),
               stall=s)
    if s.get("stage"):
        out["stage"] = str(s["stage"])
    if s["kind"] == "frozen" and not rec.get("stalled"):
        # a wedged interpreter never comes back: end it so its run slot frees up for the next project, and keep why
        # (its exit code alone would read as a crash)
        cur = read_json(os.path.join(d, REC), None)
        if isinstance(cur, dict) and cur.get("pid") == rec.get("pid"):
            cur["stalled"] = out
            write_json(os.path.join(d, REC), cur)
            threading.Thread(target=end_run, args=(d,), kwargs=dict(expected_pid=rec["pid"]),
                             daemon=True, name="desk-end-stuck").start()
    return out


# ------------------------------------------------------------------ the run processes the desk started
_PROCS = {}                    # realpath(project) -> Popen of the run this desk started (exact liveness, reaped)
_WAITERS = {}                  # realpath(project) -> the thread that records its exit and frees its run slot
STOP_GRACE_S = 10.0            # SIGINT (stop at a safe point) -> SIGTERM after this long
TERM_GRACE_S = 5.0             # SIGTERM -> SIGKILL after this long (a run wedged in a native deadlock ignores both)


def _alive(d, rec):
    """The recorded run of ``d`` is alive. The desk's own child: its Popen says (exact, reaped, no pid reuse); a run
    from before the desk started: its pid is alive (a recycled pid shows no progress and is caught by the watchdog;
    signals only ever go to a pid that leads its own session, ``_signal_group``)."""
    pid = rec.get("pid")
    p = _PROCS.get(os.path.realpath(d))
    if p is not None and p.pid == pid:
        return p.poll() is None
    return _pid_alive(pid)


def _leads_session(pid):
    from .proc import WINDOWS
    if WINDOWS:
        return True
    try:
        return os.getsid(int(pid)) == int(pid)
    except (OSError, TypeError, ValueError):
        return False
    except AttributeError:                                    # no getsid on this platform
        return True


def _signal_group(pid, sig):
    """``sig`` to the run's process group (the engine and every ffmpeg / model CLI it started); never to a pid that
    no longer leads its own session (recycled)."""
    from .proc import WINDOWS, interrupt_pid
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 1 or pid == os.getpid():
        return False                                          # never the desk itself
    if WINDOWS:
        return interrupt_pid(pid)
    if not _leads_session(pid) or pid == os.getpgrp():
        return False
    try:
        os.killpg(int(pid), sig)
        return True
    except OSError:
        return False


def _wait_gone(d, rec, timeout):
    end = time.time() + timeout
    while time.time() < end:
        if not _alive(d, rec):
            return True
        time.sleep(0.1)
    return not _alive(d, rec)


def _escalate(d, rec, grace=None, term=None):
    """After Stop's SIGINT: still alive after ``grace`` s -> SIGTERM to its group, then SIGKILL. A run frozen in a native
    deadlock never reaches Python's SIGINT handler (it needs the GIL), so Stop alone did nothing (dogfood F3)."""
    import signal
    if _wait_gone(d, rec, STOP_GRACE_S if grace is None else grace):
        return "interrupted"
    _signal_group(rec["pid"], signal.SIGTERM)
    if _wait_gone(d, rec, TERM_GRACE_S if term is None else term):
        return "terminated"
    _signal_group(rec["pid"], getattr(signal, "SIGKILL", signal.SIGTERM))
    _wait_gone(d, rec, TERM_GRACE_S if term is None else term)
    return "killed"


def end_run(d, timeout=10.0, *, expected_pid=None):
    """End the run of ``d`` now (SIGKILL to its group; it is stuck or stopped, so nothing graceful is left) and wait
    until it is gone and its run slot is free, so a new run of ``d`` can start. -> True when nothing of it is left."""
    import signal
    rec = read_json(os.path.join(d, REC), None)
    if expected_pid is not None and (not isinstance(rec, dict) or rec.get("pid") != expected_pid):
        return True                                          # a delayed watchdog must not end a newer retry
    if not isinstance(rec, dict) or not rec.get("pid") or rec.get("exit") is not None:
        return True
    if _alive(d, rec):
        _signal_group(rec["pid"], getattr(signal, "SIGKILL", signal.SIGTERM))
        if not _wait_gone(d, rec, timeout):
            return False
    rd = os.path.realpath(d)
    w = _WAITERS.get(rd)
    if w is not None and w.is_alive():
        w.join(timeout)                                       # records its exit and frees its run slot
    if w is not None and w.is_alive():
        return False
    # Its waiter's done() owns the slot. A retry may already own a new slot for this directory by now;
    # releasing it again here would let another project start while the retry is still running.
    return True


def retry_env(env, provider):
    """The run's environment with every model task pinned to ``provider`` (「换 Codex 重试」)."""
    out = dict(env)
    if provider:
        out["VSTUDIO_LLM_PROVIDER"] = provider
        for t in TASKS:
            out[f"VSTUDIO_LLM_{t}_PROVIDER"] = provider
            out.pop(f"VSTUDIO_LLM_{t}_MODEL", None)
            out[f"VSTUDIO_LLM_{t}_FALLBACK"] = ""
    return out


class RunQueue:
    """How many project runs the desk starts at once (each run already uses the machine's cores / ASR / renderer to
    its own limits): ``DESK_MAX_RUNS`` (default 2 on 8+ cores, else 1). A run asked for while the slots are taken
    waits in line (``position``: 1 = next) and starts when one ends; the desk shows it as queued."""

    def __init__(self):
        self._lock = threading.Lock()
        self.active = set()
        self.waiting = []                      # [(dir, start)] in order

    def limit(self):
        try:
            n = int(os.environ.get("DESK_MAX_RUNS") or 0)
        except ValueError:
            n = 0
        return n if n > 0 else (2 if (os.cpu_count() or 1) >= 8 else 1)

    def submit(self, d, start):
        """``start(done)`` starts the run and calls ``done()`` when it ends. -> True when it started now, False when
        it waits in line (a project already running or waiting is not added twice)."""
        rd = os.path.realpath(d)
        with self._lock:
            if rd in self.active or any(w == rd for w, _s in self.waiting):
                return rd in self.active
            if len(self.active) >= self.limit():
                self.waiting.append((rd, start))
                return False
            self.active.add(rd)
        self._go(rd, start)
        return True

    def _go(self, rd, start):
        try:
            start(lambda: self.done(rd))
        except Exception:
            self.done(rd)
            raise

    def done(self, rd):
        nxt = None
        with self._lock:
            self.active.discard(rd)
            if self.waiting and len(self.active) < self.limit():
                nxt = self.waiting.pop(0)
                self.active.add(nxt[0])
        if nxt:
            try:
                self._go(*nxt)
            except Exception:  # noqa: BLE001  (its record says it never started; the next one goes)
                pass

    def position(self, d):
        rd = os.path.realpath(d)
        with self._lock:
            for k, (w, _s) in enumerate(self.waiting):
                if w == rd:
                    return k + 1
        return None

    def cancel(self, d):
        rd = os.path.realpath(d)
        with self._lock:
            n = len(self.waiting)
            self.waiting = [(w, s) for w, s in self.waiting if w != rd]
            return n != len(self.waiting)


QUEUE = RunQueue()


def stop(d, bus=None, by="you", escalate=True):
    """「停止」 a project's run (the Studio's row menu): out of the line when it waits there, else the run the desk
    started is interrupted (SIGINT to its session: the engine stops at a safe point and the run can go on later,
    ``resume``; on Windows it is ended, ``proc.interrupt_pid``). The record says ``stopped`` (not a failure).
    -> {ok, stopped: "queued" | "running" | None}"""
    recp = os.path.join(d, REC)
    rec = read_json(recp, None)
    rec = rec if isinstance(rec, dict) else {}
    how = None
    if QUEUE.cancel(d):
        how = "queued"
    elif rec.get("exit") is None and rec.get("pid") and _alive(d, rec):
        how = "running"
    if how:
        rec.update(stopped=time.time(), stopped_by=by, queued=False)
        write_json(recp, rec)
    if how == "running":
        from .proc import interrupt_pid
        interrupt_pid(rec["pid"])                            # the child runs in its own session (start_new_session)
        if escalate:                                         # still there after the grace: SIGTERM, then SIGKILL
            threading.Thread(target=_escalate, args=(d, dict(rec)), daemon=True, name="desk-stop").start()
    if bus:
        bus.publish("batches")
    return dict(ok=True, stopped=how)


def stopped(d):
    """She stopped the last run (and none started since) -> when, else None."""
    rec = read_json(os.path.join(d, REC), None)
    return rec.get("stopped") if isinstance(rec, dict) and rec.get("stopped") else None


def queued(d):
    """The run of project ``d`` waits for a free slot -> its place in line (1 = next), else None."""
    return QUEUE.position(d)


def run_args(python, d, autopilot=False, lang=None, retry=False):
    """The desk's run of a new project: a pilot of one (ask me first) or the whole project on autopilot.
    ``retry`` (Try again): ``--resume`` too, so a run paused by its failure (a failed pilot job, the breaker) goes on
    instead of ending at once; failed stages re-run, finished ones are cache hits."""
    how = ["--autopilot"] + (["--lang", lang] if lang in ("en", "zh", "fr") else []) if autopilot else ["--pilot", "1"]
    return [python, "-m", "vstudio.project", "run", "--dir", d, *how, *(["--resume"] if retry else []),
            "--json-events"]


def spawn(python, env, d, provider=None, bus=None, args=None):
    """Start the pilot of project ``d`` in the background (or ``args`` instead of the default run command), or put it
    in line when the desk's run slots are taken (``RunQueue``): its record says ``queued`` until it starts."""
    rd = os.path.realpath(d)
    waiter = _WAITERS.get(rd)
    old = read_json(os.path.join(d, REC), None)
    if isinstance(old, dict) and old.get("exit") is None and old.get("pid") and _alive(d, old):
        if old.get("stopped") or old.get("stalled") or stuck(d, old):
            end_run(d, expected_pid=old["pid"])
        else:
            return old  # a child from before a desk restart is outside the in-memory queue
    # The watchdog can reap the child before this retry sees it. Its waiter writes
    # the exit record before releasing the slot, so an immediate submit can return
    # a running placeholder with no PID. Only wait for the captured, exited child.
    proc = _PROCS.get(rd)
    if (waiter is not None and waiter is not threading.current_thread() and waiter.ident is not None
            and isinstance(old, dict) and proc is not None and proc.pid == old.get("pid") and proc.poll() is not None):
        waiter.join(10)
    holder = {}

    def start(done):
        holder["rec"] = _start(python, env, d, provider, bus, args, done)
    if QUEUE.submit(d, start):
        return holder.get("rec") or dict(pid=None, started=None, running=True)
    rec = dict(pid=None, started=None, offset=None, exit=None, finished=None, provider=provider, queued=True,
               queued_at=time.time(), args=(args or [])[1:] or None)
    write_json(os.path.join(d, REC), rec)
    if bus:
        bus.publish("batches")
    return rec


def _start(python, env, d, provider=None, bus=None, args=None, done=None):
    log_path = os.path.join(d, LOG)
    try:
        offset = os.path.getsize(log_path)
    except OSError:
        offset = 0
    from .live import AGENT_ENV, LIVE_NAME, file_size
    agent_path = os.path.join(d, LIVE_NAME)                   # the live pane: the model CLIs' turns of this run
    agent_offset = file_size(agent_path)
    log = open(log_path, "ab")  # noqa: SIM115  (handed to the child)
    cmd = args or [python, "-m", "vstudio.project", "run", "--dir", d, "--pilot", "1", "--json-events"]
    p = subprocess.Popen(cmd, stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                         env=dict(retry_env(env, provider), **{AGENT_ENV: agent_path}), start_new_session=True)
    log.close()
    rec = dict(pid=p.pid, started=time.time(), offset=offset, agent_offset=agent_offset, exit=None, finished=None,
               provider=provider, args=cmd[1:])
    write_json(os.path.join(d, REC), rec)

    def wait():
        code = p.wait()
        cur = read_json(os.path.join(d, REC), None) or rec
        if cur.get("pid") == p.pid:
            cur.update(exit=code, finished=time.time())
            write_json(os.path.join(d, REC), cur)
        if done:
            done()
        if bus:
            bus.publish("batches")
            bus.publish("inbox")
    rd = os.path.realpath(d)
    _PROCS[rd] = p
    t = threading.Thread(target=wait, daemon=True, name="desk-run-wait")
    _WAITERS[rd] = t
    t.start()
    return rec


_RESUME_LOCK = threading.Lock()   # two answers in a row: one run goes on, the second sees it running


def recover_interrupted(runner, d, bus=None):
    """Resume a recent crashed autopilot once. Never replay arbitrary commands, approvals or stops."""
    with _RESUME_LOCK:
        rec = read_json(os.path.join(d, REC), None)
        if not isinstance(rec, dict) or not rec.get("pid") or rec.get("exit") is not None or \
                any(rec.get(k) for k in ("stopped", "stalled", "queued", "finished")):
            return False
        args = rec.get("args") or []
        if not isinstance(rec.get("started"), (int, float)) or not 0 <= time.time()-rec["started"] < 86400:
            return False
        if not any(args == run_args(runner.python, d, True, lang)[1:] for lang in (None, "zh", "en", "fr")):
            return False
        if running(d) or queued(d):
            return False
        cli = runner.sibling("vstudio.project")
        status = cli.json(["status", "--dir", d, "--brief", "--json"], timeout=60)
        if not isinstance(status, dict) or status.get("running") or status.get("pending"):
            return False
        orphan = status.get("state") == "planned" and any(
            item.get("state") == "running" for item in status.get("items") or [])
        if status.get("state") != "interrupted" and not orphan:
            return False
        if read_json(os.path.join(d, REC), None) != rec or running(d) or queued(d):
            return False
        lang = args[args.index("--lang")+1] if "--lang" in args else None
        spawn(runner.python, runner.env, d, provider=rec.get("provider"), bus=bus,
              args=run_args(runner.python, d, True, lang, retry=True))
        return True


def requeue(python, env, dirs, bus=None):
    """At start: runs that were waiting in line when the desk quit are put back in line (their record keeps the
    command), so a queued project never sits unstarted. -> the folders put back."""
    out = []
    for d in dirs:
        rec = read_json(os.path.join(d, REC), None)
        if isinstance(rec, dict) and rec.get("queued") and not rec.get("pid") and rec.get("exit") is None:
            a = rec.get("args")
            spawn(python, env, d, provider=rec.get("provider"), bus=bus,
                  args=[python, *a] if isinstance(a, list) and a else None)
            out.append(d)
    return out


def resume_after_answer(runner, d, bus=None, spawner=None):
    with _RESUME_LOCK:
        return _resume_after_answer(runner, d, bus, spawner)


def _resume_after_answer(runner, d, bus=None, spawner=None):
    """She answered a project's question in the Inbox (e.g. the per-clip review): answering records the decision but
    runs nothing, so the project sat paused until something restarted it (only the week plan did). When nothing in
    the project waits for her any more, no run is going and items are unfinished, continue it in the background:
    ``vstudio.project resume --dir d --json-events``. -> the run record, or None when there is nothing to do."""
    if runner is None or not d or not os.path.isfile(os.path.join(d, "project.yaml")) or running(d):
        return None
    cli = runner.sibling("vstudio.project")
    rd = os.path.realpath(d)
    st = cli.json(["status", "--dir", d, "--json"], timeout=120)
    items = (st.get("items") or []) if isinstance(st, dict) else []
    if not items or any(it.get("state") == "running" for it in items):
        return None
    if all(it.get("state") in ("done", "failed", "dropped") for it in items):
        return None
    pend = cli.json(["inbox", "--json"], timeout=120)
    entries = (pend.get("entries") or pend.get("items") or []) if isinstance(pend, dict) else []
    if any(os.path.realpath(e.get("project") or e.get("dir") or "") == rd for e in entries if isinstance(e, dict)):
        return None                                           # another question still waits for her
    py = runner.python
    args = [py, "-m", "vstudio.project", "resume", "--dir", d, "--json-events"]
    if isinstance(st, dict) and st.get("batch_state") == "pilot-review":
        # the desk's pilot (every new project starts as one) stops in "pilot-review", where `resume` alone ends at
        # once: she answered every question it asked, which is her look at it, so the whole project goes on (each
        # item still stops at its own questions, e.g. the review before publishing)
        args.append("--confirm-pilot")
    return (spawner or spawn)(py, runner.env, d, bus=bus, args=args)


# ------------------------------------------------------------------ 「看过程」: the run's own events, for the desk to word
FEED_EVENTS = ("run-start", "stage-start", "stage-done", "stage-retry", "stage-fail", "job-done", "checkpoint",
               "auto-answer", "autopilot-blocked", "pause", "run-end", "project-end")


def progress_feed(d, n=30):
    """The last ``n`` events of the project's current / last run (``desk-pilot.log``, the engine's --json-events) as
    {at, event, job, stage, state, checkpoint, by, exit_code} - codes only, never the engine's text or paths: the desk
    words each line (「第 1 条 · 开始转写」, 「AI 选了封面」). {events [], running}"""
    rec = read_json(os.path.join(d, REC), None)
    rec = rec if isinstance(rec, dict) else {}
    lines = _tail(os.path.join(d, LOG), int(rec.get("offset") or 0), max_bytes=262144)
    out = []
    for e in _events(lines):
        ev = e.get("event")
        if ev not in FEED_EVENTS:
            continue
        if ev == "stage-done" and e.get("cached"):
            continue                                   # made before: not news
        row = dict(at=e.get("ts"), event=ev)
        for k in ("job", "stage", "state", "checkpoint", "item", "by", "exit_code", "status", "qc"):
            v = e.get(k)
            if isinstance(v, (str, int, float)) and not isinstance(v, bool):
                row[k] = v
        if ev in ("checkpoint", "auto-answer", "autopilot-blocked"):
            kind = e.get("checkpoint_kind") or e.get("kind")
            if isinstance(kind, str):
                row["kind"] = kind
        if ev == "run-start" and isinstance(e.get("jobs"), list):
            row["n"] = len(e["jobs"])
        out.append(row)
    running = bool(rec.get("pid")) and rec.get("exit") is None and _alive(d, rec)
    return dict(events=out[-max(1, min(int(n), 200)):], running=running)
