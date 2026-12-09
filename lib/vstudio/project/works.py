"""Plain work folders made with the skill (no ``project.yaml`` / ``batch.db``): a lightweight record so the desk
app and ``project list`` see every job, not only batches and recipe projects.

    <dir>/.vstudio/work.json     {kind: "work", title, recipe, type, outputs [rel paths], covers, posts, notes,
                                  sources [abs paths], created, updated}
    $VSTUDIO_HOME/projects.json  the same registry as projects (row ``kind: "work"``)

    python -m vstudio.project adopt <dir> [--recipe guess|NAME] [--title T] --json   # existing folder -> record
    from vstudio.project import works; works.touch(dir, recipe, title, outputs)    # workflows: at the end of a job

Nothing in the folder except ``.vstudio/work.json`` is written; outputs are listed, never moved or deleted.
"""
import os
import re
import time

from vstudio.batch.util import read_json, write_json
from ..oscompat import relpath as _relpath

VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
IMAGE = {".jpg", ".jpeg", ".png", ".webp"}
OUT_DIRS = ("final", "exports", "export", "out", "output", "delivery")
NOTE_FILES = ("REPORT.md", "PICKS.md", "NOTES.md", "SEGMENTS.md", "BRIEF.md", "SCRIPT.md")
SRC_DIRS = ("raw", "src", "footage", "recordings", "photos", "source", "sources", "input", "inputs")
# skill workflow types (desk filter keys) -> the recipe manifest id when one exists
TYPES = {"talkinghead": "talkinghead", "slices": "longform-to-short", "explainer": "explainer",
         "photo-story": "photo-story", "vlog": "vlog", "podcast": "call-clips", "aigc": "ai-video",
         "script": "preproduction", "batch": "batch", "promo": "promo-recut", "slides": "slides", "other": None}
_GUESS = [  # (type, name / report keywords)
    ("talkinghead", r"talking.?head|口播|精剪"),
    ("slices", r"lecture|slice|切片|分集|course|课程|longform"),
    ("podcast", r"podcast|播客|call|interview|访谈|clip"),
    ("explainer", r"explainer|讲解|3b1b|manim|hyperframes"),
    ("photo-story", r"story|photo|文艺|照片"),
    ("vlog", r"vlog|travel|旅行|disney"),
    ("aigc", r"aigc|ai.?video|kling|seedance|veo"),
    ("promo", r"promo|宣传|recut|launch"),
    ("slides", r"slides|deck|幻灯"),
    ("script", r"script|脚本|口播稿"),
]


def record_path(d):
    return os.path.join(d, ".vstudio", "work.json")


def is_work(d):
    return os.path.exists(record_path(d))


def _rel_files(d, sub, exts, limit=200):
    """Files under ``d/sub`` (relative to ``d``), two folder levels deep; ``sub=""``: the files of ``d`` itself."""
    root = os.path.join(d, sub) if sub else d
    out = []
    if not os.path.isdir(root):
        return out
    base = root.count(os.sep)
    for dp, dns, fns in os.walk(root):
        dns[:] = [x for x in sorted(dns) if not x.startswith(".")]
        for fn in sorted(fns):
            if os.path.splitext(fn)[1].lower() in exts and not fn.startswith("."):
                out.append(_relpath(os.path.join(dp, fn), d))
                if len(out) >= limit:
                    return out
        if not sub or dp.count(os.sep) - base >= 2:
            dns[:] = []
    return out


