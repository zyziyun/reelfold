"""Project-level 「让 AI 改」: one request for every clip of a project page ("remove the series label from all clips").

Runs in the background as a job with staged progress (read N clips -> check -> ask the model -> plan), elapsed time,
a fallback notice when the routed AI times out / fails, and Cancel (kills the engine process group, so the
Claude Code / Codex CLI it started dies too):

  POST /api/outputs/<item>/project-ask {prompt, clips?, context?}  -> {job}
  GET  /api/project-ask/<job>                                      -> {state, stages, notices, elapsed, result?}
  POST /api/project-ask/<job>/stop                                 -> {ok}
  POST /api/outputs/<item>/regenerate {items}                      -> re-run recipe items (needs_rerender action)

Engine: ``python -m vstudio.project ai --project P --instruction T --outputs a,b --json-events --timeout S``
(one model call, grouped per output, needs_rerender for burned text on flattened outputs without a model call).
Clips the engine keeps no edit document for (a plain vstudio.batch folder) answer ``not-editable``.
"""
import hashlib
import json
import os
import re
import signal
import subprocess
import threading
import time

from .common import need

ENGINE_TIMEOUT = float(os.environ.get("DESK_AI_TIMEOUT") or 120)      # per provider (the engine falls back after it)
WATCHDOG_GRACE = 30.0                                                 # whole call: 3 providers x timeout + grace


def _m(code, en, zh, **params):
    return dict(code=code, message=en, message_zh=zh, params=params)


# ------------------------------------------------------------------ project-level asks (the run, not the clips)
# "pause", "change the music", "re-cut it", "another cover": what the whole project does next, answered at once with
# the real control for it (Stop / Try again / take a decision back so the run asks her there) - no model call
_VERB_ZH = r"(?:换|改|重选|重新选|另选|再选|挑|选)"
_VERB_EN = r"(?:change|swap|pick|choose|another|different|new|replace)"
_INTENTS = (
    ("pause", r"暂停|先停|停一下|停下|别做了|\bpause\b|\bstop (?:the |this )?(?:run|making|it)\b|hold on|mets? en pause|arr[eê]te"),
    ("resume", r"^\s*(?:继续|接着做|接着剪|恢复)|\bresume\b|keep going|carry on|go on making|reprends|continue (?:la|le)"),
    ("music", rf"{_VERB_ZH}.{{0,4}}(?:音乐|配乐|bgm|歌)|{_VERB_EN}\s+(?:the\s+|a\s+)?(?:music|track|song|soundtrack)|"
              r"(?:changer|autre).{0,10}musique"),
    ("cover", rf"{_VERB_ZH}.{{0,3}}封面|{_VERB_EN}\s+(?:the\s+|a\s+)?(?:cover|thumbnail)|(?:changer|autre).{{0,10}}couverture"),
    ("recut", r"重剪|重新剪|再剪一[遍次版]|换.{0,3}(?:镜头|片段)|选段|节奏|调色|色调|\bre-?cut\b|swap .{0,12}shots?|"
              r"\bpacing\b|\bre-?grade\b|colou?r grad|\bgrade\b|remonte|étalonn|rythme"),
)
CP_KINDS = {"music": ("music-pick",), "cover": ("cover-pick",),
            "recut": ("author", "segment-approval", "media-selection", "script-lock", "storyboard-approval")}


def project_intent(text):
    """A request about the whole project's run -> pause | resume | music | cover | recut, or None (a clip edit)."""
    t = (text or "").strip()
    for name, rx in _INTENTS:
        if re.search(rx, t, re.I):
            return name
    return None


def _running(e):
    live = e.get("live") or {}
    return bool(e.get("pilot") or e.get("queued") or live.get("state") in ("running",))


def project_actions(e, intent, decisions):
    """The controls for ``intent`` on project row ``e`` (its autopilot ``decisions``) -> (actions, note msg)."""
    if intent == "pause":
        if _running(e):
            return [dict(kind="stop", label=_m("pa-stop", "Pause the run", "暂停制作"))], \
                _m("pa-stop-note", "It stops at a safe point; Try again goes on from there.", "会在安全的地方停下，点「继续」从那里接着做。")
        return [], _m("pa-not-running", "It isn't making anything right now.", "现在没在制作。")
    if intent == "resume":
        if _running(e):
            return [], _m("pa-running", "It's already making it.", "已经在做了。")
        return [dict(kind="resume", label=_m("pa-resume", "Go on making it", "接着做"))], None
    kinds = CP_KINDS[intent]
    hits, seen = [], set()
    for d in decisions or []:
        if d.get("kind") in kinds and (d["checkpoint"], d.get("item")) not in seen:
            seen.add((d["checkpoint"], d.get("item")))
            hits.append(d)
    if not hits:
        return [], _m(f"pa-no-{intent}", f"This video has no {intent} step to take back.", "这条视频没有这一步可以重选。",
                      step=intent)
    words = dict(music=("Pick the music again", "重新选配乐"), cover=("Pick the cover again", "重新选封面"),
                 recut=("Cut it again", "重新剪"))[intent]
    acts = [dict(kind="reopen", checkpoint=d["checkpoint"], item=d.get("item") or "*",
                 label=_m(f"pa-reopen-{intent}", words[0], words[1])) for d in hits[:6]]
    return acts, _m("pa-reopen-note", "It goes back to that step and asks you there (Needs you); everything else is kept.",
                    "会回到这一步，在「要你看」里问你；其他的都保留。")


