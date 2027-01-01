"""Second-pass editing of every finished output (成片二次编辑): ``python -m vstudio.project output ...``.

An **output** is one finished video the desk app shows: an export of a recipe project's item
(``<item>/<platform>-<orientation>``) or a video of an adopted work folder (``final/A.mp4``). Each output gets an
**edit document** next to the project store - ``<project>/state/outputs/<slug>/edit.json`` (recipe projects) or
``<work>/.vstudio/outputs/<slug>/edit.json`` (work folders) - holding the edit history (steps of ops, undo / redo).
Nothing else in the project or work folder is written; the original output is never overwritten: renders go to
the edit folder (``renders/``).

Two modes, decided per output (``caps`` says what each allows):
  pipeline   our pipeline made the clip and kept its clean (caption-free) master + cues (talkinghead compose,
             a work folder's ``.vstudio/masters.json`` / ``<stem>.master.mp4``): every render re-composes from the
             master - captions are ours (text, style, position, keyword colour), re-layout to other aspects is a
             fresh reframe of the master.
  flattened  only the finished file exists: edits go on top of it. Trims / cuts / speed re-encode, effects and a
             title band overlay it; captions can only be ADDED, in a band layout or over a mask that hides the
             burned ones (burned text is never restyled); re-layout reframes the file (burned text may be cropped:
             the ``band`` layout keeps the whole frame).

Times in ops are seconds on the ORIGINAL output timeline (``time_base: "edited"`` = the current edited timeline,
converted when the op is recorded); positions are fractions of the canvas. Every message has a stable ``code`` +
``params`` with English ``message`` and ``message_zh`` (the desk localises by code).

    list_outputs(dir) / show(dir, out) / edit(dir, out, ops, turn) / preview_edl(dir, out, ops) / undo / redo /
    revert(dir, out, step) /
    ai(dir, out, instruction, apply, context) / chat / chat_add / chat_update (chat.json transcript)
    render: vstudio.project.outrender.render(dir, out, quality="preview" | "final", targets=[...])
"""
import copy
import glob
import os
import re
import time

from vstudio.batch.util import read_json, sha1_json, write_json

from . import outfx as FX
from ..oscompat import relpath as _relpath

VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
DOC_VERSION = 1
MIN_KEEP_S = 1.0
OPS = ("trim", "cut", "cut_remove", "speed", "loudness", "captions", "caption_text", "caption_style", "caption_add",
       "caption_remove", "caption_placement", "title", "theme", "effect_add", "effect_remove", "effect_update", "cover",
       "export_add", "export_remove", "reset", "pickup", "shot_swap", "override_reset", "voiceover", "voiceover_remove")
# what a `theme` op hands back to the theme (restyle=true): explicit look keys of captions / title / effects
THEME_LOOK = dict(caption=("color", "highlight", "stroke", "stroke_color", "font", "box", "box_color"),
                  title=("color", "band_color"), effect=("color", "anim", "angle", "theme"))
TARGET_ALIASES = {"3:4": "xiaohongshu:vertical", "9:16": "douyin:vertical", "16:9": "youtube:horizontal",
                  "小红书": "xiaohongshu", "抖音": "douyin", "b站": "bilibili", "B站": "bilibili", "视频号": "douyin",
                  "shorts": "youtube-shorts", "youtube shorts": "youtube-shorts"}
TRANSCRIBE = None            # tests / embedders: fn(path, language) -> transcript dict or [{"w","t","te"}]
TRANSLATE = None             # tests / embedders: fn(system, prompt) -> (json, info) for vstudio.bilingual
LANGS = {"en": ("English", "英语"), "zh": ("Chinese", "中文"), "fr": ("French", "法语"), "ja": ("Japanese", "日语"),
         "es": ("Spanish", "西班牙语"), "de": ("German", "德语"), "ko": ("Korean", "韩语"), "pt": ("Portuguese", "葡萄牙语")}


# --------------------------------------------------------------------------- messages
def msg(code, message, message_zh=None, **params):
    """A user-facing message: stable ``code`` + ``params`` (the desk localises by code), English ``message``."""
    d = dict(code=code, params=params, message=message)
    if message_zh:
        d["message_zh"] = message_zh
    return d


class OutputError(ValueError):
    def __init__(self, code, message, message_zh=None, **params):
        super().__init__(message)
        self.info = msg(code, message, message_zh, **params)


def _err(code, en, zh=None, **params):
    return OutputError(code, en, zh, **params)


def llm_failed(e, provider=None):
    """A failed ``vstudio.llm.complete`` -> OutputError ``llm-failed`` whose params list EVERY provider tried
    (``tried`` / ``errors`` / ``codes`` / ``attempts``), so the desk can say "Claude Code expired; Codex also
    failed: ..." instead of only the first error."""
    from vstudio import llm
    ei = llm.error_info(e) if isinstance(e, llm.LLMError) else dict(
        code=llm.failure_code(e), tried=[provider], errors=[str(e)[:300]], codes=[llm.failure_code(e)], attempts=[])
    names_ = ", ".join(str(x) for x in ei["tried"] if x) or str(provider or "")
    many = len([x for x in ei["tried"] if x]) > 1
    en = (f"every AI provider failed ({names_}): " if many else "the model call failed: ") + str(e)[:200]
    zh = f"所有 AI 模型都失败了（{names_}）" if many else "模型调用失败"
    return OutputError("llm-failed", en, zh, provider=provider or (ei["tried"][0] if ei["tried"] else None),
                       error=str(e)[:300], code_hint=ei["code"], tried=ei["tried"], errors=ei["errors"],
                       codes=ei["codes"], attempts=ei["attempts"])


# s per CLI provider attempt for output ai. Claude Code (Opus) takes ~65 s on a clip's ~15k-char context with the
# effects catalogue: 60 s timed it out on every vlog ask, marked it unresponsive (vstudio.llm_auth) and the chat fell
# back to the rules ("No model"). An expired login is caught by the auth cache now, so the limit is for slow answers.
AI_CLI_TIMEOUT = 180.0


# --------------------------------------------------------------------------- owners and outputs
def owner_kind(d):
    d = os.path.abspath(d)
    if os.path.exists(os.path.join(d, "project.yaml")):
        return "project"
    if os.path.exists(os.path.join(d, ".vstudio", "work.json")):
        return "work"
    return None


def _owner(d):
    d = os.path.abspath(d)
    k = owner_kind(d)
    if not k:
        from .core import find
        f = find(d)
        if owner_kind(f) == "project":
            return f, "project"
        if os.path.isdir(d) and _work_files(d):                 # a plain skill folder: adopt it (record only)
            from . import works as W
            W.adopt(d)
            return d, "work"
        raise _err("unknown-owner", f"{d} is neither a project (project.yaml) nor an adopted work folder",
                   f"{d} 不是项目（project.yaml）也不是已登记的作品文件夹", dir=d)
    return d, k


def _work_files(d):
    from . import works as W
    rec = read_json(W.record_path(d), {}) or {}
    rels = list(rec.get("outputs") or []) or W.scan(d)["outputs"]
    out = []
    for r in rels:
        p = os.path.join(d, r)
        if os.path.isfile(p) and os.path.splitext(p)[1].lower() in VIDEO and "/.vstudio/" not in "/" + r:
            out.append(r)
    return out


def edits_root(d, kind):
    return os.path.join(d, "state", "outputs") if kind == "project" else os.path.join(d, ".vstudio", "outputs")


def slug_id(oid):
    s = re.sub(r"[^\w.-]+", "_", oid, flags=re.UNICODE).strip("._")[:60] or "output"
    return f"{s}-{sha1_json(oid, 6)}"


def _probe(path):
    from vstudio import media
    try:
        i = media.probe(path)
    except media.FFmpegError as e:
        if re.search(r"moov atom not found|invalid data found when processing input", str(e), re.I):
            raise _err("output-incomplete", "This video was not written completely. Retry this version's render; "
                       "reloading the preview cannot repair it.",
                       "这段视频没有完整写入。请重试这个版本的渲染；重新加载预览无法修复它。") from e
        raise
    return dict(w=int(i.get("display_w") or i["w"]), h=int(i.get("display_h") or i["h"]), fps=float(i["fps"] or 30.0),
                duration=float(i["duration"] or 0.0), has_audio=bool(i["has_audio"]))


def file_sig(path):
    """Cheap content signature (size, mtime, first + last MiB) - stable across reads, changes with the file."""
    import hashlib
    st = os.stat(path)
    h = hashlib.sha1(f"{st.st_size}:{int(st.st_mtime)}".encode())
    with open(path, "rb") as f:
        h.update(f.read(1 << 20))
        if st.st_size > 2 << 20:
            f.seek(-(1 << 20), 2)
            h.update(f.read(1 << 20))
    return h.hexdigest()[:20]


def _profile_for(w, h, key=None):
    from vstudio import platform as P
    if key:
        try:
            return P.profile(*key.split(":", 1)) if ":" in key else P.profile(key)
        except Exception:  # noqa: BLE001
            pass
    prefer = ["xiaohongshu:vertical", "douyin:vertical", "youtube:horizontal", "xiaohongshu:full", "bilibili:horizontal"]
    for k in prefer + P.list_profiles():
        p = P.profile(*k.split(":"))
        if (p.w, p.h) == (w, h):
            return p
    for k in prefer:                                      # same aspect, other size
        p = P.profile(*k.split(":"))
        if abs(p.w / p.h - w / h) < 0.01:
            return p
    return None


def _project_outputs(pdir, *, playable=True):
    from vstudio.batch.store import Store

    from . import manifests as M
    from .core import Project
    p = Project(pdir)
    collect = M.resolve_ref(p.manifest["outputs"]["collect"])
    st = Store(p.state_dir)
    out, ids = [], set()
    try:
        for j in st.jobs():
            if j["state"] == "dropped":
                continue
            rows = st.stage_rows(j["id"])
            try:
                ents = collect(p, j, rows) or []
            except Exception:  # noqa: BLE001  (an unfinished item: nothing to edit yet)
                ents = []
            for e in ents:
                f = e.get("file")
                if not f or not os.path.isfile(f) or os.path.splitext(f)[1].lower() not in VIDEO:
                    continue
                if playable and j["state"] not in ("done", "approved", "packaged"):
                    # Failed/running renderers may leave a large MP4 without its closing metadata.
                    # Existence is not evidence of a playable output; successful sibling outputs stay visible.
                    try:
                        _probe_cached(f)
                    except OutputError as err:
                        if err.info["code"] == "output-incomplete":
                            continue
                        raise
                tag = "-".join(x for x in (e.get("platform"), e.get("orientation")) if x) or os.path.basename(f)
                oid = f"{j['id']}/{tag}"
                if oid in ids:                       # out/story.mp4 + out/bilibili/story.mp4: the folder tells them apart
                    oid = f"{j['id']}/{os.path.basename(os.path.dirname(f))}-{tag}"
                ids.add(oid)
                out.append(dict(id=oid, file=os.path.abspath(f), item=j["id"], job_state=j["state"],
                                platform=e.get("platform"), orientation=e.get("orientation"),
                                title=(j["params"] or {}).get("title"), cover=e.get("cover"), post=e.get("post"),
                                duration=e.get("duration"),
                                **{k: e[k] for k in ("w", "h", "fps", "safe_box", "caption_box", "platforms", "posts",
                                                    "sidecars", "video_sig", "key")
                                   if e.get(k) is not None},
                                _rows=rows, _params=j["params"] or {}))
    finally:
        st.close()
    return out


def item_files(pdir):
    """What each item of a project has made, from the one source every reader shares (the recipe's
    ``outputs.collect`` over the stage records: the same list ``export`` and ``output list`` use) ->
    ``{item: {state, files: [{file, platform, orientation, platforms, cover, post, posts, duration, w, h, fps,
    ...}]}}`` (``platforms``: the planned platforms the file is for; ``posts``: {platform: post.md} when they differ).
    Only existing video files; the desk's clip list, its thumbnails and the Ready count read this, so a recipe whose
    exports live under ``items/<item>/`` (vlog, explainer, polish, photo-story...) counts as made like a batch one."""
    out = {}
    for o in _project_outputs(pdir):
        e = out.setdefault(o["item"], dict(state=o["job_state"], files=[]))
        e["files"].append({k: v for k, v in o.items() if not k.startswith("_") and k not in ("id", "item", "job_state")})
    return out


def _work_master(d, rel):
    """A clean master our pipeline left for a work-folder output: ``.vstudio/masters.json`` {rel: {master, cues}}
    (``register_master``), else ``<stem>.master.mp4`` / ``<stem>_clean.mp4`` next to it or in work/."""
    rec = (read_json(os.path.join(d, ".vstudio", "masters.json"), {}) or {}).get(rel)
    if isinstance(rec, dict) and rec.get("master"):
        m = rec["master"] if os.path.isabs(rec["master"]) else os.path.join(d, rec["master"])
        c = rec.get("cues")
        c = (c if os.path.isabs(c) else os.path.join(d, c)) if c else None
        if os.path.isfile(m):
            return m, (c if c and os.path.isfile(c) else None)
    stem = os.path.splitext(os.path.basename(rel))[0]
    here = os.path.dirname(os.path.join(d, rel))
    for folder in (here, os.path.join(d, "work")):
        for name in (f"{stem}.master.mp4", f"{stem}_master.mp4", f"{stem}.clean.mp4", f"{stem}_clean.mp4"):
            m = os.path.join(folder, name)
            if os.path.isfile(m):
                c = next((x for x in (os.path.join(folder, f"{stem}.cues.json"), os.path.join(folder, f"{stem}_cues.json"))
                          if os.path.isfile(x)), None)
                return m, c
    return None, None


def register_master(d, output, master, cues=None):
    """Workflows: say which clean master (+ cues JSON) made a work-folder output, so its second-pass edits
    re-compose from the master (``pipeline`` mode) instead of editing the flattened file."""
    d = os.path.abspath(d)
    rel = _relpath(os.path.abspath(os.path.join(d, output)), d)
    path = os.path.join(d, ".vstudio", "masters.json")
    data = read_json(path, {}) or {}
    data[rel] = dict(master=os.path.abspath(master), cues=os.path.abspath(cues) if cues else None)
    write_json(path, data)
    return data[rel]


def list_outputs(d):
    """-> {ok, dir, kind, outputs [{id, file, title, platform, mode, edited, steps, renders}]} (no media work
    beyond reading edit docs)."""
    d, kind = _owner(d)
    rows = []
    if kind == "project":
        for o in _project_outputs(d):
            rows.append(dict(id=o["id"], file=o["file"], title=o.get("title"), item=o["item"],
                             platform=o.get("platform"), orientation=o.get("orientation"), job_state=o["job_state"]))
    else:
        from . import works as W
        rec = W.show(d) or {}
        for r in _work_files(d):
            rows.append(dict(id=r, file=os.path.normpath(os.path.join(d, r)),
                             title=os.path.splitext(os.path.basename(r))[0],
                             item=None, platform=None, orientation=None, work_title=rec.get("title")))
    root = edits_root(d, kind)
    for r in rows:
        doc = read_json(os.path.join(root, slug_id(r["id"]), "edit.json"), None)
        r["edited"] = bool(doc and doc.get("steps"))
        r["steps"] = len((doc or {}).get("steps") or [])
        r["mode"] = (doc or {}).get("mode")
        r["edit_dir"] = os.path.join(root, slug_id(r["id"]))
    return dict(ok=True, dir=d, kind=kind, outputs=rows)


def _match(rows, output):
    for r in rows:
        if r["id"] == output:
            return r
    ap = os.path.abspath(output)
    for r in rows:
        try:
            if os.path.abspath(r["file"]) == ap or (os.path.exists(ap) and os.path.samefile(r["file"], ap)):
                return r
        except OSError:
            continue
    hits = [r for r in rows if os.path.basename(r["file"]) == output or r["id"].endswith("/" + output)]
    return hits[0] if len(hits) == 1 else None


def _cues_of_job(rows, params, *, warnings=None):
    """The cues the pipeline burned: proofread's (else compose's), with the review caption edits applied."""
    pr = (rows.get("proofread") or {}).get("out") or {}
    cm = (rows.get("compose") or {}).get("out") or {}
    path = pr.get("cues") if pr.get("cues") and os.path.exists(pr["cues"]) else cm.get("cues")
    d = (read_json(path, {}) or {}) if path else {}
    cues = d.get("cues") if isinstance(d, dict) else d
    cues = list(cues or [])
    missed = []
    if params.get("caption_overrides"):
        from vstudio.batch.edits import apply_caption_overrides
        a = (read_json(cm["cues"], {}) or {}) if cm.get("cues") else {}
        cues, _, missed = apply_caption_overrides(
            cues, params["caption_overrides"], asr_cues=a.get("cues") if isinstance(a, dict) else a)
    if warnings is not None:
        warnings.extend(msg("caption-edit-missed", "Previous caption edit not applied", "未沿用上版字幕修改",
                            original=m.get("from"), correction=m.get("to"), time=m.get("t"))
                        for m in missed)
    return _edit_cues(cues)


def _cues_file(path):
    if not path:
        return []
    return _edit_cues(path)


def _edit_cues(source):
    """Keep the shared caption payload, including translations and language metadata."""
    from vstudio.export import load_cues
    return [dict(c.to_dict(), kind=c.meta.get("kind")) for c in load_cues(source) if c.text.strip()]


def resolve(d, output):
    """-> the output record: {id, owner, kind, file, info, mode, master, cues, platform, reason, edit_dir}."""
    d, kind = _owner(d)
    if kind == "project":
        rows = _project_outputs(d, playable=False)
    else:
        rows = [dict(id=r, file=os.path.normpath(os.path.join(d, r)),
                     title=os.path.splitext(os.path.basename(r))[0])
                for r in _work_files(d)]
    o = _match(rows, output)
    if not o:
        raise _err("unknown-output", f"no output {output!r} in {d} (output list --json shows the ids)",
                   f"{d} 里没有成片 {output!r}", output=output, dir=d, known=[r["id"] for r in rows][:50])
    info = _probe(o["file"])
    rec = dict(id=o["id"], owner=d, kind=kind, file=o["file"], title=o.get("title"), info=info, mode="flattened",
               master=None, master_info=None, cues=[], captions_on=False, platform=None, reason=None,
               edit_dir=os.path.join(edits_root(d, kind), slug_id(o["id"])))
    if o.get("platform"):
        rec["platform"] = f"{o['platform']}:{o['orientation']}" if o.get("orientation") else o["platform"]
    master, cues = None, []
    if kind == "project":
        cm = ((o.get("_rows") or {}).get("compose") or {}).get("out") or {}
        if cm.get("master") and os.path.isfile(cm["master"]):
            master = cm["master"]
            rec["caption_warnings"] = []
            cues = _cues_of_job(o["_rows"], o["_params"], warnings=rec["caption_warnings"])
            rec["captions_on"] = bool(o["_params"].get("captions", True))
            finish = (((o.get("_rows") or {}).get("finish") or {}).get("out") or {})
            per_target = finish.get("effects_by_target")
            rec["baseline_effects"] = (per_target.get(rec["platform"], []) if per_target is not None
                                       else finish.get("effects") or [])
            framing = read_json(os.path.splitext(o["file"])[0] + ".crop.json", {})
            if (isinstance(framing, dict) and framing.get("mode_used") in ("letterbox", "pad-blur")
                    and framing.get("target") == [info["w"], info["h"]]
                    and framing.get("src") == master and not framing.get("region")):
                # Recover the actual export transform, not a possibly changed
                # project default. Its fit margins may contain editorial panels.
                rec["framing_mode"] = framing["mode_used"]
        else:
            rec["reason"] = msg("no-master", "the recipe kept no clean master for this output: edits go on top of "
                                "the finished file", "这个成片没有保留干净母版：在成片上叠加编辑")
    else:
        rel = _relpath(o["file"], d)
        from . import imports as IM
        imp = IM.version_of(d, rel)
        if imp:                                  # a finished video imported for second-pass editing
            rec["imported"] = dict(clip=imp["clip"], title=imp["title"], sources=imp["sources"],
                                   shots_path=imp["shots_path"], platform=imp["version"].get("platform"),
                                   original=imp["version"].get("original"))
            v = imp["version"]
            post = v.get("post") or {}
            said = " ".join(x for x in (post.get("title"), post.get("body")) if x)
            if said.strip():                     # editorial hint only: post copy need not match the spoken audio
                from vstudio import bilingual as BL
                rec["lang_hint"] = BL.detect_lang([said])
            if v.get("platform"):
                rec["platform"] = f"{v['platform']}:{v.get('orientation') or 'vertical'}"
        master, cpath = _work_master(d, rel)
        if master:
            cues = _cues_file(cpath)
            rec["captions_on"] = bool(cues)
        else:
            rec["reason"] = msg("no-master", "made outside a pipeline that keeps masters: edits go on top of the "
                                "finished file", "不是保留母版的流程做的：在成片上叠加编辑")
    if master:
        mi = _probe(master)
        if abs(mi["duration"] - info["duration"]) > 0.35:
            rec["reason"] = msg("master-mismatch", f"the master ({mi['duration']:.2f}s) does not match the output "
                                f"({info['duration']:.2f}s): editing the finished file",
                                "母版与成片时长不一致：在成片上编辑", master_s=round(mi["duration"], 2),
                                output_s=round(info["duration"], 2))
        else:
            rec.update(mode="pipeline", master=master, master_info=mi, cues=cues)
    rec["profile"] = _profile_for(info["w"], info["h"], rec["platform"])
    return rec