def scan(d):
    """What a work folder holds: outputs (videos), covers, post copy, notes, sources, contact sheet. Intermediate
    renders in out/ / output/ are left out when final/ or exports/ hold videos; ``linked_outputs`` of the record
    (outputs relinked from elsewhere) are listed too."""
    d = os.path.abspath(d)
    outs, covers, posts = [], [], []
    final_videos = any(_rel_files(d, s_, VIDEO, 1) for s_ in ("final", "exports", "export"))
    for sub in OUT_DIRS:
        if not os.path.isdir(os.path.join(d, sub)):
            continue
        if final_videos and sub in ("out", "output"):          # intermediate renders when a final/ exists
            covers += [p for p in _rel_files(d, sub, IMAGE) if re.search(r"cover|封面", os.path.basename(p), re.I)]
            continue
        outs += _rel_files(d, sub, VIDEO)
        covers += [p for p in _rel_files(d, sub, IMAGE) if re.search(r"cover|封面", os.path.basename(p), re.I)]
        posts += [p for p in _rel_files(d, sub, {".md"}) if re.search(r"post|文案|发布", os.path.basename(p), re.I)]
    if os.path.exists(os.path.join(d, "post.md")):
        posts.insert(0, "post.md")
    sheets = [p for p in _rel_files(d, "", IMAGE, 50) + _rel_files(d, "final", IMAGE)
              if re.search(r"contact_sheet|^sheet\.", os.path.basename(p))]
    notes = [n for n in NOTE_FILES if os.path.exists(os.path.join(d, n))]
    sources = []
    for sub in SRC_DIRS:
        sources += [os.path.normpath(os.path.join(d, p)) for p in _rel_files(d, sub, VIDEO | {".wav", ".mp3", ".m4a"} | IMAGE, 50)]
    linked = (read_json(record_path(d), {}) or {}).get("linked_outputs", [])
    outs += [p for p in linked if isinstance(p, str) and os.path.isabs(p) and os.path.isfile(p) and p not in outs]
    return dict(outputs=outs, covers=covers, posts=posts, sheets=sheets, notes=notes, sources=sources[:50])


def looks_like_work(d):
    """A folder the skill worked in: final/ exports, a REPORT / PICKS / NOTES, post copy, a contact sheet, or a
    work/ folder with skill scripts or media."""
    if not os.path.isdir(d) or os.path.exists(os.path.join(d, "batch.db")) or \
            os.path.exists(os.path.join(d, "project.yaml")):
        return False
    if is_work(d) or any(os.path.exists(os.path.join(d, n)) for n in NOTE_FILES + ("post.md",)):
        return True
    if any(os.path.isdir(os.path.join(d, s)) and _rel_files(d, s, VIDEO, 1) for s in OUT_DIRS):
        return True
    if any(os.path.exists(os.path.join(d, n)) for n in ("contact_sheet.jpg", "sheet.jpg")):
        return True
    w = os.path.join(d, "work")
    if os.path.isdir(w):
        try:
            names = os.listdir(w)
        except OSError:
            return False
        return any(n.endswith((".py", ".asr.json", ".wav", ".mp4")) for n in names)
    return False


def guess_type(d, files=None):
    """-> one of TYPES (desk filter key)."""
    d = os.path.abspath(d)
    if os.path.exists(os.path.join(d, "batch.db")):
        return "batch"
    text = os.path.basename(d).lower()
    rp = os.path.join(d, "REPORT.md")
    if os.path.exists(rp):
        try:
            with open(rp, encoding="utf-8") as f:
                text += " " + f.readline().lower()
        except OSError:
            pass
    for t, pat in _GUESS:
        if re.search(pat, text, re.I):
            return t
    has = lambda *p: any(os.path.exists(os.path.join(d, x)) for x in p)  # noqa: E731
    if has("project/hyperframes.json", "hyperframes.json", "project/compositions"):
        return "explainer"
    if has("clips.json", "recordings"):
        return "podcast"
    if has("footage") and has("music"):
        return "vlog"
    if has("photos"):
        return "photo-story"
    if has("SCRIPT.md") and not (files or scan(d))["outputs"]:
        return "script"
    if os.path.isdir(os.path.join(d, "work", "clips")):
        return "slices"
    return "other"


def _title(d):
    rp = os.path.join(d, "REPORT.md")
    if os.path.exists(rp):
        try:
            with open(rp, encoding="utf-8") as f:
                ln = f.readline().strip().lstrip("# ").strip()
            if ln and not re.search(r"\breport\b", ln, re.I):        # "02-x — REPORT" -> the folder name
                return ln[:120]
        except OSError:
            pass
    return os.path.basename(d.rstrip(os.sep))


def is_project(d):
    """``d`` is a recipe project: it holds ``project.yaml`` or is registered as one (a projects.json row whose
    ``kind`` is not ``work``). Such a folder never gets a work record."""
    from . import home as H
    d = os.path.abspath(d)
    if os.path.exists(os.path.join(d, "project.yaml")):
        return True
    real = os.path.realpath(d)
    return any(os.path.realpath(p["dir"]) == real and p.get("kind") != "work" for p in H.projects())


