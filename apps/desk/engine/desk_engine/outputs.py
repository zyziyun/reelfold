"""Outputs: every finished clip of a project / batch / work folder, its player data and second-pass editing.

Engine contract: ``python -m vstudio.project output list|show|edit|ai|render|undo|redo|revert|chat|preview-edl|effects
--json`` (engine references/OUTPUT_EDIT.md). The engine is the one edit model: the sidecar checks its API version at
start (desk_engine.handshake), then validates requests, calls the engine and shapes its answers. A clip the engine
keeps no edit document for (a plain vstudio.batch folder) plays, and every edit answers ``not-editable``.

The desk always returns one normalised document per clip (``show``):
  {id, item, title, state, output_id, file, files, cover, post, duration, fps, w, h, mode, caps, caps_notes,
   words, waveform, captions [{id, start, end, text, added, removed}], effects [{id, effect, start, end, params,
   label {en, zh}}], trim {start, end} | null, cuts [{start, end, index}], speed, title_band, cover_edit, exports
   [{target, layout}], steps [{id, at, by, describe [...]}], undo, redo, renders [{target, quality, file, fresh}],
   warnings, engine real|none}
"""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time

from . import pilot
from . import works as WK
from .common import BadRequest, need, read_json, write_json

OPS = ("trim", "cut", "cut_remove", "speed", "loudness", "captions", "caption_text", "caption_style", "caption_add", "theme",
       "caption_remove", "caption_placement", "title", "effect_add", "effect_update", "effect_remove", "cover",
       "export_add", "export_remove", "reset", "shot_swap", "override_reset", "voiceover", "voiceover_remove")
VO_MODES = ("intro", "full", "span")
NLE_FORMATS = ("xmeml", "jianying", "capcut", "otio")
TARGET_RE = re.compile(r"^([a-z][a-z-]{0,30}(:[a-z]{3,12})?|\d{1,2}:\d{1,2})$")



def _targets(d, clip_id):
    """The platforms a project's video is made for (project.yaml ``params.platforms``, its item's own when it has
    them): its schedule offers these, never every account she has - the English cut of a goal video is for YouTube,
    its Chinese cut for 小红书 / B站."""
    import yaml
    try:
        with open(os.path.join(d, "project.yaml"), encoding="utf-8") as f:
            pj = yaml.safe_load(f) or {}
    except (OSError, ValueError, yaml.YAMLError):
        return []
    plats = (pj.get("params") or {}).get("platforms") or []
    for it in pj.get("items") or []:
        if isinstance(it, dict) and it.get("id") and str(clip_id).split("/")[0] == it["id"]:
            plats = ((it.get("params") or {}).get("platforms")) or plats
    if isinstance(plats, str):
        plats = [plats]
    return list(dict.fromkeys(str(p).split(":")[0] for p in plats if isinstance(p, str) and p))

class EngineMessage(BadRequest):
    """An engine refusal with its code (exit 5 + {ok: false, code, params, message, message_zh})."""

    def __init__(self, doc):
        super().__init__(doc.get("message") or doc.get("error") or doc.get("code") or "engine error")
        self.doc = {k: doc.get(k) for k in ("code", "params", "message", "message_zh")}


def _m(code, en, zh, **params):
    return dict(code=code, params=params, message=en, message_zh=zh)


NOT_EDITABLE = _m("not-editable", "this clip has no edit document in the video engine (an older batch folder): it plays "
                  "here, and is changed where it was made", "这条片子在视频引擎里没有编辑记录（旧的批量文件夹）：可以在这里播放，"
                  "修改请回到制作它的地方")
_READ_ONLY_CAPS = dict(dict.fromkeys(("trim", "cut", "speed", "loudness", "effects", "title_band", "cover", "export", "undo",
                                      "ai", "captions_ours", "caption_text", "caption_style", "caption_restyle_burned",
                                      "caption_toggle", "caption_add", "audio", "cut_words"), False),
                       caption_placements=[], cut_snap=None)


# ------------------------------------------------------------------ media facts (ffprobe, cached)
_probe_cache = {}
_probe_lock = threading.Lock()


def _ffprobe():
    for p in (os.environ.get("DESK_FFPROBE"), shutil.which("ffprobe"), "/opt/homebrew/bin/ffprobe",
              "/usr/local/bin/ffprobe"):
        if p and os.path.exists(p):
            return p
    return None