# ------------------------------------------------------------------ jobs
class ProjectAsk:
    def __init__(self, outputs, bus=None):
        self.o, self.bus = outputs, bus
        self.jobs = {}
        self._lock = threading.Lock()
        self.autopilot = None          # the desk's Autopilot (app.py): the decisions a project-level ask takes back

    def engine_has_ai(self):
        """``python -m vstudio.project ai`` is there whenever the engine runs (its API version was checked at start)."""
        return self.o.runner is not None

    # ---------------------------------------------------------- API
    def start(self, item_id, prompt, clips=None, context=None):
        need(isinstance(prompt, str) and 0 < len(prompt.strip()) <= 500, "prompt: 1-500 chars")
        need(clips is None or (isinstance(clips, list) and 0 < len(clips) <= 60 and all(isinstance(x, str) for x in clips)),
             "clips: clip ids")
        need(context is None or (isinstance(context, dict) and len(json.dumps(context)) < 4000), "context: an object")
        e = self.o._entry(item_id)
        from .outputs import list_clips
        allc = [c for c in list_clips(e) if not c.get("extra") and c.get("files") and
                c.get("state") not in ("queued", "running")]
        if clips:
            allc = [c for c in allc if c["id"] in clips]
        said = self._remake_asked(item_id, e, prompt)
        if said:                     # "follow the subject" / "rewrite the post copy": the real action, at once
            return self._answer_now(item_id, e, prompt, "remake", said=said)
        intent = project_intent(prompt) if e.get("kind") in ("project", "work") else None
        if intent or not allc:
            return self._answer_now(item_id, e, prompt, intent)
        job = hashlib.sha1(f"{item_id}{prompt}{time.time()}".encode()).hexdigest()[:10]
        j = dict(job=job, item=item_id, prompt=prompt.strip(), state="running", stages=[], notices=[], partial=None,
                 started=time.time(), result=None, error=None, proc=None, stop=threading.Event(),
                 timeout=ENGINE_TIMEOUT, clips=[c["id"] for c in allc])
        with self._lock:
            self.jobs[job] = j
            for k in [k for k, v in self.jobs.items() if v["state"] != "running" and time.time() - v["started"] > 3600]:
                self.jobs.pop(k, None)
        threading.Thread(target=self._run, args=(j, e, allc, context), daemon=True).start()
        return dict(ok=True, job=job, clips=j["clips"], timeout=j["timeout"])

    def _remake_asked(self, item_id, e, prompt):
        """The vertical framing / the post copy of the project's finished clips made again (Autopilot.remake_asked)
        -> the reply messages, or None."""
        if self.autopilot is None or e.get("kind") != "project":
            return None
        from .autopilot import remake_intent
        from .common import BadRequest
        want = remake_intent(prompt)
        if not want:
            return None
        try:
            return self.autopilot.remake_asked(item_id, want)
        except BadRequest as m:
            return [_m("remake-failed", str(m), str(m))]
        except Exception:  # noqa: BLE001  (the remake failed to start: answered as an edit)
            return None

    def _answer_now(self, item_id, e, prompt, intent, said=None):
        """A project-level ask (pause, the music, the cover, cut it again) or nothing made yet: answered at once with
        the real controls (a finished job, polled like the others). ``said``: the settings it made again (remake)."""
        decisions = []
        if intent in CP_KINDS and self.autopilot is not None:
            try:
                decisions = (self.autopilot.get(item_id) or {}).get("decisions") or []
            except Exception:  # noqa: BLE001  (no autopilot record: no decisions to take back)
                decisions = []
        if said:
            actions, note = [], None
        elif intent:
            actions, note = project_actions(e, intent, decisions)
        else:
            actions, note = [], _m("pa-nothing-made", "Nothing is made yet to change. I can pause the run, pick the music "
                                   "or the cover again, or cut it again.", "还没有做好的片子可以改。我可以暂停制作、重选配乐或封面，或者重新剪。")
        job = hashlib.sha1(f"{item_id}{prompt}{time.time()}".encode()).hexdigest()[:10]
        now = time.time()
        res = dict(answer="remake" if said else "actions" if actions else "nothing", groups=[], needs_rerender=None, actions=actions,
                   intent=intent, summary=None, warnings=list(said or []) + ([note] if note else []), provider="rules",
                   model=None,
                   fallback=None, cost_usd=0.0, seconds=0.0, model_called=False, engine="desk")
        j = dict(job=job, item=item_id, prompt=prompt.strip(), state="done", stages=[], notices=[], partial=None,
                 started=now, ended=now, result=res, error=None, proc=None, stop=threading.Event(), timeout=0.0,
                 clips=[])
        with self._lock:
            self.jobs[job] = j
        self._emit(j, event="done", answer=res["answer"])
        return dict(ok=True, job=job, clips=[], timeout=0.0)

    def get(self, job):
        need(isinstance(job, str) and re.match(r"^[0-9a-f]{10}$", job), "job: an id")
        j = self.jobs.get(job)
        if not j:
            raise KeyError(f"no project ask {job}")
        return self._public(j)

    def stop(self, job):
        need(isinstance(job, str) and re.match(r"^[0-9a-f]{10}$", job), "job: an id")
        j = self.jobs.get(job)
        if not j:
            raise KeyError(f"no project ask {job}")
        j["stop"].set()
        killed = self._kill(j)
        if j["state"] == "running":
            j["state"] = "cancelled"
            self._live(j, "stop", "stopped", by="you")
            self._emit(j, event="cancelled")
        return dict(ok=True, job=job, killed=killed)

    def regenerate(self, item_id, items):
        need(isinstance(items, list) and 0 < len(items) <= 60 and all(isinstance(x, str) and re.match(r"^[\w.-]{1,128}$", x)
                                                                   for x in items), "items: item ids")
        e = self.o._entry(item_id)
        need(e["kind"] == "project", "regenerate: only a recipe project's items can be made again")
        need(self.o.runner is not None, "regenerate: the video engine is not running")
        subprocess.Popen([self.o.runner.python, "-m", "vstudio.project", "run", "--dir", e["dir"], "--items",
                          ",".join(items), "--json"], env=self.o.runner.env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return dict(ok=True, started=True, items=items)

    # ---------------------------------------------------------- internals
    def _public(self, j):
        return {k: v for k, v in j.items() if k not in ("proc", "stop")} | dict(
            elapsed=round((j.get("ended") or time.time()) - j["started"], 1))

    def _emit(self, j, **ev):
        if self.bus:
            self.bus.publish("project-ask", item=j["item"], job=j["job"], **ev)

    def _live(self, j, kind, text, **data):
        """A line in the job's live transcript (GET /api/live/ask/<job>: the panel's log, next to the model CLI's
        own streamed lines)."""
        from .live import emit_engine
        emit_engine(self.o.live_path(j["job"]), kind, text, data={k: v for k, v in data.items() if v is not None})

    def _stage(self, j, stage, **kw):
        j["stages"].append(dict(stage=stage, at=round(time.time() - j["started"], 2), **kw))
        self._emit(j, event="stage", stage=stage, **kw)
        self._live(j, "stage", " · ".join(str(x) for x in (stage, kw.get("n"), kw.get("provider")) if x), stage=stage,
                   **{k: v for k, v in kw.items() if isinstance(v, (str, int, float))})

    def _kill(self, j):
        p = j.get("proc")
        if p is None or p.poll() is not None:
            return False
        from .proc import kill_tree
        kill_tree(p, signal.SIGTERM)                  # the engine + the model CLI it started
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            kill_tree(p, getattr(signal, "SIGKILL", signal.SIGTERM))
        return True

    def _finish(self, j, result=None, error=None):
        if j["state"] != "running":                   # cancelled meanwhile: keep it cancelled
            return
        j["ended"] = time.time()
        if error:
            j.update(state="failed", error=error)
            self._live(j, "error", str(error.get("message") or "failed")[:300], code=error.get("code"))
            self._emit(j, event="failed", error=error)
        else:
            j.update(state="done", result=result)
            self._live(j, "stage", "done", stage="done")
            self._emit(j, event="done", answer=result.get("answer"))

    def _run(self, j, e, clips, context):
        try:
            ids = {}
            if e["kind"] != "batch" and self.engine_has_ai():
                for c in clips:
                    oid = self.o._output_id(e, c)
                    if oid:
                        ids[oid] = c
            if ids and len(ids) == len(clips):
                self._run_engine(j, e, ids, context)
            else:
                self._run_unowned(j, e, clips, context)
        except Exception as ex:  # noqa: BLE001
            doc = getattr(ex, "doc", None)
            self._finish(j, error=doc if isinstance(doc, dict) and doc.get("code") else
                         _m("ask-failed", str(ex)[:300], "AI 修改失败", error=str(ex)[:300]))

    def command(self, e, j, ids, context):
        """The engine command (tests replace it)."""
        r = self.o.runner
        cmd = [r.python, "-m", "vstudio.project", "ai", "--project", e["dir"], "--instruction", j["prompt"],
               "--outputs", ",".join(ids), "--json-events", "--timeout", f"{j['timeout']:g}"]
        if context:
            cmd += ["--context", json.dumps(context, ensure_ascii=False)]
        return cmd, r.env

    def _run_engine(self, j, e, ids, context):
        cmd, env = self.command(e, j, list(ids), context)
        from .live import AGENT_ENV
        path = self.o.live_path(j["job"])
        if path:                                     # the model CLI's stream -> the job's live transcript
            env = dict(env or os.environ, **{AGENT_ENV: path})
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True,
                             env=env, start_new_session=True)
        j["proc"] = p
        if j["stop"].is_set():
            self._kill(j)
        # watchdog: every provider has its own timeout + fallback; past that, the whole call is stopped
        limit = j["timeout"] * 3 + WATCHDOG_GRACE
        def watchdog():
            if p.poll() is None and not j["stop"].is_set():
                j["notices"].append(dict(kind="watchdog", seconds=limit))
                self._kill(j)
        wd = threading.Timer(limit, watchdog)
        wd.daemon = True
        wd.start()
        result, fail = None, None
        for line in p.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            if ev.get("event") == "stage":
                self._stage(j, ev.get("stage"), n=ev.get("n"), provider=ev.get("provider"))
            elif ev.get("event") == "partial":         # the rule answer, before the model call: shown at once
                j["partial"] = self._map(dict(needs_rerender=ev.get("needs_rerender")), ids)["needs_rerender"]
                self._emit(j, event="partial")
            elif ev.get("event") == "fallback":
                n = dict(kind="fallback", **{"from": ev.get("from")}, to=ev.get("to"), code=ev.get("code"),
                         at=round(time.time() - j["started"], 2))
                j["notices"].append(n)
                self._emit(j, event="fallback", **{k: v for k, v in n.items() if k != "kind"})
            elif ev.get("event") == "done":
                result = ev.get("result")
            elif ev.get("event") == "failed":
                fail = {k: ev.get(k) for k in ("code", "message", "message_zh", "params")}
        p.wait()
        wd.cancel()
        if j["stop"].is_set():
            return
        if result:
            self._finish(j, self._map(result, ids))
        elif any(n["kind"] == "watchdog" for n in j["notices"]):
            self._finish(j, error=_m("ask-timeout", f"no answer after {int(limit)} s: stopped", f"{int(limit)} 秒没有回答，已停止",
                                     seconds=int(limit)))
        else:
            self._finish(j, error=fail or _m("ask-failed", f"the engine exited {p.returncode}", "AI 修改失败",
                                             code=p.returncode))

    @staticmethod
    def _map(r, ids):
        """Engine output ids -> desk clip ids (groups, needs_rerender)."""
        def cid(oid):
            c = ids.get(oid)
            return c["id"] if c else None
        groups = []
        for g in r.get("groups") or []:
            c = cid(g.get("output"))
            if not c:
                continue
            props = [dict(id=f"p{i + 1}", op=p.get("normalized") or p.get("op"), describe=p.get("describe"),
                          why=p.get("why")) for i, p in enumerate(g.get("proposed") or []) if isinstance(p, dict)]
            groups.append(dict(clip=c, title=ids[g["output"]]["title"], mode=g.get("mode"), proposals=props,
                               dropped=g.get("dropped") or [], summary=g.get("summary"), source=g.get("source")))
        nr = r.get("needs_rerender")
        if isinstance(nr, dict):
            cl = [cid(x) for x in nr.get("outputs") or []]
            nr = dict(nr, clips=[x for x in cl if x], titles=[ids[x]["title"] for x in nr.get("outputs") or [] if x in ids])
        return dict(answer=r.get("answer"), groups=groups, needs_rerender=nr, summary=r.get("summary"),
                    warnings=r.get("warnings") or [], provider=r.get("provider"), model=r.get("model"),
                    routed=r.get("routed"), fallback=r.get("fallback"), failed=r.get("failed"), cost_usd=r.get("cost_usd"),
                    seconds=r.get("seconds"), model_called=bool(r.get("model_called")), engine="real")

    def _run_unowned(self, j, e, clips, context):
        """Some clips have no edit document in the engine (a plain vstudio.batch folder): nothing to change here."""
        from .outputs import NOT_EDITABLE
        self._finish(j, error=NOT_EDITABLE)