def touch(d, recipe=None, title=None, outputs=None, client=None, sources=None, register=True, status=None,
          stage=None, progress=None, message=None, eta=None, needs_you=None):
    """Create / update the work record of folder ``d`` (+ register it) and, with ``status`` (running | waiting |
    done | failed), its live status (``.vstudio/status.json``, heartbeat = now; see vstudio.batch.livestatus).
    ``outputs``: paths (abs or relative to ``d``); default = the videos found in final/ exports/ out/. Call it at
    the start (status="running"), from long steps (stage / progress / message / eta) and at the end (status="done").

    A recipe project folder (``is_project``: project.yaml, or registered as a project) only gets its live status:
    its registry row is left as it is and no ``.vstudio/work.json`` is written (turning it into a ``work`` row
    made the desk drop the project)."""
    from vstudio.batch import livestatus as LS

    from . import home as H
    d = os.path.abspath(d)
    if os.path.isdir(d) and is_project(d):
        live = None
        if status:
            live = LS.write(d, status, stage=stage, progress=progress, message=message, eta=eta,
                            needs_you=needs_you, by="workflow")
        return dict(ok=True, dir=d, kind="project", record=None, status=live)
    os.makedirs(d, exist_ok=True)
    old = read_json(record_path(d), {}) or {}
    live = None
    if status:
        live = LS.write(d, status, stage=stage, progress=progress, message=message, eta=eta, needs_you=needs_you,
                        by="workflow")
    quick = old and status == "running" and not (recipe or title or outputs or client or sources)
    if quick:                                       # a heartbeat: the record exists, nothing else changed
        return dict(ok=True, dir=d, record=record_path(d), status=live, **old)
    found = scan(d)
    typ = guess_type(d, found)
    if recipe and recipe != "guess":
        rec_type = next((k for k, v in TYPES.items() if v == recipe or k == recipe), None)
        typ = rec_type or typ
        recipe_id = TYPES.get(recipe, recipe) if recipe in TYPES else recipe
    else:
        recipe_id = old.get("recipe") or TYPES.get(typ)
    outs = [_relpath(os.path.abspath(os.path.join(d, p)), d) for p in outputs] if outputs else found["outputs"]
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    rec = dict(old, kind="work", title=title or old.get("title") or _title(d), recipe=recipe_id, type=typ,
               outputs=outs, covers=found["covers"], posts=found["posts"], sheets=found["sheets"],
               notes=found["notes"], sources=list(sources or old.get("sources") or found["sources"]),
               client=client or old.get("client"), created=old.get("created") or now, updated=now)
    write_json(record_path(d), rec)
    if register:
        H.register(d, rec["title"], recipe_id, None, rec["client"], kind="work")
    return dict(ok=True, dir=d, record=record_path(d), status=live, **rec)


def adopt(d, recipe="guess", title=None, client=None):
    """An existing folder made with the skill -> a work record + registry entry (nothing else is written)."""
    d = os.path.abspath(d)
    if not os.path.isdir(d):
        raise FileNotFoundError(f"no folder {d}")
    if is_project(d):
        raise ValueError(f"{d} is already a project (project.yaml / registered as a project)")
    return touch(d, recipe=recipe, title=title, client=client)


def show(d):
    rec = read_json(record_path(d), None)
    return dict(rec, dir=os.path.abspath(d)) if isinstance(rec, dict) else None


# ------------------------------------------------------------------ the desk's listing of a work folder
def recipe_type(recipe):
    """A batch / project recipe name -> the desk type key."""
    r = (recipe or "").lower()
    if r.startswith("project:"):
        r = r.split(":", 1)[1].split("@")[0]
    if r.startswith("launch-kit"):                  # a product launch kit is filed with the promos
        return "promo"
    for t, rid in TYPES.items():
        if rid and (r == rid or r.startswith(rid)):
            return t
    if "split" in r or "longform" in r or "slice" in r:
        return "slices"
    if "talkinghead" in r:
        return "talkinghead"
    if "podcast" in r or "call" in r:
        return "podcast"
    return "other"


def _unfinished_take(rec):
    """A recorded take the editor opened and she has not finished yet (``recording.finished`` is set by Finish): it
    waits under Ready to make, and is never offered for posting."""
    r = (rec or {}).get("recording")
    return isinstance(r, dict) and not r.get("finished")