def probe(path):
    """-> {w, h, fps, duration} (empty when ffprobe is missing or the file is not a video)."""
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_mtime, st.st_size)
    with _probe_lock:
        if key in _probe_cache:
            return _probe_cache[key]
    out = {}
    fp = _ffprobe()
    if fp:
        try:
            r = subprocess.run([fp, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=width,height,r_frame_rate:format=duration", "-of", "json", path],
                               capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
            doc = json.loads(r.stdout or "{}")
            s = (doc.get("streams") or [{}])[0]
            num, _, den = (s.get("r_frame_rate") or "0/1").partition("/")
            fps = float(num) / float(den or 1) if float(den or 1) else None
            out = dict(w=s.get("width"), h=s.get("height"), fps=round(fps, 3) if fps else None,
                       duration=float((doc.get("format") or {}).get("duration") or 0) or None)
        except (OSError, ValueError, subprocess.SubprocessError, ZeroDivisionError):
            out = {}
    with _probe_lock:
        _probe_cache[key] = out
    return out


# ------------------------------------------------------------------ transcripts
def _heard(words, duration=None):
    """``words`` without what whisper invented over music / silence (the engine's ``asr.drop_hallucinated_words``, the
    same filter its output editor applies, so word selections keep the engine's signature): a music-only vlog whose
    transcript reads "Thank you." twice has no words and opens on its timeline."""
    if not words:
        return words
    from vstudio.asr import drop_hallucinated_words
    return drop_hallucinated_words(words, duration=duration)


def _words_from_asr(doc):
    words = []
    if isinstance(doc, dict) and "segments" not in doc and "words" not in doc:
        # an engine ASR sidecar (``<file>.asr.json``): {cache key: transcript}; the newest entry is the last one
        doc = next((v for v in reversed(list(doc.values())) if isinstance(v, dict) and v.get("segments")), None)
    if isinstance(doc, dict):
        from vstudio.asr import join_subwords
        for seg in doc.get("segments") or []:
            for w in join_subwords(seg.get("words") or []):     # "s" "au" "ce" in Chinese speech -> "sauce"
                t, te = w.get("start", w.get("t")), w.get("end", w.get("te"))
                txt = (w.get("word") or w.get("w") or "").strip()
                if txt and t is not None and te is not None:
                    words.append(dict(w=txt, t=round(float(t), 3), te=round(float(te), 3)))
        if not words:
            for w in doc.get("words") or []:
                t, te = w.get("start", w.get("t")), w.get("end", w.get("te"))
                txt = (w.get("word") or w.get("w") or "").strip()
                if txt and t is not None and te is not None:
                    words.append(dict(w=txt, t=round(float(t), 3), te=round(float(te), 3)))
    words.sort(key=lambda w: w["t"])
    return words


def _asr_for(file, workdir=None, extra=()):
    cands = list(extra) + [file + ".asr.json", os.path.splitext(file)[0] + ".asr.json"]
    if workdir:
        cands += [os.path.join(workdir, n) for n in ("exports/xiaohongshu-vertical.mp4.asr.json", "clean.asr.json")]
    for c in cands:
        if c and os.path.exists(c):
            w = _words_from_asr(read_json(c, None))
            if w:
                return _heard(w)
    return []


def _mapped_words(file, duration):
    """The pipeline's own transcript mapped through the clip's cuts (no second ASR pass) -> words or []."""
    try:
        from vstudio.batch.transcripts import mapped_words
        return mapped_words(file, duration=duration or None) or []
    except Exception:  # noqa: BLE001  (no pipeline transcript: 「听一遍」 transcribes it)
        return []


def waveform(words, duration, n=None):
    """A speech-shaped envelope from the word timings (deterministic; ~8 bars per second)."""
    if not duration:
        return []
    n = n or int(min(2400, max(240, duration * 8)))
    out = []
    for i in range(n):
        t = (i + 0.5) * duration / n
        speaking = any(w["t"] - 0.05 <= t <= w["te"] + 0.05 for w in words) if words else True
        h = int(hashlib.sha1(f"{i}".encode()).hexdigest()[:4], 16) / 65535
        out.append(round((0.35 + 0.6 * h) if speaking else 0.04 + 0.05 * h, 3))
    return out


# ------------------------------------------------------------------ listing (one clip per output)
def _engine_item_files(pdir):
    """A project's made files per item from the engine (``vstudio.project.outputs.item_files``: the recipe's
    ``outputs.collect`` over the stage records - the one source export / output list / the Ready count share), or {}
    (a broken project: the batch layout below still answers)."""
    try:
        from vstudio.project import outputs as O
        return O.item_files(pdir) or {}
    except Exception:  # noqa: BLE001  (a broken project)
        return {}


def _ver(p):
    """A file's content version for its media URL (its mtime, ms): a remake (the framing, the music) writes the
    export again in place, and the player / thumbs must load the new bytes, not the ones cached for the path."""
    try:
        return str(os.stat(p).st_mtime_ns // 1_000_000)
    except OSError:
        return None


_file_row = WK.file_row


def _read_post(path):
    try:
        with open(path, encoding="utf-8") as f:
            return WK.parse_post_single(f.read(20000))
    except OSError:
        return None


def _batch_clips(bdir, project_dir=None):
    """jobs/<id>/export/[exports/]manifest.json of a batch (or a project's state/) -> clips. A project's item whose
    recipe exports elsewhere (``items/<item>/exports/`` of a vlog, an explainer...) takes its files from the engine's
    collect (``project_dir``), so a finished vlog is made, has its cover and opens in the editor."""
    eng = None
    states = {}
    try:
        db = os.path.join(bdir, "batch.db")
        if os.path.exists(db):
            from .common import read_db
            with read_db(db) as con:
                for jid, st, qc, rv in con.execute("SELECT id, state, qc, review FROM jobs ORDER BY ord, id"):
                    states[jid] = dict(state=st, qc=qc, review=rv)
    except Exception:  # noqa: BLE001
        pass
    out = []
    jobs_dir = os.path.join(bdir, "jobs")
    ids = list(states) or (sorted(os.listdir(jobs_dir)) if os.path.isdir(jobs_dir) else [])
    for jid in ids:
        jdir = os.path.join(jobs_dir, jid)
        # the export stage's manifest: export/exports/ (vstudio.batch stages today), export/ (batches made before)
        man = read_json(os.path.join(jdir, "export", "exports", "manifest.json"), None) or \
            read_json(os.path.join(jdir, "export", "manifest.json"), None) or {}
        job = read_json(os.path.join(jdir, "job.json"), None) or {}
        params = job.get("params") or {}
        files, cover, post = [], None, None
        for e in man.get("exports") or []:
            if not isinstance(e, dict) or not e.get("file"):
                continue
            hits = []
            for dp, _dns, fns in os.walk(os.path.join(jdir, "export")):
                if e["file"] in fns:
                    hits.append(os.path.join(dp, e["file"]))
            if not hits:
                continue
            p = hits[0]
            row = _file_row(p, e)
            if not any(f["aspect"] == row["aspect"] for f in files):
                files.append(row)
            if not cover and e.get("cover") and os.path.exists(os.path.join(os.path.dirname(p), e["cover"])):
                cover = os.path.join(os.path.dirname(p), e["cover"])
            if not post and e.get("post") and os.path.exists(os.path.join(os.path.dirname(p), e["post"])):
                post = _read_post(os.path.join(os.path.dirname(p), e["post"]))
        posts = {}
        if not files and project_dir:
            if eng is None:
                eng = _engine_item_files(project_dir)
            for e in (eng.get(jid) or {}).get("files") or []:
                p = e.get("file")
                if not p or not os.path.isfile(p):
                    continue
                row = _file_row(p, e)
                same = next((f for f in files if f["aspect"] == row["aspect"]), None)
                if same is None:
                    files.append(row)
                elif row.get("platforms"):           # another file of the canvas: its platforms join the kept one's
                    same["platforms"] = list(dict.fromkeys((same.get("platforms") or []) + row["platforms"]))
                if not cover and e.get("cover") and os.path.isfile(e["cover"]):
                    cover = e["cover"]
                if not post and e.get("post") and os.path.isfile(e["post"]):
                    post = _read_post(e["post"])
                # each platform's own post copy (a photo story writes one per platform folder)
                for pf, path in (e.get("posts") or {}).items():
                    if pf not in posts and isinstance(path, str) and os.path.isfile(path):
                        pp = _read_post(path)
                        if pp and (pp.get("title") or pp.get("body")):
                            posts[str(pf).split(":")[0]] = pp
        st = states.get(jid) or {}
        state = st.get("state") or ("done" if files else "queued")
        if not cover:
            sheet = os.path.join(jdir, "preview", "sheet.jpg")
            cover = sheet if os.path.exists(sheet) else None
        # the clip's title: the AI's post title, else the segment's title from the plan, else the job id
        out.append(dict(id=jid, title=clip_title(post, params.get("title"), jid), state=state, qc=st.get("qc"),
                        review=st.get("review"), files=files, cover=cover,
                        post=post or (dict(title=params.get("title") or "", body=params.get("body") or "",
                                           tags=params.get("tags") or []) if params.get("title") else None),
                        duration=next((f["duration"] for f in files if f.get("duration")), None), extra=False,
                        jobdir=jdir, **({"posts": posts} if posts else {})))
    return out


def clip_title(post, picked, jid):
    """One title per clip: the AI-written post title (``post.title``) first, then the title the plan gave the
    segment, and only then the job id (``lesson_part1`` is a file name, not a title)."""
    for t in ((post or {}).get("title"), picked):
        if isinstance(t, str) and t.strip():
            return t.strip()
    return jid


TITLE_MAX = 300                  # the publish board's title cap (calendar.MAX_TITLE)


def list_clips(entry):
    """A history entry (kind batch | project | work, dir) -> clips (the ones she deleted left out: purge.py)."""
    from .purge import hidden_clips
    kind, d = entry["kind"], entry["dir"]
    if kind == "work":
        from .imports import import_clips
        imp = import_clips(d, probe=probe)               # finished videos imported: one clip per imported clip
        out = imp if imp is not None else WK.clips(d, probe=probe)
    elif kind == "project":
        out = _batch_clips(os.path.join(d, "state"), project_dir=d)
    else:
        out = _batch_clips(d)
    _ready(d, out)
    gone = hidden_clips(d)
    return [c for c in out if c["id"] not in gone] if gone else out


def _ready(d, clips):
    """A reviewer approved the clip on a shared review page (share.py): it shows as approved (ready)."""
    from vstudio.project import share
    marks = (read_json(os.path.join(share.owner_dirs(d)[2], "ready.json"), None) or {}).get("clips") or {}
    for c in clips:
        mark = marks.get(c["id"])
        if not mark:
            continue
        if share.is_current(mark):
            if c.get("state") == "done":
                c.update(state="approved", review="approved")
        elif c.get("review") == "approved" or c.get("state") == "approved":
            c["review"] = None
            if c["state"] == "approved":
                c["state"] = "done"
    return clips


def _versioned(c):
    """The clip with its media's versions: each file's ``v`` (a render's key, else its mtime) and ``cover_v``."""
    out = dict(c, files=[dict(f, v=f.get("v") or _ver(f["path"])) for f in c.get("files") or []])
    if c.get("cover"):
        out["cover_v"] = c.get("cover_v") or _ver(c["cover"])
    return out


def _public_clip(c):
    return {k: v for k, v in _versioned(c).items() if k not in ("jobdir", "workdir")}


# ------------------------------------------------------------------ op validation (desk side, before the engine)
def validate_ops(ops):
    need(isinstance(ops, list) and 0 < len(ops) <= 50, "ops: 1-50 edits")
    need(len(json.dumps(ops, ensure_ascii=False)) < 20000, "ops: too large")
    out = []
    for o in ops:
        need(isinstance(o, dict) and o.get("op") in OPS, f"op: {' | '.join(OPS)}")
        for k, v in o.items():
            need(isinstance(k, str) and re.match(r"^[a-z_]{1,24}$", k), "bad op field")
            if isinstance(v, float):
                need(math.isfinite(v), f"{k}: number")
        for k in ("start", "end", "t", "value", "duration"):
            if o.get(k) is not None:
                need(isinstance(o[k], (int, float)) and not isinstance(o[k], bool) and -1 <= o[k] <= 36000, f"{k}: seconds")
        if o["op"] in ("export_add", "export_remove"):
            need(isinstance(o.get("target"), str) and TARGET_RE.match(o["target"]), "target: 3:4 | 9:16 | 16:9 | platform")
        if o["op"] == "effect_add":
            need(isinstance(o.get("effect"), str) and 0 < len(o["effect"]) <= 40, "effect: id")
        if o.get("lang") is not None:
            need(o["op"] == "export_add" and isinstance(o["lang"], str) and re.match(r"^[a-z]{2}(-[a-z]{2})?$", o["lang"]),
                 "lang: a language code (en, zh, fr ...)")
        if o["op"] == "shot_swap":
            need(isinstance(o.get("shot"), int) and not isinstance(o.get("shot"), bool) and 0 <= o["shot"] < 10000,
                 "shot: a shot number")
            need(o.get("source") is None or (isinstance(o["source"], str) and 0 < len(o["source"]) < 4096),
                 "source: a footage file")
            need(o.get("restore") in (None, True, False), "restore: true / false")
        if o.get("words") is not None:
            w = o["words"]
            need(isinstance(w, list) and len(w) == 2 and all(isinstance(x, int) and not isinstance(x, bool) and
                                                             0 <= x < 200000 for x in w) and w[0] <= w[1],
                 "words: [first, last] word indices")
        if o.get("gap") is not None:
            need(isinstance(o["gap"], int) and not isinstance(o["gap"], bool) and 0 <= o["gap"] < 200000, "gap: a word index")
        if o.get("keep") is not None:
            need(isinstance(o["keep"], (int, float)) and not isinstance(o["keep"], bool) and 0 <= o["keep"] <= 5, "keep: seconds")
        if o.get("sig") is not None:
            need(isinstance(o["sig"], str) and re.match(r"^[0-9a-f]{6,40}$", o["sig"]), "sig: the words signature")
        if o.get("why") is not None:
            need(isinstance(o["why"], str) and len(o["why"]) <= 200, "why: text")
        if o["op"] == "voiceover":            # a narration over the clip (engine vstudio.project.outvoice)
            need(o.get("mode") in (None,) + VO_MODES, "mode: intro | full | span")
            need(o.get("source") in (None, "tts", "take"), "source: tts | take")
            for k in ("text", "text_zh", "ask", "voice"):
                need(o.get(k) is None or (isinstance(o[k], str) and len(o[k]) <= 2000), f"{k}: text")
            need(o.get("take") is None or (isinstance(o["take"], str) and 0 < len(o["take"]) < 4096), "take: a file")
            ln = o.get("lines")
            need(ln is None or (isinstance(ln, list) and len(ln) <= 60 and all(
                isinstance(x, dict) and all(isinstance(v, (str, int, float)) and not isinstance(v, bool)
                                            for v in x.values()) for x in ln)), "lines: [{start, end, text, text_zh}]")
            need(o.get("voices") is None or isinstance(o["voices"], dict), "voices: {lang: voice}")
        if o["op"] == "voiceover_remove":
            need(isinstance(o.get("id"), str) and re.match(r"^vo\d{1,6}$", o["id"]), "id: a voice-over id")
        if o["op"] == "override_reset":
            need(isinstance(o.get("key"), str) and re.match(r"^[a-z_]{1,24}(:[\w.-]{1,80})?$", o["key"]),
                 "key: one of her hand edits (overrides[].key)")
        out.append(dict(o))
    return out


_RLOCKS = {}                       # (item, clip) -> the lock its renders take turns on
_RLOCK_GUARD = threading.Lock()


class Outputs:
    """Clip listing + the output editor over the engine's edit model."""

    def __init__(self, data_dir, history, runner=None, bus=None):
        self.dir = os.path.join(data_dir, "outputs")
        self.history, self.runner, self.bus = history, runner, bus
        self._lock = threading.Lock()
        self._list_locks = {}
        self._lists = {}
        self._edited = {}
        self._jobs = {}

    # ---------------------------------------------------------- capability
    def real(self):
        """True when the engine runs (its API version was checked at start: every output verb is there)."""
        return self.runner is not None

    def _cli(self, args, timeout=600, env_extra=None, track=None):
        from .caps import CliError
        try:
            return self.runner.sibling("vstudio.project").json(["output", *args, "--json"], timeout=timeout,
                                                               env_extra=env_extra, track=track)
        except CliError as e:
            doc = getattr(e, "doc", None)
            if isinstance(doc, dict) and doc.get("code"):
                raise EngineMessage(doc) from e
            raise

    def _read(self, act, project, output=None):
        return self._document("list_outputs", project) if act == "list" else self._document("show", project, output)

    def _document(self, action, project, *args, **kwargs):
        """Use the sidecar's already-loaded engine for document operations. The action is always a code
        constant, never request input. Serialize read-modify-write for an owner, just like list reads.
        AI, transcription and rendering still run in cancellable children with their own environments."""
        from vstudio.project import outputs as O
        try:
            with self._list_lock(os.path.realpath(project)):
                r = getattr(O, action)(project, *args, **kwargs)
        except O.OutputError as e:
            raise EngineMessage(dict(e.info)) from e
        return json.loads(json.dumps(r, ensure_ascii=False, default=str))

    def _list_lock(self, key):
        with self._lock:
            return self._list_locks.setdefault(key, threading.RLock())

    def _invalidate_list(self, e):
        # Wait out an in-flight read so it cannot put pre-edit state back in the cache.
        key = os.path.realpath(e["dir"])
        with self._list_lock(key):
            self._lists.pop(key, None)

    def _engine_list(self, e):
        """``output list`` for a project / work folder (cached per owner for a few seconds) -> {abs file: id}."""
        if not self.real() or e["kind"] == "batch":
            return None
        k = os.path.realpath(e["dir"])
        with self._list_lock(k):
            return self._cached_list(e, k)

    def _cached_list(self, e, k):
        hit = self._lists.get(k)
        if hit and time.time() - hit[0] < 5:
            return hit[1]
        try:
            doc = self._read("list", e["dir"])
            m = {os.path.realpath(o["file"]): o["id"] for o in doc.get("outputs") or [] if o.get("file") and o.get("id")}
            self.__dict__.setdefault("_edited", {})[k] = {o["id"] for o in doc.get("outputs") or [] if o.get("id") and o.get("steps")}
        except Exception:  # noqa: BLE001  (an owner the engine does not know: its clips are not editable)
            m = None
        self._lists[k] = (time.time(), m)
        return m

    def _as_published(self, e, cl, *, index=None):
        """A clip edited in the editor goes out as edited: its fresh final renders (``outrender.fresh_finals``)
        stand in for the original files and cover in the listing that publishing, the calendar and the queue read
        (the editor itself keeps editing the original). Edited since the last render: the listing says so
        (``edited_stale``) and keeps the original until the background render is done."""
        # No file can match a published render on a script-only or
        # unfinished project. Do not rediscover all outputs just to return [].
        if not any(c.get("files") for c in cl):
            return cl
        # No document tree means there are no edited renders to substitute.
        # Avoid reading all project jobs again just to find that out.
        if index is None and e.get("kind") == "project":
            from vstudio.project.outputs import edits_root
            if not os.path.exists(edits_root(e["dir"], "project")):
                return cl
        if index is not None:
            m, edited = index
        else:
            m = self._engine_list(e)
            edited = self.__dict__.get("_edited", {}).get(os.path.realpath(e["dir"])) or set()
        if not m or not edited:
            return cl
        from vstudio.project import outrender as R
        for c in cl:
            oid = m.get(os.path.realpath(c["files"][0]["path"])) if c.get("files") else None
            if not oid or oid not in edited:
                continue
            try:
                fin = R.fresh_finals(e["dir"], oid)
            except Exception:  # noqa: BLE001  (the editor can still recover the source, never publish it)
                c["edited_stale"] = True
                continue
            if "primary" not in fin:
                c["edited_stale"] = True
                continue
            # An original alternate aspect has no guarantee that it contains the latest edits.
            files = [dict(c["files"][0])]
            p = fin["primary"]
            for dim in ("w", "h"):
                if p.get(dim):
                    files[0][dim] = p[dim]
            files[0]["aspect"] = WK.aspect_of(p.get("w"), p.get("h")) or files[0].get("aspect")
            # v: the render's key - the file is replaced in place by every render, the player's URL must change
            files[0].update(path=p["file"], duration=p.get("duration") or files[0].get("duration"), v=p.get("key"),
                            sidecars=p.get("sidecars") or [], caption_issues=p.get("caption_issues") or [])
            for tg, r in fin.items():
                if tg == "primary":
                    continue
                asp = WK.aspect_of(r.get("w"), r.get("h")) or tg
                row = dict(path=r["file"], aspect=asp, w=r.get("w"), h=r.get("h"), duration=r.get("duration"),
                           platform=tg, v=r.get("key"), sidecars=r.get("sidecars") or [],
                           caption_issues=r.get("caption_issues") or [])
                k = next((i for i, f in enumerate(files) if i and f.get("aspect") == asp), None)
                if k is None:
                    files.append(row)
                else:
                    files[k] = dict(files[k], **row)
            c["files"] = files
            if p.get("duration"):                   # the edited length (cuts, speed), not the original file's
                c["duration"] = p["duration"]
            cov = (p if p.get("cover") else next((r for r in fin.values() if r.get("cover")), None)) or {}
            c["cover"] = cov.get("cover") or (c.get("cover") if index is None else None)
            if cov.get("cover"):                    # replaced in place by every render too: its URL keys on the render
                c["cover_v"] = cov.get("key")
            c["edited"] = True
        return cl

    # ---------------------------------------------------------- lookup
    def _entry(self, item_id, max_age=3.0):
        return self.history.find(item_id, max_age=max_age)

    # ---------------------------------------------------------- her title for a clip (one title per clip)
    def _titles_path(self):
        return os.path.join(self.dir, "titles.json")

    def _title_key(self, e, clip_id):
        return hashlib.sha1(f"{os.path.realpath(e['dir'])}\0{clip_id}".encode()).hexdigest()[:16]

    def _titled(self, e, cl):
        """Her own title (set in the editor header or on a publish card) wins over the AI's; ``title_custom`` says so."""
        own = read_json(self._titles_path(), None) or {}
        for c in cl:
            t = own.get(self._title_key(e, c["id"])) if isinstance(own, dict) else None
            c["title_custom"] = isinstance(t, str) and bool(t.strip())
            if c["title_custom"]:
                c["title"] = t.strip()
        return cl

    def set_title(self, item_id, clip_id, title):
        """Rename a clip (None / "" = back to the AI's title). Every publish card and platform that has no title of its
        own follows (calendar.decorate reads the clip's title)."""
        need(title is None or (isinstance(title, str) and len(title.strip()) <= TITLE_MAX and "\n" not in title),
             f"title: up to {TITLE_MAX} chars, one line")
        e, c = self._clip(item_id, clip_id)
        auto = next((x["title"] for x in list_clips(e) if x["id"] == clip_id), None)
        with self._lock:
            own = read_json(self._titles_path(), None)
            own = own if isinstance(own, dict) else {}
            k = self._title_key(e, clip_id)
            if title and title.strip() and title.strip() != auto:
                own[k] = title.strip()
            else:
                own.pop(k, None)
            write_json(self._titles_path(), own)
        self._publish(item_id, clip_id)
        if self.bus:
            self.bus.publish("calendar")
        _e, c = self._clip(item_id, clip_id)
        return dict(ok=True, title=c["title"], title_custom=c["title_custom"])

    def clips(self, item_id):
        # only the entry's kind and folder are read here (they never change for an id): a listing up to 30 s old will
        # do. All projects asks for 200+ projects' clips at start-up; a fresh listing every 3 s made that 12 s.
        e = self._entry(item_id, max_age=30.0)
        cl = self._titled(e, self._as_published(e, list_clips(e)))
        self.history.allow_media([f["path"] for c in cl for f in c["files"]] + [c["cover"] for c in cl if c.get("cover")])
        if e["kind"] == "project":                   # the platforms each was made for: a missing one shows as not made
            for c in cl:
                c["targets"] = _targets(e["dir"], c["id"])
        return dict(item=item_id, kind=e["kind"], clips=[_public_clip(c) for c in cl],
                    confirm=WK.confirmations(e["dir"]) if e["kind"] == "work" else [])

    # ---------------------------------------------------------- the making, piece by piece (work-in-progress tiles)
    MEDIA_KINDS = ("image", "images", "video", "videos", "audio", "sheet")

    def pieces(self, item_id):
        """What a project's run has made so far, as the recipe declares it (each stage's ``wip`` files while it runs,
        each finished stage's ``preview``, a waiting checkpoint's options): ``vstudio.project`` ``Project.pieces``,
        media only, in recipe order, per item. A batch / work folder: none."""
        e = self._entry(item_id)
        out = []
        if e["kind"] == "project":
            try:
                from vstudio.project.core import Project
                doc = Project(e["dir"]).pieces()
            except Exception:  # noqa: BLE001  (a project mid-write: nothing to show yet)
                doc = dict(items=[])
            titles = {c["id"]: c["title"] for c in list_clips(e)}
            for it in doc.get("items") or []:
                for p in it.get("pieces") or []:
                    if p.get("kind") not in self.MEDIA_KINDS or not p.get("path"):
                        continue
                    out.append(dict(p, job=it["id"], title=titles.get(it["id"]) or it["id"], job_state=it.get("state")))
        self.history.allow_media([p["path"] for p in out])
        return dict(item=item_id, kind=e["kind"], pieces=out)

    def _clip(self, item_id, clip_id):
        need(isinstance(clip_id, str) and WK.CLIP_ID_RE.match(clip_id) and ".." not in clip_id, "bad clip id")
        e = self._entry(item_id)
        for c in self._titled(e, list_clips(e)):
            if c["id"] == clip_id:
                return e, c
        raise KeyError(f"no clip {clip_id}")

    def _output_id(self, e, c):
        """The engine's output id for the clip's primary file (None: the engine keeps no edit document for it)."""
        m = self._engine_list(e)
        if not m or not c["files"]:
            return None
        return m.get(os.path.realpath(c["files"][0]["path"]))

    def _owned(self, e, c):
        """The engine's output id, or ``not-editable`` (a clip of an owner the engine does not edit)."""
        oid = self._output_id(e, c)
        if not oid:
            raise EngineMessage(NOT_EDITABLE)
        return oid

    # ---------------------------------------------------------- the clip facts both paths share
    def _base(self, e, c):
        main = c["files"][0] if c["files"] else None
        file = main["path"] if main else None
        info = probe(file) if file else {}
        dur = (main or {}).get("duration") or info.get("duration") or c.get("duration") or 0
        from .timeline import transcript_path            # 「听一遍这条片子」 keeps its words in the desk data dir
        words = _asr_for(file, c.get("workdir") or (os.path.join(e["dir"], "work", "clips", c.get("letter") or "")
                                                     if c.get("letter") else None),
                         extra=[transcript_path(os.path.dirname(self.dir), file)]) if file else []
        dur = dur or (words[-1]["te"] if words else 0)
        jobdir = c.get("jobdir")
        captions, mode = [], "flattened"
        if jobdir:
            cues = read_json(os.path.join(jobdir, "compose", "cues.json"), None)
            rows = cues.get("cues") if isinstance(cues, dict) else cues
            for i, q in enumerate(rows or []):
                if isinstance(q, dict):
                    txt = q.get("text") if isinstance(q.get("text"), str) else "".join(q.get("lines") or [])
                    captions.append(dict(id=str(q.get("i", i)), start=q.get("start", q.get("t0", 0)),
                                         end=q.get("end", q.get("t1", 0)), text=txt))
            mode = "pipeline" if captions else "flattened"
            if not words:
                words = _words_from_asr(read_json(os.path.join(jobdir, "compose", "out", "final.mp4.asr.json"), None))
        if not words and file:
            words = _mapped_words(file, dur)
        return dict(id=c["id"], title=c["title"], title_custom=bool(c.get("title_custom")), state=c["state"], file=file,
                    files=_versioned(c)["files"], cover=c.get("cover"), cover_v=_versioned(c).get("cover_v"),
                    post=c.get("post"), duration=dur, fps=(main or {}).get("fps") or info.get("fps") or 30,
                    w=(main or {}).get("w") or info.get("w"), h=(main or {}).get("h") or info.get("h"),
                    words=words, captions=captions, mode=mode,
                    safe_box=(main or {}).get("safe_box"), caption_box=(main or {}).get("caption_box"))

    def _normalise(self, base, eng, item_id, words=None):
        """Engine ``show`` (or the desk state) + the clip facts -> the desk document."""
        out = dict(base, item=item_id)
        o = eng.get("output") or {}
        st = eng.get("state") or {}
        tl = eng.get("timeline") or {}
        dur = o.get("duration") or base["duration"]
        segs = tl.get("segments") or []
        trim = st.get("trim") or [None, None]
        out["trim"] = None if not trim or trim == [None, None] else dict(
            start=trim[0] if trim[0] is not None else 0, end=trim[1] if trim[1] is not None else dur)
        cuts = []
        for i, c in enumerate(st.get("cuts") or []):
            if isinstance(c, dict):
                cuts.append(dict(start=c.get("start"), end=c.get("end"), index=i, **({"why": c["why"]} if c.get("why") else {})))
            elif isinstance(c, (list, tuple)) and len(c) >= 2:      # the engine's state: [start, end, why]
                why = str(c[2]).split(";")[0].strip() if len(c) > 2 and c[2] else ""
                cuts.append(dict(start=c[0], end=c[1], index=i, **({"why": why} if why else {})))
        if not cuts and len(segs) > 1:
            cuts = [dict(start=a[1], end=b[0], index=i) for i, (a, b) in enumerate(zip(segs, segs[1:])) if b[0] - a[1] > 0.02]
        out["cuts"] = cuts
        if eng.get("captions") is not None:
            out["captions"] = [dict(id=str(c.get("id")), start=c.get("start"), end=c.get("end"), text=c.get("text"),
                                    added=bool(c.get("added")), removed=bool(c.get("removed")),
                                    **({"review_text": c["review_text"]} if "review_text" in c else {}))
                               for c in eng["captions"] if isinstance(c, dict)]
        out["caption_style"] = (st.get("captions") or {}).get("style") or {}
        effs = eng.get("effects") if eng.get("effects") is not None else st.get("effects") or []
        out["effects"] = [dict(id=x.get("id"), effect=x.get("effect"), start=x.get("start"), end=x.get("end"),
                               params=x.get("params") or {},
                               label=x.get("label") or self._effect_label(x.get("effect"))) for x in effs]
        out["speed"] = st.get("speed") or 1.0
        out["title_band"] = st.get("title")
        out["cover_edit"] = st.get("cover")
        out["exports"] = st.get("exports") or []
        hist = eng.get("history") or {}
        out["steps"] = [dict(id=s_.get("id"), at=s_.get("at"), by=s_.get("by"), describe=s_.get("describe") or [],
                             reverted=bool(s_.get("reverted")), revert_of=s_.get("revert_of"))
                        for s_ in hist.get("steps") or []]
        out["chat"] = [_public_turn(t) for t in eng.get("chat") or [] if isinstance(t, dict)]
        # her hand edits the AI keeps (engine overrides): each with "Reset to AI version" (op override_reset)
        out["overrides"] = [dict(key=x.get("key"), label=x.get("label"), at=x.get("at"), added=bool(x.get("added")))
                            for x in eng.get("overrides") or [] if isinstance(x, dict) and x.get("key")]
        out["undo"], out["redo"] = hist.get("undo", len(out["steps"])), hist.get("redo", 0)
        out["renders"] = eng.get("renders") or []
        out["caps"] = eng.get("caps") or {}
        out["caps_notes"] = eng.get("caps_notes") or []
        out["warnings"] = eng.get("warnings") or []
        out["mode"] = o.get("mode") or base["mode"]
        out["duration"] = dur
        out["fps"] = o.get("fps") or base["fps"]
        if words:
            out["words"] = words
        out["waveform"] = waveform(out["words"], dur)
        out["words_sig"] = eng.get("words_sig")
        out["marks"] = eng.get("marks") if isinstance(eng.get("marks"), list) else []
        out["caps"].setdefault("cut_words", bool(out["words"]) and out["caps"].get("cut", True) is not False)
        out["caps"].setdefault("cut_strategy", "remaster" if out["mode"] == "pipeline" else "hard")
        for s_, raw in zip(out["steps"], hist.get("steps") or []):
            if raw.get("retimed"):
                s_["retimed"] = raw["retimed"]
            if raw.get("note"):
                s_["note"] = raw["note"]
        return out

    def show(self, item_id, clip_id):
        e, c = self._clip(item_id, clip_id)
        base = self._base(e, c)
        oid = self._output_id(e, c)
        doc = self._engine_doc(base, item_id, oid, e) if oid else self._unowned_doc(e, c, base, item_id, clip_id)
        if e["kind"] == "work":
            wrec = read_json(WK.record_path(e["dir"]), {}) or {}
            rec = wrec.get("recording")
            if isinstance(rec, dict) and rec.get("session"):
                doc["title"] = wrec.get("title") or doc.get("title")
                sess = read_json(os.path.join(e["dir"], "session.json"), {}) or {}
                doc["recording"] = dict(session=rec["session"], dir=e["dir"], script=bool(rec.get("script")),
                                        group=rec.get("group") or sess.get("group"), created=rec.get("created"),
                                        studio=sess.get("studio", True) is not False,
                                        screen=bool((sess.get("tracks") or {}).get("screen")),
                                        finished=rec.get("finished") or None)
        doc.setdefault("pickups", [])
        doc["targets"] = _targets(e["dir"], clip_id) if e["kind"] == "project" else []
        paths = [f["path"] for f in doc.get("files") or []] + [doc.get("cover")] + \
            [r.get("file") for r in doc.get("renders") or []]
        self.history.allow_media([p for p in paths if p])
        return doc

    def _engine_doc(self, base, item_id, oid, e):
        eng = self._read("show", e["dir"], oid)
        paths = eng.get("paths") or {}
        tr = read_json(paths.get("transcript") or os.path.join(paths.get("dir") or "/nonexistent", "transcript.json"), None)
        efile = (eng.get("output") or {}).get("file")
        if efile and base["file"] and os.path.realpath(efile) != os.path.realpath(base["file"]) and os.path.isfile(efile):
            # a pickup was spliced in: the clip plays (and is edited on) the spliced file
            base = dict(base, file=efile, duration=(eng.get("output") or {}).get("duration") or base["duration"],
                        files=[dict(base["files"][0], path=efile, duration=(eng.get("output") or {}).get("duration"))]
                        + base["files"][1:])
        words = [dict(w=w["w"], t=w["t"], te=w["te"], **({"p": w["p"]} if w.get("p") is not None else {}))
                 for w in _heard((tr or {}).get("words") or [], (eng.get("output") or {}).get("duration")
                                 or base["duration"])] if isinstance(tr, dict) else None
        doc = self._normalise(base, eng, item_id, words or None)
        doc.update(engine="real", output_id=oid, pickups=eng.get("pickups") or [], imported=eng.get("imported"))
        return doc

    def _unowned_doc(self, e, c, base, item_id, clip_id):
        """A clip the engine keeps no edit document for (a plain vstudio.batch folder): it plays, nothing is editable."""
        eng = dict(output=dict(mode=base["mode"], duration=base["duration"], fps=base["fps"]),
                   caps=dict(_READ_ONLY_CAPS, mode=base["mode"]), caps_notes=[NOT_EDITABLE],
                   history=dict(steps=[], undo=0, redo=0))
        doc = self._normalise(base, eng, item_id)
        doc.update(engine="none", output_id=None)
        return doc

    # ---------------------------------------------------------- pickups (补录)
    @staticmethod
    def recordings_root():
        try:
            from vstudio.batch.clients import home
            return os.path.join(home(), "recordings")
        except ImportError:
            return os.path.join(os.path.expanduser(os.environ.get("VSTUDIO_HOME") or "~/.config/vstudio"), "recordings")

    def pickup(self, item_id, clip_id, session_dir, at_word=None, replace=None, sig=None):
        """Splice a pickup recorded with the recorder (``session_dir``, a session under the recordings folder) into
        the clip: before transcript word ``at_word``, or in place of words ``replace`` [i0, i1] (``sig`` = the
        words_sig they were picked from). One undo step (``vstudio.project output pickup``) -> the clip document."""
        e, c = self._clip(item_id, clip_id)
        need(isinstance(session_dir, str) and os.path.isabs(session_dir), "session_dir: a recorder session")
        root = os.path.realpath(self.recordings_root())
        real = os.path.realpath(session_dir)
        need(real.startswith(root + os.sep) and os.path.isfile(os.path.join(real, "session.json")),
             "session_dir: a recorder session")
        need((at_word is None) != (replace is None), "at_word or replace")
        if at_word is not None:
            need(isinstance(at_word, int) and not isinstance(at_word, bool) and 0 <= at_word <= 100000, "at_word: a word index")
        if replace is not None:
            need(isinstance(replace, list) and len(replace) == 2 and all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in replace)
                 and replace[0] <= replace[1], "replace: [first word, last word]")
        need(sig is None or (isinstance(sig, str) and re.match(r"^[0-9a-f]{6,40}$", sig)), "sig")
        self._adopt_on_first_edit(e)
        oid = self._output_id(e, c)
        if not oid:
            raise EngineMessage(_m("pickup-engine", "pickups need the video engine on this Mac", "补录需要本机的视频引擎"))
        args = ["pickup", "--project", e["dir"], "--output", oid, "--src", real]
        args += ["--at-word", str(at_word)] if at_word is not None else ["--replace", json.dumps(replace)]
        if sig:
            args += ["--sig", sig]
        r = self._cli(args, timeout=1800)
        self._invalidate_list(e)
        self._publish(item_id, clip_id)
        return dict(ok=True, step=r.get("step"), pickup=r.get("pickup"), doc=self.show(item_id, clip_id))

    # ---------------------------------------------------------- edit / undo / redo / render
    # ---------------------------------------------------------- the edit for editing software (engine nle.py)
    def _nle_args(self, fmt, media, to_app):
        need(fmt in NLE_FORMATS, f"format: {' | '.join(NLE_FORMATS)}")
        need(media in ("link", "copy"), "media: link | copy")
        need(to_app in (None, True, False), "to_app: true / false")
        return ["--format", fmt, "--media", media] + (["--to-app"] if to_app else [])

    def nle(self, item_id, clip_id, fmt, media="link", to_app=False):
        """One clip's edit as a Premiere / Resolve XML, a 剪映 / CapCut draft or an OTIO timeline (engine ``output nle``)
        -> {ok, format, dir, main, files, notes, cues, clips, in_app}. Only the engine can: its cuts, speed, levels and
        captions are the edit document's."""
        args = self._nle_args(fmt, media, to_app)
        e, c = self._clip(item_id, clip_id)
        oid = self._output_id(e, c)
        if not oid:
            raise EngineMessage(_m("nle-needs-engine", "this clip cannot go to editing software yet (open it in the "
                                   "editor once, then try again)", "这条还不能导出到剪辑软件（先在编辑器里打开一次再试）"))
        self._adopt_on_first_edit(e)
        return self._cli(["nle", "--project", e["dir"], "--output", oid] + args, timeout=900)

    def nle_all(self, item_id, fmt, media="link", to_app=False):
        """Every clip of a project, each its own timeline, in one folder -> {ok, format, dir, outputs, failed}."""
        args = self._nle_args(fmt, media, to_app)
        e = self._entry(item_id)
        need(e["kind"] in ("project", "work"), "only a project or a work folder")
        if not self._engine_list(e):
            raise EngineMessage(_m("nle-needs-engine", "nothing here can go to editing software yet",
                                   "这里还没有可以导出到剪辑软件的成片"))
        self._adopt_on_first_edit(e)
        return self._cli(["nle", "--project", e["dir"], "--all"] + args, timeout=1800)

    def _adopt_on_first_edit(self, e):
        """「转成项目」 happens transparently: a plain work folder gets its record on the first edit."""
        if e["kind"] == "work" and not os.path.exists(WK.record_path(e["dir"])):
            try:
                self.history.adopt(e["id"])
            except Exception:  # noqa: BLE001  (read-only folder: the edit log lives in the desk data dir anyway)
                pass

    def edit(self, item_id, clip_id, ops, by="user", turn=None, note=None):
        e, c = self._clip(item_id, clip_id)
        ops = validate_ops(ops)
        need(by in ("user", "you", "ai"), "by: user | you | ai")
        need(note is None or (isinstance(note, str) and len(note) <= 200), "note: text")
        need(turn is None or (isinstance(turn, str) and TURN_RE.match(turn)), "turn: a chat turn id")
        self._adopt_on_first_edit(e)
        oid = self._owned(e, c)
        author = "ai" if by == "ai" else "user"
        try:
            r = self._document("edit", e["dir"], oid, ops, by=author, note=note or None, turn=turn)
        except EngineMessage as m:                       # the engine transcribed other words: cut by time
            if m.doc.get("code") != "stale-words" or not all(o.get("start") is not None for o in ops if o.get("words")):
                raise
            plain = [{k: v for k, v in o.items() if k not in ("words", "sig")} for o in ops]
            r = self._document("edit", e["dir"], oid, plain, by=author, note=note or None, turn=turn)
        self._invalidate_list(e)
        self._publish(item_id, clip_id)
        return dict(ok=True, step=r.get("step"), values=r.get("values"), warnings=r.get("warnings") or [])

    # ---------------------------------------------------------- export (final renders with progress events)
    def export(self, item_id, clip_id, targets, watermark=None):
        """Render the final versions for ``targets`` in the background; progress goes out as ``output-render``
        events {job, event target-start | stage-done | target-done | render-done | stopped | failed, target, stage,
        progress}. Engine: ``output render --quality final --targets ... --json-events``."""
        need(isinstance(targets, list) and 0 < len(targets) <= 12 and
             all(isinstance(x, str) and (x == "primary" or TARGET_RE.match(x)) for x in targets),
             "targets: primary | platform[:orientation] list")
        e, c = self._clip(item_id, clip_id)
        job = hashlib.sha1(f"{item_id}{clip_id}{time.time()}".encode()).hexdigest()[:10]
        stop = threading.Event()
        self._jobs[job] = dict(stop=stop, proc=None, item=item_id, clip=clip_id)
        threading.Thread(target=self._export_run, args=(job, e, c, item_id, clip_id, list(targets), stop, watermark),
                         daemon=True).start()
        return dict(ok=True, job=job, targets=targets)

    def _render_lock(self, item_id, clip_id):
        with _RLOCK_GUARD:
            return _RLOCKS.setdefault((item_id, clip_id), threading.Lock())

    def export_stop(self, job):
        need(isinstance(job, str) and re.match(r"^[0-9a-f]{10}$", job), "job: an export id")
        j = self._jobs.get(job)
        if not j:
            raise KeyError(f"no export {job}")
        j["stop"].set()
        if j.get("proc") is not None:
            from .proc import kill_tree
            try:
                kill_tree(j["proc"])
            except OSError:
                pass
        return dict(ok=True, job=job)

    def _export_run(self, job, e, c, item_id, clip_id, targets, stop, watermark=None):
        def emit(ev):
            if self.bus:
                self.bus.publish("output-render", item=item_id, clip=clip_id, job=job,
                                 **{k: v for k, v in ev.items() if k in ("event", "target", "stage", "progress", "file",
                                                                       "duration", "cached", "error", "stage_progress")})
        lk = self._render_lock(item_id, clip_id)
        lk.acquire()                                       # one render of a clip at a time: a background render and
        try:                                               # her Export queue up instead of writing the same stages
            if stop.is_set():
                emit(dict(event="stopped"))
                return
            oid = self._output_id(e, c)
            if not oid:
                emit(dict(event="failed", error=NOT_EDITABLE["message"]))
                return
            r = self.runner.sibling("vstudio.project")
            cmd = [r.python, "-m", "vstudio.project", "output", "render", "--project", e["dir"], "--output", oid,
                   "--quality", "final", "--targets", ",".join(targets), "--json-events", "--json"]
            if watermark is not None:                 # her choice for this export; absent = her default
                cmd += ["--watermark", "on" if watermark else "off"]
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=r.env,
                                 stdin=subprocess.DEVNULL)
            self._jobs[job]["proc"] = p
            for line in p.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict) and ev.get("event"):
                    if ev.get("file"):
                        self.history.allow_media([ev["file"]])
                    emit(ev)
            p.wait()
            if stop.is_set():
                emit(dict(event="stopped"))
            elif p.returncode != 0:
                emit(dict(event="failed", error=f"render exited {p.returncode}"))
            self._publish(item_id, clip_id)
        except Exception as ex:  # noqa: BLE001
            emit(dict(event="failed", error=str(ex)[:300]))
        finally:
            lk.release()
            self._jobs.pop(job, None)

    # ---------------------------------------------------------- one earlier step, later ones kept
    def revert(self, item_id, clip_id, step_id):
        """Cancel ONE earlier step (engine ``output revert --step``): recorded as a new undoable step; refused with
        ``revert-conflict`` when a later step builds on it."""
        need(isinstance(step_id, str) and re.match(r"^[\w.:-]{1,80}$", step_id), "step: a history step id")
        e, c = self._clip(item_id, clip_id)
        oid = self._owned(e, c)
        r = self._document("revert", e["dir"], oid, step_id)
        self._invalidate_list(e)
        self._publish(item_id, clip_id)
        return dict(ok=True, step=r.get("step"), reverted=step_id)

    # ---------------------------------------------------------- the clip's chat transcript (history = the chat)
    def chat_add(self, item_id, clip_id, turn):
        need(isinstance(turn, dict), "add: a turn object")
        e, c = self._clip(item_id, clip_id)
        clean = _clean_turn(turn)
        oid = self._owned(e, c)
        r = self._document("chat_add", e["dir"], oid, clean)
        return dict(ok=True, turn=_public_turn(r.get("turn") or {}))

    def chat_update(self, item_id, clip_id, turn_id, patch):
        need(isinstance(turn_id, str) and TURN_RE.match(turn_id), "turn: a chat turn id")
        need(isinstance(patch, dict), "set: an object")
        e, c = self._clip(item_id, clip_id)
        clean = _clean_turn(patch)
        oid = self._owned(e, c)
        r = self._document("chat_update", e["dir"], oid, turn_id, clean)
        return dict(ok=True, turn=_public_turn(r.get("turn") or {}))

    def undo(self, item_id, clip_id, steps=1, redo=False):
        e, c = self._clip(item_id, clip_id)
        need(isinstance(steps, int) and not isinstance(steps, bool) and 0 < steps <= 200, "steps: 1-200")
        oid = self._owned(e, c)
        try:
            for _ in range(steps):
                self._document("redo" if redo else "undo", e["dir"], oid)
        finally:
            self._invalidate_list(e)
        self._publish(item_id, clip_id)
        return dict(ok=True)

    def render(self, item_id, clip_id, quality="preview", targets="primary", with_ops=None):
        e, c = self._clip(item_id, clip_id)
        need(quality in ("preview", "final"), "quality: preview | final")
        need(isinstance(targets, str) and re.match(r"^[a-z0-9:,_-]{1,200}$", targets), "targets: primary | all | list")
        ops = None
        if with_ops is not None:                         # before / after preview of ops that are not applied
            ops = validate_ops(with_ops)
            need(quality == "preview", "with_ops: preview only")
        oid = self._owned(e, c)
        if ops is not None:
            r = self._cli(["render", "--project", e["dir"], "--output", oid, "--quality", "preview", "--targets",
                           "primary", "--with-ops", json.dumps(ops, ensure_ascii=False)], timeout=3600)
            files = [dict(target=x.get("target"), file=x.get("file"), cover=x.get("cover"), duration=x.get("duration"))
                     for x in r.get("targets") or []]
            self.history.allow_media([f[k] for f in files for k in ("file", "cover") if f.get(k)])
            return dict(ok=True, targets=files, compare=True)
        with self._render_lock(item_id, clip_id):     # one render of a clip at a time (they share stage files)
            r = self._cli(["render", "--project", e["dir"], "--output", oid, "--quality", quality, "--targets",
                           targets], timeout=3 * 3600)
        files = [dict(target=x.get("target"), file=x.get("file"), cover=x.get("cover"), cached=x.get("cached"))
                 for x in r.get("targets") or []]
        self.history.allow_media([f["file"] for f in files if f.get("file")])
        self._publish(item_id, clip_id)
        return dict(ok=True, targets=files, seconds=r.get("seconds"))

    # ---------------------------------------------------------- a recording's Finish
    def finish(self, item_id, clip_id, platforms=None):
        """Finish a recorded take in place (the editor's 「Finish」): the take is already transcribed and cleaned, so
        nothing is transcribed again and no second project is made. Captions from its transcript, a version in each
        platform's own shape (a landscape take: 9:16 for Shorts / TikTok / Reels, 16:9 for YouTube), one final render
        of every version, then the recording is marked finished: one row, Ready to post.
        -> {ok, ops, targets, finished}"""
        e, c = self._clip(item_id, clip_id)
        need(e["kind"] == "work", "finish: only a recording can be finished here")
        rp = WK.record_path(e["dir"])
        rec = (read_json(rp, {}) or {}).get("recording")
        need(isinstance(rec, dict) and rec.get("session"), "finish: only a recording can be finished here")
        plats = platforms or []
        need(isinstance(plats, list) and len(plats) <= 30 and all(isinstance(x, str) and re.match(r"^[a-z0-9:_-]{1,40}$", x)
                                                                     for x in plats), "platforms: platform ids")
        doc = self.show(item_id, clip_id)
        ops = finish_ops(doc, plats)
        if ops:
            self.edit(item_id, clip_id, ops, by="you", note="finish")
        r = self.render(item_id, clip_id, "final", "all")
        wrec = read_json(rp, {}) or {}
        when = time.strftime("%Y-%m-%dT%H:%M:%S")
        if isinstance(wrec.get("recording"), dict):
            wrec["recording"]["finished"] = when
            write_json(rp, wrec)
        self._publish(item_id, clip_id)
        return dict(ok=True, ops=ops, targets=r.get("targets") or [], finished=when)

    def style_plan(self, item_id, clip_id, files, cues, ai):
        import tempfile
        from . import aichoice
        doc = self.show(item_id, clip_id)
        if not isinstance(files, list) or len(files) > 12 or not all(
                isinstance(p, str) and os.path.isabs(p) and os.path.isfile(p) for p in files):
            raise ValueError("Choose up to 12 local images or videos")
        if not isinstance(cues, list) or not cues or not all(
                isinstance(c, dict) and isinstance(c.get("text"), str)
                and 0 <= c["start"] < c["end"] <= doc["duration"] + .01 for c in cues):
            raise ValueError("Expected timed captions")
        os.makedirs(self.dir, exist_ok=True)
        work = tempfile.mkdtemp(dir=self.dir, prefix="visuals-")
        keep = set()
        request = os.path.join(work, "request.json")
        try:
            with open(request, "w", encoding="utf8") as f:
                json.dump(dict(files=files, duration=doc["duration"], cues=cues, ai=ai,
                               audio_source=doc.get("file") if ai else None), f)
            choice = aichoice.read_project(self._entry(item_id)["dir"]) if ai else None
            result = self.runner.sibling("vstudio.style_assist").json([request], timeout=600,
                                                                      env_extra=aichoice.env(choice))
            keep = {effect["params"]["file"] for effect in result["effects"] if effect["effect"] == "media-insert"}
            self.history.allow_media(list(keep))
            return result
        finally:
            # Only normalized images needed for playback survive this request.
            for folder, _, names in os.walk(work, topdown=False):
                for name in names:
                    path = os.path.join(folder, name)
                    if path not in keep:
                        os.unlink(path)
                if not os.listdir(folder):
                    os.rmdir(folder)

    # ---------------------------------------------------------- live skip preview of pending transcript cuts
    def preview_edl(self, item_id, clip_id, ops):
        """The kept ranges if ``ops`` (pending cuts) were applied - the same snapping and segment rules as the
        render, nothing written (engine ``output preview-edl``): {keep [[a, b]], cuts [[a, b]], duration,
        source_duration, dropped}."""
        ops = validate_ops(ops) if ops else []
        e, c = self._clip(item_id, clip_id)
        oid = self._owned(e, c)
        r = self._document("preview_edl", e["dir"], oid, ops)
        return dict(ok=True, keep=r.get("keep") or [], cuts=r.get("cuts") or [], duration=r.get("duration"),
                    source_duration=r.get("source_duration"), dropped=r.get("dropped") or [], engine="real")

    # ---------------------------------------------------------- 让 AI 改 (natural language -> proposed ops)
    # ---------------------------------------------------------- a chat edit's live transcript (its progress bar)
    LIVE_RE = re.compile(r"^[0-9a-f]{10,12}$")

    def live_path(self, live):
        """``<outputs>/live/<id>.jsonl``: one chat edit's (or one project-level ask's) transcript - the engine's steps
        (``stage``: start / read / think / check / done, ``error``) and the model CLI's own stream (agentlog), read by
        GET /api/live/ask/<id>. None for no / a bad id."""
        if not (isinstance(live, str) and self.LIVE_RE.match(live)):
            return None
        d = os.path.join(self.dir, "live")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, f"{live}.jsonl")

    def _prune_live(self):
        d = os.path.join(self.dir, "live")
        try:
            for n in os.listdir(d):
                f = os.path.join(d, n)
                if time.time() - os.path.getmtime(f) > 2 * 86400:
                    os.remove(f)
        except OSError:
            pass

    def asking(self, live):
        return live in self.__dict__.get("_asks", {})

    def stop_ask(self, live):
        """Stop: the engine call (and the model CLI it started) is killed; the request then fails quietly."""
        need(isinstance(live, str) and self.LIVE_RE.match(live), "bad ask id")
        track = self.__dict__.get("_asks", {}).get(live)
        from .caps import kill_tracked
        n = kill_tracked(track) if track else 0
        from .live import emit_engine
        if track is not None:
            emit_engine(self.live_path(live), "stop", "stopped", data=dict(by="you"))
        return dict(ok=True, killed=n)

    def ask(self, item_id, clip_id, prompt, context=None, live=None):
        """``live``: an id the desk made for this request; its steps and the model's streamed lines go to
        :meth:`live_path` while it runs (the chat bubble's progress bar and log)."""
        need(live is None or (isinstance(live, str) and self.LIVE_RE.match(live)), "live: an id")
        from .live import emit_engine
        path = self.live_path(live) if live else None
        track = []
        if live:
            self._prune_live()
            self.__dict__.setdefault("_asks", {})[live] = track
        emit_engine(path, "stage", "start", data=dict(stage="start"))
        try:
            r = self._ask(item_id, clip_id, prompt, context, path, track)
        except BaseException as ex:
            doc = getattr(ex, "doc", None)
            code = doc.get("code") if isinstance(doc, dict) else None
            emit_engine(path, "error", str(ex)[:300] or "failed", data=dict(code=code or "ask-failed"))
            raise
        finally:
            if live:
                self.__dict__.get("_asks", {}).pop(live, None)
        emit_engine(path, "stage", f"done · {len(r.get('proposals') or [])} change(s)",
                    data=dict(stage="done", n=len(r.get("proposals") or []), provider=r.get("provider"),
                              model=r.get("model"), seconds=r.get("seconds")))
        return r

    def _ask(self, item_id, clip_id, prompt, context, path, track):
        from .live import emit_engine
        need(isinstance(prompt, str) and 0 < len(prompt.strip()) <= 500, "prompt: 1-500 chars")
        context = _check_context(context)
        e, c = self._clip(item_id, clip_id)
        oid = self._output_id(e, c)
        t0 = time.time()
        said = self._remake_asked(item_id, clip_id, e, prompt)
        if said:                     # "follow the subject" / "rewrite the post copy": the real action, not a guess
            r = dict(summary=None, proposals=[], dropped=[], warnings=said, engine="desk", provider=None,
                     context=context, cost_usd=0.0, seconds=round(time.time() - t0, 2), remake=True)
            r["turn"] = self._record_ask(e, clip_id, prompt, context, r, oid)
            return r
        if not oid:
            raise EngineMessage(NOT_EDITABLE)
        try:
            return self._engine_ask(e, oid, prompt, context, path, track, t0)
        except EngineMessage as m:
            if m.doc.get("code") not in ("llm-failed", "llm-bad-json"):
                raise
            note = m.doc                                  # no working model: the engine's own rules still help
        emit_engine(path, "stage", "the AI did not answer: simple rules instead",
                    data=dict(stage="rules", code=note.get("code")))
        r = self._engine_ask(e, oid, prompt, context, path, track, t0, provider="none")
        p = note.get("params") or {}
        r.update(warnings=[note] + list(r.get("warnings") or []),
                 failed=dict(provider=p.get("provider"), code=_failure_code(p.get("error"))))
        return r

    def _engine_ask(self, e, oid, prompt, context, path, track, t0, provider=None):
        """``output ai`` (``provider="none"``: the engine's rule proposals, no model) -> the chat reply."""
        from .live import AGENT_ENV
        extra = (["--context", json.dumps(context)] if context else []) + (["--provider", provider] if provider else [])
        r = self._cli(["ai", "--project", e["dir"], "--output", oid, "--instruction", prompt, *extra], timeout=600,
                      env_extra={AGENT_ENV: path} if path else None, track=track)
        props = [dict(id=f"p{i + 1}", op=p.get("normalized") or p.get("op"), describe=p.get("describe"),
                      why=p.get("why")) for i, p in enumerate(r.get("proposed") or []) if isinstance(p, dict)]
        out = dict(summary=r.get("summary"), proposals=props, dropped=r.get("dropped") or [],
                   warnings=r.get("warnings") or [], engine="real", provider=r.get("provider"),
                   model=r.get("model"), routed=r.get("routed"), fallback=r.get("fallback"),
                   cost_usd=r.get("cost_usd"), seconds=r.get("seconds") or round(time.time() - t0, 2),
                   context=r.get("context", context), turn=r.get("turn"))
        if not out["turn"]:
            out["turn"] = self._record_ask(e, None, prompt, context, out, oid)
        if r.get("route") == "launch-kit":                # a launch film: changed in the kit, not here
            out["route"], out["kit"] = "launch-kit", r.get("kit")
            self._kit_rerender(e, oid, out)
        return out

    def _kit_rerender(self, e, oid, out):
        """The clip chat asked a launch-kit film for a change of the film itself (vstudio.project.outkit): the engine
        planned it as launch.config.yaml keys (``kit.patch``). Act at once like any chat change: write them into the
        kit's config and run the project again in the background - the kit's render stage watches that file, so every
        size and language of the film is rendered again. The reply says what changed (the turn's messages)."""
        kit = out.get("kit") or {}
        if not kit.get("patch"):
            return
        ap = getattr(self, "autopilot", None)
        if ap is None or ap.runner is None:
            return
        msgs = list(out.get("warnings") or [])
        if pilot.running(e["dir"]) or pilot.queued(e["dir"]):
            msgs.append(_m("kit-busy", "The project is making something right now; ask again when it has finished.",
                           "项目正在制作中，做完后再说一次。"))
        else:
            try:
                done = self._cli(["kit", "--project", e["dir"], "--output", oid, "--set", json.dumps(kit["patch"])])
                kit.update(applied=True, backup=done.get("backup"))
                ap._resume(e["dir"])
                if self.bus:
                    self.bus.publish("batches")
                msgs.append(_m("kit-rerender", "Rendering the launch films again with these settings (every size "
                                               "and language); this clip updates when they are done.",
                               "正在用新设置重新渲染发布成片（所有尺寸和语言），完成后这条会自动更新。"))
            except EngineMessage as m:
                msgs.append(m.doc)
        out["warnings"] = msgs
        if out.get("turn"):
            try:
                self._cli(["chat", "--project", e["dir"], "--output", oid, "--turn", out["turn"], "--set",
                           json.dumps({"warnings": msgs}, ensure_ascii=False)])
            except Exception:  # noqa: BLE001  (the reply still says it; the transcript keeps the plan)
                pass

    def _remake_asked(self, item_id, clip_id, e, prompt):
        """The clip chat asks for a standing setting of a finished project clip (its vertical framing, its post copy):
        made again in the background (Autopilot.remake_asked) -> the reply messages, or None (an edit as before)."""
        ap = getattr(self, "autopilot", None)
        if ap is None or e.get("kind") != "project":
            return None
        from .autopilot import remake_intent
        want = remake_intent(prompt)
        if not want:
            return None
        try:
            return ap.remake_asked(item_id, want, clip=clip_id)
        except BadRequest as m:
            return [dict(code="remake-failed", message=str(m), message_zh=str(m), params={})]
        except Exception as x:  # noqa: BLE001  (the remake failed to start: the chat answers as an edit)
            print(f"[outputs] remake from the chat: {x}", file=sys.stderr, flush=True)
            return None

    def _record_ask(self, e, clip_id, prompt, context, r, oid=None):
        """Records the turn in the engine's chat transcript (where ``show`` reads it) -> its id, or None."""
        if not oid:
            return None
        turn = dict(role="ai", text=prompt, context=context, summary=r.get("summary"),
                    proposed=r.get("proposals") or [], dropped=r.get("dropped") or [],
                    warnings=r.get("warnings") or [], provider=r.get("provider"),
                    model=r.get("model"), cost_usd=r.get("cost_usd"), seconds=r.get("seconds"),
                    status="draft" if r.get("proposals") else "note",
                    **({"fallback": r["fallback"]} if isinstance(r.get("fallback"), dict) else {}))
        doc = self._document("chat_add", e["dir"], oid, _clean_turn(turn))
        return (doc.get("turn") or {}).get("id")

    def effects(self):
        # the catalogue is fixed for the engine this process runs: ask the CLI once (each call is a ~3 s Python start,
        # paid on every editor open before this cache)
        hit = getattr(self, "_effects_cache", None)
        if hit is not None:
            return hit
        doc = self._cli(["effects", "--no-thumbs"], timeout=60)
        self._effects_cache = dict(effects=doc.get("effects") or [], engine="real")
        return self._effects_cache

    def _effect_label(self, effect):
        """An effect id -> its {en, zh} label from the engine's catalogue (the id itself when unknown)."""
        try:
            cat = self.effects().get("effects") or []
        except Exception:  # noqa: BLE001  (no catalogue: the id is a readable label)
            cat = []
        return next((x.get("label") for x in cat if x.get("id") == effect and x.get("label")),
                    dict(en=effect, zh=effect))

    def _publish(self, item_id, clip_id):
        if self.bus:
            self.bus.publish("output-edit", item=item_id, clip=clip_id)