# --------------------------------------------------------------------------- capabilities
def capabilities(rec, doc=None):
    """Flags the desk greys controls with + the notes explaining each limit ({code, params, message})."""
    pipe = rec["mode"] == "pipeline"
    burned = (doc or {}).get("burned") or {}
    caps = dict(mode=rec["mode"], trim=True, cut=True, cut_snap="words", speed=True, loudness=True, effects=True,
                title_band=True, theme=True, cover=True, export=True, undo=True, ai=True,
                captions_ours=pipe, caption_text=pipe, caption_style=True, caption_restyle_burned=False,
                caption_toggle=pipe, caption_add=True, caption_placements=["ours"] if pipe else ["band", "mask"],
                relayout="master" if pipe else "reframe-file", relayout_layouts=["auto"] if pipe else ["auto", "band"],
                burned_captions=None if pipe else burned.get("captions"), audio=rec["info"]["has_audio"],
                cut_words=True, cut_strategy=cut_strategy(rec, burned))
    notes = []
    if not pipe:
        notes.append(msg("flattened", "edits are applied on top of the finished file (no clean master)",
                         "在成片上叠加编辑（没有干净母版）"))
        notes.append(msg("captions-add-only", "captions can only be added, in a band layout or over a mask; "
                         "burned-in text cannot be restyled", "字幕只能新增（字幕条布局或遮罩上），已烧录的文字不能改样式"))
        notes.append(msg("relayout-crops-burned", "a re-layout reframes the file: burned text near the edges may be "
                         "cropped (use layout band to keep the whole frame)",
                         "换比例会重新取景，边缘的烧录文字可能被裁掉（用 band 布局保留整幅画面）"))
        if rec.get("reason"):
            notes.append(rec["reason"])
    if not rec["info"]["has_audio"]:
        caps["loudness"] = False
        notes.append(msg("no-audio", "the output has no audio track", "成片没有音轨"))
    imp = rec.get("imported")
    caps["imported"] = bool(imp)
    caps["sources"] = len((imp or {}).get("sources") or [])
    sm = shot_map(rec)
    caps["shots"] = sum(1 for x in (sm or {}).get("shots") or [] if x.get("match")) if sm else 0
    caps["shot_swap"] = bool(caps["shots"])
    caps["languages"] = sorted(LANGS)          # export_add {lang}: a version re-voiced + re-captioned in it
    if imp and not caps["sources"]:
        notes.append(msg("no-footage", "no footage is linked: re-cuts and new aspects use the finished video only",
                         "没有关联素材：重剪和换比例只能用成片本身"))
    elif imp and not sm:
        notes.append(msg("shots-not-matched", "the footage is linked but its shots are not matched yet",
                         "已关联素材，镜头还没对齐"))
    return caps, notes


def shot_map(rec):
    """The shot match of an imported output (vstudio.shotmatch via imports.match_shots) or None - also None while a
    pickup's spliced file is what the edits apply to (its shots are not the matched ones)."""
    imp = rec.get("imported")
    if not imp or not imp.get("shots_path") or rec.get("file") != (rec.get("orig") or {}).get("file", rec.get("file")):
        return None
    m = read_json(imp["shots_path"], None)
    if not isinstance(m, dict) or not m.get("shots"):
        return None
    if abs(float(m.get("duration") or 0) - float(rec["info"]["duration"] or 0)) > 0.5:
        return None
    return m


# --------------------------------------------------------------------------- the document
def empty_state():
    return dict(trim=[None, None], cuts=[], speed=1.0, loudness=dict(lufs=None, tp=None),
                captions=dict(enabled=None, style={}, overrides={}, removed=[], added=[], placement=None),
                title=None, theme=None, effects=[], cover=None, exports=[], seq=0, base=None, pickups=[], shots={},
                voiceovers=[])


class Doc:
    def __init__(self, rec):
        self.rec = rec
        self.dir = rec["edit_dir"]
        self.path = os.path.join(self.dir, "edit.json")
        d = read_json(self.path, None)
        sig = file_sig(rec["file"])
        if not isinstance(d, dict) or d.get("version") != DOC_VERSION:
            d = dict(version=DOC_VERSION, output=rec["id"], owner=rec["owner"], kind=rec["kind"], file=rec["file"],
                     created=_stamp(), steps=[], redo=[])
        if d.get("source_sig") and d["source_sig"] != sig:
            d.setdefault("warnings", []).append(msg("source-changed", "the output file changed since the edits "
                                                    "were made; they are re-applied to the new file",
                                                    "成片文件已变化，编辑会重新应用到新文件").copy())
            d.pop("transcript_sig", None)
            d.pop("burned", None)
        d.update(source_sig=sig, mode=rec["mode"], file=rec["file"], master=rec.get("master"))
        self.d = d

    def save(self):
        self.d["updated"] = _stamp()
        os.makedirs(self.dir, exist_ok=True)
        write_json(self.path, self.d)

    def state(self, steps=None):
        st = empty_state()
        # Recipe finishing is part of the original edit, so later chat edits must not erase it.
        if self.rec["mode"] == "pipeline":
            st["effects"] = copy.deepcopy(self.rec.get("baseline_effects") or [])
        act = active_steps(self.d["steps"] if steps is None else steps)
        resets = [(i, o["key"]) for i, s in enumerate(act) for o in s["ops"] if o["op"] == "override_reset"]
        for i, s in enumerate(act):
            later = [k for j, k in resets if j > i] if resets and s.get("by") != "ai" else ()
            for op in s["ops"]:
                op = _without_keys(op, later) if later and not op.get("derived") else op
                if op is not None:
                    st = fold(st, op)
                    if op["op"] == "reset" and self.rec["mode"] == "pipeline":
                        st["effects"] = copy.deepcopy(self.rec.get("baseline_effects") or [])
        if st["captions"]["enabled"] is None:
            st["captions"]["enabled"] = bool(self.rec.get("captions_on"))
        # ids stay unique across reverted steps too (a revert can itself be undone)
        st["seq"] = max([st["seq"]] + [o.get("seq", 0) for s in self.d["steps"] for o in s["ops"]])
        return st


def _stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def reverted_ids(steps):
    """Ids of steps cancelled by a (not itself cancelled) ``revert`` step. Walked newest first, so reverting a
    revert step brings its target back."""
    dead = set()
    for s in reversed(steps):
        if s["id"] in dead:
            continue
        if s.get("revert_of"):
            dead.add(s["revert_of"])
    return dead


def active_steps(steps):
    """The steps whose ops make the current state: everything except revert markers and what they cancel."""
    dead = reverted_ids(steps)
    return [s for s in steps if s["id"] not in dead and not s.get("revert_of")]


# --------------------------------------------------------------------------- her edits (overrides)
# What she changed by hand in the clip editor / inspector is an override: an AI step (a chat proposal, the project
# AI) never changes it unless she points at it, a new render of the output (a re-run, "Redo the visuals") re-applies
# it, the model is told about it, and each one can go back to the AI version (``override_reset {key}``: her ops on
# that key are left out of the fold; undo brings them back). The idea of OpenFilm's ``overrides`` attribute
# (github.com/openfilm/openfilm, MIT): edits a person made that agents must keep.
_STYLE_KEY = "caption_style:"
_SIMPLE_KEYS = {"trim": "trim", "speed": "speed", "loudness": "loudness", "captions": "captions", "title": "title",
                "theme": "theme", "cover": "cover", "caption_placement": "caption_placement"}


def override_keys(op):
    """The things a normalized op sets that count as a hand edit: ``caption:<cue>``, ``caption_style:<field>``,
    ``effect:<id>``, ``title``, ``cover``, ``trim``, ``speed``, ``theme``, ``captions``, ``caption_placement``,
    ``loudness``. Cuts, exports, pickups and shot swaps are not overrides (they are her cut, kept as steps)."""
    k = op.get("op")
    if k in _SIMPLE_KEYS:
        return [_SIMPLE_KEYS[k]]
    if k in ("caption_text", "caption_remove"):
        return [f"caption:{op.get('cue')}"]
    if k == "caption_add":
        return [f"caption:{c.get('id')}" for c in op.get("cues") or [] if c.get("id")]
    if k == "caption_style":
        return [_STYLE_KEY + f for f in sorted(op.get("style") or {})]
    if k in ("effect_add", "effect_update", "effect_remove"):
        return [f"effect:{op.get('id')}"]
    return []


def _without_keys(op, keys):
    """``op`` with the parts that set ``keys`` taken out (a reset to the AI version) -> op | None (nothing left)."""
    mine = set(override_keys(op)) & set(keys)
    if not mine:
        return op
    if op["op"] == "caption_style":
        style = {f: v for f, v in op["style"].items() if _STYLE_KEY + f not in mine}
        return dict(op, style=style) if style else None
    if op["op"] == "caption_add":
        cues = [c for c in op.get("cues") or [] if f"caption:{c.get('id')}" not in mine]
        return dict(op, cues=cues) if cues else None
    return None


def _override_label(key, op, st):
    """{code, params, message, message_zh} naming one override for the desk's list."""
    kind, _, ref = key.partition(":")
    if kind == "caption":
        return msg("override-caption", f"caption {ref}", f"字幕 {ref}", cue=ref)
    if kind == "caption_style":
        return msg("override-caption-style", f"caption {ref}", f"字幕{ref}", field=ref)
    if kind == "effect":
        e = next((x for x in st["effects"] if x["id"] == ref), None) or {}
        sp = FX.SPECS.get(e.get("effect") or op.get("effect") or "") or {}
        return msg("override-effect", f"{sp.get('en') or 'effect'} {ref}", f"{sp.get('zh') or '特效'} {ref}",
                   id=ref, effect=e.get("effect") or op.get("effect"))
    names = dict(trim=("trim", "首尾裁剪"), speed=("speed", "速度"), loudness=("loudness", "响度"),
                 captions=("captions on / off", "字幕开关"), title=("title band", "标题条"), theme=("theme", "配色主题"),
                 cover=("cover", "封面"), caption_placement=("caption placement", "字幕位置"))
    en, zh = names.get(kind, (kind, kind))
    return msg(f"override-{kind.replace('_', '-')}", en, zh)


def overrides(doc, steps=None):
    """Her hand edits in force -> [{key, label, by_step, at, added, ops [describe]}], oldest first. A key is hers
    while the last active step that set it is hers (``by`` not ``ai``); an AI step she applied after it takes it
    over, a ``reset`` clears them all, an ``override_reset`` gives that key back to the AI version."""
    cur, created = _override_map(doc.d["steps"] if steps is None else steps)
    if not cur:
        return []
    st = doc.state(steps)
    out = []
    for key, o in cur.items():
        out.append(dict(key=key, label=_override_label(key, o["op"], st), by_step=o["by_step"], at=o["at"],
                        added=key in created, ops=o["ops"]))
    return out


def _override_map(steps):
    """{key: {by_step, at, op, ops}}, {keys she created} from an edit document's steps."""
    cur, created = {}, set()
    for s in active_steps(steps or []):
        ai_ = s.get("by") == "ai"
        for op in s["ops"]:
            if op["op"] == "reset":
                cur.clear()
                continue
            if op["op"] == "override_reset":
                cur.pop(op["key"], None)
                continue
            if op.get("derived"):
                continue                     # captions / effects re-timed by a cut: the cut is the edit
            if op["op"] == "effect_add" or op["op"] == "caption_add":
                for key in override_keys(op):
                    if not ai_:
                        created.add(key)
            for key in override_keys(op):
                if ai_:
                    cur.pop(key, None)
                    continue
                o = cur.get(key) or dict(key=key, first=s["id"], ops=[])
                o.update(by_step=s["id"], at=s.get("at"), op=op)
                o["ops"] = (o["ops"] + [describe(op)])[-4:]
                cur[key] = o
    return cur, created


def item_overrides(d, item):
    """Her hand edits on every output of one project item -> {output id: [keys]} (only outputs that have some):
    what a re-made item (Redo the visuals) re-applies, for the model's brief. Reads the edit documents only."""
    out = {}
    try:
        rows = list_outputs(d)["outputs"]
    except Exception:  # noqa: BLE001  (a project that cannot list its outputs has no edits to keep)
        return out
    for r in rows:
        if r.get("item") != item or not r.get("steps"):
            continue
        doc = read_json(os.path.join(r["edit_dir"], "edit.json"), None) or {}
        keys = sorted(_override_map(doc.get("steps") or [])[0])
        if keys:
            out[r["id"]] = keys
    return out


_NAMES = dict(title=r"title|标题|标题条|headline", cover=r"cover|thumbnail|封面", trim=r"trim|head|tail|开头|结尾|裁",
              speed=r"speed|faster|slower|倍速|速度|加速|减速|快一点|慢一点", theme=r"theme|look|palette|配色|风格|主题",
              loudness=r"loud|volume|音量|响度|声音", captions=r"captions?|subtitles?|字幕",
              caption_placement=r"caption (?:position|placement)|字幕(?:位置|放)",
              caption_style=r"captions?|subtitles?|字幕")


def named_in(instruction, key, st=None):
    """Does her instruction name the part ``key`` is ("remove the title" names ``title``; an effect by its id, its
    name or its text; a caption by its id or its words)? Then the AI may change it: she asked."""
    t = str(instruction or "")
    if not t.strip():
        return False
    kind, _, ref = key.partition(":")
    if kind in _NAMES and re.search(_NAMES[kind], t, re.I):
        return True
    if kind == "title":
        txt = ((st or {}).get("title") or {}).get("text") if isinstance((st or {}).get("title"), dict) else None
        parts = [x for x in re.split(r"[\s【】,，。.!！?？:：|/-]+", txt or "") if len(x) >= 2 and not x.isdigit()]
        return any(x.lower() in t.lower() for x in parts)
    if kind == "effect":
        e = next((x for x in (st or {}).get("effects") or [] if x["id"] == ref), None)
        if ref and ref in t:
            return True
        if e:
            sp = FX.SPECS.get(e["effect"]) or {}
            words = [sp.get("en"), sp.get("zh"), e["effect"]] + [v for k_, v in (e.get("params") or {}).items()
                                                                 if k_ in ("text", "title", "name") and v]
            return any(w and len(str(w)) >= 2 and str(w).lower() in t.lower() for w in words)
    if kind == "caption":
        return bool(re.search(r"(?:caption|cue|字幕)\s*#?" + re.escape(ref) + r"\b", t, re.I))
    return False


def override_conflict(keys, mine, focus=None, instruction=None, st=None):
    """The keys of an AI op that would change her hand edits (``mine``: {key}), minus what she points at in
    ``focus`` (cues / an effect of the chat context) or names in her ``instruction``: then she asked for that one."""
    pointed = {k for k in mine if named_in(instruction, k, st)}
    for c in (focus or {}).get("cues") or []:
        pointed.add(f"caption:{c.get('id') if isinstance(c, dict) else c}")
    eff = (focus or {}).get("effect")
    if eff:
        pointed.add(f"effect:{eff.get('id') if isinstance(eff, dict) else eff}")
    return sorted((set(keys) & set(mine)) - pointed)


def kept_message(keys):
    return msg("user-override", "you changed this by hand, so the AI left it as you made it (Reset to the AI "
               "version first to let the AI change it)", "这里你手动改过，AI 保留了你的版本（想让 AI 改，先「恢复 AI 版本」）",
               keys=list(keys))


def guard_ai_op(n, mine, focus=None, instruction=None, st=None):
    """An AI op against her overrides -> (op to keep | None, error msg | None, warning | None). A theme keeps her
    colours (restyle off); a reset is refused while she has hand edits; anything else touching one is dropped -
    unless she points at it (``focus``) or names it in her ``instruction``."""
    if not mine:
        return n, None, None
    if n["op"] == "reset" and not re.search(r"\breset\b|start over|from scratch|全部恢复|重来|恢复原样", str(instruction or ""),
                                            re.I):
        return None, kept_message(sorted(mine)), None
    if n["op"] == "reset":
        return n, None, None
    if n["op"] == "theme" and n.get("restyle") and any(
            (k.startswith(_STYLE_KEY) or k == "title" or k.startswith("effect:")) and not named_in(instruction, k, st)
            for k in mine):
        return dict(n, restyle=False), None, msg("theme-kept-yours", "the new theme keeps the colours you set by "
                                                 "hand", "新配色保留了你手动设置的颜色")
    hit = override_conflict(override_keys(n), mine, focus, instruction, st)
    if hit:
        return None, kept_message(hit), None
    return n, None, None


def overrides_note(mine):
    """One line for a model prompt: what she changed by hand (keep it)."""
    if not mine:
        return ""
    return ("The creator changed these by hand in the editor; they are kept (an op that changes them is dropped "
            "unless she points at that exact part): " + ", ".join(sorted(mine)) + ".")


# --------------------------------------------------------------------------- fold (pure: normalized op -> state)
def fold(st, op):
    st = copy.deepcopy(st)
    k = op["op"]
    c = st["captions"]
    if k == "trim":
        st["trim"] = [op.get("start"), op.get("end")]
    elif k == "cut":
        st["cuts"] = merge_cuts(st["cuts"] + [[op["start"], op["end"], op.get("why") or ""]])
    elif k == "cut_remove":
        st["cuts"] = [x for i, x in enumerate(st["cuts"]) if i != op["index"]]
    elif k == "speed":
        st["speed"] = op["value"]
    elif k == "loudness":
        st["loudness"] = dict(lufs=op.get("lufs"), tp=op.get("tp"))
    elif k == "captions":
        c["enabled"] = op["enabled"]
    elif k == "caption_text":
        if op["cue"].startswith("a"):
            for a in c["added"]:
                if a["id"] == op["cue"]:
                    a["text"] = op["text"]
        else:
            c["overrides"][op["cue"]] = op["text"]
            if "review_text" in op:
                c.setdefault("review", {})[op["cue"]] = op["review_text"]
            elif "review" in c:
                c["review"].pop(op["cue"], None)
    elif k == "caption_style":
        c["style"] = {kk: v for kk, v in dict(c["style"], **op["style"]).items() if v is not None}
    elif k == "caption_add":
        for cue in op["cues"]:
            c["added"].append(dict(cue))
        st["seq"] = max(st["seq"], op.get("seq", 0))
        if op.get("placement"):
            c["placement"] = op["placement"]
    elif k == "caption_remove":
        if op["cue"].startswith("a"):
            c["added"] = [a for a in c["added"] if a["id"] != op["cue"]]
        elif op["cue"] not in c["removed"]:
            c["removed"].append(op["cue"])
    elif k == "caption_placement":
        c["placement"] = op["placement"]
    elif k == "title":
        st["title"] = op.get("title")
    elif k == "theme":
        st["theme"] = op.get("theme")
        if op.get("restyle", True):
            c["style"] = {kk: v for kk, v in c["style"].items() if kk not in THEME_LOOK["caption"]}
            if st.get("title"):
                st["title"] = {kk: v for kk, v in st["title"].items() if kk not in THEME_LOOK["title"]}
            for e in st["effects"]:
                e["params"] = {kk: (None if kk in THEME_LOOK["effect"] else v) for kk, v in e["params"].items()}
    elif k == "effect_add":
        st["effects"].append(dict(id=op["id"], effect=op["effect"], start=op["start"], end=op["end"],
                                  params=dict(op["params"])))
        st["seq"] = max(st["seq"], op.get("seq", 0))
    elif k == "effect_remove":
        st["effects"] = [e for e in st["effects"] if e["id"] != op["id"]]
    elif k == "effect_update":
        for e in st["effects"]:
            if e["id"] == op["id"]:
                e["start"], e["end"] = op["start"], op["end"]
                e["params"] = dict(op["params"])
    elif k == "cover":
        st["cover"] = op.get("cover")
    elif k == "export_add":
        x = dict(target=op["target"], layout=op.get("layout") or "auto")
        if op.get("lang"):
            x.update(lang=op["lang"], src_lang=op.get("src_lang"), lines=op.get("lines") or [],
                     voice=op.get("voice") or "auto")
        st["exports"] = [e for e in st["exports"] if e["target"] != op["target"]] + [x]
    elif k == "export_remove":
        st["exports"] = [x for x in st["exports"] if x["target"] != op["target"]]
    elif k == "pickup":
        st = remap(st, op["at"], op["end"], op["dur"])
        st["base"] = op["file"]
        st["pickups"] = (st.get("pickups") or []) + [dict(id=op["id"], start=op["at"], end=round(op["at"] + op["dur"], 5),
                                                          text=op.get("text") or "", replaced=op.get("replaced") or "")]
    elif k == "shot_swap":
        sh = dict(st.get("shots") or {})
        if op.get("swap"):
            sh[str(op["shot"])] = dict(op["swap"])
        else:
            sh.pop(str(op["shot"]), None)
        st["shots"] = sh
    elif k == "voiceover":                       # a new full narration replaces the previous full take
        def replaced(v):
            return v["id"] == op["id"] or (
                op.get("mode") == v.get("mode") == "full"
                and max(v["start"], op["start"]) < min(v["end"], op["end"]))
        st["voiceovers"] = [v for v in st.get("voiceovers") or [] if not replaced(v)] + [
            {kk: v for kk, v in op.items() if kk not in ("op", "seq")}]
        st["seq"] = max(st["seq"], op.get("seq", 0))
    elif k == "voiceover_remove":
        st["voiceovers"] = [v for v in st.get("voiceovers") or [] if v["id"] != op["id"]]
    elif k == "revert":
        pass                                     # a marker: Doc.state() skips the step it cancels
    elif k == "override_reset":
        pass                                     # Doc.state() leaves her ops on that key out
    elif k == "reset":
        seq = st["seq"]
        st = empty_state()
        st["seq"] = seq
    return st