def summarize(d):
    rec = read_json(record_path(d), None)
    rec = rec if isinstance(rec, dict) else None
    found = scan(d)
    typ = (rec or {}).get("type") or guess_type(d, found)
    newest = 0.0
    for p in found["outputs"] + found["notes"] + found["posts"]:
        try:
            newest = max(newest, os.path.getmtime(os.path.join(d, p)))
        except OSError:
            pass
    try:
        newest = newest or os.path.getmtime(d)
        created = os.stat(d).st_birthtime if hasattr(os.stat(d), "st_birthtime") else None
    except OSError:
        created = None
    thumb = next((os.path.join(d, p) for p in found["sheets"] + found["covers"]), None)
    return dict(name=(rec or {}).get("title") or _title(d), recipe=(rec or {}).get("recipe") or TYPES.get(typ),
                client=(rec or {}).get("client"), type=typ, created=created, updated=newest or None,
                counts=dict(total=len(found["outputs"]), green=0, red=0, approved=0, done=len(found["outputs"]),
                            failed=0),
                status="done" if found["outputs"] else "in-progress",
                missing_outputs=bool((rec or {}).get("outputs") and not found["outputs"]), thumb=thumb,
                recording_source=_unfinished_take(rec), deliveries=0, adopted=bool(rec))


def detail(d, max_text=40000):
    """Everything the work page shows: outputs (videos), covers, sheets, post copy and notes (text)."""
    found = scan(d)
    rec = read_json(record_path(d), None)
    if isinstance(rec, dict) and rec.get("outputs"):
        found["outputs"] = [p for p in rec["outputs"] if os.path.exists(os.path.join(d, p))] or found["outputs"]

    def text(rel):
        try:
            with open(os.path.join(d, rel), encoding="utf-8", errors="replace") as f:
                return f.read(max_text)
        except OSError:
            return ""
    def full(rel):                                            # rel ids use "/": an absolute path of this OS
        return os.path.normpath(os.path.join(d, rel))
    return dict(outputs=[full(p) for p in found["outputs"]],
                covers=[full(p) for p in found["covers"]],
                sheets=[full(p) for p in found["sheets"]],
                posts=[dict(path=full(p), text=text(p)) for p in found["posts"][:10]],
                notes=[dict(path=full(p), text=text(p)) for p in found["notes"]],
                sources=found["sources"], record=rec if isinstance(rec, dict) else None)


# ------------------------------------------------------------------ clips: one card per output (not per file)
ASPECT_SUFFIX = re.compile(r"(?:[_.-](?:9x16|916|3x4|34|16x9|169|1x1|vertical|horizontal|full|portrait|landscape))+$", re.I)
CLIP_ID_RE = re.compile(r"^[\w一-鿿][\w一-鿿 .()+-]{0,119}$")


PLATFORM_SUFFIX = re.compile(r"[_.-](xiaohongshu|xhs|rednote|douyin|tiktok|youtube[_-]?shorts|shorts|bilibili|youtube|"
                             r"shipinhao|channels|instagram|reels)$", re.I)
DIMS_SUFFIX = re.compile(r"[_.-]\d{3,4}x\d{3,4}$", re.I)
COVER_SUFFIX = re.compile(r"[_.-]?(cover|封面)(\.feed)?$", re.I)


PLATFORM_ONLY = re.compile(r"^(xiaohongshu|xhs|rednote|douyin|tiktok|youtube([_-]?shorts)?|shorts|bilibili|shipinhao|"
                           r"channels|instagram|reels|final|output|export|cover)$", re.I)
MAIN_KEY = "main"


def clip_key(rel):
    """``final/A_换圈子_9x16.mp4`` -> ``A_换圈子``; ``ep1_xiaohongshu_3x4`` / ``ep1_cover_9x16`` -> ``ep1``: the
    versions (aspect, platform, size) and the cover of one clip share a key."""
    stem = os.path.splitext(os.path.basename(rel))[0]
    for _ in range(4):
        before = stem
        for rx in (ASPECT_SUFFIX, DIMS_SUFFIX, COVER_SUFFIX, PLATFORM_SUFFIX):
            stem = rx.sub("", stem) or stem
        if stem == before:
            break
    if PLATFORM_ONLY.match(stem):                       # douyin.mp4 / xhs_3x4.mp4: versions of the folder's clip
        return MAIN_KEY
    return stem


def aspect_of(w, h):
    if not w or not h:
        return None
    r = w / h
    for name, v in (("9:16", 9 / 16), ("3:4", 3 / 4), ("1:1", 1.0), ("4:3", 4 / 3), ("16:9", 16 / 9)):
        if abs(r - v) < 0.04:
            return name
    return f"{w}:{h}"


