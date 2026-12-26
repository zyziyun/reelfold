"""python -m vstudio.intake analyze | plan | revise | apply | goal | goal-edit | goal-more | schema  (every command:
--json -> one document).

goal: one goal-style request ("make as many videos as you can from this card") -> a survey of the footage (stories by
time + place + light) and a plan of several videos, each with the request its own ``plan`` starts from (goal.py).
goal-edit: her edits on that plan card (drop / rename / kind / length / merge / platforms).
goal-more: more videos for a group already made - new plan cards cut from the clips no video of it plays yet.

plan / revise --json-events: one JSON event per line on stdout while it works (logs -> stderr), the progress the
desk's plan card shows: {event: stage | progress, stage: scan | probe | listen | faces | transcribe | model | write,
...} (``inventory`` / ``plan.make_plan`` list the fields), then {event: done, plan} - or {event: error, error} and
a non-zero exit."""
import argparse
import json
import sys
import time

from . import apply as AP
from . import inventory as I
from . import plan as PL


def _out(a, obj, text=None):
    if a.json or text is None:
        print(json.dumps(obj, ensure_ascii=False, indent=None if a.json else 1, default=str))
    else:
        print(text)


def _echo(a):
    return (lambda s: print(s, file=sys.stderr)) if not a.quiet else None


def _save(path, obj):
    if path:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _plan_text(p):
    lines = [p["summary_zh"], ""]
    for x in p["projects"]:
        it = x["items"]
        lines.append(f"[{x['id']}] {x['recipe']} ({x['recipe_label']}) - {x['name']}: {it['method']}"
                     f" x{it.get('count') or '?'}  params {json.dumps(x['params'], ensure_ascii=False)}")
        for r in it.get("rows") or []:
            rng = (r.get("params") or {}).get("range")
            lines.append(f"    {r['id']}: {rng} {(r.get('params') or {}).get('title', '')}  {r.get('why', '')}")
        need = [c["label"] for c in x["checkpoints"] if c["needs_you"]]
        lines.append(f"    needs you: {', '.join(need)} | est {x['estimate']['wall_min']} min, ${x['estimate']['api_usd']}")
    for q in p.get("questions") or []:
        lines.append(f"? {q['text']} {q.get('options') or ''} (default {q.get('default')})")
    for r in p.get("risks") or []:
        lines.append(f"! {r}")
    for w in p.get("warnings") or []:
        lines.append(f"warning: {w}")
    pl = p["planner"]
    lines.append(f"planner: {pl.get('provider')} {pl.get('model') or ''} fallback={pl.get('fallback')} {pl.get('reason') or ''}")
    return "\n".join(lines)


def cmd_analyze(a):
    res = I.analyze(a.inputs, asr=a.asr, use_cache=not a.no_cache, language=a.language, echo=_echo(a))
    _save(a.out, res)
    view = res if a.full else dict(I.compact(res), digest=res["digest"], seconds=res["seconds"], asr=res["asr"],
                                    inputs=res["inputs"], hashes={f["id"]: f.get("qhash") for f in res["files"]})
    lines = [f"{res['totals']}"] + [f"{f['id']} {f['kind']:5} {I.material_role(f):16} {f['rel']}" for f in res["files"]]
    _out(a, view, "\n".join(lines))
    return 0


def _with_events(a, make, out):
    """Run ``make(on_event)`` -> plan; with --json-events stream its progress and end with {event: done, plan}."""
    if not a.json_events:
        try:
            p = make(None)
        except PL.PlanError as e:
            _out(a, dict(ok=False, error=str(e), code=f"plan-{e.code}"), f"error: {e}")
            return 5
        _save(out, p)
        _out(a, p, _plan_text(p))
        return 0
    from vstudio.batch.cli import json_event_sink
    emit, stream = json_event_sink()
    try:
        p = make(emit)
        _save(out, p)
    except Exception as e:
        # a PlanError carries a code the desk words in her language (plan-empty ...); anything else is a crash
        emit(dict(event="error", ts=round(time.time(), 2), error=f"{type(e).__name__}: {e}"[:600],
                  code=f"plan-{e.code}" if isinstance(e, PL.PlanError) else None))
        raise
    emit(dict(event="done", ts=round(time.time(), 2), plan=p))
    stream.flush()
    return 0


def cmd_plan(a):
    analysis = _load(a.analysis) if a.analysis else None
    return _with_events(a, lambda ev: PL.make_plan(
        a.prompt, a.inputs, client=a.client, provider=a.provider, model=a.model, analysis=analysis, asr=a.asr,
        auto=[x for x in (a.auto or "").split(",") if x], echo=_echo(a), language=a.language, timeout=a.timeout,
        on_event=ev, ui_lang=a.ui_lang, ignore_needs=a.ignore_needs, recipe=a.recipe, platforms=a.platforms), a.out)


def cmd_revise(a):
    plan = _load(a.plan)
    return _with_events(a, lambda ev: PL.revise(plan, a.prompt, provider=a.provider, model=a.model, client=a.client,
                                                echo=_echo(a), timeout=a.timeout, on_event=ev,
                                                ui_lang=a.ui_lang),
                        a.out or (a.plan if a.in_place else None))