def remap(st, at, end, dur):
    """The state on a pickup's new timeline: times before ``at`` stay, [at, end) is gone (replaced), times from
    ``end`` on move by ``dur - (end - at)``. Ranges are split around the insert (a cut running across ``at`` keeps
    its part before it and continues after the pickup); what collapses to nothing is dropped."""
    d = float(dur) - (float(end) - float(at))

    def pt(t, side):
        if t is None:
            return None
        t = float(t)
        if t < at or (side == "start" and t == at):
            return t
        if t >= end and not (side == "end" and t == end == at):
            return round(t + d, 5)
        return at if side == "start" else round(at + dur, 5)       # inside the replaced range: keep the pickup

    def rng(a, b):
        """[a, b] -> pieces on the new timeline (before the insert / after it)."""
        out = []
        if a < at:
            out.append((a, min(b, at)))
        if b > end:
            out.append((max(a, end) + d, b + d))
        return [(round(x, 5), round(y, 5)) for x, y in out if y - x > 0.02]
    st = copy.deepcopy(st)
    st["cuts"] = merge_cuts([[x, y, w] for a, b, w in st["cuts"] for x, y in rng(float(a), float(b))])
    t0, t1 = st["trim"]
    st["trim"] = [pt(t0, "start"), pt(t1, "end")]
    effs = []
    for e in st["effects"]:
        span = rng(float(e["start"]), float(e["end"])) if float(e["end"]) > float(e["start"]) else None
        if span is None:
            effs.append(dict(e, start=pt(e["start"], "start"), end=pt(e["end"], "start")))
        elif span:
            effs.append(dict(e, start=span[0][0], end=span[-1][1]))
    st["effects"] = effs
    c = st["captions"]
    added = []
    for q in c["added"]:
        span = rng(float(q["start"]), float(q["end"]))
        if span:
            added.append(dict(q, start=span[0][0], end=span[-1][1]))
    c["added"] = added
    if isinstance(st.get("cover"), dict) and st["cover"].get("t") is not None:
        st["cover"] = dict(st["cover"], t=pt(st["cover"]["t"], "start"))
    pks = []
    for p in st.get("pickups") or []:
        span = rng(float(p["start"]), float(p["end"]))
        if span:
            pks.append(dict(p, start=span[0][0], end=span[-1][1]))
    st["pickups"] = pks
    return st


def merge_cuts(cuts):
    cs = sorted([[float(a), float(b), w] for a, b, w in (list(x)[:3] + [""] * (3 - len(list(x)[:3])) for x in cuts)])
    out = []
    for a, b, w in cs:
        if out and a <= out[-1][1] + 0.02:
            out[-1][1] = max(out[-1][1], b)
            out[-1][2] = "; ".join(x for x in (out[-1][2], w) if x)
        else:
            out.append([a, b, w])
    return [[round(a, 5), round(b, 5), w] for a, b, w in out]     # 5 decimals: zero-crossed edges are sub-ms


# --------------------------------------------------------------------------- timeline
def segments(st, dur):
    """Kept source ranges: trim minus cuts."""
    a = float(st["trim"][0] if st["trim"][0] is not None else 0.0)
    b = float(st["trim"][1] if st["trim"][1] is not None else dur)
    segs = [[a, b]]
    for ca, cb, _ in st["cuts"]:
        nxt = []
        for x, y in segs:
            if cb <= x or ca >= y:
                nxt.append([x, y])
                continue
            if ca > x:
                nxt.append([x, ca])
            if cb < y:
                nxt.append([cb, y])
        segs = nxt
    return [[round(x, 5), round(y, 5)] for x, y in segs if y - x > 0.04]


def joins(st, segs):
    """Transitions at cut joins: [{index k (between seg k and k+1), effect id, transition, duration}]."""
    out = {}
    bounds = [(segs[k][1], segs[k + 1][0]) for k in range(len(segs) - 1)]
    for e in st["effects"]:
        if e["effect"] != "xfade-joins":
            continue
        t = float(e["start"])
        best = None
        for k, (ea, sb) in enumerate(bounds):
            dist = 0.0 if ea - 0.05 <= t <= sb + 0.05 else min(abs(t - ea), abs(t - sb))
            if dist <= 0.35 and (best is None or dist < best[1]):
                best = (k, dist)
        if best is not None:
            k = best[0]
            room = min(segs[k][1] - segs[k][0], segs[k + 1][1] - segs[k + 1][0]) * 0.45
            d = round(min(float(e["params"].get("duration") or 0.4), room), 3)
            if d >= 0.05:
                out[k] = dict(index=k, id=e["id"], transition=e["params"].get("transition") or "fade", duration=d)
    return [out[k] for k in sorted(out)]


class Timeline:
    """Source (original output) seconds <-> edited seconds, through trim, cuts, transitions and speed."""

    def __init__(self, st, dur):
        self.segs = segments(st, dur)
        self.joins = joins(st, self.segs)
        jd = {j["index"]: j["duration"] for j in self.joins}
        self.speed = float(st["speed"] or 1.0)
        self.offs, o = [], 0.0
        for k, (a, b) in enumerate(self.segs):
            self.offs.append(o)
            o += (b - a) - jd.get(k, 0.0)
        self.length_src = sum(b - a for a, b in self.segs) - sum(jd.values())
        self.duration = self.length_src / self.speed

    def to_edit(self, t, side="start"):
        """Edited time of source ``t``; inside a cut -> the next kept start (side start) / previous end (end)."""
        for k, (a, b) in enumerate(self.segs):
            if a - 1e-6 <= t <= b + 1e-6:
                return (self.offs[k] + min(max(t, a), b) - a) / self.speed
            if t < a:
                if side == "start":
                    return self.offs[k] / self.speed
                if k == 0:
                    return None
                pa, pb = self.segs[k - 1]
                return (self.offs[k - 1] + pb - pa) / self.speed
        if side == "end" and self.segs:
            a, b = self.segs[-1]
            return (self.offs[-1] + b - a) / self.speed
        return None

    def to_src(self, e):
        x = float(e) * self.speed
        for k, (a, b) in enumerate(self.segs):
            if x <= self.offs[k] + (b - a) + 1e-6 or k == len(self.segs) - 1:
                return round(a + max(0.0, min(b - a, x - self.offs[k])), 3)
        return None

    def span(self, s, e):
        a, b = self.to_edit(s, "start"), self.to_edit(e, "end")
        if a is None or b is None or b - a < 0.04:
            return None
        return a, b

    def as_dict(self):
        return dict(segments=self.segs, joins=self.joins, speed=self.speed, duration=round(self.duration, 3))


# --------------------------------------------------------------------------- transcript (cut snapping)
def _transcriber():
    if TRANSCRIBE is not None:
        return TRANSCRIBE
    ref = os.environ.get("VSTUDIO_OUTPUT_TRANSCRIBER")
    if ref:
        mod, _, attr = ref.rpartition(":")
        if mod.endswith(".py") and os.path.isfile(mod):          # "/abs/fixture.py:fn" (tests: no PYTHONPATH needed)
            import importlib.util
            spec = importlib.util.spec_from_file_location("vstudio_test_transcriber", mod)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            fn = getattr(m, attr)
        else:
            from vstudio.batch.util import import_ref
            fn = import_ref(ref)
        return lambda path, language=None: fn(path, language=language)

    def run(path, language=None):
        from vstudio import asr
        return asr.transcribe(path, language=language, cache=False)
    return run


def transcript_path(doc):
    """``transcript.json`` for the output itself; ``transcripts/<sig>.json`` for a pickup's spliced file."""
    sig = getattr(doc, "tsig", None) or doc.d["source_sig"]
    if sig == doc.d["source_sig"]:
        return os.path.join(doc.dir, "transcript.json")
    return os.path.join(doc.dir, "transcripts", f"{sig}.json")


def _tsig(doc):
    return getattr(doc, "tsig", None) or doc.d["source_sig"]


def _transcript_language(value):
    """Keep ASR language codes, never a free-form hint or the detection mode 'auto'."""
    value = str(value or "").strip().lower()
    return value if re.fullmatch(r"[a-z]{2,3}", value) and value != "und" else None


def write_words(doc, W, language=None):
    path = transcript_path(doc)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tr = dict(sig=_tsig(doc), file=doc.rec["file"], words=W, at=_stamp(), joined=1)
    if language := _transcript_language(language):
        tr["language"] = language
    write_json(path, tr)
    return W


def _heard(doc, W):
    """``W`` without what whisper invented over music / silence (``asr.drop_hallucinated_words``): a music-only clip
    whose cached transcript reads "Thank you." twice has no words, so it opens on its timeline and gets no captions."""
    if not W:
        return W
    from vstudio.asr import drop_hallucinated_words
    return drop_hallucinated_words(W, duration=(doc.rec.get("info") or {}).get("duration"))


def words(doc, required=True):
    """Word timings of the output (source seconds), transcribed once per file signature and cached in the edit
    folder (``transcript.json``; a pickup's spliced file: ``transcripts/<sig>.json``). -> [{"w","t","te"}] ([] when
    unavailable and not required, or when all whisper heard was a hallucination over music)."""
    path = transcript_path(doc)
    tr = read_json(path, None)
    if isinstance(tr, dict) and tr.get("sig") == _tsig(doc) and not _split_terms(tr):
        return _heard(doc, tr["words"])
    W = _pipeline_words(doc)
    if W:
        return W
    if not doc.rec["info"]["has_audio"]:
        if required:
            raise _err("no-audio", "the output has no audio: nothing to transcribe", "成片没有音轨，无法转写")
        return []
    try:
        from vstudio.batch.livestatus import write as lw
        lw(doc.dir, "running", stage="transcribe", message=os.path.basename(doc.rec["file"]), by="output-edit")
        # An imported post can be localized independently of its audio. Let ASR honor the user's
        # configured language/detection mode instead of forcing the post's English/Chinese hint.
        language = None if doc.rec.get("imported") else doc.rec.get("lang_hint")
        raw = _transcriber()(doc.rec["file"], language=language)
    except Exception as e:  # noqa: BLE001
        if required:
            raise _err("transcribe-failed", f"could not transcribe the output: {str(e)[:200]}",
                       "转写失败", error=str(e)[:200]) from e
        return []
    finally:
        from vstudio.batch.livestatus import write as lw
        lw(doc.dir, "done", stage="transcribe", by="output-edit")
    if isinstance(raw, dict):
        W = _flat_words(raw)
    else:
        W = []
        for w in raw or []:
            row = dict(w=str(w["w"]), t=float(w["t"]), te=float(w["te"]))
            if w.get("p") is not None:
                row["p"] = round(float(w["p"]), 3)
            W.append(row)
    return _heard(doc, write_words(doc, W, raw.get("language") if isinstance(raw, dict) else None))


_LATIN = re.compile(r"[A-Za-z0-9']+")