def aspect_from_name(rel):
    n = os.path.basename(rel).lower()
    if re.search(r"9x16|916|vertical|full|portrait", n):
        return "9:16" if "xiaohongshu-vertical" not in n else "3:4"
    if re.search(r"3x4|34\b", n):
        return "3:4"
    if re.search(r"16x9|169|horizontal|landscape", n):
        return "16:9"
    return None


def parse_posts(text):
    """post.md with ``## <file> · 封面 <cover>`` sections -> {clip key: {title, body, tags, file, cover}}."""
    out = {}
    parts = re.split(r"^##\s+", text or "", flags=re.M)
    for part in parts[1:]:
        head, _, rest = part.partition("\n")
        m = re.match(r"\s*([^\s·|]+\.(?:mp4|mov|m4v))", head)
        if not m:
            continue
        cover = re.search(r"([^\s·|]+\.(?:jpg|jpeg|png|webp))", head)
        lines = [ln.rstrip() for ln in rest.strip().splitlines()]
        title = next((ln.strip() for ln in lines if ln.strip()), "")
        tags = []
        body = []
        for ln in lines[1:]:
            if re.fullmatch(r"\s*(#\S+\s*)+", ln or "x"):
                tags += [t.lstrip("#") for t in ln.split()]
            else:
                body.append(ln)
        out[clip_key(m.group(1))] = dict(title=title, body="\n".join(body).strip(), tags=tags, file=m.group(1),
                                         cover=cover.group(1) if cover else None)
    return out


COUNT_NOTE = re.compile(r"\s*[(（][^()（）]*\d+(?:\.\d+)?\s*/\s*\d+[)）]\s*$")


def parse_post_single(text):
    """A per-clip post file -> {title, body, tags}. Understands ``**标题**：…`` / ``## 标题`` + next line,
    ``**正文**：`` / ``## 正文`` sections, #tag lines, and drops length notes like ``(15.0/20)``."""
    title, body, tags = None, [], []
    mode = None
    for ln in (text or "").splitlines():
        s_ = ln.strip()
        m = re.match(r"^\*\*(标题|title)\*\*\s*[:：]\s*(.*)$", s_, re.I)
        if m:
            title = COUNT_NOTE.sub("", m.group(2)).strip() or title
            mode = "title" if not m.group(2).strip() else None
            continue
        m = re.match(r"^\*\*(正文|body)\*\*\s*[:：]\s*(.*)$", s_, re.I)
        if m:
            mode = "body"
            if m.group(2).strip():
                body.append(m.group(2))
            continue
        m = re.match(r"^#{1,6}\s*(.*)$", s_)
        if m and not re.fullmatch(r"(#\S+\s*)+", s_):
            h = m.group(1)
            mode = "title" if re.match(r"^(标题|title)", h, re.I) else "body" if re.match(r"^(正文|body|文案)", h, re.I) \
                else ("skip" if mode else None)
            continue
        if re.match(r"^(视频|封面|video|cover|备选|alternatives?)\s*[:：]", s_, re.I):
            continue
        if s_ and re.fullmatch(r"(#\S+\s*)+", s_):
            tags += [x.lstrip("#") for x in s_.split()]
            continue
        m = re.match(r"^(标签|tags)\s*[:：]\s*(.+)$", s_, re.I)      # B站's tag line: 标签：西雅图，航拍
        if m:
            tags += [x.strip().lstrip("#") for x in re.split(r"[,，、\s]+", m.group(2)) if x.strip().lstrip("#")]
            continue
        if mode == "skip":
            continue
        if mode == "title" and s_:
            title = COUNT_NOTE.sub("", s_).strip()
            mode = None
            continue
        if title is None and s_ and mode != "body":
            title = COUNT_NOTE.sub("", s_).strip()
            continue
        body.append(ln)
    return dict(title=title or "", body="\n".join(body).strip(), tags=tags)


