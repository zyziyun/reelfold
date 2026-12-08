"""Shared helpers for the desk engine: event bus (SSE), batch registry, hashing, small validators."""
import hashlib
import json
import os
import queue
import re
import tempfile
import threading
import time
from contextlib import contextmanager


def sha1_json(obj, n=None):
    """Same algorithm as vstudio.batch.util.sha1_json (used for the package confirmation code)."""
    h = hashlib.sha1(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
    return h[:n] if n else h


def batch_id(path):
    """One id per real folder: /var/... and /private/var/... (or any symlinked spelling) are the same batch."""
    return hashlib.sha1(os.path.realpath(path).encode()).hexdigest()[:12]


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def replace(src, dst, wait=5.0):
    """os.replace for a file the API threads read or a folder just written: Windows refuses to replace a file someone
    has open (every Python open() lacks FILE_SHARE_DELETE), or to rename a folder with an open file in it (a reader,
    the antivirus), with PermissionError - retry for up to `wait` s (vstudio.oscompat.replace)."""
    end = time.monotonic() + wait
    while True:
        try:
            return os.replace(src, dst)
        except PermissionError:
            if os.name != "nt" or time.monotonic() >= end:
                raise
            time.sleep(0.02)


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    tmp = f"{path}.tmp{os.getpid()}.{threading.get_ident()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=str)
    replace(tmp, path)


# ------------------------------------------------------------------ temp / junk (registry hygiene)
_TEMP_ROOTS = {}


def _temp_roots():
    """The system temp dirs, resolved once per temp dir: is_temp_path runs for every registry entry and every row of
    the project list (900 calls for 220 projects), and five realpath() calls each was 75% of a listing's time - on
    Windows, where every realpath opens the file (and walks up a missing /tmp, /private/tmp ...), the list and a bulk
    Archive of 220 projects took over a minute on the CI runner."""
    t = tempfile.gettempdir()
    got = _TEMP_ROOTS.get(t)
    if got is None:
        roots = {t, "/tmp", "/private/tmp", "/var/tmp", "/private/var/tmp"}
        # normcase: Windows compares case-insensitively (and gettempdir may be the 8.3 short form, realpath the long one)
        got = _TEMP_ROOTS[t] = tuple({os.path.normcase(os.path.realpath(r)) for r in roots} |
                                     {os.path.normcase(os.path.abspath(r)) for r in roots})
    return got


_VARF = re.compile(r"^(/private)?/var/folders/[^/]+/[^/]+/T(/|$)")


def is_temp_path(path):
    p = os.path.abspath(path or "")
    rp = os.path.realpath(p)
    if _VARF.match(p) or _VARF.match(rp):
        return True
    return any(x == r or x.startswith(r.rstrip(os.sep) + os.sep) for r in _temp_roots()
               for x in (os.path.normcase(p), os.path.normcase(rp)))


def keep_entry(entry_dir, registry_path, marker=None):
    d = entry_dir or ""
    if not d or not os.path.isdir(d) or (marker and not os.path.exists(os.path.join(d, marker))):
        return False
    return is_temp_path(registry_path) or not is_temp_path(d)


def prune_json_registry(path, marker=None):
    """Drop missing / temp-dir entries from a ``[{dir, ...}]`` JSON registry. -> removed entries."""
    rows = read_json(path, None)
    if not isinstance(rows, list):
        return []
    keep = [r for r in rows if isinstance(r, dict) and keep_entry(r.get("dir"), path, marker)]
    gone = [r for r in rows if r not in keep]
    if gone:
        try:
            write_json(path, keep)
        except OSError:
            pass
    return gone



# Display names may be Chinese (B5): any letters / digits / CJK plus space . _ - ( ); folders use safe_name().
NAME_RE = re.compile(r"^[^\W_][\w .()（）·-]{0,63}$")


def safe_name(name):
    """A display name -> a folder / file-safe ASCII slug (a short hash keeps Chinese names unique)."""
    import hashlib
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")
    if s == name:
        return s
    return f"{s[:40]}-{hashlib.sha1(name.encode()).hexdigest()[:8]}".lstrip("-")
JOB_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def rebase(p, bdir):
    """B11: a batch moved or cloned keeps absolute artifact paths of its old place; map ``.../jobs/...`` (or
    ``.../review/...``) back into this batch folder when the stored path is gone or points elsewhere."""
    if not isinstance(p, str) or not (os.path.isabs(p) or re.match(r"^[A-Za-z]:[\\/]", p)):
        return p
    root = os.path.abspath(bdir).rstrip(os.sep) + os.sep
    if p.startswith(root) and os.path.exists(p):
        return p
    # either separator: a batch made on a Mac and opened on Windows (or the other way round) maps too
    for seg in ("jobs", "review", "package"):
        hits = list(re.finditer(rf"[\\/]{seg}[\\/]", p))
        if hits:
            cand = os.path.join(bdir, *re.split(r"[\\/]+", p[hits[-1].start() + 1:]))
            if os.path.exists(cand):
                return cand
    return p


class BadRequest(ValueError):
    pass


class Gone(BadRequest):
    """A route whose work the engine no longer offers here (410); ``doc``: {code, message, message_zh, params}."""
    status = 410

    def __init__(self, doc):
        super().__init__(doc.get("message") or doc.get("code"))
        self.doc = doc


def need(cond, msg):
    if not cond:
        raise BadRequest(msg)


# ------------------------------------------------------------------ live status (.vstudio/status.json)
# Mirrors vstudio.batch.livestatus (written by the batch runner, project runs, `vstudio.project touch` and the skill's
# long stages, inside or outside the desk). A running record whose heartbeat is old and whose process is gone is
# "interrupted" - never running forever.
LIVE_STALE_S = 600
LIVE_HARD_S = 7200


def _pid_alive(pid):
    from .proc import pid_alive
    return pid_alive(pid)


def live_status(d, now=None):
    rec = read_json(os.path.join(d, ".vstudio", "status.json"), None)
    if not isinstance(rec, dict) or rec.get("status") not in ("running", "waiting", "done", "failed"):
        return None
    import socket
    now = now or time.time()
    try:
        age = max(0.0, now - float(rec.get("heartbeat") or 0))
    except (TypeError, ValueError):
        age = float("inf")
    state = rec["status"]
    if state == "running":
        gone = rec.get("host") != socket.gethostname() or not _pid_alive(rec.get("pid"))
        if age > LIVE_HARD_S or (age > LIVE_STALE_S and gone):
            state = "interrupted"
    out = {k: rec.get(k) for k in ("status", "stage", "progress", "message", "eta", "started", "heartbeat",
                                   "finished", "updated_by")}
    out.update(state=state, age=round(age, 1) if age != float("inf") else None, needs_you=bool(rec.get("needs_you"))
               and state == "waiting")
    out.update(live_words(rec, state))
    return out


# The batch runner's own status lines are engine words ("0/1 jobs", "done: 3 jobs", "checkpoint: publish",
# stage "s003:export"): the desk gets them as a code + params and a bare stage list, and words them itself.
_JOBS_RE = re.compile(r"^(\d+)/(\d+) jobs$")
_END_RE = re.compile(r"^([a-z][\w-]*): (\d+) jobs$")
_SOME_FAILED_RE = re.compile(r"^done, (\d+) jobs; some failed$")
_CP_RE = re.compile(r"^checkpoint: (.+)$")
_ITEMS_FAILED_RE = re.compile(r"^(\d+) item\(s\) failed$")
_STAGE_RE = re.compile(r"^(?:([^:\s]+):)?([a-z][\w-]*)$", re.I)
ENGINE_MESSAGES = {"waits for you (pilot review / paused)": "waiting", "done": "done",
                   "pilot finished: review it, then confirm the pilot": "pilot", "refused: over budget": "over-budget"}


def live_words(rec, state):
    """status.json -> {stages [{job, stage}], code, params, message} with the engine's own English replaced by a code
    (the desk words it: 「第 1/3 条」, 「等你：发布前看一眼」); a free message an agent wrote stays as it is."""
    out = {}
    stages = []
    for part in str(rec.get("stage") or "").split(","):
        m = _STAGE_RE.match(part.strip())
        if m:
            stages.append(dict(job=m.group(1), stage=m.group(2)))
    # a waiting / finished record keeps the last running stage ("s003:export") and 100 %: that is not where it is
    if state in ("waiting", "done") and rec.get("stage") and not str(rec.get("stage")).startswith("cp_"):
        stages = []
        out["stage"] = None
        if state == "waiting":
            out["progress"] = None
    else:
        out["stage"] = stages[0]["stage"] if stages else (rec.get("stage") or None)
    out["stages"] = stages
    done, total = rec.get("jobs_done"), rec.get("jobs_total")
    msg = str(rec.get("message") or "").strip()
    code, params = rec.get("live_code"), dict(rec.get("live_params") or {})
    if not code and msg:
        m = _JOBS_RE.match(msg)
        if m:
            code, done, total = "jobs", int(m.group(1)), int(m.group(2))
        elif _SOME_FAILED_RE.match(msg):
            code, params = "some-failed", dict(n=int(_SOME_FAILED_RE.match(msg).group(1)))
        elif _END_RE.match(msg):
            code, params = "finished", dict(n=int(_END_RE.match(msg).group(2)))
        elif _CP_RE.match(msg):
            code, params = "checkpoint", dict(kinds=[x.strip() for x in _CP_RE.match(msg).group(1).split(",") if x.strip()])
        elif _ITEMS_FAILED_RE.match(msg):
            code, params = "items-failed", dict(n=int(_ITEMS_FAILED_RE.match(msg).group(1)))
        elif msg.startswith("paused: "):
            code = "paused"
        elif msg in ENGINE_MESSAGES:
            code = ENGINE_MESSAGES[msg]
    if code == "jobs" and isinstance(done, int) and isinstance(total, int):
        params.update(done=done, total=total)
    if code:
        out.update(code=code, params=params, message=None)
    if code == "checkpoint" and params.get("kinds") and not stages:
        out["stage"] = "cp_" + str(params["kinds"][0])        # where it waits: the step of that question
    if isinstance(total, int) and total > 0:
        out.update(jobs_done=done if isinstance(done, int) else None, jobs_total=total)
    return out


class EventBus:
    """Fan-out of engine events to every SSE subscriber (bounded queues; slow readers drop events)."""

    def __init__(self):
        self._subs = set()
        self._lock = threading.Lock()

    def subscribe(self):
        q = queue.Queue(maxsize=500)
        with self._lock:
            self._subs.add(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            self._subs.discard(q)

    def publish(self, kind, **data):
        ev = dict(type=kind, ts=time.time(), **data)
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(ev)
            except queue.Full:
                pass


class Registry:
    """The desk's list of known batch folders: <data>/batches.json [{id, dir, name, added}]."""

    def __init__(self, data_dir):
        self.path = os.path.join(data_dir, "batches.json")
        self._lock = threading.Lock()

    def all(self):
        # the id follows the real folder, also for entries written before ids did
        return [dict(b, id=batch_id(b["dir"])) for b in (read_json(self.path, []) or []) if isinstance(b, dict) and b.get("dir")]

    def get(self, bid):
        return next((b for b in self.all() if b["id"] == bid), None)

    def add(self, path, name):
        path = os.path.abspath(path)
        with self._lock:
            items = [b for b in self.all() if b["id"] != batch_id(path)]
            ent = dict(id=batch_id(path), dir=path, name=name, added=time.time())
            items.append(ent)
            write_json(self.path, items)
        return ent

    def prune(self):
        """Drop entries whose folder is gone or that point into temp dirs (test junk). -> number removed."""
        with self._lock:
            return len(prune_json_registry(self.path, "batch.db"))

    def remove(self, bid):
        with self._lock:
            write_json(self.path, [b for b in self.all() if b["id"] != bid])


try:                                            # the run store's own lock: its opens and closes and ours, one at a time
    from vstudio.batch.store import OPEN_LOCK as _DB_LOCK
except ImportError:                             # the test engine without vstudio
    _DB_LOCK = threading.RLock()


@contextmanager
def read_db(db, timeout=1.0):
    """A read of a run store (``batch.db``, WAL) from the desk, on a plain connection that only reads (``query_only``;
    ``mode=ro`` only for a folder she can only read). Opening and closing it waits for any other open / close of a run
    store in this process (``vstudio.batch.store.OPEN_LOCK``): a connect racing a close on another thread hung every
    thread of the engine in sqlite3.connect / close (the Inbox and All projects then never answered again). The read
    itself runs alongside the others."""
    import sqlite3
    with _DB_LOCK:
        try:
            con = sqlite3.connect(db, timeout=timeout)
            con.execute("PRAGMA query_only=1")
        except sqlite3.Error:                    # a folder she can only read: the read-only open
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=timeout)
    try:
        yield con
    finally:
        with _DB_LOCK:
            con.close()