def _split_terms(tr):
    """A transcript cached before sub-word joining (no ``joined``) of Chinese speech with English tokens side by side:
    it may show "s au ce" for "source", so it is transcribed again once."""
    if tr.get("joined"):
        return False
    W = tr.get("words") or []
    if not any(re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", str(w.get("w", ""))) for w in W):
        return False
    return any(_LATIN.fullmatch(str(a.get("w", ""))) and _LATIN.match(str(b.get("w", ""))) and
               float(b.get("t", 0)) - float(a.get("te", 0)) <= 0.02 for a, b in zip(W, W[1:]))


def _flat_words(raw):
    """``asr.words_of`` that keeps the word probability (``p``, used by the low-confidence marks) when present."""
    segs = raw.get("segments") if isinstance(raw, dict) else raw
    if not segs and isinstance(raw, dict) and raw.get("words"):
        segs = [dict(words=[dict(word=w.get("w", w.get("word", "")), start=w.get("t", w.get("start")),
                                 end=w.get("te", w.get("end")), probability=w.get("p", w.get("probability")))
                            for w in raw["words"]])]
    from vstudio.asr import join_subwords
    out = []
    for s in segs or []:
        for w in join_subwords(s.get("words") or []):      # "s" "au" "ce" in Chinese speech -> "sauce"
            txt = str(w.get("word", "")).strip()
            if not txt:
                continue
            row = dict(w=txt, t=round(float(w["start"]), 3), te=round(float(w["end"]), 3))
            p = w.get("probability", w.get("p"))
            if p is not None:
                row["p"] = round(float(p), 3)
            out.append(row)
    return out


def words_sig(W):
    """Signature of a word list (text + times): a word selection made against another transcript is stale."""
    return sha1_json([[w["w"], round(float(w["t"]), 3), round(float(w["te"]), 3)] for w in W or []], 10)


def cached_words(doc):
    """The cached transcript words of this output (never transcribes) or None. A speech-pipeline cut that was
    never transcribed gets the pipeline's own words, mapped through its cuts (``_pipeline_words``)."""
    tr = read_json(transcript_path(doc), None)
    if isinstance(tr, dict) and tr.get("sig") == _tsig(doc) and isinstance(tr.get("words"), list):
        return _heard(doc, tr["words"])
    return _pipeline_words(doc)


def _pipeline_words(doc):
    """The source transcript mapped through the batch job's cuts (``batch.transcripts.mapped_words``) for an
    output that is a pipeline cut and not a pickup splice: cached as its transcript so it opens with words and
    word cuts snap to them, no second ASR pass. None otherwise."""
    if _tsig(doc) != doc.d["source_sig"]:
        return None
    try:
        from vstudio.batch.transcripts import mapped_transcript
        tr = mapped_transcript(doc.rec["file"], duration=doc.rec["info"].get("duration"))
        if not tr and doc.rec.get("master"):
            tr = mapped_transcript(doc.rec["master"], duration=doc.rec["info"].get("duration"))
    except Exception:  # noqa: BLE001  (a hint: the output is transcribed as before)
        return None
    if not tr:
        return None
    W = tr["words"]
    try:
        write_words(doc, W, tr.get("language"))
    except OSError:
        pass
    return W


def _energy(doc, W):
    try:
        from vstudio import cleanup as C
        return C.energy_of(doc.rec["file"], W)
    except Exception:  # noqa: BLE001  (whisper times only)
        return None


# --------------------------------------------------------------------------- cut edges: zero crossings, caption lines
ZC_WIN = 0.005          # s: a cut edge moves at most this far to the nearest audio zero crossing


def zero_cross(samples, sr, t, t0, win=ZC_WIN):
    """The audio zero crossing nearest to ``t`` within ±``win`` s (linear interpolation between the two samples
    around the sign change) in a mono float array ``samples`` that starts at absolute time ``t0``; ``t`` itself
    when there is none. Pure."""
    import numpy as np
    x = np.asarray(samples, dtype=np.float64).ravel()
    if x.size < 2 or not sr:
        return t
    c = (t - t0) * sr
    lo = max(0, int(np.floor((t - win - t0) * sr)))
    hi = min(x.size - 1, int(np.ceil((t + win - t0) * sr)))
    if hi - lo < 1:
        return t
    seg = x[lo:hi + 1]
    neg = seg < 0
    k = np.nonzero(neg[1:] != neg[:-1])[0]
    if k.size == 0:
        return t
    a, b = seg[k], seg[k + 1]
    den = np.where(np.abs(a - b) > 1e-12, a - b, 1.0)
    pos = lo + k + np.clip(a / den, 0.0, 1.0)
    pos = pos[np.abs(pos - c) <= win * sr + 1e-9]
    if pos.size == 0:
        return t
    return float(t0 + pos[int(np.argmin(np.abs(pos - c)))] / sr)


def _pcm_window(path, t, win=0.01, sr=48000):
    """~2*win s of mono float PCM around ``t`` (one tiny ffmpeg call) -> (samples, sr, t0) or None on any
    failure (no audio stream, no ffmpeg)."""
    import subprocess

    import numpy as np
    try:
        from vstudio import media
        t0 = max(0.0, float(t) - win)
        r = subprocess.run([media.ffmpeg_bin(), "-v", "error", "-ss", f"{t0:.6f}", "-i", path, "-t", f"{2 * win:.6f}",
                            "-vn", "-map", "0:a:0", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                           capture_output=True, timeout=30)
        if r.returncode != 0:
            return None
        x = np.frombuffer(r.stdout, np.float32)
        return (x, sr, t0) if x.size >= 8 else None
    except Exception:  # noqa: BLE001
        return None


def _zero_edges(rec, s, e):
    """(s', e', applied): both cut edges moved to the nearest zero crossing (±5 ms) of the audio the renderer
    cuts (the master in pipeline mode)."""
    if not rec["info"].get("has_audio"):
        return s, e, False
    src = rec["master"] if rec["mode"] == "pipeline" and rec.get("master") else rec["file"]
    out, hit = [], False
    for t in (s, e):
        w = _pcm_window(src, t)
        z = zero_cross(w[0], w[1], t, w[2]) if w else t
        hit = hit or z != t
        out.append(round(z, 5))
    if out[1] - out[0] < 0.03:
        return s, e, False
    return out[0], out[1], hit


def cut_strategy(rec, burned=None):
    """How a transcript cut treats the picture: ``remaster`` (pipeline: captions are re-composed), ``snap_captions``
    (flattened with burned captions: edges snap to caption line boundaries), ``hard`` (flattened, none detected)."""
    if rec["mode"] == "pipeline":
        return "remaster"
    return "snap_captions" if (burned or {}).get("captions") else "hard"


def _doc_strategy(doc):
    if doc.rec["mode"] == "pipeline":
        return "remaster"
    b = doc.d.get("burned")
    return cut_strategy(doc.rec, b if isinstance(b, dict) else burned_text(doc))


CAPTION_SNAP_S = 0.3


def _caption_gaps(W):
    """Silences between the burned caption lines, approximated by ``subs.cues_from_words(W, max_chars=14)`` (the
    burned captions were made from the same speech): [(a, b)] incl. the open ends."""
    from vstudio import subs
    mids = [(w["t"] + w["te"]) / 2 for w in W]
    groups = []
    for c in subs.cues_from_words(W, max_chars=14, fixes=False):
        ws = [w for w, m in zip(W, mids) if c.start - 1e-3 <= m <= c.end + 1e-3]
        if ws:
            groups.append((ws[0]["t"], ws[-1]["te"]))
    if not groups:
        return [(float("-inf"), float("inf"))]
    return [(float("-inf"), groups[0][0])] + [(a[1], b[0]) for a, b in zip(groups, groups[1:])] + \
        [(groups[-1][1], float("inf"))]


def _snap_captions(W, s, e):
    """Move each edge of a transcript cut to the nearest caption line boundary within 0.3 s -> (s, e, warnings)."""
    gaps = _caption_gaps(W)
    out, warns = [], []
    for t in (s, e):
        if any(a - 1e-3 <= t <= b + 1e-3 for a, b in gaps):
            out.append(t)
            continue
        best = None
        for a, b in gaps:
            pad = 0.03 if b - a > 0.06 else (b - a) / 2
            p = min(max(t, a + pad), b - pad)
            if best is None or abs(p - t) < abs(best - t):
                best = p
        if best is not None and abs(best - t) <= CAPTION_SNAP_S:
            out.append(round(best, 3))
        else:
            out.append(t)
            warns.append(msg("cut-splits-burned-caption", "this cut splits a caption burned into the picture",
                             "这处剪辑会切断画面里的字幕", at=round(t, 2)))
    if out[1] - out[0] < 0.03:
        return s, e, warns
    return out[0], out[1], warns


def _index(v, name, n):
    if isinstance(v, str) and re.fullmatch(r"\s*\d+\s*", v):          # --param gap=3 from the CLI
        v = int(v)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v:
        raise _err("bad-param", f"{name} must be a word index", f"{name} 需要词序号", name=name, value=v)
    i = int(v)
    if not 0 <= i < n:
        raise _err("bad-param", f"{name}={i} is outside the transcript (0-{n - 1})", f"{name} 超出文字稿范围",
                   name=name, value=i, n=n)
    return i


# --------------------------------------------------------------------------- burned text detection
def burned_text(doc):
    """{captions: bool, band: lower|middle, box [x0,y0,x1,y1] fractions} of the flattened file (cached)."""
    b = doc.d.get("burned")
    if isinstance(b, dict):
        return b
    out = dict(captions=None, band=None, box=None)
    try:
        from vstudio.intake import inventory as I
        old = I.FACES
        I.FACES = lambda img: []
        try:
            fr = I._frames(doc.rec["file"], doc.rec["info"]["duration"], n=6)
            facts = I.visual_facts([I.frame_stats(img) for _, img in fr], doc.rec["info"]["w"], doc.rec["info"]["h"])
        finally:
            I.FACES = old
        out["captions"] = bool(facts.get("burned_captions"))
        out["band"] = facts.get("caption_band")
        if out["captions"]:
            out["box"] = [0.06, 0.70, 0.94, 0.96] if out["band"] == "lower" else [0.06, 0.53, 0.94, 0.77]
    except Exception:  # noqa: BLE001  (no cv2 / unreadable: unknown)
        pass
    doc.d["burned"] = out
    return out


# --------------------------------------------------------------------------- op validation (-> normalized op)
def _num(v, name, code="bad-param"):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise _err(code, f"{name} must be a number, got {v!r}", f"{name} 需要数字", name=name, value=v) from None
    if x != x:
        raise _err(code, f"{name} must be a number", f"{name} 需要数字", name=name, value=v)
    return x


def _src_time(v, name, op, tl, dur):
    t = _num(v, name)
    if op.get("time_base") == "edited":
        t = tl.to_src(t)
    if t < -0.01 or t > dur + 0.01:
        raise _err("bad-time", f"{name}={t:g}s is outside the output (0-{dur:.2f}s)", f"{name} 超出成片范围",
                   name=name, value=round(t, 3), duration=round(dur, 3))
    return round(min(max(t, 0.0), dur), 3)


def _cue_rows(rec, st):
    """The caption list the editor shows: pipeline cues (id = index) + added ones (id a<n>), source seconds."""
    c = st["captions"]
    rows = []
    for i, cue in enumerate(rec.get("cues") or []):
        k = str(i)
        rows.append(dict(id=k, start=cue["start"], end=cue["end"], text=c["overrides"].get(k, cue["text"]),
                         original=cue["text"], edited=k in c["overrides"], removed=k in c["removed"], added=False,
                         kind=cue.get("kind")))
        if k in c.get("review", {}):
            rows[-1]["review_text"] = c["review"][k]
    for a in c["added"]:
        rows.append(dict(id=a["id"], start=a["start"], end=a["end"], text=a["text"], original=None, edited=False,
                         removed=False, added=True, kind=None))
    return rows


CAPTION_STYLE = dict(size={"type": "number", "minimum": 0.6, "maximum": 1.8}, color={"type": "color"},
                     highlight={"type": "color"}, keywords={"type": "array"}, stroke={"type": "number", "minimum": 0,
                                                                                         "maximum": 0.2},
                     stroke_color={"type": "color"}, position={"enum": ["bottom", "middle", "top", "custom"]},
                     y={"type": "number", "minimum": 0.05, "maximum": 0.95},
                     font={"enum": ["cjk-bold", "cjk", "serif"]}, box={"type": "boolean"},
                     box_color={"type": "color"}, max_lines={"type": "number", "minimum": 1, "maximum": 3})
TITLE_KEYS = ("text", "sub", "color", "band_color", "y", "height", "size")


def _color(v, name):
    if v in (None, ""):
        return None
    from vstudio import draw as D
    try:
        D.rgb(v)
    except (ValueError, TypeError):
        raise _err("bad-param", f"{name}: not a colour ({v!r}; use #RRGGBB)", f"{name} 不是颜色", name=name,
                   value=v) from None
    return v if str(v).startswith("#") or isinstance(v, (list, tuple)) else "#" + str(v)


def _style(raw):
    out, warns = {}, []
    for k, v in (raw or {}).items():
        if k not in CAPTION_STYLE:
            warns.append(msg("unknown-param", f"caption style: unknown key {k!r} dropped", f"字幕样式：未知参数 {k}",
                             name=k))
            continue
        d = CAPTION_STYLE[k]
        if v is None:
            out[k] = None
        elif d.get("type") == "color":
            out[k] = _color(v, k)
        elif d.get("type") == "number":
            x = _num(v, k)
            out[k] = min(max(x, d["minimum"]), d["maximum"])
        elif d.get("type") == "array":
            out[k] = [str(x) for x in (v if isinstance(v, (list, tuple)) else re.split(r"[,，|｜]", str(v))) if str(x).strip()]
        elif d.get("type") == "boolean":
            out[k] = bool(v) if not isinstance(v, str) else v.lower() in ("1", "true", "yes", "on")
        elif "enum" in d:
            if v not in d["enum"]:
                raise _err("bad-param", f"caption style {k}: one of {', '.join(d['enum'])}", f"字幕样式 {k} 取值无效",
                           name=k, value=v, allowed=d["enum"])
            out[k] = v
    return out, warns


def target_key(t):
    from vstudio import platform as P
    s = str(t or "").strip()
    s = TARGET_ALIASES.get(s, TARGET_ALIASES.get(s.lower(), s))
    try:
        if ":" in s:
            name, ori = s.split(":", 1)
            ori = TARGET_ALIASES.get(ori, ori)
            p = P.profile(name, ori)
        else:
            p = P.profile(s)
    except Exception:  # noqa: BLE001
        raise _err("unknown-target", f"unknown export target {t!r} (platform[:orientation], 3:4, 9:16, 16:9)",
                   f"未知的导出目标 {t!r}", target=t, known=P.list_profiles()) from None
    return f"{p.name}:{p.orientation}"


def _new_id(st, prefix):
    st["seq"] += 1
    return f"{prefix}{st['seq']}", st["seq"]


def normalize(doc, st, op):
    """Validate one op against the output + the current state -> (normalized op, value, warnings). Raises
    OutputError with a code on a refusal. Pure except for cached transcript / detection reads."""
    rec = doc.rec
    if not isinstance(op, dict) or "op" not in op:
        raise _err("bad-op", "an op is an object with an 'op' key", "操作需要 op 字段")
    k = str(op["op"]).strip().lower().replace("-", "_")
    k = {"add_effect": "effect_add", "remove_effect": "effect_remove", "move_effect": "effect_update",
         "effect_move": "effect_update", "update_effect": "effect_update", "uncut": "cut_remove",
         "caption": "caption_text", "add_caption": "caption_add", "export": "export_add", "title_band": "title",
         "subtitle_style": "caption_style", "voice_over": "voiceover", "narration": "voiceover", "tts": "voiceover",
         "add_voiceover": "voiceover", "remove_voiceover": "voiceover_remove"}.get(k, k)
    if k not in OPS:
        raise _err("unknown-op", f"unknown op {op['op']!r}; ops: {', '.join(OPS)}", f"未知操作 {op['op']!r}",
                   op=op["op"], ops=list(OPS))
    dur = rec["info"]["duration"]
    tl = Timeline(st, dur)
    pipe = rec["mode"] == "pipeline"
    warns, value = [], {}
    n = dict(op=k)
    if k == "pickup":                            # made by pickup() only: the spliced file must exist
        if not (isinstance(op.get("file"), str) and os.path.isfile(op["file"])):
            raise _err("bad-param", "a pickup op is made by `output pickup`", "补录请用 output pickup", param="file")
        return {kk: op[kk] for kk in ("op", "id", "at", "end", "dur", "file", "src", "text", "replaced", "gain_db",
                                       "room_db") if kk in op}, dict(text=op.get("text")), []

    if k == "trim":
        s = op.get("start", st["trim"][0])
        e = op.get("end", st["trim"][1])
        s = _src_time(s, "start", op, tl, dur) if s is not None else None
        e = _src_time(e, "end", op, tl, dur) if e is not None else None
        a, b = (s or 0.0), (e if e is not None else dur)
        W = words(doc, required=False) if op.get("snap", True) else []
        if W and (s or e is not None):
            from vstudio import cleanup as C
            sa, sb = C.snap_range(W, a, b, _energy(doc, W))
            if s is not None:
                s = round(max(0.0, sa), 3)
            if e is not None:
                e = round(min(dur, sb), 3)
            a, b = (s or 0.0), (e if e is not None else dur)
            value["snapped"] = True
        if b - a < MIN_KEEP_S:
            raise _err("too-short", f"only {b - a:.2f}s would be left (at least {MIN_KEEP_S:g}s)",
                       f"只剩 {b - a:.2f} 秒（至少 {MIN_KEEP_S:g} 秒）", kept_s=round(b - a, 3), min_s=MIN_KEEP_S)
        n.update(start=s, end=e)
        value.update(start=s, end=e)
    elif k == "cut":
        from vstudio import cleanup as C
        by_words, by_gap = op.get("words") is not None, op.get("gap") is not None
        no_snap = bool(op.get("no_snap"))
        W = None
        if by_words or by_gap or op.get("sig"):
            W = words(doc)
            if op.get("sig") and str(op["sig"]) != words_sig(W):
                raise _err("stale-words", "the transcript changed since you selected these words; select again",
                           "文字稿已更新，请重新选择", expected=words_sig(W), got=op["sig"])
        why = str(op.get("why") or ("pause" if by_gap else ""))
        said = ""
        if by_gap:
            i = _index(op["gap"], "gap", max(0, len(W) - 1))
            keep = min(2.0, max(0.05, _num(op.get("keep", 0.25), "keep")))
            g = float(W[i + 1]["t"]) - float(W[i]["te"])
            if g < keep + 0.05:
                raise _err("bad-param", f"the pause after word {i} is {g:.2f}s: too short to shorten to {keep:g}s",
                           f"这个停顿只有 {g:.2f} 秒，不能再缩短", name="gap", value=i, gap_s=round(g, 3),
                           keep_s=keep)
            s, e = round(float(W[i]["te"]) + keep / 2, 3), round(float(W[i + 1]["t"]) - keep / 2, 3)
            value.update(gap=i, gap_s=round(g, 3), keep_s=keep)
        else:
            if by_words:
                ws = op["words"] if isinstance(op["words"], (list, tuple)) else [op["words"], op["words"]]
                if len(ws) != 2:
                    raise _err("bad-param", "words: [first index, last index]", "words 需要 [起, 止] 序号",
                               name="words", value=op["words"])
                i0, i1 = _index(ws[0], "words", len(W)), _index(ws[1], "words", len(W))
                if i1 < i0:
                    raise _err("bad-param", "words: the last index is before the first", "words 序号顺序反了",
                               name="words", value=[i0, i1])
                s = round(min(max(float(W[i0]["t"]), 0.0), dur), 3)
                e = round(min(max(float(W[i1]["te"]), 0.0), dur), 3)
                value["word_range"] = [i0, i1]
            else:
                s = _src_time(op.get("start"), "start", op, tl, dur)
                e = _src_time(op.get("end"), "end", op, tl, dur)
            if e <= s:
                raise _err("bad-time", "cut: end must be after start", "剪切：结束要晚于开始", start=s, end=e)
            if W is None:
                # Only time selections can bypass speech alignment on a video without an audio track.
                W = words(doc, required=not no_snap and rec["info"]["has_audio"])
            if W and not no_snap:
                r = C.snap_cut(W, _energy(doc, W), s, e)
                if by_words and (not r or r[0] > _mid(W[i0]) or r[1] < _mid(W[i1])):
                    r = C.snap_cut(W, None, s, e)           # the audio disagrees: a selection keeps its words
                if not r:
                    raise _err("cut-no-word", f"cut {s:g}-{e:g}s holds no whole word", "这个区间里没有完整的词",
                               start=s, end=e)
                s, e = r
                if (by_words or why == "transcript") and not pipe and _doc_strategy(doc) == "snap_captions":
                    s, e, w_ = _snap_captions(W, s, e)
                    warns += w_
                    value["caption_snap"] = not w_
        if not no_snap:
            s, e, zc = _zero_edges(rec, s, e)
            if zc:
                value["zero_cross"] = True
        if W and not by_gap:
            said = C.join_words([w for w in W if s <= (w["t"] + w["te"]) / 2 <= e])
        n.update(start=s, end=e, why=why)
        test = fold(st, n)
        kept = sum(b - a for a, b in segments(test, dur))
        if kept < MIN_KEEP_S:
            raise _err("too-short", f"only {kept:.2f}s would be left", f"只剩 {kept:.2f} 秒", kept_s=round(kept, 3),
                       min_s=MIN_KEEP_S)
        value.update(cut=[s, e], words=said, snapped=bool(W) and not by_gap, kept_s=round(kept, 3))
    elif k == "cut_remove":
        i = int(_num(op.get("index"), "index"))
        if not 0 <= i < len(st["cuts"]):
            raise _err("unknown-cut", f"no cut #{i} (there are {len(st['cuts'])})", f"没有第 {i} 个剪切",
                       index=i, n=len(st["cuts"]))
        n["index"] = i
    elif k == "speed":
        v = _num(op.get("value", op.get("speed")), "value")
        if not 0.25 <= v <= 4:
            raise _err("bad-param", f"speed {v:g} outside 0.25-4", "倍速需在 0.25-4 之间", name="value", value=v)
        n["value"] = round(v, 3)
    elif k == "loudness":
        if not rec["info"]["has_audio"]:
            raise _err("no-audio", "the output has no audio track", "成片没有音轨")
        lufs = op.get("lufs", op.get("value"))
        n["lufs"] = None if lufs is None else min(-8.0, max(-30.0, _num(lufs, "lufs")))
        n["tp"] = None if op.get("tp") is None else min(-0.1, max(-6.0, _num(op["tp"], "tp")))
    elif k == "captions":
        if not pipe:
            raise _err("captions-not-ours", "the burned-in captions of a flattened output cannot be switched off "
                       "(add captions over a mask instead)", "成片的烧录字幕不能关闭（可以用遮罩盖住再加新字幕）")
        n["enabled"] = bool(op.get("enabled", True))
    elif k in ("caption_text", "caption_remove"):
        cue = str(op.get("cue", op.get("id", "")))
        rows = {r["id"]: r for r in _cue_rows(rec, st)}
        if cue not in rows:
            raise _err("unknown-cue", f"no caption {cue!r}", f"没有字幕 {cue}", cue=cue)
        if not pipe and not cue.startswith("a"):
            raise _err("captions-not-ours", "burned-in captions cannot be edited", "烧录字幕不能修改")
        n["cue"] = cue
        if k == "caption_text":
            text = str(op.get("text") or "").strip()
            if not text:
                raise _err("empty-text", "caption text is empty (use caption_remove)", "字幕不能为空")
            if not cue.startswith("a") and not op.get("force"):
                from vstudio import proofread
                why = proofread.faithful(rows[cue]["original"], text)
                if why:
                    raise _err("not-faithful", f"the new caption no longer says what was said ({why}); pass "
                               "force=true to keep it anyway", "新字幕和原话不一致（可用 force=true 强制）",
                               cue=cue, reason=why)
            n["text"] = text
            value["from"] = rows[cue]["text"]
    elif k == "caption_style":
        sty, w = _style(op.get("style") or {x: v for x, v in op.items() if x not in ("op", "time_base")})
        warns += w
        if not sty:
            raise _err("bad-param", "caption_style needs style keys", "字幕样式没有参数", allowed=list(CAPTION_STYLE))
        if not pipe:
            warns.append(msg("style-added-only", "style applies to the added captions only (burned-in text keeps "
                             "its look)", "样式只作用于新增字幕"))
        n["style"] = sty
    elif k == "caption_add":
        cues = []
        if op.get("from_transcript"):
            s = _src_time(op.get("start", 0.0), "start", op, tl, dur)
            e = _src_time(op.get("end", dur), "end", op, tl, dur)
            W = [w for w in words(doc) if s <= (w["t"] + w["te"]) / 2 <= e]
            if not W:
                raise _err("no-words", "no speech in that range", "这段没有语音")
            from vstudio import subs
            for c in subs.cues_from_words(W, max_chars=int(op.get("max_chars") or 14)):
                cues.append(dict(start=round(c.start, 3), end=round(c.end, 3), text=c.text))
        else:
            text = str(op.get("text") or "").strip()
            if not text:
                raise _err("empty-text", "caption text is empty", "字幕不能为空")
            s = _src_time(op.get("start"), "start", op, tl, dur)
            e = _src_time(op.get("end"), "end", op, tl, dur)
            if e - s < 0.2:
                raise _err("bad-time", "a caption needs at least 0.2s", "字幕至少 0.2 秒", start=s, end=e)
            cues.append(dict(start=s, end=e, text=text))
        tmp = dict(st)
        for c in cues:
            c["id"], n["seq"] = _new_id(tmp, "a")
        n["cues"] = cues
        if not pipe and not (st["captions"].get("placement") or {}).get("mode") in ("band", "mask"):
            b = burned_text(doc)
            n["placement"] = dict(mode="mask", box=b.get("box") or [0.06, 0.74, 0.94, 0.92], style="blur")
            warns.append(msg("placement-auto", "flattened output: the new captions sit on a mask over the lower "
                             "band (caption_placement changes it)", "新字幕放在下方遮罩上（可用 caption_placement 修改）",
                             box=n["placement"]["box"]))
        value["ids"] = [c["id"] for c in cues]
    elif k == "caption_placement":
        if pipe:
            raise _err("placement-pipeline", "captions of a pipeline output are placed in the platform caption box "
                       "(use caption_style position)", "母版成片的字幕位置用 caption_style 的 position 调整")
        mode = str(op.get("mode") or "mask")
        if mode not in ("band", "mask", "none"):
            raise _err("bad-param", "placement mode: band | mask | none", "布局只能是 band / mask / none",
                       name="mode", value=mode)
        pl = dict(mode=mode)
        if mode == "mask":
            box = op.get("box") or (burned_text(doc).get("box")) or [0.06, 0.74, 0.94, 0.92]
            box = [min(1.0, max(0.0, _num(x, "box"))) for x in box][:4]
            if len(box) != 4 or box[2] <= box[0] or box[3] <= box[1]:
                raise _err("bad-param", "box: [x0, y0, x1, y1] fractions", "box 需要 [x0, y0, x1, y1]", name="box")
            pl.update(box=box, style=op.get("style") if op.get("style") in ("blur", "solid") else "blur",
                      always=bool(op.get("always", True)))
        elif mode == "band":
            pl["band"] = min(0.35, max(0.1, _num(op.get("band", 0.2), "band")))
        n["placement"] = pl
    elif k == "title":
        t = {x: op[x] for x in TITLE_KEYS if x in op}
        if not str(t.get("text") or "").strip():
            n["title"] = None
        else:
            for c in ("color", "band_color"):
                if c in t:
                    t[c] = _color(t[c], c)
            for x, lo, hi in (("y", 0.0, 0.9), ("height", 0.05, 0.3), ("size", 0.5, 2.0)):
                if x in t:
                    t[x] = min(hi, max(lo, _num(t[x], x)))
            n["title"] = t
    elif k == "theme":
        from vstudio import theme as TH
        raw = op.get("theme", op.get("name"))
        over = {x: op[x] for x in TH.COLOR_TOKENS if op.get(x) is not None}
        for x in over:
            over[x] = _color(over[x], x)
        if raw in (None, "", "none", "default") and not over:
            n["theme"] = None
        else:
            name = TH.canonical(raw) if raw not in (None, "") else None
            if raw not in (None, "") and not name:
                raise _err("unknown-theme", f"unknown theme {raw!r}; themes: {', '.join(TH.names(True))}",
                           f"未知的配色主题 {raw!r}", theme=raw, known=TH.names(True))
            n["theme"] = dict(theme=name, **over) if over else name
        n["restyle"] = bool(op.get("restyle", not op.get("keep_colors", False)))
        value["themes"] = TH.names(True)
    elif k == "effect_add":
        eid = FX.resolve(op.get("effect"))
        if not eid:
            raise _err("unknown-effect", f"unknown effect {op.get('effect')!r} (output effects --json)",
                       f"未知特效 {op.get('effect')!r}", effect=op.get("effect"), known=list(FX.SPECS))
        sp = FX.SPECS[eid]
        try:
            params, w = FX.validate(eid, op.get("params") or {})
        except ValueError as e:
            raise _err("bad-param", str(e), f"特效参数无效：{e}", effect=eid) from None
        warns += [msg("param-adjusted", x, x, effect=eid) for x in w]
        whole = sp["default_dur"] is None
        s = _src_time(op.get("start", 0.0 if whole else None), "start", op, tl, dur) \
            if (op.get("start") is not None or whole) else None
        if s is None:
            raise _err("bad-time", f"{eid}: start is required", f"{sp['zh']} 需要开始时间", effect=eid)
        if op.get("end") is not None:
            e = _src_time(op["end"], "end", op, tl, dur)
        elif op.get("duration") is not None:
            e = min(dur, s + _num(op["duration"], "duration") * (tl.speed if op.get("time_base") == "edited" else 1))
        else:
            e = dur if whole else min(dur, s + float(sp["default_dur"]))
        if e - s < 0.05 and sp["kind"] not in ("audio", "join"):
            raise _err("bad-time", f"{eid}: end must be after start", "结束要晚于开始", effect=eid, start=s, end=e)
        if eid in ("end-fade", "vlog-grade", "music-bed", "progress-bar-pil", "portrait-retouch", "morph-cuts") and \
                any(x["effect"] == eid for x in st["effects"]):
            raise _err("duplicate-effect", f"{eid} is already on this output (effect_update changes it)",
                       f"{sp['zh']} 已经有了（用 effect_update 修改）", effect=eid)
        tmp = dict(seq=st["seq"])
        iid, n["seq"] = _new_id(tmp, "fx")
        n.update(id=op.get("id") if op.get("id") and not any(x["id"] == op["id"] for x in st["effects"]) else iid,
                 effect=eid, start=round(s, 3), end=round(max(e, s), 3), params=params)
        if sp["kind"] in ("overlay", "camera", "fullframe", "box") and not tl.span(s, max(e, s)):
            warns.append(msg("effect-cut-away", f"{eid} at {s:g}s falls inside a cut: it will not show",
                             f"{sp['zh']} 在被剪掉的部分里，不会显示", effect=eid, start=s))
        value["id"] = n["id"]
    elif k in ("effect_remove", "effect_update"):
        iid = str(op.get("id") or "")
        cur = next((x for x in st["effects"] if x["id"] == iid), None)
        if not cur:
            raise _err("unknown-effect-instance", f"no effect instance {iid!r}", f"没有特效 {iid}", id=iid,
                       known=[x["id"] for x in st["effects"]])
        n["id"] = iid
        if k == "effect_update":
            s, e = cur["start"], cur["end"]
            if op.get("shift") is not None:
                d = _num(op["shift"], "shift")
                s, e = max(0.0, s + d), min(dur, e + d)
            if op.get("start") is not None:
                s = _src_time(op["start"], "start", op, tl, dur)
                if op.get("end") is None and op.get("duration") is None:
                    e = min(dur, s + (cur["end"] - cur["start"]))
            if op.get("end") is not None:
                e = _src_time(op["end"], "end", op, tl, dur)
            if op.get("duration") is not None:
                e = min(dur, s + _num(op["duration"], "duration"))
            if e < s:
                raise _err("bad-time", "end must be after start", "结束要晚于开始", start=s, end=e)
            patch, w = FX.validate(cur["effect"], op.get("params") or {}, partial=True)
            warns += [msg("param-adjusted", x, x, effect=cur["effect"]) for x in w]
            params = dict(cur["params"], **patch)
            try:
                params, _ = FX.validate(cur["effect"], params)
            except ValueError as ex:
                raise _err("bad-param", str(ex), f"特效参数无效：{ex}", effect=cur["effect"]) from None
            n.update(start=round(s, 3), end=round(e, 3), params=params)
    if k in ("effect_add", "effect_update") and n.get("params", {}).get("replace") and \
            (n.get("effect") == "music-bed" or any(e["id"] == n.get("id") and e["effect"] == "music-bed"
                                                    for e in st["effects"])):
        if rec["mode"] == "flattened" and cached_words(doc):
            warns.append(msg("music-under-voice", "the old music stays under the speech (it is mixed into the voice); "
                             "the new music carries everything else", "说话处仍有原来的配乐（已混进人声），其余部分换成新音乐"))
    if k == "cover":
        if op.get("clear"):
            n["cover"] = None
        else:
            t = _src_time(op.get("t", (st["trim"][0] or 0.0) + 0.5), "t", op, tl, dur)
            style = op.get("style") or "card"
            if style not in ("card", "plain", "band"):
                raise _err("bad-param", "cover style: card | plain | band", "封面样式：card / plain / band",
                           name="style", value=style)
            n["cover"] = dict(t=t, text=str(op.get("text") or ""), style=style)
            if op.get("aspect") is not None:
                if op["aspect"] not in ("3:4", "9:16", "16:9"):
                    raise _err("bad-param", "cover aspect: 3:4 | 9:16 | 16:9", "封面比例：3:4 / 9:16 / 16:9")
                n["cover"]["aspect"] = op["aspect"]
    elif k in ("export_add", "export_remove"):
        tk = target_key(op.get("target") or op.get("platform"))
        n["target"] = tk
        if k == "export_add":
            lay = op.get("layout") or "auto"
            if lay not in ("auto", "band"):
                raise _err("bad-param", "layout: auto | band", "布局：auto / band", name="layout", value=lay)
            if lay == "band" and pipe:
                warns.append(msg("band-pipeline", "a pipeline output re-lays out from the master; band is not needed",
                                 "母版成片直接重新构图，不需要 band"))
                lay = "auto"
            n["layout"] = lay
            if not pipe and lay == "auto" and not op.get("lang") and (burned_text(doc).get("captions")):
                warns.append(msg("relayout-crops-burned", "burned captions may be cropped by the re-layout; "
                                 "layout band keeps the whole frame", "换比例可能裁掉烧录字幕，band 布局可保留整幅画面",
                                 target=tk))
            if op.get("lang"):
                n.update(_language_version(doc, op, warns))
                value["lines"] = len(n["lines"])
        elif not any(x["target"] == tk for x in st["exports"]):
            raise _err("unknown-target", f"{tk} is not in this output's exports", f"导出里没有 {tk}", target=tk)
    elif k == "shot_swap":
        n.update(_shot_swap(rec, st, op, value))
        if n.get("swap") and (burned_text(doc).get("captions")):
            warns.append(msg("swap-hides-burned", "the new take has no burned captions over it (a title bar or "
                             "caption box of the video stays); add captions for that stretch if it needs them",
                             "新镜头上没有原来烧录的字幕（标题条、字幕底框会保留）；需要的话为这段加字幕", shot=n["shot"]))
    elif k == "voiceover":
        from . import outvoice as VO
        n = VO.normalize(doc, st, op, tl, dur, warns)
        value.update(id=n["id"], lines=len(n["lines"]))
    elif k == "voiceover_remove":
        vid = str(op.get("id") or "")
        if not any(v["id"] == vid for v in st.get("voiceovers") or []):
            raise _err("unknown-voiceover", f"no voice-over {vid!r}", "没有这段旁白", id=vid,
                       known=[v["id"] for v in st.get("voiceovers") or []])
        n["id"] = vid
    elif k == "reset":
        pass
    elif k == "override_reset":
        key = str(op.get("key") or "")
        mine = {o["key"]: o for o in overrides(doc)}
        if key not in mine:
            raise _err("unknown-override", f"{key!r} is not one of your hand edits", f"{key!r} 不是你手动改过的地方",
                       key=key, known=sorted(mine))
        n["key"] = key
        value["label"] = mine[key]["label"]
        value["added"] = mine[key]["added"]
    return n, value, warns


def _shot_swap(rec, st, op, value):
    """{shot, source?, t?, restore?} -> {shot, swap {source, t} | None}: another take of one shot from the linked
    footage (the picture only; the sound stays). No source: the next unused stretch of the shot's own footage (then
    the other clips), skipping the take it has now."""
    from vstudio import shotmatch as SM
    m = shot_map(rec)
    if not m:
        raise _err("no-shots", "this clip has no matched footage: link the footage it was made from first",
                   "这个片段没有对齐的素材：请先关联原始素材")
    shots = m["shots"]
    try:
        i = int(op.get("shot"))
    except (TypeError, ValueError):
        raise _err("bad-param", "shot: the shot number (0-based)", "shot 需要镜头编号", name="shot") from None
    if not (0 <= i < len(shots)):
        raise _err("bad-param", f"shot {i}: this clip has shots 0-{len(shots) - 1}", f"没有镜头 {i}", name="shot",
                   n=len(shots))
    if op.get("restore") or op.get("swap") is None and op.get("original"):
        value.update(shot=i, restored=True)
        return dict(shot=i, swap=None)
    cur = (st.get("shots") or {}).get(str(i))
    need = shots[i]["end"] - shots[i]["start"]
    srcs = {x["path"]: x for x in m.get("sources") or []}
    src = op.get("source")
    if src:
        # An explicit linked path wins even when another camera used the same filename.
        # Only a bare filename may use shorthand, and it must identify one source.
        requested = str(src)
        hit = [requested] if requested in srcs else [p for p in srcs
            if requested == os.path.basename(requested) and os.path.basename(p) == requested]
        if len(hit) > 1:
            raise _err("ambiguous-source", f"{src} matches multiple linked videos; choose its full source path",
                       f"{src} 对应多个关联视频，请选择完整的素材路径", source=src, matches=hit)
        if not hit:
            raise _err("unknown-source", f"{src} is not footage linked to this clip", f"{src} 不是这个片段关联的素材",
                       source=src, known=[os.path.basename(p) for p in srcs][:30])
        src = hit[0]
        t = op.get("t")
        if t is None:
            alt = next((a for a in SM.alternatives(m, i, n=12) if a["source"] == src), None)
            t = alt["t"] if alt else 0.0
        t = _num(t, "t")
        dur = srcs[src].get("duration") or 0
        if dur and t + need > dur + 0.05:
            raise _err("bad-time", f"{os.path.basename(src)} has {dur:.1f}s: a {need:.1f}s take cannot start at "
                       f"{t:g}s", "素材不够长", source=os.path.basename(src), t=t, need=round(need, 2))
        why = "picked"
    else:
        alts = [a for a in SM.alternatives(m, i, n=12)
                if not (cur and a["source"] == cur["source"] and abs(a["t"] - cur["t"]) < 0.05)]
        if not alts:
            raise _err("no-alternative", "the linked footage has no unused take long enough for this shot",
                       "关联素材里没有够长的其他镜头", shot=i)
        src, t, why = alts[0]["source"], alts[0]["t"], alts[0]["why"]
    value.update(shot=i, source=os.path.basename(src), t=round(float(t), 3), why=why)
    return dict(shot=i, swap=dict(source=src, t=round(float(t), 3)))


def _sentences(W, max_s=9.0):
    """Words -> spoken lines [(start, end, text)]: a new line at a sentence end, a pause over 0.6 s or ``max_s``."""
    from vstudio import subs
    out, cur = [], []
    for w in W:
        if cur and (w["t"] - cur[-1]["te"] > 0.6 or w["te"] - cur[0]["t"] > max_s):
            out.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?。！？…]$", w["w"].strip()):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    rows = []
    for g in out:
        txt = subs.cues_from_words(g, max_chars=10000)
        text = " ".join(c.text for c in txt).strip()
        if text:
            rows.append((round(g[0]["t"], 3), round(g[-1]["te"], 3), text))
    return rows


def _language_version(doc, op, warns):
    """export_add {lang}: what is said, line by line, translated (vstudio.bilingual, the routed ``translate``
    model) -> {lang, src_lang, lines [[start, end, said, translated]], voice}. The render re-voices it (vstudio.tts)
    over a music bed and captions it in that language."""
    from vstudio import bilingual as BL
    lang = str(op.get("lang") or "").strip().lower()[:5]
    lang = {"cn": "zh", "zh-cn": "zh", "chinese": "zh", "english": "en", "french": "fr"}.get(lang, lang)
    if lang not in LANGS:
        raise _err("bad-param", f"lang: one of {', '.join(sorted(LANGS))}", "不支持这种语言", name="lang", value=lang)
    if not doc.rec["info"]["has_audio"]:
        raise _err("no-audio", "the output has no audio: nothing to re-voice", "成片没有音轨，无法重新配音")
    W = words(doc, required=True)
    rows = _sentences(W)
    if not rows:
        raise _err("no-words", "nobody speaks in this clip: a language version needs speech (add captions instead)",
                   "片子里没有人声：换语言版本需要有说话（可以改为加字幕）")
    tr = read_json(transcript_path(doc), {})
    src_lang = (_transcript_language(tr.get("language")) if tr.get("sig") == _tsig(doc) else None) \
        or BL.detect_lang([r[2] for r in rows])
    if src_lang == lang:
        warns.append(msg("same-language", "the clip is already in this language: the lines are voiced again as "
                         "they are", "片子本来就是这种语言：按原文重新配音", lang=lang))
        tr = [r[2] for r in rows]
    else:
        tr, info = BL.translate_texts([r[2] for r in rows], src_lang, lang, call=TRANSLATE)
        if info.get("missing") or info.get("error"):
            if not any(tr):
                raise _err("needs-model", "translating needs an AI model (Settings › AI); nothing was translated",
                           "翻译需要 AI 模型（设置 › AI）；没有翻译任何内容", error=info.get("error"))
            warns.append(msg("lines-untranslated", f"{info.get('missing')} line(s) could not be translated and are "
                             "left out", f"{info.get('missing')} 句没能翻译，已略过", n=info.get("missing")))
    lines = [[a, b, said, t] for (a, b, said), t in zip(rows, tr) if (t or "").strip()]
    voice = op.get("voice") or "auto"
    return dict(lang=lang, src_lang=src_lang, lines=lines, voice=str(voice)[:80])


def describe(op, value=None):
    """A short {code, params, message, message_zh} line for a normalized op (history, AI proposals). ``value``:
    the op's value from ``normalize`` (a cut's ``words`` = what was said in it)."""
    k = op["op"]
    if k == "trim":
        return msg("op-trim", f"trim to {op.get('start') or 0:g}s - {op.get('end') if op.get('end') is not None else 'end'}",
                   "裁剪首尾", start=op.get("start"), end=op.get("end"))
    if k == "cut":
        said = str((value or {}).get("words") or "")
        why = op.get("why") or ""
        a, b = round(op["start"], 2), round(op["end"], 2)
        q = f" “{said[:40]}”" if said else ""
        return msg("op-cut", f"cut {a:g}-{b:g}s{q}", f"剪掉 {a:g}-{b:g} 秒" + (f"「{said[:40]}」" if said else ""),
                   start=op["start"], end=op["end"], why=why, said=said)
    if k == "caption_text":
        return msg("op-caption-text", f"caption {op['cue']}: {op['text']}", f"字幕 {op['cue']} 改为：{op['text']}",
                   cue=op["cue"], text=op["text"], force=bool(op.get("force")))
    if k == "caption_remove":
        return msg("op-caption-remove", f"remove caption {op['cue']}", f"删除字幕 {op['cue']}", cue=op["cue"])
    if k == "effect_remove":
        return msg("op-effect-remove", f"remove effect {op['id']}", f"删除特效 {op['id']}", id=op["id"])
    if k == "speed":
        return msg("op-speed", f"speed {op['value']:g}x", f"{op['value']:g} 倍速", value=op["value"])
    if k == "effect_add":
        s = FX.SPECS[op["effect"]]
        return msg("op-effect-add", f"add {s['en']} at {op['start']:g}s", f"在 {op['start']:g} 秒加{s['zh']}",
                   effect=op["effect"], start=op["start"], end=op["end"])
    if k == "export_add":
        if op.get("lang"):
            en, zh = LANGS.get(op["lang"], (op["lang"], op["lang"]))
            return msg("op-export-lang", f"a {en} version for {op['target']} (voice + captions)",
                       f"{op['target']} 的{zh}版本（配音 + 字幕）", target=op["target"], lang=op["lang"],
                       lines=len(op.get("lines") or []))
        return msg("op-export-add", f"export {op['target']}", f"导出 {op['target']}", target=op["target"])
    if k == "shot_swap":
        sw = op.get("swap")
        if not sw:
            return msg("op-shot-restore", f"shot {op['shot'] + 1} back to the original take",
                       f"第 {op['shot'] + 1} 个镜头换回原来的", shot=op["shot"], n=op["shot"] + 1)
        return msg("op-shot-swap", f"shot {op['shot'] + 1}: another take from {os.path.basename(sw['source'])} at "
                   f"{sw['t']:g}s", f"第 {op['shot'] + 1} 个镜头换成 {os.path.basename(sw['source'])} 的 {sw['t']:g} 秒",
                   shot=op["shot"], n=op["shot"] + 1, source=os.path.basename(sw["source"]), t=sw["t"])
    if k == "caption_add":
        return msg("op-caption-add", f"add {len(op['cues'])} caption(s)", f"新增 {len(op['cues'])} 条字幕",
                   n=len(op["cues"]))
    if k == "voiceover":
        from . import outvoice as VO
        return VO.describe(op)
    if k == "voiceover_remove":
        return msg("op-voiceover-remove", f"remove voice-over {op['id']}", "去掉一段旁白", id=op["id"])
    if k == "pickup":
        said = str(op.get("text") or "")
        q = f" “{said[:40]}”" if said else ""
        rep_ = op["end"] > op["at"]
        return msg("op-pickup", f"{'replace' if rep_ else 'insert'} a pickup at {op['at']:g}s{q}",
                   f"在 {op['at']:g} 秒{'替换为' if rep_ else '补录'}" + (f"「{said[:40]}」" if said else ""),
                   at=op["at"], end=op["end"], dur=op["dur"], said=said, replaced=op.get("replaced") or "")
    if k == "override_reset":
        lab = (value or {}).get("label") or {}
        return msg("op-override-reset", f"back to the AI version: {lab.get('message') or op['key']}",
                   f"恢复 AI 版本：{lab.get('message_zh') or op['key']}", key=op["key"])
    if k == "revert":
        return msg("op-revert", f"revert step {op['step']}", "撤销了其中一步", step=op["step"])
    if k == "theme":
        t = op.get("theme")
        name = t.get("theme") if isinstance(t, dict) else t
        return msg("op-theme", f"theme {name or 'default'}", f"配色主题：{name or '默认'}", theme=name)
    if k == "title":
        return msg("op-title", "set the title band" if op.get("title") else "remove the title band",
                   "设置标题条" if op.get("title") else "去掉标题条", text=(op.get("title") or {}).get("text"))
    return msg(f"op-{k.replace('_', '-')}", k.replace("_", " "), None,
               **{x: v for x, v in op.items() if x not in ("op", "params", "cues") and not isinstance(v, (dict, list))})


# --------------------------------------------------------------------------- public API
def _load(d, output):
    rec = resolve(d, output)
    doc = Doc(rec)
    _effective(rec, doc)
    return rec, doc


_PROBES = {}


def _probe_cached(path):
    st = os.stat(path)
    k = (path, st.st_size, st.st_mtime_ns)
    if k not in _PROBES:
        if len(_PROBES) > 64:
            _PROBES.clear()
        _PROBES[k] = _probe(path)
    return _PROBES[k]


def _effective(rec, doc, st=None):
    """Point ``rec`` at the file the edits apply to now: the newest active pickup's spliced file (``state.base``),
    else the output itself. Called on load and again before showing (an undo / redo may change it)."""
    if "orig" not in rec:
        rec["orig"] = dict(file=rec["file"], info=rec["info"])
    st = st if st is not None else doc.state()
    base = st.get("base")
    if base and os.path.isfile(base):
        rec["file"], rec["info"] = base, _probe_cached(base)
        doc.tsig = file_sig(base)
    else:
        rec["file"], rec["info"] = rec["orig"]["file"], rec["orig"]["info"]
        doc.tsig = doc.d["source_sig"]
    return rec


def apply_ops(doc, ops, by="user", note=None, dry=False):
    """Normalize every op in order against the evolving state (all or nothing) -> (step, values, warnings)."""
    st0 = st = doc.state()
    normed, values, warns, retime_ = [], [], [], False
    for i, op in enumerate(ops):
        try:
            n, v, w = normalize(doc, st, op)
        except OutputError as e:
            e.info["params"] = dict(e.info["params"], index=i)
            raise
        st = fold(st, n)
        normed.append(n)
        values.append(v)
        warns += w
        if n["op"] == "cut" and (n.get("why") in RETIME_WHY or op.get("words") is not None or
                                 op.get("gap") is not None):
            retime_ = True
    descs = [describe(n, v) for n, v in zip(normed, values)]
    retimed = None
    if retime_:
        new_cuts = [(n["start"], n["end"]) for n in normed if n["op"] == "cut"]
        derived, retimed = retime(doc, st0, st, new_cuts)
        for n in derived:
            n["derived"] = True              # made by the cut: not a hand edit of its own (overrides)
            st = fold(st, n)
            normed.append(n)
            descs.append(describe(n))
    step = dict(id=f"s{len(doc.d['steps']) + 1}-{sha1_json([normed, time.time()], 6)}", at=_stamp(), by=by,
                note=note, ops=normed, describe=descs)
    if retimed is not None:
        step["retimed"] = retimed
    if not dry:
        doc.d["steps"].append(step)
        doc.d["redo"] = []
        doc.save()
    return step, values, warns


RETIME_WHY = ("transcript", "filler", "pause")
MIN_EFFECT_S = 0.4


def _mid(w):
    return (float(w["t"]) + float(w["te"])) / 2


def _in_cuts(t, cuts):
    return any(a <= t <= b for a, b in cuts)


def _touches(a, b, cuts):
    return any(b > x and a < y for x, y in cuts)


def _bound_words(e, W):
    """The words a pop-words effect shows: its text found among the words inside its window, else the word at
    its start."""
    from vstudio import cleanup as C
    ws = [w for w in W if e["start"] - 1e-3 <= _mid(w) <= e["end"] + 1e-3]
    want = C.norm((e.get("params") or {}).get("text") or "")
    if want and ws:
        txt, own = "", []
        for k, w in enumerate(ws):
            n = C.norm(w["w"])
            txt += n
            own += [k] * len(n)
        at = txt.find(want)
        if at >= 0:
            return [ws[k] for k in sorted(set(own[at:at + len(want)]))]
    first = next((w for w in W if float(w["te"]) > e["start"]), None)
    return [first] if first is not None and float(first["t"]) <= e["end"] else []


def _shorten_correction(text, words, deleted):
    """Remove only unambiguous spans of a corrected cue. Keep spelling, line breaks and punctuation
    outside those spans. Never infer a new boundary inside a merged or translated word."""
    from vstudio.cleanup import join_words

    raw = join_words(words)
    if not raw or len(words) != len(deleted):
        return None
    if text == raw:
        return join_words([w for w, gone in zip(words, deleted) if not gone])
    # An expanded phrase may leave extra words behind even at the edge of a cue.
    if len(text.split()) > len(raw.split()):
        return None
    ranges = []
    pos = 0
    for word, gone in zip(words, deleted):
        token = word["w"].strip()
        if not token:
            return None
        start = raw.find(token, pos)
        if start < 0:
            return None
        if gone:
            if ranges and ranges[-1][1] == pos:
                ranges[-1] = ranges[-1][0], start + len(token)
            else:
                ranges.append((start, start + len(token)))
        pos = start + len(token)
    spans = []
    for a, b in ranges:
        piece = raw[a:b]
        # Exact boundary anchors cover e.g. "Um open real fold" -> "Um open ReelFold".
        # If a repeated word changed, guessing which occurrence survived would be destructive.
        if raw.find(piece) != raw.rfind(piece) or text.find(piece) != text.rfind(piece):
            return None
        start = text.find(piece)
        end = start + len(piece)
        if start < 0 or (spans and spans[-1][1] > start):
            return None
        # At a run-on boundary (e.g. Chinese), a new neighbouring character can be
        # part of a rewritten token. Require the whole adjacent character, even at cue edges.
        if (raw[a - 1:a] if a else "") != (text[start - 1:start] if start else ""):
            return None
        if raw[b:b + 1] != text[end:end + 1]:
            return None
        # A word expanded into a phrase may still contain the original spelling.
        # Don't leave a dangling piece when the adjacent word also moved.
        if a and b < len(raw) and raw[a - 1].isspace() and raw[b].isspace():
            prefix = raw[:a].split()[-1]
            suffix = raw[b:].split()[0]
            if not (text[:start].rstrip().endswith(prefix) or text[end:].lstrip().startswith(suffix)):
                return None
        spans.append((start, end))
    for start, end in reversed(spans):
        left, right = text[:start], text[end:]
        if left.endswith(" ") and right.startswith(" "):
            right = right[1:]
        text = left + right
    return text.strip() or None


def retime(doc, st0, st1, new_cuts):
    """Captions and effects after transcript cuts, as ops of the SAME step (one Apply = one undo step).

    ``st0`` / ``st1``: the state before / after the step's own ops; ``new_cuts``: [(a, b)] the step's cuts. Pipeline
    cues touched by a new cut lose the cut words (``caption_text`` force, or ``caption_remove`` when nothing - or
    under 2 characters, appended to the previous kept cue - is left); visual effects squeezed under 0.4 s, pop-words
    whose word was cut and SFX that start inside a cut are removed; a partly cut effect is only reported (the render
    maps it). music-bed is never touched. -> (derived ops, retimed info)."""
    import re as _re

    from vstudio import cleanup as C
    rec = doc.rec
    dur = rec["info"]["duration"]
    tl0, tl1 = Timeline(st0, dur), Timeline(st1, dur)
    cuts = [(a, b) for a, b, *_ in st1["cuts"]]
    W = cached_words(doc) or []
    ops = []
    info = dict(captions=dict(retimed=0, shortened=0, removed=0), effects=dict(trimmed=[], removed=[]), sfx_removed=0,
                targets=["primary"] + [x["target"] for x in st1["exports"]])
    if rec["mode"] == "pipeline" and rec.get("cues"):
        rows = [r for r in _cue_rows(rec, st1) if not r["added"] and not r["removed"]]
        previous = [(a, b) for a, b, *_ in st0["cuts"]]
        new_text, removed, carry, short = {}, [], {}, set()
        protected = {r["id"] for r in rows if r["edited"]}
        for r in rows:
            s0, s1 = tl0.span(r["start"], r["end"]), tl1.span(r["start"], r["end"])
            ws = [w for w in W if r["start"] - 1e-3 <= _mid(w) <= r["end"] + 1e-3]
            touched = any(_in_cuts(_mid(w), new_cuts) for w in ws) if ws else _touches(r["start"], r["end"], new_cuts)
            if touched:
                keep = [w for w in ws if not _in_cuts(_mid(w), cuts)]
                if s1 is None or (not keep and (ws or not r["edited"])):
                    removed.append(r["id"])
                    continue
                before = [w for w in ws if not _in_cuts(_mid(w), previous)]
                if r["edited"] or (before and r["text"] != C.join_words(before)):
                    # A second derived caption_text from a neighbouring one-character cue
                    # would clear a review marker created in this same step.
                    protected.add(r["id"])
                    deleted = [_in_cuts(_mid(w), cuts) for w in before]
                    text = None if "review_text" in r else _shorten_correction(r["text"], before, deleted)
                    if text is None:
                        ops.append(dict(op="caption_text", cue=r["id"], text=r["text"], force=True,
                                        review_text=C.join_words(keep)))
                    elif text != r["text"]:
                        new_text[r["id"]] = text
                        short.add(r["id"])
                elif len(keep) < len(ws):
                    text = C.join_words(keep)
                    if len(_re.sub(r"\s", "", text)) < 2:
                        removed.append(r["id"])
                        carry[r["id"]] = text
                        continue
                    new_text[r["id"]] = text
                    short.add(r["id"])
            if s0 and s1 and (abs(s0[0] - s1[0]) > 1e-3 or abs(s0[1] - s1[1]) > 1e-3):
                info["captions"]["retimed"] += 1
        order = [r["id"] for r in rows]
        cur = {r["id"]: r["text"] for r in rows}
        for cid, text in carry.items():
            prev = next((x for x in reversed(order[:order.index(cid)]) if x not in removed), None)
            if prev in protected or prev is None:
                removed.remove(cid)
                new_text[cid] = text
                short.add(cid)
            else:
                new_text[prev] = C.join_words([dict(w=new_text.get(prev, cur[prev])), dict(w=text)])
        for cid in order:
            if cid in new_text and cid not in removed and new_text[cid] != cur[cid]:
                ops.append(dict(op="caption_text", cue=cid, text=new_text[cid], force=True))
                info["captions"]["shortened"] += cid in short
        for cid in removed:
            ops.append(dict(op="caption_remove", cue=cid))
        info["captions"]["removed"] = len(removed)
    for e in st1["effects"]:
        sp = FX.SPECS[e["effect"]]
        label = dict(en=sp["en"], zh=sp["zh"])
        if e["effect"] == "sfx-placement":
            if any(a < e["start"] < b for a, b in new_cuts):
                ops.append(dict(op="effect_remove", id=e["id"]))
                info["sfx_removed"] += 1
            continue
        if sp["kind"] in ("audio", "join", "look", "end", "progress") or not _touches(e["start"], e["end"], new_cuts):
            continue
        s0, s1 = tl0.span(e["start"], e["end"]), tl1.span(e["start"], e["end"])
        L0 = s0[1] - s0[0] if s0 else 0.0
        L1 = s1[1] - s1[0] if s1 else 0.0
        gone = s1 is None or L1 < MIN_EFFECT_S
        if not gone and e["effect"] == "pop-words":
            gone = any(_in_cuts(_mid(w), cuts) for w in _bound_words(e, W))
        if gone:
            ops.append(dict(op="effect_remove", id=e["id"]))
            info["effects"]["removed"].append(dict(id=e["id"], effect=e["effect"], label=label))
        elif L1 < L0 - 0.01:
            info["effects"]["trimmed"].append(dict(id=e["id"], effect=e["effect"], label=label, from_s=round(L0, 2),
                                                   to_s=round(L1, 2)))
    return ops, info


def edit(d, output, ops, by="user", note=None, turn=None):
    """Apply ops as one undo step. ``turn``: the chat turn (``ai`` proposal) these ops come from; it is marked
    applied with the new step id, so the transcript knows which card made which step."""
    rec, doc = _load(d, output)
    if isinstance(ops, dict):
        ops = [ops]
    if not ops:
        raise _err("no-ops", "nothing to apply", "没有操作")
    if turn is not None and not _find_turn(doc, turn):
        raise _err("unknown-turn", f"no chat turn {turn!r}", f"没有这条对话 {turn!r}", turn=turn)
    step, values, warns = apply_ops(doc, ops, by=by, note=note)
    if turn is not None:
        chat_update(d, output, turn, dict(status="applied", applied_step=step["id"], applied_ops=len(ops)), _doc=doc)
    out = show_doc(rec, doc)
    out.update(ok=True, step=step, values=values, warnings=warns + out.get("warnings", []))
    return out


def undo(d, output):
    rec, doc = _load(d, output)
    if not doc.d["steps"]:
        raise _err("nothing-to-undo", "nothing to undo", "没有可撤销的编辑")
    s = doc.d["steps"].pop()
    doc.d["redo"].append(s)
    doc.save()
    out = show_doc(rec, doc)
    out.update(ok=True, undone=s)
    return out


def redo(d, output):
    rec, doc = _load(d, output)
    if not doc.d["redo"]:
        raise _err("nothing-to-redo", "nothing to redo", "没有可重做的编辑")
    s = doc.d["redo"].pop()
    doc.d["steps"].append(s)
    doc.save()
    out = show_doc(rec, doc)
    out.update(ok=True, redone=s)
    return out


def _ids_made(op):
    if op["op"] == "effect_add":
        return {op["id"]}
    if op["op"] == "caption_add":
        return {c["id"] for c in op.get("cues") or []}
    return set()


def _ids_used(op):
    if op["op"] in ("effect_update", "effect_remove"):
        return {op.get("id")}
    if op["op"] in ("caption_text", "caption_remove"):
        return {op.get("cue")}
    return set()


def revert(d, output, step_id, note=None, by="user"):
    """Cancel ONE earlier step without touching the steps after it: a new step ``{op: revert, step}`` is recorded
    (undo / redo it like any step) and the state is re-folded without the cancelled step. Refused with
    ``revert-conflict`` when a later step builds on it (edits an effect / caption it added, removes a cut by index
    after it changed the cut list, or a later reset makes it moot): then only 「回到这一步」 (undo N) is honest."""
    rec, doc = _load(d, output)
    steps = doc.d["steps"]
    k = next((i for i, x in enumerate(steps) if x["id"] == step_id), None)
    if k is None:
        raise _err("unknown-step", f"no step {step_id!r} in the history", f"历史里没有这一步 {step_id!r}",
                   step=step_id)
    target = steps[k]
    dead = reverted_ids(steps)
    if step_id in dead:
        raise _err("already-reverted", "that step is already reverted", "这一步已经撤销过了", step=step_id)
    later = [x for x in steps[k + 1:] if x["id"] not in dead and not x.get("revert_of")]
    made = set().union(*[_ids_made(o) for o in target["ops"]]) if target["ops"] else set()
    cuts = any(o["op"] in ("cut", "cut_remove") for o in target["ops"])
    blockers = []
    picks = any(o["op"] == "pickup" for o in target["ops"])
    for x in later:
        for o in x["ops"]:
            if (_ids_used(o) & made) or (cuts and o["op"] == "cut_remove") or o["op"] == "reset" or \
                    (picks and o["op"] in ("pickup", "cut", "trim", "effect_add", "caption_add", "cover")):
                blockers.append(x["id"])
                break
    if blockers:
        raise _err("revert-conflict", f"later step(s) {', '.join(blockers)} build on {step_id}: undo back to it "
                   "instead", f"后面有 {len(blockers)} 步依赖这一步，只能「回到这一步」", step=step_id,
                   steps=blockers, n=len(blockers))
    op = dict(op="revert", step=step_id)
    d_ = describe(op)
    d_["params"]["what"] = [m.get("message") for m in (target.get("describe") or [])][:3]
    st = dict(id=f"s{len(steps) + 1}-{sha1_json([op, time.time()], 6)}", at=_stamp(), by=by, note=note, ops=[op],
              describe=[d_], revert_of=step_id)
    steps.append(st)
    doc.d["redo"] = []
    doc.save()
    _chat_mark_reverted(doc, step_id, st["id"])
    out = show_doc(rec, doc)
    out.update(ok=True, step=st, reverted=step_id)
    return out


# --------------------------------------------------------------------------- chat transcript (per output)
CHAT_VERSION = 1
TURN_STATUS = ("draft", "applied", "discarded", "reverted", "note")


def _chat_path(doc):
    return os.path.join(doc.dir, "chat.json")


def _chat_load(doc):
    c = read_json(_chat_path(doc), None)
    if not isinstance(c, dict) or c.get("version") != CHAT_VERSION or not isinstance(c.get("turns"), list):
        c = dict(version=CHAT_VERSION, output=doc.rec["id"], turns=[])
    return c


def _chat_save(doc, c):
    os.makedirs(doc.dir, exist_ok=True)
    c["updated"] = _stamp()
    write_json(_chat_path(doc), c)


def _find_turn(doc, turn_id):
    return next((x for x in _chat_load(doc)["turns"] if x.get("id") == turn_id), None)


def _clean_turn(t):
    """Only JSON-safe, bounded fields go into the transcript (it is the creator's history, not a log dump)."""
    keep = ("text", "context", "proposed", "dropped", "summary", "provider", "model", "cost_usd", "seconds",
            "warnings", "status", "applied_step", "applied_ops", "reverted_by", "role", "card", "reply", "fallback")
    out = {k: t[k] for k in keep if k in t}
    if isinstance(out.get("text"), str):
        out["text"] = out["text"][:2000]
    if "status" in out and out["status"] not in TURN_STATUS:
        raise _err("bad-param", f"status: {' | '.join(TURN_STATUS)}", "状态不对", name="status", value=out["status"])
    return out


def chat(d, output):
    """The output's chat transcript: {ok, turns [{id, at, role, text, context, proposed, dropped, summary, provider,
    model, cost_usd, status draft|applied|discarded|reverted|note, applied_step, reverted_by}]}."""
    rec, doc = _load(d, output)
    return dict(ok=True, output=rec["id"], turns=_chat_load(doc)["turns"], path=_chat_path(doc))


def chat_add(d, output, turn, _doc=None):
    """Append one turn (the desk records its own cards: slash-command cards, notes). -> {ok, turn}."""
    if not isinstance(turn, dict):
        raise _err("bad-param", "a turn is an object", "对话需要是对象", name="turn")
    doc = _doc or _load(d, output)[1]
    c = _chat_load(doc)
    t = dict(_clean_turn(turn), id=f"t{len(c['turns']) + 1}-{sha1_json([turn, time.time()], 4)}", at=_stamp())
    t.setdefault("role", "user")
    t.setdefault("status", "note")
    c["turns"].append(t)
    c["turns"] = c["turns"][-500:]
    _chat_save(doc, c)
    return dict(ok=True, turn=t)


def chat_update(d, output, turn_id, patch, _doc=None):
    """Patch one turn (status, applied_step, ...). -> {ok, turn}."""
    if not isinstance(patch, dict):
        raise _err("bad-param", "the patch is an object", "需要对象", name="set")
    doc = _doc or _load(d, output)[1]
    c = _chat_load(doc)
    for t in c["turns"]:
        if t.get("id") == turn_id:
            t.update(_clean_turn(patch))
            t["updated"] = _stamp()
            _chat_save(doc, c)
            return dict(ok=True, turn=t)
    raise _err("unknown-turn", f"no chat turn {turn_id!r}", f"没有这条对话 {turn_id!r}", turn=turn_id)


def _chat_mark_reverted(doc, step_id, by_step):
    c = _chat_load(doc)
    hit = False
    for t in c["turns"]:
        if t.get("applied_step") == step_id:
            t.update(status="reverted", reverted_by=by_step, updated=_stamp())
            hit = True
    if hit:
        _chat_save(doc, c)


def _to_words(raw):
    if isinstance(raw, dict):
        return _flat_words(raw)
    W = []
    for w in raw or []:
        row = dict(w=str(w["w"]), t=float(w["t"]), te=float(w["te"]))
        if w.get("p") is not None:
            row["p"] = round(float(w["p"]), 3)
        W.append(row)
    return W


def pickup_point(W, dur, at_word=None, replace=None):
    """Where a pickup goes, from transcript word indices: ``replace`` [i0, i1] -> (just before word i0, just after
    word i1), never into the neighbouring words; ``at_word`` i (0..len) -> a point in the gap before word i
    (at most 0.15 s after the previous word, so the pickup follows it naturally). -> (at, end)."""
    n = len(W)
    if replace is not None:
        i0, i1 = int(replace[0]), int(replace[1])
        if not (0 <= i0 <= i1 < n):
            raise _err("bad-param", "replace: word indices out of range", "补录位置超出范围", param="replace")
        lo = float(W[i0 - 1]["te"]) if i0 > 0 else 0.0
        hi = float(W[i1 + 1]["t"]) if i1 + 1 < n else float(dur)
        a = max(lo, float(W[i0]["t"]) - 0.08)
        b = min(hi, float(W[i1]["te"]) + 0.12)
        return round(a, 3), round(max(a, b), 3)
    i = int(at_word)
    if not (0 <= i <= n):
        raise _err("bad-param", "at_word: a word index (0 = before the first word)", "补录位置超出范围", param="at_word")
    prev = float(W[i - 1]["te"]) if i > 0 else 0.0
    nxt = float(W[i]["t"]) if i < n else float(dur)
    a = prev + min(0.15, max(0.0, nxt - prev) / 2) if i > 0 else max(0.0, nxt - 0.15)
    return round(a, 3), round(a, 3)


def pickup(d, output, src, at=None, end=None, at_word=None, replace=None, sig=None, by="user", note=None):
    """Splice a pickup (补录) into the output as ONE undo step: ``src`` = a recorder session folder (muxed + studio
    sound like the recording) or a media file. Where: ``replace`` [i0, i1] (transcript word indices: those words are
    replaced), ``at_word`` i (inserted before word i), or ``at`` / ``end`` seconds on the current timeline. The
    pickup is transcribed, trimmed to its speech, levelled / room-toned / crossfaded in (``vstudio.pickup.splice``);
    the spliced file becomes the base later edits apply to, every existing edit moves with it (``remap``), and the
    new transcript is the old one + the pickup's words (no re-transcription)."""
    from vstudio import pickup as P
    from vstudio import cleanup as C
    rec, doc = _load(d, output)
    if rec["mode"] != "flattened":
        raise _err("pickup-pipeline", "pickups go into clips edited as finished files", "这条片子不支持补录")
    if not rec["info"].get("has_audio"):
        raise _err("no-audio", "the output has no audio track", "成片没有音轨")
    W = words(doc, required=False) or []
    if sig and W and words_sig(W) != sig:
        raise _err("stale-words", "the transcript changed: pick the spot again", "逐字稿已变化，请重新选位置")
    dur = rec["info"]["duration"]
    if replace is not None or at_word is not None:
        if not W:
            raise _err("no-words", "no transcript yet", "还没有逐字稿")
        a, b = pickup_point(W, dur, at_word=at_word, replace=replace)
    else:
        a = _num(at, "at")
        b = _num(end if end is not None else at, "end")
    if not (0 <= a <= b <= dur + 1e-3):
        raise _err("bad-param", "the pickup point is outside the clip", "补录位置不在片子里", param="at")
    n = 1 + sum(1 for s in doc.d["steps"] + doc.d["redo"] for o in s["ops"] if o["op"] == "pickup")
    pid = f"p{n}"
    pdir = os.path.join(doc.dir, "pickups")
    os.makedirs(pdir, exist_ok=True)
    tag = sha1_json([pid, src, a, b, time.time()], 6)
    if os.path.isdir(src):
        from vstudio.create import record as RE
        media = RE.prepare(src, os.path.join(pdir, f"{pid}-{tag}.take.mp4"))
    elif os.path.isfile(src):
        media = src
    else:
        raise _err("bad-param", f"no pickup recording at {src}", "找不到补录文件", param="src")
    try:
        PW = _to_words(_transcriber()(media, language=None))
    except Exception as e:  # noqa: BLE001
        raise _err("transcribe-failed", f"could not transcribe the pickup: {str(e)[:200]}", "补录转写失败",
                   error=str(e)[:200]) from e
    pdur = _probe(media)["duration"]
    span = P.speech_span(PW, pdur)
    if not span:
        raise _err("pickup-silent", "no speech was heard in the pickup", "补录里没有听到说话")
    info = P.splice(rec["file"], media, a, b, out=os.path.join(pdir, f"{pid}-{tag}.mp4"), span=span)
    said = C.join_words([w for w in PW if span[0] - 1e-3 <= _mid(w) <= span[1] + 1e-3])
    gone = C.join_words([w for w in W if info["at"] <= _mid(w) < info["end"]])
    new_words = P.shift_words(W, info["at"], info["end"], info["inserted"], PW, info["span"][0])
    op = dict(op="pickup", id=pid, at=info["at"], end=info["end"], dur=info["inserted"], file=info["out"], src=media,
              text=said, replaced=gone, gain_db=info["gain_db"], room_db=info["room_db"])
    step, _, warns = apply_ops(doc, [op], by=by, note=note)
    _effective(rec, doc)
    write_words(doc, new_words)
    out = show_doc(rec, doc)
    out.update(ok=True, step=step, pickup=dict(info, id=pid, text=said, replaced=gone),
               warnings=warns + out.get("warnings", []))
    return out


def show(d, output):
    rec, doc = _load(d, output)
    out = show_doc(rec, doc)
    out["ok"] = True
    return out


def show_doc(rec, doc):
    st = doc.state()
    _effective(rec, doc, st)
    dead = reverted_ids(doc.d["steps"])
    if rec["mode"] == "flattened" and not isinstance(doc.d.get("burned"), dict):
        try:                                       # once per file signature: caps.cut_strategy needs it
            burned_text(doc)
            doc.save()
        except Exception:  # noqa: BLE001
            pass
    caps, notes = capabilities(rec, doc.d if rec["mode"] == "flattened" else None)
    tl = Timeline(st, rec["info"]["duration"])
    from . import outrender as R
    try:
        renders = R.render_status(rec, doc, st)
    except Exception as e:  # noqa: BLE001
        renders = dict(error=str(e)[:200])
    effects = []
    for e in st["effects"]:
        sp = FX.SPECS[e["effect"]]
        span = tl.span(e["start"], e["end"]) if sp["kind"] not in ("audio", "join", "look", "end") else None
        effects.append(dict(e, label=dict(en=sp["en"], zh=sp["zh"]), kind=sp["kind"], stage=sp["stage"],
                            edited=list(span) if span else None))
    prof = rec.get("profile")
    out = dict(output=dict(id=rec["id"], file=rec["file"], title=rec.get("title"), owner=rec["owner"], kind=rec["kind"],
                           mode=rec["mode"], canvas=[rec["info"]["w"], rec["info"]["h"]], fps=rec["info"]["fps"],
                           duration=round(rec["info"]["duration"], 3), has_audio=rec["info"]["has_audio"],
                           platform=rec.get("platform") or (f"{prof.name}:{prof.orientation}" if prof else None),
                           master=rec.get("master")),
               caps=caps, caps_notes=notes, state=st, captions=_cue_rows(rec, st) if (rec["cues"] or
                                                                                      st["captions"]["added"]) else [],
               effects=effects, timeline=tl.as_dict(),
               history=dict(steps=[dict(id=s["id"], at=s["at"], by=s.get("by"), note=s.get("note"),
                                        describe=s.get("describe") or [describe(o) for o in s["ops"]],
                                        reverted=s["id"] in dead, revert_of=s.get("revert_of"),
                                        retimed=s.get("retimed"))
                                   for s in doc.d["steps"]], undo=len(doc.d["steps"]), redo=len(doc.d["redo"])),
               chat=_chat_load(doc)["turns"],
               renders=renders, warnings=list(doc.d.get("warnings") or []) + rec.get("caption_warnings", []),
               paths=dict(doc=doc.path, dir=doc.dir, renders=os.path.join(doc.dir, "renders"),
                          transcript=transcript_path(doc)))
    out["pickups"] = list(st.get("pickups") or [])
    out["overrides"] = overrides(doc)
    out["imported"] = _imported_doc(rec, st)
    W = cached_words(doc)
    out["words_sig"] = words_sig(W) if W is not None else None
    try:
        out["marks"] = marks(W) if W else []
    except Exception:  # noqa: BLE001  (marks are a hint: show never fails because of them)
        out["marks"] = []
    return out


def _imported_doc(rec, st):
    """An imported output: its clip, the footage linked, its shots (with their current take) - None otherwise."""
    imp = rec.get("imported")
    if not imp:
        return None
    m = shot_map(rec)
    cur = st.get("shots") or {}
    shots = None
    if m:
        shots = [dict(i=x["i"], start=x["start"], end=x["end"],
                      source=x["match"]["source"] if x.get("match") else None,
                      t=x["match"]["t"] if x.get("match") else None,
                      score=x["match"]["score"] if x.get("match") else None,
                      swap=cur.get(str(x["i"]))) for x in m["shots"]]
    return dict(clip=imp["clip"], original=imp.get("original"), platform=imp.get("platform"),
                sources=imp.get("sources") or [], shots=shots, coverage=(m or {}).get("coverage"))


# --------------------------------------------------------------------------- transcript marks
MARKS_MAX = 500
PAUSE_MARK_S = 0.6
LOWCONF_P = 0.5
_MARKS_MEMO = {}


def marks(W, limit=MARKS_MAX):
    """Hints for the transcript editor, from the cached words (indices into ``W``): fillers (``cleanup.detect``
    without audio, rows not kept), pauses over 0.6 s and low-confidence words (``p`` < 0.5 when the transcript has
    it) -> [{kind filler|pause|lowconf, i0, i1, text, save_s, group}], at most ``limit``."""
    import bisect

    from vstudio import cleanup as C
    if not W:
        return []
    key = (words_sig(W), limit)
    if key in _MARKS_MEMO:
        return copy.deepcopy(_MARKS_MEMO[key])
    out = []
    mids = [_mid(w) for w in W]
    try:
        LW = C.load_words([dict(w=w["w"], t=w["t"], te=w["te"]) for w in W])
        for e in C.detect(LW):
            if e["kind"] != "filler" or e.get("action") == "keep" or not e.get("words"):
                continue
            a, b = LW[e["words"][0]]["t"], LW[e["words"][-1]]["te"]
            i0 = bisect.bisect_left(mids, a - 1e-3)
            i1 = bisect.bisect_right(mids, b + 1e-3) - 1
            if i1 < i0:
                continue
            text = C.join_words(W[i0:i1 + 1])
            out.append(dict(kind="filler", i0=i0, i1=i1, text=text, save_s=round(float(e["t1"]) - float(e["t0"]), 1),
                            group=C.norm(e.get("text") or text)))
    except Exception:  # noqa: BLE001
        pass
    for i in range(len(W) - 1):
        g = float(W[i + 1]["t"]) - float(W[i]["te"])
        if g > PAUSE_MARK_S:
            out.append(dict(kind="pause", i0=i, i1=i + 1, text=f"{g:.1f}s", save_s=round(g - 0.25, 1), group="pause"))
    for i, w in enumerate(W):
        if w.get("p") is not None and float(w["p"]) < LOWCONF_P:
            out.append(dict(kind="lowconf", i0=i, i1=i, text=str(w["w"]), save_s=0.0, group="lowconf"))
    out.sort(key=lambda m: (m["i0"], m["i1"], m["kind"]))
    out = out[:limit]
    if len(_MARKS_MEMO) > 32:
        _MARKS_MEMO.clear()
    _MARKS_MEMO[key] = copy.deepcopy(out)
    return out


def preview_edl(d, output, ops):
    """What the renderer would keep if ``ops`` were applied (nothing is written to the edit document): the ops are
    normalized + folded in order exactly like ``edit`` (same snapping); one that fails is skipped and reported in
    ``dropped``. -> {ok, output, keep [[a, b]] (``segments``, the renderer's own), cuts [[a, b]], duration (edited),
    source_duration, ops [{index, op, describe, value}], dropped [{index, op, error}], warnings}."""
    rec, doc = _load(d, output)
    if isinstance(ops, dict):
        ops = [ops]
    if not isinstance(ops, list):
        raise _err("no-ops", "preview-edl needs a JSON op or a list of ops", "需要操作列表")
    dur = rec["info"]["duration"]
    st = doc.state()
    done, dropped, warns = [], [], []
    for i, op in enumerate(ops):
        try:
            n, v, w = normalize(doc, st, op)
        except OutputError as e:
            dropped.append(dict(index=i, op=op, error=e.info))
            continue
        st = fold(st, n)
        done.append(dict(index=i, op=n, describe=describe(n, v), value=v))
        warns += w
    tl = Timeline(st, dur)
    return dict(ok=True, output=rec["id"], keep=segments(st, dur), cuts=[[a, b] for a, b, *_ in st["cuts"]],
                duration=round(tl.duration, 3), source_duration=round(dur, 3), ops=done, dropped=dropped,
                warnings=warns)


# --------------------------------------------------------------------------- AI: instruction -> ops
AI_SYSTEM = """You edit ONE finished short video by proposing edit operations as JSON. You never render anything.
Rules:
- Use only the ops listed and only effect ids from the effect catalogue (never invent an effect, op or param).
- Times are seconds on the ORIGINAL output timeline (the transcript / captions below use it).
- Positions are fractions of the canvas (x, y = centre, 0..1). Keep text short and in the content's language.
- On-screen text and the platforms' languages: YouTube / TikTok / Instagram / X versions are always English;
  Xiaohongshu / Bilibili / Douyin versions are Chinese. When the clip goes to both groups, write the English in the
  text params (text, sub, name, role, title, label ...) and the Chinese in the same param + "_zh" (text_zh, sub_zh,
  ...); each version shows its own language. Premium look: few words, no exclamation marks, no emoji.
- Respect the capability flags (e.g. a flattened output cannot restyle or edit burned-in captions).
- Prefer few, purposeful ops; do not repeat existing effects.
- Sticker images may use direct public HTTPS raster image URLs; the engine downloads and saves them locally.
  Do not use an HTML library page as an image. Finding a sticker does not locate a face.
- For face masking / 人脸打码 use effect_add with effect="privacy-sticker", explicit start/end and params
  target="left"|"center"|"right", style="mosaic"|"blur"|"cat"|"dog". The renderer detects and tracks locally;
  you do not need face coordinates or tracking data in this context. Cat/dog masks are built in: no URL needed.
  Submit this operation when the user identifies a position and interval; do not refuse because tracking data
  is absent from this prompt. Never guess coordinates, infer gender/identity, or use a static sticker as tracking.
  Describe tracking as requested, not verified: uncertain tracking stops the export with the affected times.
- A different video aspect needs source-based recomposition, not padding the finished movie. Never silently
  use band/letterbox to satisfy a size request. If source layout cannot be rebuilt here, explain the need to
  remake from original materials, or offer only a cover with a new aspect while retaining the video canvas.
- `her_edits` lists what the creator changed by hand (caption text / style fields, effects, title, cover, trim ...):
  keep them exactly; do not propose an op that changes one unless she points at it or names it.
- A voice-over / narration / 配音 / 旁白 / TTS request is the `voiceover` op: it does generate new speech (the
  engine's own TTS) - never answer that a narration cannot be made.
- Redoing a full narration uses ONE `voiceover` with mode full. It replaces earlier overlapping full narrations
  and their captions together; never duplicate its subtitles with caption_add. Use intro/span for a short addition.
- `output.speech` says whether anyone speaks in the clip. With speech false there is no voice: never say music is
  ducked / lowered under a voice or that captions follow the speech; describe only what the ops really do.
Return {"ops": [{"op": ..., ...}], "summary": "<one sentence, English>"}."""

OP_DOC = {
    "trim": "{op, start?, end?} keep only this source range",
    "cut": "{op, start, end, why?} remove an inner range (snapped to whole words)",
    "speed": "{op, value} 0.25-4",
    "loudness": "{op, lufs} e.g. -14",
    "captions": "{op, enabled} pipeline only",
    "caption_text": "{op, cue, text} pipeline cues only; must say what was said",
    "caption_style": "{op, style: {size 0.6-1.8, color, highlight, keywords [..], position bottom|middle|top, font}}",
    "caption_add": "{op, start, end, text} or {op, from_transcript: true, start?, end?}",
    "caption_remove": "{op, cue}",
    "title": "{op, text, sub?} title band at the top ('' removes it); 【word】 in the text = the emphasised word",
    "theme": "{op, theme: editorial|mono|soft|night|xhs-pop|classic, accent?} the whole look (配色 / 风格 / 更高级); "
             "hands explicit caption / title / effect colours back to the theme (restyle: false keeps them)",
    "effect_add": "{op, effect, start, end?, params {..}}",
    "effect_remove": "{op, id}",
    "effect_update": "{op, id, start?, end?, shift?, params?}",
    "cover": "{op, t, text, style card|plain|band, aspect?: 3:4|9:16|16:9} cover only; never changes the video canvas",
    "export_add": "{op, target: platform[:orientation] | 3:4 | 9:16 | 16:9, layout?: auto|band, lang?: en|zh|fr|..} "
                  "lang = a version in another language: the speech translated, voiced again and captioned "
                  "(e.g. an English YouTube version of a Chinese clip)",
    "voiceover": "{op, mode: intro|full|span, start?, end?, lines?: [{start, text, text_zh?}], text?, text_zh?, ask?, "
                 "voice?} a narration voice added over the clip (TTS in a voice cast for the clip: lively for a vlog, "
                 "calm for history; a speaker she names wins): intro = a short opening from the start (1-2 lines), "
                 "full = the whole clip narrated, lines timed to its moments and placed in the gaps of on-camera "
                 "speech (never over her own voice), span = text from start. Write the lines yourself (English in "
                 "text, 中文 in text_zh; other languages MUST use text_<ISO code>, e.g. text_fr/text_ja/text_ko, "
                 "at top level or within each line); ask = her words when you cannot write "
                 "them. The clip's sound and music are ducked under it and its lines captioned",
    "voiceover_remove": "{op, id} remove a voice-over",
    "shot_swap": "{op, shot, source?, t?, restore?} imported clips with matched footage only (`shots` in the context): "
                 "replace the picture of one shot with another take from the linked footage (the sound stays); "
                 "no source = the next unused take; restore: true = back to the original",
}


def _ai_context(rec, doc, st, use_asr=True):
    caps, _ = capabilities(rec, doc.d if rec["mode"] == "flattened" else None)
    lines = []
    rows = _cue_rows(rec, st)
    if rows:
        lines = [f"[{r['id']}] {r['start']:.2f}-{r['end']:.2f} {r['text']}" for r in rows if not r["removed"]][:400]
    else:
        W = words(doc, required=False) if use_asr else []
        if not W:
            tr = read_json(os.path.join(doc.dir, "transcript.json"), None)
            W = _heard(doc, (tr or {}).get("words") or [])
        if W:
            from vstudio import subs
            lines = [f"{c.start:.2f}-{c.end:.2f} {c.text}" for c in subs.cues_from_words(W, max_chars=24)][:400]
    fx = [dict(id=r["id"], zh=r["label"]["zh"], en=r["label"]["en"], what=r["description"]["en"],
               stage=r["stage"], params={p: {kk: vv for kk, vv in d.items() if kk in ("type", "default", "enum",
                                                                                     "minimum", "maximum",
                                                                                     "required")}
                                         for p, d in r["params"].items()})
          for r in FX.catalogue()]
    # does anyone speak in it (a music-only vlog: no): the model must not describe a voice that is not there
    return dict(output=dict(duration=round(rec["info"]["duration"], 2), canvas=[rec["info"]["w"], rec["info"]["h"]],
                            mode=rec["mode"], platform=rec.get("platform"), speech=bool(lines)),
                caps=caps, state=dict(trim=st["trim"], cuts=st["cuts"], speed=st["speed"], title=st["title"],
                                      theme=st.get("theme"),
                                      effects=[dict(id=e["id"], effect=e["effect"], start=e["start"], end=e["end"])
                                               for e in st["effects"]], exports=st["exports"],
                                      caption_style=st["captions"]["style"]),
                her_edits=[dict(key=o["key"], what=o["label"]["message"]) for o in overrides(doc)],
                ops={k: v for k, v in OP_DOC.items() if k != "shot_swap" or caps.get("shot_swap")}, effects=fx,
                transcript=lines, **_shots_context(rec, st))


def _shots_context(rec, st):
    """For the model: the shots of an imported clip, where each came from and the other takes it could use."""
    from vstudio import shotmatch as SM
    m = shot_map(rec)
    if not m:
        return {}
    cur = st.get("shots") or {}
    rows = []
    for x in m["shots"][:80]:
        mt = x.get("match")
        sw = cur.get(str(x["i"]))
        rows.append(dict(shot=x["i"], start=x["start"], end=x["end"],
                         source=os.path.basename(mt["source"]) if mt else None, at=mt["t"] if mt else None,
                         swapped=dict(source=os.path.basename(sw["source"]), t=sw["t"]) if sw else None,
                         alternatives=[dict(source=os.path.basename(a["source"]), t=a["t"], why=a["why"])
                                       for a in SM.alternatives(m, x["i"], n=3)]))
    return dict(shots=rows, footage=[dict(file=os.path.basename(s["path"]), duration=s["duration"])
                                     for s in m.get("sources") or []][:60])


def check_context(ctx, rec, st):
    """``ai --context``: what the creator is pointing at -> a clean dict {range [a, b], cues [..], effect} (seconds on
    the original timeline). Refusals: ``bad-context`` (shape / range), ``unknown-effect-instance``."""
    if ctx in (None, "", {}):
        return None
    if not isinstance(ctx, dict):
        raise _err("bad-context", "context is an object {range, cues, effect}", "上下文需要 {range, cues, effect}")
    out = {}
    dur = rec["info"]["duration"]
    if ctx.get("range") is not None:
        r = ctx["range"]
        if not (isinstance(r, (list, tuple)) and len(r) == 2 and all(isinstance(x, (int, float)) and
                                                                   not isinstance(x, bool) for x in r)):
            raise _err("bad-context", "range is [start, end] in seconds", "range 需要 [开始, 结束] 秒", name="range")
        a, b = float(r[0]), float(r[1])
        if not (0 <= a < b <= dur + 0.5):
            raise _err("bad-context", f"range {a:g}-{b:g}s is outside the clip (0-{dur:.1f}s)",
                       f"选区 {a:g}-{b:g} 秒超出片长", name="range", start=a, end=b, duration=round(dur, 2))
        out["range"] = [round(a, 3), round(min(b, dur), 3)]
    if ctx.get("cues") is not None:
        cs = ctx["cues"]
        if not (isinstance(cs, list) and len(cs) <= 50 and all(isinstance(x, (str, int)) for x in cs)):
            raise _err("bad-context", "cues is a list of cue ids", "cues 需要字幕 id 列表", name="cues")
        out["cues"] = [str(x) for x in cs]
    if ctx.get("effect") is not None:
        fid = ctx["effect"]
        if not any(e["id"] == fid for e in st["effects"]):
            raise _err("unknown-effect-instance", f"no effect {fid!r} on this output", f"没有这个效果 {fid!r}",
                       id=fid)
        out["effect"] = fid
    return out or None


def _focus(rec, st, ctx):
    """The context spelled out for the model: the selected words / cues / the effect instance."""
    f = dict(ctx)
    if ctx.get("cues"):
        rows = {r["id"]: r for r in _cue_rows(rec, st)}
        f["cue_rows"] = [dict(id=c, start=rows[c]["start"], end=rows[c]["end"], text=rows[c]["text"])
                         for c in ctx["cues"] if c in rows]
    if ctx.get("effect"):
        f["effect_instance"] = next(e for e in st["effects"] if e["id"] == ctx["effect"])
    return f


# "smooth the jump cuts" / 平滑跳剪 / 跳剪太生硬 -> morph-cuts (RIFE bridges where the face barely moved)
MORPH_CUT_RE = r"跳剪|跳切|jump[ -]?cuts?|剪辑点"
MORPH_HOW_RE = r"平滑|顺滑|丝滑|自然|生硬|突兀|太跳|smooth|morph|jarring|harsh|abrupt|seamless"


def wants_morph_cuts(text):
    """The creator asks to smooth the jump cuts (平滑跳剪, "smooth the jump cuts", "跳剪太生硬", "morph cut")."""
    t = text or ""
    return bool(re.search(r"morph[ -]?cuts?", t, re.I) or
                (re.search(MORPH_CUT_RE, t, re.I) and re.search(MORPH_HOW_RE, t, re.I)))


# "tighter" / "remove the pauses" / 紧凑 / 去掉停顿 / 气口: with no model, the transcript's own Pauses + Fillers tools
TIGHTER_RE = (r"tight(?:er|en)|snappier|(?:remove|cut|shorten|trim|drop)\s+(?:all\s+)?(?:the\s+)?(?:long\s+)?"
              r"(?:pauses|silences?|gaps)|紧凑|紧一点|停顿|气口|拖沓")


def wants_tighter(text):
    return bool(re.search(TIGHTER_RE, text or "", re.I))


def _tighten_ops(doc, st):
    """Offline "tighter": every pause the transcript marks (over 0.6 s) shortened to 0.25 s and every plain
    hesitation (um / uh / 嗯) cut - the same cuts as Transcript > Pauses > Tighten all and Fillers > Remove."""
    from vstudio import cleanup as C
    try:
        W = words(doc, required=False)
    except OutputError:
        return []
    if not W:
        return []
    done = [(float(c[0]), float(c[1])) if isinstance(c, (list, tuple)) else (float(c["start"]), float(c["end"]))
            for c in st.get("cuts") or [] if (isinstance(c, (list, tuple)) and len(c) >= 2) or
            (isinstance(c, dict) and c.get("start") is not None and c.get("end") is not None)]
    cut = lambda a, b: any(x < b and a < y for x, y in done)  # noqa: E731
    ops = []
    for m in marks(W):
        i0, i1 = m["i0"], m["i1"]
        if m["kind"] == "pause":
            a, b = float(W[i0]["te"]), float(W[i1]["t"])
            if not cut(a + 0.1, b - 0.1):
                ops.append(dict(op="cut", gap=i0, keep=0.25, why="pause"))
        elif m["kind"] == "filler" and C.norm(m.get("group") or m.get("text")) in C.HESITATION:
            if not cut(float(W[i0]["t"]), float(W[i1]["te"])):
                ops.append(dict(op="cut", words=[i0, i1], why="filler"))
    return ops


def _rule_ops(text, dur, ctx=None):
    """Offline fallback (no model configured): a few literal phrases -> ops (``ctx``: the selection they refer to)."""
    ops = []
    rng = (ctx or {}).get("range")
    if rng and re.search(r"剪掉|删掉|去掉|cut|remove|delete", text, re.I) and \
            re.search(r"这段|这里|这部分|选中|this|it\b|selection|here", text, re.I):
        ops.append(dict(op="cut", start=rng[0], end=rng[1]))
    if rng and re.search(r"推镜|放大|zoom", text, re.I):
        ops.append(dict(op="effect_add", effect="punch-in", start=rng[0], end=rng[1]))
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:倍速?|x\b|×)", text, re.I)
    if m:
        ops.append(dict(op="speed", value=float(m.group(1))))
    m = re.search(r"(?:去掉|剪掉|删掉|cut)\s*(?:开头|前|the first)\s*(\d+(?:\.\d+)?)\s*(?:秒|s)", text, re.I)
    if m:
        ops.append(dict(op="trim", start=float(m.group(1))))
    m = re.search(r"(?:去掉|剪掉|删掉|cut)\s*(?:结尾|最后|the last)\s*(\d+(?:\.\d+)?)\s*(?:秒|s)", text, re.I)
    if m:
        ops.append(dict(op="trim", end=max(0.0, dur - float(m.group(1)))))
    # a version for a platform: "TikTok version", "a Shorts version", "export for Reels", 出抖音版 (each in its own
    # profile's shape; "YouTube Shorts" is the Shorts one, not also the 16:9 YouTube)
    low = text.lower()
    if re.search(r"导出|export|发|版本|版|做一个|出一版|version", text, re.I):
        named = [tgt for word, tgt in ((r"小红书|xiaohongshu|rednote", "xiaohongshu:vertical"),
                                       (r"抖音|douyin", "douyin:vertical"), (r"b站|bilibili", "bilibili:horizontal"),
                                       (r"\btik\s?tok\b", "tiktok:vertical"), (r"\bshorts\b", "youtube-shorts:vertical"),
                                       (r"\breels?\b|instagram", "instagram:reels"),
                                       (r"youtube(?!\s*shorts)", "youtube:horizontal"), (r"视频号", "douyin:vertical"))
                 if re.search(word, low)]
        if not named:                                 # a bare shape: "a 9:16 version"
            named = [tgt for word, tgt in (("3:4", "xiaohongshu:vertical"), ("9:16", "douyin:vertical"),
                                           ("16:9", "youtube:horizontal")) if word in low]
        for tgt in dict.fromkeys(named):
            ops.append(dict(op="export_add", target=tgt))
    if re.search(r"配色|主题|风格|颜色|色调|高级|好看|品味|丑|黑白|夜间|深色|柔和|低饱和|红色|小红书红|theme|palette", text, re.I):
        from vstudio import theme as TH
        words_ = sorted(list(TH.ALIASES) + TH.names(True) + [TH.PRESETS[x]["label_zh"] for x in TH.names(True)],
                        key=len, reverse=True)
        pick = next((TH.canonical(w) for w in words_ if w.lower() in text.lower() and w != "高级"), None)
        if not pick and re.search(r"高级|好看|品味|丑|elegant|premium|tasteful", text, re.I):
            pick = "editorial"
        if pick:
            ops.append(dict(op="theme", theme=pick))
    if wants_morph_cuts(text):
        ops.append(dict(op="effect_add", effect="morph-cuts", start=0))
    if re.search(r"配音|旁白|解说|tts|voice[- ]?over|narrat", text, re.I) and \
            not re.search(r"去掉|删掉|不要|remove|delete", text, re.I):
        full = re.search(r"全程|整个|整段|全片|从头到尾|whole|full|entire|throughout", text, re.I)
        ops.append(dict(op="voiceover", mode="full" if full else "intro", ask=text[:200]))
    if re.search(r"进度条|progress bar", text, re.I):
        ops.append(dict(op="effect_add", effect="progress-bar-pil", start=0))
    if re.search(r"淡出|fade out", text, re.I):
        ops.append(dict(op="effect_add", effect="end-fade", start=0))
    if re.search(r"磨.?皮|美颜|美肤|修图|skin|beauty|retouch", text, re.I):
        lv = 0.8 if re.search(r"强|多一点|明显|strong|more", text, re.I) else \
            (0.3 if re.search(r"轻|一点点|稍微|light|subtle|a bit", text, re.I) else 0.5)
        mode = "beauty" if re.search(r"美颜|瘦脸|化妆|妆|beauty|makeup|slim", text, re.I) else "skin"
        ops.append(dict(op="effect_add", effect="portrait-retouch", start=0, params=dict(strength=lv, mode=mode)))
    if re.search(r"降噪|噪音|杂音|底噪|人声增强|人声优化|去回声|回音|studio sound|denoise|noise", text, re.I):
        lv = "strong" if re.search(r"强|很吵|厉害|strong|heavy", text, re.I) else \
            ("light" if re.search(r"轻|一点点|稍微|light|subtle", text, re.I) else "standard")
        ops.append(dict(op="effect_add", effect="studio-sound", start=0, params=dict(strength=lv)))
    if re.search(r"背景音乐|配乐|bgm|background music", text, re.I) and not re.search(r"去掉|删掉|不要|remove", text, re.I):
        from vstudio import music as MU
        ops.append(dict(op="effect_add", effect="music-bed", start=0, params=dict(mood=MU.mood_of(text))))
    m = re.search(r"(-\d+(?:\.\d+)?)\s*LUFS", text, re.I)
    if m:
        ops.append(dict(op="loudness", lufs=float(m.group(1))))
    seen, out = set(), []
    for o in ops:
        key = sha1_json(o)
        if key not in seen:
            seen.add(key)
            out.append(o)
    return out