def parse_picks(text):
    """PICKS.md: the pick table (id -> title) and the 'creator should confirm' bullets (id -> [text])."""
    titles, confirm = {}, []
    for ln in (text or "").splitlines():
        m = re.match(r"^\|\s*([A-Z0-9]{1,3})\b[^|]*\|[^|]*\|[^|]*\|\s*([^|]+?)\s*\|", ln)
        if m and not set(m.group(2)) <= set("-: "):
            titles[m.group(1)] = re.sub(r"\s*\(\d+\)\s*$", "", m.group(2)).strip()
    sec = re.search(r"^##[^\n]*(creator should confirm|需要你确认|请确认)[^\n]*\n(.*?)(?=^##\s|\Z)", text or "",
                    flags=re.M | re.S | re.I)
    if sec:
        for ln in sec.group(2).splitlines():
            m = re.match(r"^\s*[-*]\s+(?:\*\*([A-Z0-9]{1,3})\*\*\s*)?(.+)$", ln)
            if m and not re.match(r"^\s*skipped\b", m.group(2), re.I):
                confirm.append(dict(clip=m.group(1), text=m.group(2).strip()))
    return dict(titles=titles, confirm=confirm)


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0.0


def _clip_state(cdir):
    """work/clips/<X>/: done (an export exists) | running (a log written in the last 10 min) | queued."""
    exp = [p for sub in ("exports", "exports916", "out", "final") for p in _rel_files(cdir, sub, VIDEO)]
    newest = 0.0
    for dp, _dns, fns in os.walk(cdir):
        for fn in fns:
            if fn.endswith((".log", ".mov", ".mp4", ".json")):
                try:
                    newest = max(newest, os.path.getmtime(os.path.join(dp, fn)))
                except OSError:
                    pass
        break
    if exp:
        return "done", [os.path.join(cdir, p) for p in exp]
    if newest and time.time() - newest < 600:
        return "running", []
    return "queued", []


def clips(d, probe=None):
    """Every output of a plain work folder as one clip: versions (aspect), cover, post copy, in-progress clips from
    ``work/clips/*`` (B2). -> [{id, title, state, files [{path, aspect, w, h}], cover, post, duration, source}]"""
    found = scan(d)
    posts = {}
    unsectioned = None
    mt = lambda rel: _mtime(os.path.join(d, rel))  # noqa: E731
    for rel in sorted(found["posts"], key=mt):            # newer files win (final/v2 over final/)
        try:
            with open(os.path.join(d, rel), encoding="utf-8", errors="replace") as f:
                text = f.read(200000)
        except OSError:
            continue
        sections = parse_posts(text)
        if sections:
            posts.update(sections)
        elif re.match(r"^(post|文案|发布)", os.path.basename(rel), re.I):
            unsectioned = parse_post_single(text)
        elif re.search(r"[_-](post|文案)$", os.path.splitext(os.path.basename(rel))[0], re.I):
            key = clip_key(re.sub(r"[_-](post|文案)$", "", os.path.splitext(os.path.basename(rel))[0], flags=re.I) + ".mp4")
            posts[key] = dict(parse_post_single(text), file=None, cover=None)
    picks = {}
    if os.path.exists(os.path.join(d, "PICKS.md")):
        try:
            with open(os.path.join(d, "PICKS.md"), encoding="utf-8", errors="replace") as f:
                picks = parse_picks(f.read(200000))["titles"]
        except OSError:
            pass
    groups = {}
    for rel in found["outputs"]:
        groups.setdefault(clip_key(rel), []).append(rel)
    others = [k for k in groups if k != MAIN_KEY]
    if MAIN_KEY in groups and len(others) == 1:          # cuda-explainer.mp4 + douyin.mp4 + youtube.mp4 = one clip
        groups[others[0]] += groups.pop(MAIN_KEY)
    covers = {}
    for rel in sorted(found["covers"], key=mt):
        covers[clip_key(rel)] = rel
    keys = list(groups)
    if unsectioned and len(groups) == 1 and not posts:      # one clip + one plain post.md: they belong together
        posts[keys[0]] = dict(unsectioned, file=None, cover=None)
    if posts:                                   # post.md names the real clips; other files are extras
        keys = [k for k in posts if k in groups] + [k for k in groups if k not in posts]
    out = []
    for k in keys:
        files = []
        for rel in sorted(groups[k], key=lambda r: (-mt(r), len(r), r)):
            p = os.path.join(d, rel)
            info = (probe or (lambda _p: {}))(p) or {}
            asp = aspect_of(info.get("w"), info.get("h")) or aspect_from_name(rel) or "原尺寸"
            if any(f["aspect"] == asp for f in files):
                continue
            files.append(dict(path=p, aspect=asp, w=info.get("w"), h=info.get("h"), fps=info.get("fps"),
                              duration=info.get("duration")))
        files.sort(key=lambda f: (0 if f["aspect"] in ("3:4", "原尺寸") else 1 if f["aspect"] == "9:16" else 2))
        post = posts.get(k)
        cov = (post or {}).get("cover")
        cover = os.path.join(d, covers[k]) if k in covers else \
            (os.path.join(d, covers[MAIN_KEY]) if MAIN_KEY in covers and len(groups) == 1 else None)
        if cov and not cover and os.path.exists(os.path.join(d, os.path.dirname(groups[k][0]), cov)):
            cover = os.path.join(d, os.path.dirname(groups[k][0]), cov)
        letter = re.match(r"^([A-Z0-9]{1,3})[_ -]", k)
        title = (post or {}).get("title") or (picks.get(letter.group(1)) if letter else None) or \
            re.sub(r"^[A-Z0-9]{1,3}[_-]", "", k).replace("_", " ")
        out.append(dict(id=k, title=title, state="done", files=files, cover=cover, post=post,
                        duration=next((f["duration"] for f in files if f.get("duration")), None),
                        extra=bool(posts) and k not in posts, letter=letter.group(1) if letter else None))
    done_letters = {c["letter"] for c in out if c.get("letter")}
    cdir = os.path.join(d, "work", "clips")
    if os.path.isdir(cdir):
        for name in sorted(os.listdir(cdir)):
            p = os.path.join(cdir, name)
            if not os.path.isdir(p) or name.startswith(".") or name in done_letters:
                continue
            state, exp = _clip_state(p)
            files = []
            for e in exp:
                info = (probe or (lambda _p: {}))(e) or {}
                asp = aspect_of(info.get("w"), info.get("h")) or aspect_from_name(e) or "原尺寸"
                if not any(f["aspect"] == asp for f in files):
                    files.append(dict(path=e, aspect=asp, w=info.get("w"), h=info.get("h"), fps=info.get("fps"),
                                      duration=info.get("duration")))
            cov = next((os.path.join(p, c) for c in ("cover_3x4.jpg", "cover.jpg") if os.path.exists(os.path.join(p, c))),
                       None)
            out.append(dict(id=name, title=picks.get(name) or name, state=state, files=files, cover=cov, post=None,
                            duration=next((f["duration"] for f in files if f.get("duration")), None), extra=False,
                            letter=name, workdir=p))
    order = lambda c: (c.get("extra", False), c.get("letter") or "~", c["id"])  # noqa: E731
    return sorted(out, key=order)