def cmd_apply(a):
    try:
        res = AP.apply_plan(_load(a.plan), a.out, run=a.run, dry_run=a.dry_run, echo=_echo(a), autopilot=a.autopilot,
                            group=a.group)
    except (AP.ApplyError, ValueError) as e:
        _out(a, dict(ok=False, error=str(e)), f"error: {e}")
        return 5
    _out(a, res, "\n".join([f"{c['id']} {c['recipe']}: {c['dir']} items {c.get('items')}" for c in res["projects"]] +
                           ["next:"] + [f"  python -m {n}" for n in res.get("next") or []]))
    return 0


def cmd_goal(a):
    from . import goal as G
    make = lambda ev: G.make_goal(a.prompt, a.inputs or [], platforms=a.platforms, ui_lang=a.ui_lang,  # noqa: E731
                                  provider=a.provider, model=a.model, on_event=ev, timeout=a.timeout)
    if not a.json_events:
        try:
            doc = make(None)
        except ValueError as e:
            _out(a, dict(ok=False, error=str(e), code="plan-empty"), f"error: {e}")
            return 5
        _save(a.out, doc)
        _out(a, doc, "\n".join([doc["goal"]] + [f"{v['id']} {v['kind']:8} {v['length_s']:>4}s {v['title']}: "
                                                  f"{v['request']}" for v in doc["videos"]]))
        return 0
    from vstudio.batch.cli import json_event_sink
    emit, stream = json_event_sink()
    try:
        doc = make(emit)
        _save(a.out, doc)
    except Exception as e:
        emit(dict(event="error", ts=round(time.time(), 2), error=f"{type(e).__name__}: {e}"[:600],
                  code="plan-empty" if isinstance(e, ValueError) else None))
        raise
    emit(dict(event="done", ts=round(time.time(), 2), plan=doc))
    stream.flush()
    return 0


def cmd_goal_edit(a):
    from . import goal as G
    try:
        doc = G.edit_goal(_load(a.goal), json.loads(a.ops))
    except ValueError as e:
        _out(a, dict(ok=False, error=str(e)), f"error: {e}")
        return 5
    _save(a.out or (a.goal if a.in_place else None), doc)
    _out(a, doc, "\n".join(f"{v['id']} {'(dropped) ' if v.get('dropped') else ''}{v['title']}" for v in doc["videos"]))
    return 0


def cmd_goal_more(a):
    from . import goal as G
    used = []
    if a.used:
        with open(a.used, encoding="utf-8") as f:
            used = [p for p in json.load(f) if isinstance(p, str)]
    doc = _load(a.goal)

    def run(ev):
        return G.extend_goal(doc, a.n, used, about=a.about, ui_lang=a.ui_lang, provider=a.provider, model=a.model,
                             on_event=ev, timeout=a.timeout)
    if not a.json_events:
        try:
            out, ids, info = run(None)
        except ValueError as e:
            _out(a, dict(ok=False, error=str(e)), f"error: {e}")
            return 5
        _save(a.out or (a.goal if a.in_place else None), out)
        _out(a, dict(ok=True, added=ids, planner=info, plan=out),
             "\n".join(f"{v['id']} {v['kind']:8} {v['title']}" for v in out["videos"] if v["id"] in ids) or "nothing new")
        return 0
    from vstudio.batch.cli import json_event_sink
    emit, stream = json_event_sink()
    try:
        out, ids, info = run(emit)
        _save(a.out or (a.goal if a.in_place else None), out)
    except Exception as e:
        emit(dict(event="error", ts=round(time.time(), 2), error=f"{type(e).__name__}: {e}"[:600]))
        raise
    emit(dict(event="done", ts=round(time.time(), 2), plan=out, added=ids, planner=info))
    stream.flush()
    return 0


def cmd_schema(a):
    _out(a, PL.schema())
    return 0