def _kit_answer(d, output, doc, st, src, instruction, focus, apply, record):
    """``ai`` on a launch-kit film asked for a change of the film itself (outkit): no editor ops - the kit change
    (launch.config.yaml keys) and what it does, applied to the config with ``apply`` (the caller then re-runs the
    project: the kit's render stage watches the file). The turn is recorded like any reply (status note)."""
    from . import outkit as KIT
    t0 = time.time()
    pl = KIT.plan(src, instruction)
    warns = list(pl["changes"])
    if not pl["patch"]:
        warns.append(msg("kit-what", "This clip is the launch kit's film" + ("" if src["speech"] else " (no speech)") +
                         ": its pace, camera, transitions, backdrop, music and each feature's time on screen are set "
                         "in the kit. Say which to change - e.g. \"slower\", \"a darker backdrop\", \"more time on the "
                         "calendar\".",
                         "这条是发布套件做出来的成片" + ("" if src["speech"] else "（没有人声）") + "：节奏、运镜、转场、背景、"
                         "音乐和每个功能的停留时间都在套件里设置。说说想改哪一项，比如「慢一点」「背景深一点」「日历多停一会」。"))
    done = None
    if apply and pl["patch"]:
        try:
            done = KIT.apply(src, pl["patch"])
        except ValueError as e:
            raise _err("kit-config-invalid", str(e)[:300], "发布套件的设置有问题", error=str(e)[:300]) from e
    n_fx = len(st["effects"]) + (1 if st.get("theme") else 0) + (1 if st.get("title") else 0)
    if pl["patch"] and n_fx:
        warns.append(msg("kit-editor-on-top", f"This clip also has {n_fx} editor change(s) on top of the film (looks, "
                         "sound, overlays): undo them here to see the kit's film as it is.",
                         f"这条成片上还叠着 {n_fx} 个剪辑器改动（风格、声音、叠加元素）：在这里撤销，就能看到套件原本的成片。",
                         n=n_fx))
    out = dict(ok=True, instruction=instruction, context=focus, proposed=[], ops=[], dropped=[], summary=pl["summary"],
               warnings=warns, cost_usd=0.0, seconds=round(time.time() - t0, 2), provider="rules", model=None,
               summary_info=None if not pl["summary"] else dict(code="ai-summary", params=dict(text=pl["summary"]),
                                                                message=pl["summary"], message_zh=pl["summary"]),
               route="launch-kit", applied=False,
               kit=dict(item=src["item"], config=src["config"], cut=src["cut"], patch=pl["patch"],
                        applied=bool(done), backup=(done or {}).get("backup")))
    if record:
        turn = chat_add(d, output, dict(role="ai", text=instruction, context=focus, summary=pl["summary"], proposed=[],
                                        dropped=[], warnings=warns, provider="rules", model=None, cost_usd=0.0,
                                        seconds=out["seconds"], status="note"), _doc=doc)["turn"]
        out["turn"] = turn["id"]
    return out