def confirmations(d):
    """The 'creator should confirm' bullets of PICKS.md / NOTES.md (the 需要你 card of a work folder)."""
    out = []
    for n in ("PICKS.md", "NOTES.md"):
        p = os.path.join(d, n)
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    out += [dict(c, source=n) for c in parse_picks(f.read(200000))["confirm"]]
            except OSError:
                pass
    return out


def file_row(p, e):
    """One made file -> the clip file row. ``platform``: the export's own ("youtube:horizontal"), else the first
    planned platform the collector says it is for; ``platforms``: every one of them (a photo story's out/story.mp4
    is for 小红书, out/bilibili/story.mp4 for B站). Sidecar caption files are checked against the video."""
    asp = aspect_of(e.get("w"), e.get("h")) or aspect_from_name(p) or "原尺寸"
    pls = [str(x) for x in e.get("platforms") or [] if x]
    own = ":".join(str(x) for x in (e.get("platform"), e.get("orientation")) if x) if e.get("platform") else None
    row = dict(path=p, aspect=asp, w=e.get("w"), h=e.get("h"), fps=e.get("fps"), duration=e.get("duration"),
               platform=own or (pls[0] if pls else None), safe_box=e.get("safe_box"), caption_box=e.get("caption_box"))
    if pls:
        row["platforms"] = pls
    if e.get("sidecars"):
        from .outrender import checked_sidecars
        directory = os.path.dirname(os.path.abspath(p))
        tracks = [dict(t, file=os.path.join(directory, t["file"]))
                  for t in e["sidecars"] if isinstance(t, dict) and isinstance(t.get("file"), str)]
        row["sidecars"], row["caption_issues"] = checked_sidecars(
            dict(e, file=p, sidecars=tracks), directory)
    return row