def build_parser():
    ap = argparse.ArgumentParser(prog="python -m vstudio.intake", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        p.add_argument("--json", action="store_true", help="one JSON document on stdout")
        p.add_argument("--quiet", action="store_true", help="no progress on stderr")
        return p

    p = add("analyze", cmd_analyze, "inventory files / folders (video, audio, images, pdf / docx / pptx / md / srt)")
    p.add_argument("--inputs", nargs="+", required=True)
    p.add_argument("--asr", default="sample", choices=["off", "sample", "full"])
    p.add_argument("--language", help="ASR language (default: persona)")
    p.add_argument("--no-cache", action="store_true")
    p.add_argument("--full", action="store_true", help="every fact and path (default: the compact summary)")
    p.add_argument("--out", help="also write the full analysis JSON here")

    p = add("plan", cmd_plan, "natural-language request + materials -> plan JSON")
    p.add_argument("--prompt", required=True)
    p.add_argument("--inputs", nargs="+", help="files / folders (none: a request planned from its words and links)")
    p.add_argument("--analysis", help="a saved `analyze --out` file instead of --inputs")
    p.add_argument("--client", help="client folder or slug (defaults, llm routes)")
    p.add_argument("--provider", help="LLM provider for task intake (default: the route; none = rules only)")
    p.add_argument("--model")
    p.add_argument("--timeout", type=float, help="seconds per CLI provider attempt (default: grows with the prompt from 150, env "
                                                 "VSTUDIO_LLM_CLI_TIMEOUT); then the route's fallback")
    p.add_argument("--asr", default="auto", choices=["off", "sample", "auto", "full"],
                   help="auto: full transcript only for videos the request selects content from (<= 45 min)")
    p.add_argument("--language")
    p.add_argument("--auto", help="checkpoints the projects may answer with their default (e.g. hook,cover)")
    p.add_argument("--ui-lang", choices=sorted(PL.REPLY_LANGS), help="language of the plan's questions / risks "
                                                                     "(default: the request's)")
    p.add_argument("--out", help="write the plan JSON here")
    p.add_argument("--recipe", help="the request's intent is fixed: plan this recipe by the rules (no model call)")
    p.add_argument("--platforms", nargs="+", help="platform ids (e.g. youtube-shorts tiktok) when the request names none: "
                   "the app's platform chip; a platform the request names wins")
    p.add_argument("--ignore-needs", action="store_true",
                   help="plan without what the request still needs from her (her Notion notes ...): no `needs`")
    p.add_argument("--json-events", action="store_true", help="progress events on stdout, then {event: done, plan}")

    p = add("revise", cmd_revise, "update a plan from a follow-up instruction")
    p.add_argument("--plan", required=True)
    p.add_argument("--prompt", required=True)
    p.add_argument("--client")
    p.add_argument("--provider")
    p.add_argument("--model")
    p.add_argument("--timeout", type=float, help="seconds per CLI provider attempt (default: grows with the prompt from 150)")
    p.add_argument("--out")
    p.add_argument("--in-place", action="store_true", help="overwrite --plan")
    p.add_argument("--ui-lang", choices=sorted(PL.REPLY_LANGS), help="as plan (default: the plan's own)")
    p.add_argument("--json-events", action="store_true", help="progress events on stdout, then {event: done, plan}")

    p = add("apply", cmd_apply, "create the project(s) from a plan (a series when mixed); pilot run optional")
    p.add_argument("--plan", required=True)
    p.add_argument("--out", help="parent folder of the project folders (default $VSTUDIO_HOME/projects/<plan id>)")
    p.add_argument("--run", action="store_true", help="start each project's pilot run right away")
    p.add_argument("--autopilot", action="store_true",
                   help="create the projects on autopilot: no pilot, the engine decides every checkpoint itself")
    p.add_argument("--group", help="the group the projects belong to (a goal's id): its videos get different music")
    p.add_argument("--dry-run", action="store_true")

    p = add("goal", cmd_goal, "a goal-style request (several videos from a folder / card) -> survey + a plan of videos")
    p.add_argument("--prompt", required=True)
    p.add_argument("--inputs", nargs="+", help="folders / files (also read from paths named in --prompt)")
    p.add_argument("--platforms", nargs="+", help="platform ids when the request names none")
    p.add_argument("--provider", help="LLM provider for task intake (default: the route; none = rules only)")
    p.add_argument("--model")
    p.add_argument("--timeout", type=float, help="seconds per CLI provider attempt")
    p.add_argument("--ui-lang", choices=sorted(PL.REPLY_LANGS), help="language of the plan card's lines")
    p.add_argument("--out", help="write the goal JSON here")
    p.add_argument("--json-events", action="store_true", help="progress events on stdout, then {event: done, plan}")

    p = add("goal-edit", cmd_goal_edit, "apply plan-card edits to a goal JSON (rebuilds each video's request)")
    p.add_argument("--goal", required=True)
    p.add_argument("--ops", required=True, help='JSON list, e.g. [{"op": "drop", "video": "v2"}]')
    p.add_argument("--out")
    p.add_argument("--in-place", action="store_true", help="overwrite --goal")

    p = add("goal-more", cmd_goal_more, "more videos for a made group: new plan cards from the clips no video plays")
    p.add_argument("--goal", required=True)
    p.add_argument("--n", type=int, default=3, help="how many more videos")
    p.add_argument("--about", help="what they are about, in her words")
    p.add_argument("--used", help="a JSON list of the clip paths the group's videos already play")
    p.add_argument("--provider")
    p.add_argument("--model")
    p.add_argument("--timeout", type=float)
    p.add_argument("--ui-lang", choices=sorted(PL.REPLY_LANGS))
    p.add_argument("--out")
    p.add_argument("--in-place", action="store_true", help="overwrite --goal")
    p.add_argument("--json-events", action="store_true", help="progress events on stdout, then {event: done, plan}")

    add("schema", cmd_schema, "the plan JSON Schema")
    return ap


def main(argv=None):
    from vstudio.oscompat import cli_args
    a = build_parser().parse_args(cli_args(argv))
    return a.fn(a)