def kit_apply(d, output, patch):
    """Write a kit change (``ai`` -> ``kit.patch``) into the output's launch.config.yaml -> {ok, config, backup,
    item}. The caller re-runs the project (``resume``): the kit's stages that watch the file render again."""
    from . import outkit as KIT
    rec, _doc = _load(d, output)
    src = KIT.source(rec)
    if not src:
        raise _err("not-a-kit-film", "this output is not a launch-kit film", "这条成片不是发布套件做的")
    if not isinstance(patch, dict) or not patch:
        raise _err("bad-param", "patch: launch.config.yaml keys to change", "需要要修改的设置", name="patch")
    try:
        done = KIT.apply(src, patch)
    except ValueError as e:
        raise _err("kit-config-invalid", str(e)[:300], "发布套件的设置有问题", error=str(e)[:300]) from e
    return dict(ok=True, item=src["item"], **done)


def _turn_fallback(fb):
    """The routed AI failed and another answered: who, why and when, kept with the turn (its footer says it)."""
    if not isinstance(fb, dict) or not fb.get("from") or not fb.get("to"):
        return None
    out = {k: fb[k] for k in ("from", "to", "code", "seconds", "cached", "limit") if fb.get(k) is not None}
    if fb.get("error"):
        out["error"] = str(fb["error"])[:200]
    return out