def platform_shape(pf):
    """A platform's default version (or a target's own, ``tiktok:vertical``) -> (export target, width / height), or
    None (not a vstudio.platform profile)."""
    name, _, ori = str(pf or "").partition(":")
    try:
        from vstudio import platform as P
        p = P.profile(name, ori) if ori else P.profile(name)
        return f"{p.name}:{p.orientation}", p.w / float(p.h)
    except Exception:  # noqa: BLE001  (not a profile)
        return None


def finish_ops(doc, platforms):
    """The edit a recording's Finish applies (pure): captions from its transcript when it has none, and an export in
    each platform's own shape the take is not already in (one per shape: Shorts and TikTok share the 9:16). A screen
    recording, or a wider shape than the take, keeps the whole frame (layout band); a camera take is reframed."""
    ops = []
    caps = doc.get("caps") or {}
    if doc.get("words") and not doc.get("captions") and caps.get("caption_add") is not False \
            and doc.get("mode") == "flattened":
        ops.append(dict(op="caption_add", from_transcript=True))
        if caps.get("burned_captions") is not True:       # a clean take: captions over the picture, no blur mask
            ops.append(dict(op="caption_placement", mode="none"))
    f0 = (doc.get("files") or [{}])[0]
    src = (f0.get("w") / float(f0["h"])) if f0.get("w") and f0.get("h") else None
    have = [src] if src else []
    for x in doc.get("exports") or []:
        sh = platform_shape(x.get("target"))
        if sh:
            have.append(sh[1])
    screen = bool((doc.get("recording") or {}).get("screen"))
    for pf in platforms or []:
        sh = platform_shape(pf)
        if not sh or not src or any(abs(sh[1] - r) < 0.04 for r in have):
            continue
        have.append(sh[1])
        ops.append(dict(op="export_add", target=sh[0], layout="band" if screen or sh[1] > src + 0.04 else "auto"))
    return ops