def _ai_stage(stage, text, **data):
    """A step of a chat edit in the job's live transcript (``VSTUDIO_AGENT_LOG``, set by the desk): the desk's
    progress bar reads these (read -> think -> check) between the model CLI's own streamed lines. No-op when off."""
    try:
        from vstudio import agentlog
        agentlog.emit_engine(agentlog.target(), "stage", text,
                             data=dict(stage=stage, **{k: v for k, v in data.items() if v is not None}))
    except Exception:  # noqa: BLE001  (the transcript never breaks the edit)
        pass


def ai(d, output, instruction, apply=False, provider=None, model=None, use_asr=True, context=None, record=True,
       timeout=None):
    """Natural language -> validated ops (task ``output_edit`` of vstudio.llm). Every proposed op is checked by the
    same validator as ``edit``; unknown ops / effects / params are dropped with a reason, never invented.
    -> {ok, proposed [{op, describe}], dropped [{op, error}], summary, provider, model, cost_usd, applied?}."""
    from vstudio import llm
    from . import outkit as KIT
    rec, doc = _load(d, output)
    st = doc.state()
    focus = check_context(context, rec, st)
    kit = KIT.source(rec)
    if kit and KIT.wants_kit(instruction, focus):        # the film's look / motion / features: the launch kit's job
        return _kit_answer(d, output, doc, st, kit, instruction, focus, apply, record)
    _ai_stage("read", "reading the clip: transcript, edits so far, effects")
    route = llm.route("output_edit", provider, model)
    t0 = time.time()
    warns, raw_ops, summary, cost, used = [], [], None, 0.0, dict(provider=route.provider, model=route.model)
    # A literal, standalone request needs neither a transcript nor a model round trip.
    # Preserve explicit provider overrides, selections, kits and compound instructions.
    literal = (route.provider == "ollama" and not provider and not model and not focus and not kit and
               re.fullmatch(r"(?:\d+(?:\.\d+)?\s*(?:倍速|[x×](?:\s+speed)?)|"
                            r"(?:去掉|剪掉|删掉)\s*(?:开头|结尾|前|最后)\s*\d+(?:\.\d+)?\s*秒|"
                            r"cut the (?:first|last) \d+(?:\.\d+)?\s*(?:s|seconds?))"
                            r"[.。!！]?", instruction.strip(), re.I))
    if route.provider == "none" or literal:
        raw_ops = _rule_ops(instruction, rec["info"]["duration"], focus)
        if wants_tighter(instruction) and not any(o.get("op") in ("cut", "speed") for o in raw_ops):
            raw_ops += _tighten_ops(doc, st)
        used = dict(provider="rules", model=None)
        if not literal:
            warns.append(msg("no-model", "no model is configured for task output_edit: only literal phrases were "
                             "understood (persona llm.tasks.output_edit or llm.default)",
                             "没有配置 output_edit 模型，只理解了字面指令"))
    else:
        import json as _json
        ctx = _ai_context(rec, doc, st, use_asr=use_asr and not kit)
        if kit:
            ctx["source"] = KIT.context(kit)
        if focus:
            ctx["focus"] = _focus(rec, st, focus)
        point = ""
        if focus:
            point = ("\n\nThe creator is pointing at `focus` in the context (a selected range of the timeline, caption "
                     "cues and / or one effect instance). Words like this / here / it / 这段 / 这里 / 这个 mean the "
                     "focus: change only that part (an effect in focus: effect_update that id) unless the "
                     "instruction clearly says otherwise.")
        prompt = (f"Instruction from the creator:\n{instruction}{point}\n\nContext (JSON):\n"
                  + _json.dumps(ctx, ensure_ascii=False, default=str))
        schema = {"type": "object", "properties": {"ops": {"type": "array", "items": {"type": "object"}},
                                                   "summary": {"type": "string"}}, "required": ["ops"]}
        _ai_stage("think", f"asking {route.provider}" + (f" ({route.model})" if route.model else "")
                  + f" · {len(ctx.get('transcript') or [])} transcript lines", provider=route.provider,
                  model=route.model)
        try:
            ct = timeout if timeout is not None else (None if os.environ.get("VSTUDIO_LLM_CLI_TIMEOUT")
                                                      else AI_CLI_TIMEOUT)
            r = llm.complete("output_edit", AI_SYSTEM, prompt, schema=schema, provider=provider, model=model,
                             max_tokens=6000, cli_timeout=ct)
        except Exception as e:  # noqa: BLE001
            raise llm_failed(e, route.provider) from e
        j = r.get("json") or {}
        raw_ops = j.get("ops") if isinstance(j, dict) else None
        if not isinstance(raw_ops, list):
            raise _err("llm-bad-json", "the model did not return {ops: [...]}", "模型没有返回 ops 列表",
                       provider=r["provider"])
        summary = j.get("summary")
        cost = r.get("cost_usd") or 0.0
        used = dict(provider=r["provider"], model=r["model"], routed=route.provider, fallback=r.get("fallback"))
    _ai_stage("check", f"checking {len(raw_ops)} proposed change(s)", n=len(raw_ops))
    proposed, dropped = [], []
    cur = st
    mine = {o["key"] for o in overrides(doc)}
    for op in raw_ops:
        if not isinstance(op, dict):
            dropped.append(dict(op=op, error=msg("bad-op", "not an object", "不是对象")))
            continue
        clean = {k: v for k, v in op.items() if k not in ("why", "reason", "description")}
        try:
            from .outassets import prepare
            clean = prepare(doc, clean)
            n, v_, w = normalize(doc, cur, clean)
        except OutputError as e:
            dropped.append(dict(op=op, error=e.info))
            continue
        kept, why_kept, note = guard_ai_op(n, mine if used["provider"] != "rules" else (), focus, instruction, st)
        if kept is None:                                  # her hand edit stays as she made it (rules = her words)
            dropped.append(dict(op=op, error=why_kept))
            continue
        if kept is not n:
            n, w = kept, w + [note]
            clean = dict(clean, restyle=False)
        why_not = KIT.refuse(kit, n) if kit else None
        if why_not:                                       # a voice treatment on a film with no voice, a 2nd music bed
            dropped.append(dict(op=op, error=why_not))
            continue
        if n["op"] == "voiceover":                        # applied as proposed: its lines / voices, not written again
            from . import outvoice as VO
            clean = VO.replayable(n)
        cur = fold(cur, n)
        proposed.append(dict(op=clean, normalized=n, describe=describe(n, v_), why=op.get("why") or op.get("reason"),
                             warnings=w))
    out = dict(ok=True, instruction=instruction, context=focus, proposed=proposed, ops=[p["op"] for p in proposed],
               dropped=dropped, summary=summary, warnings=warns, cost_usd=cost, seconds=round(time.time() - t0, 2),
               summary_info=None if not summary else dict(code="ai-summary", params=dict(text=str(summary)),
                                                          message=str(summary), message_zh=str(summary)),
               **used)
    turn = None
    if record:
        turn = chat_add(d, output, dict(role="ai", text=instruction, context=focus, summary=summary,
                                        proposed=[dict(op=p["normalized"], describe=p["describe"], why=p["why"])
                                                  for p in proposed],
                                        dropped=[dict(error=x["error"]) for x in dropped], warnings=warns,
                                        provider=used.get("provider"), model=used.get("model"), cost_usd=cost,
                                        seconds=out["seconds"], status="draft" if proposed else "note",
                                        fallback=_turn_fallback(used.get("fallback"))),
                        _doc=doc)["turn"]
        out["turn"] = turn["id"]
    if apply and proposed:
        res = edit(d, output, [p["op"] for p in proposed], by="ai", note=instruction,
                   turn=turn["id"] if turn else None)
        out.update(applied=True, step=res["step"], show=res)
    else:
        out["applied"] = False
    return out