TURN_RE = re.compile(r"^t\d{1,5}-[0-9a-f]{2,12}$")
TURN_STATUS = ("draft", "applied", "discarded", "reverted", "note")
TURN_KEYS = ("role", "text", "context", "proposed", "dropped", "summary", "provider", "model", "cost_usd", "seconds",
             "warnings", "status", "applied_step", "applied_ops", "reverted_by", "card", "reply", "fallback")


def _check_context(ctx):
    """``{range: [a, b], cues: [..], effect: id}`` (what the creator points at) -> clean dict | None."""
    if ctx in (None, {}):
        return None
    need(isinstance(ctx, dict), "context: {range, cues, effect}")
    out = {}
    if ctx.get("range") is not None:
        r = ctx["range"]
        need(isinstance(r, list) and len(r) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                         and math.isfinite(x) for x in r) and 0 <= r[0] < r[1] <= 36000,
             "context.range: [start, end] seconds")
        out["range"] = [round(float(r[0]), 3), round(float(r[1]), 3)]
    if ctx.get("cues") is not None:
        need(isinstance(ctx["cues"], list) and len(ctx["cues"]) <= 50 and
             all(isinstance(x, str) and len(x) <= 20 for x in ctx["cues"]), "context.cues: cue ids")
        out["cues"] = list(ctx["cues"])
    if ctx.get("effect") is not None:
        need(isinstance(ctx["effect"], str) and re.match(r"^[\w-]{1,40}$", ctx["effect"]), "context.effect: an id")
        out["effect"] = ctx["effect"]
    return out or None


def _clean_turn(t):
    out = {k: t[k] for k in TURN_KEYS if k in t}
    need(len(json.dumps(out, ensure_ascii=False, default=str)) < 60000, "turn: too large")
    if isinstance(out.get("text"), str):
        out["text"] = out["text"][:2000]
    need(out.get("status") is None or out["status"] in TURN_STATUS, f"status: {' | '.join(TURN_STATUS)}")
    need(out.get("role") is None or out["role"] in ("user", "ai"), "role: user | ai")
    return out


def _public_turn(t):
    """One chat turn for the UI: proposals carry an id + op whichever side recorded them."""
    props = []
    for i, p in enumerate(t.get("proposed") or t.get("proposals") or []):
        if isinstance(p, dict):
            props.append(dict(id=p.get("id") or f"p{i + 1}", op=p.get("normalized") or p.get("op"),
                              describe=p.get("describe"), why=p.get("why")))
    out = {k: t.get(k) for k in TURN_KEYS if k not in ("proposed",)}
    out.update(id=t.get("id"), at=t.get("at"), proposals=props, role=t.get("role") or "user",
               status=t.get("status") or "note")
    return out


def _failure_code(err):
    from vstudio.llm import failure_code
    return failure_code(err)
