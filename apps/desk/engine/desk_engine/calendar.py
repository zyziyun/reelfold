"""Publish calendar (发布): scheduled posts per day + the clips not scheduled yet.

Desk store ``<DESK_DATA_DIR>/calendar.json`` [{id, item, clip, title, platform, at "YYYY-MM-DDTHH:MM", state
planned|ready|filled|posted, cover, caption?, enabled?, stats?, platform_title?, url?, posted_at?, via?}]. One row = one clip on one platform at one time;
the desk groups the rows of one clip on one day into a single card. ``vstudio.project calendar`` (pubcal) is the
engine's own planner; the desk keeps this store until the two are joined (the desk never posts: the assisted-fill
browser stops before 发布, ``filled`` = the form is filled and waits for her to press publish).

Every list row also carries what the board shows without asking again: ``status`` (draft | ready | filled | posted),
``caption`` (her per-platform text, else the clip's post copy), ``limit`` / ``length`` (the platform's post-text
limit, counted the platform's way: X weighs CJK as 2) and ``warnings`` [{kind caption_too_long | no_caption |
slot_clash | title_too_long, platform, ...}] plus ``title_limit`` / ``title_length`` (the platform's title rule:
小红书 counts CJK 1 and latin 0.5). ``title`` is the card's title (the drawer edits it on every row of the card);
``platform_title`` is her own title for one platform (``title_custom`` says it is set) and wins on that platform. ``posted`` rows may carry the post ``url`` and ``via``
(assisted | api). Unscheduling only removes rows: video files are never touched.
"""
import datetime as dt
import hashlib
import json
import os
import re
import threading
import time

from . import schedule_text
from .common import need, read_json, write_json

AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
STATES = ("planned", "ready", "filled", "uploaded", "scheduled", "posted")
DELIVERED = ("uploaded", "scheduled", "posted")
STATUS = dict(planned="draft", ready="ready", filled="filled", uploaded="uploaded", scheduled="scheduled", posted="posted")
PLATFORM_RE = re.compile(r"^[a-z][a-z-]{0,30}(:[a-z]{3,12})?$")
ITEM_RE = re.compile(r"^[0-9a-f]{12}$")
MAX_CAPTION = 40000
MAX_TITLE = 300
URL_RE = re.compile(r"^https://[^\s]{4,2040}$")
MAX_MANY = 200
MAX_CLIPS = 100          # schedule_clips: clips per request (All projects sends hundreds in a few of these: progress)
MAX_IDS = 5000           # unschedule / restore: a bulk Schedule of hundreds of videos is one undo
SLOT_DAYS = 3650         # schedule_clips looks this far ahead for free days

# post-text limits when the engine's platform table (vstudio.platform) is not importable: chars, X weighted
FALLBACK_LIMITS = {"xiaohongshu": 1000, "douyin": 1000, "tiktok": 4000, "youtube": 5000, "youtube-shorts": 5000,
                   "bilibili": 2000, "wechat-channels": 1000, "x": 280, "instagram": 2200, "facebook": 63206,
                   "linkedin": 3000, "threads": 500, "pinterest": 500, "kuaishou": 500, "weibo": 2000, "zhihu": 300,
                   "snapchat": 160, "dailymotion": 3000, "kwai": 500, "reddit": 40000}


def update_token(row):
    """Opaque precondition for asynchronous writes, computed from persisted data."""
    return hashlib.sha256(json.dumps(row, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def video_path(value, clip):
    """An explicit rendition must belong to this clip and still be available."""
    if value is None:
        return None
    need(isinstance(value, str), "video_path: a finished clip file")
    need(any(f.get("path") == value for f in clip.get("files", [])) and os.path.isfile(value),
         "the selected finished video is unavailable; choose another version")
    return value


def post_title(value, key):
    need(value is None or (isinstance(value, str) and 0 < len(value.strip()) <= MAX_TITLE and "\n" not in value),
         f"{key}: 1-{MAX_TITLE} chars, one line")
    return value.strip() if value is not None else None


def api_result(value):
    """Persist only the bounded platform receipt, never infer public from requested visibility."""
    need(isinstance(value, dict), "api_result: platform response")
    need(isinstance(value.get("url"), str) and URL_RE.match(value["url"]), "api_result.url: https://...")
    need(value.get("privacy") in ("public", "private", "unlisted", "unknown"), "api_result.privacy")
    when = value.get("publishAt")
    need(when is None or (isinstance(when, str) and len(when) <= 64), "api_result.publishAt")
    if when is not None:
        try:
            parsed = dt.datetime.fromisoformat(when.replace("Z", "+00:00"))
            need(parsed.tzinfo is not None, "api_result.publishAt: timezone required")
        except ValueError:
            need(False, "api_result.publishAt: ISO timestamp")
    need(isinstance(value.get("lockedPrivate"), bool), "api_result.lockedPrivate")
    notes = value.get("warnings")
    need(isinstance(notes, list) and len(notes) <= 50 and all(isinstance(x, str) and len(x) <= 4000 for x in notes),
         "api_result.warnings")
    out = {k: value.get(k) for k in ("url", "privacy", "publishAt", "lockedPrivate", "warnings")}
    for key, limit in (("id", 64), ("failureReason", 200), ("checkedAt", 64)):
        if key in value:
            need(isinstance(value[key], str) and 0 < len(value[key]) <= limit, f"api_result.{key}")
            out[key] = value[key]
    if "id" in out:
        need(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", out["id"]), "api_result.id")
    if "checkedAt" in out:
        try:
            need(dt.datetime.fromisoformat(out["checkedAt"].replace("Z", "+00:00")).tzinfo is not None,
                 "api_result.checkedAt: timezone required")
        except ValueError:
            need(False, "api_result.checkedAt: ISO timestamp")
    if "captions" in value:
        tracks = value["captions"]
        need(isinstance(tracks, list) and len(tracks) <= 50, "api_result.captions")
        out["captions"] = []
        for track in tracks:
            need(isinstance(track, dict), "api_result.caption")
            need(track.get("status") in ("serving", "syncing", "failed", "unknown", "error"), "api_result.caption.status")
            need(isinstance(track.get("language"), str) and re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]+)*", track["language"]), "api_result.caption.language")
            clean = {k: track[k] for k in ("language", "status")}
            for key, limit in (("id", 256), ("name", 150), ("error", 300), ("failureReason", 300)):
                if key in track:
                    need(isinstance(track[key], str) and len(track[key]) <= limit, f"api_result.caption.{key}")
                    clean[key] = track[key]
            out["captions"].append(clean)
    if "uploadStatus" in value:
        need(value["uploadStatus"] in ("uploaded", "processed", "failed", "rejected", "deleted", "unknown"), "api_result.uploadStatus")
        out["uploadStatus"] = value["uploadStatus"]
    return out


def api_state(result):
    if result.get("uploadStatus") and result["uploadStatus"] not in ("processed", "uploaded"):
        return "uploaded"
    if result["privacy"] == "public":
        return "uploaded" if result.get("uploadStatus") == "uploaded" else "posted"
    return "scheduled" if result["privacy"] == "private" and result.get("publishAt") and not result["lockedPrivate"] else "uploaded"


def _xlen(text):
    n = 0
    for ch in text or "":
        c = ord(ch)
        n += 1 if c <= 4351 or 8192 <= c <= 8205 or 8208 <= c <= 8223 or 8242 <= c <= 8247 else 2
    return n


def text_limit(platform, text):
    """(length counted the platform's way, the platform's post-text limit or None)."""
    base = (platform or "").split(":")[0]
    try:
        from vstudio import platform as PF
        p = PF.profile(base, use_persona=False)
        return PF.text_len(p, text or ""), (p.desc_max or None)
    except Exception:  # noqa: BLE001  (engine not on the path, or a platform it does not know)
        lim = FALLBACK_LIMITS.get(base)
        return (_xlen(text) if base == "x" else len(text or "")), lim


# title limits when vstudio.platform is not importable (0 = the platform has no title)
FALLBACK_TITLES = {"xiaohongshu": 20, "douyin": 55, "tiktok": 55, "youtube": 100, "youtube-shorts": 100, "bilibili": 80,
                   "wechat-channels": 16, "reddit": 300, "pinterest": 100, "weibo": 30, "zhihu": 30, "dailymotion": 255}


def _xhs_len(text):
    return sum(0.5 if ord(c) < 0x2E80 else 1.0 for c in text or "")


def title_limit(platform, title):
    """(title length counted the platform's way, the platform's title limit or None when it has no title)."""
    base = (platform or "").split(":")[0]
    try:
        from vstudio import platform as PF
        p = PF.profile(base, use_persona=False)
        return PF.title_len(p, title or ""), (p.title_max or None)
    except Exception:  # noqa: BLE001
        lim = FALLBACK_TITLES.get(base) or None
        return (_xhs_len(title) if base == "xiaohongshu" else float(len(title or ""))), lim


def has_title_field(platform):
    """The platform has its own title field (YouTube, 小红书, …); X / Instagram / Threads do not."""
    if not platform:
        return False
    return title_limit(platform, "")[1] is not None


def post_text(post, platform=None):
    """A clip's post copy {title, body, tags} -> the text one platform gets by default. A platform with a title field
    gets the title there, so the text starts with the body (no title repeated as its first line); a platform without
    one (X, Instagram) gets the title leading the text. No platform: the title leads (the copy as a whole)."""
    if not isinstance(post, dict):
        return ""
    body = str(post.get("body") or "").strip()
    # a copy with no body of its own (no AI copy model: the title drafted from the captions) still has a text
    title = "" if has_title_field(platform) and body else str(post.get("title") or "").strip()
    parts = [title, body]
    tags = [str(t).lstrip("#").strip() for t in (post.get("tags") or []) if str(t).strip("# ")]
    if tags and not any("#" + t in parts[1] for t in tags):
        parts.append(" ".join("#" + t for t in tags))
    out = []
    for p in parts:
        if p and p not in out and not (out and out[-1].startswith(p)):
            out.append(p)
    return "\n\n".join(out)


def shorten_rules(platform, text, lim):
    """Fit ``text`` into ``lim`` (counted the platform's way) without a model."""
    fits = lambda t: text_limit(platform, t)[0] <= lim  # noqa: E731
    lines = [ln.rstrip() for ln in text.strip().split("\n")]
    tags = []
    while lines and (re.fullmatch(r"(#[^\s#]+\s*)+", lines[-1].strip() or "-") or not lines[-1].strip()):
        last = lines.pop().strip()
        tags = last.split() + tags if last else tags
    body = "\n".join(lines).strip()
    sents = [x for x in re.split(r"(?<=[。！？!?.；;])\s*|\n+", body) if x.strip()]
    def build(ss, tg):
        b = "".join(x if re.search(r"[\u2e80-\u9fff]", x) else x + " " for x in ss).strip()
        return (b + ("\n\n" + " ".join(tg) if tg else "")).strip()
    for keep_tags in range(len(tags), -1, -1):
        for k in range(len(sents), 0, -1):
            out = build(sents[:k], tags[:keep_tags])
            if fits(out):
                return out
    out = sents[0] if sents else text
    while out and not fits(out + "…"):
        out = out[:-1]
    return (out.rstrip() + "…") if out else ""


def _day(s):
    return dt.date.fromisoformat(s)


def _iso(d):
    return d.isoformat()


def _plus_hours(at, h):
    t = dt.datetime.strptime(at, "%Y-%m-%dT%H:%M") + dt.timedelta(hours=h)
    return t.strftime("%Y-%m-%dT%H:%M")


class Calendar:
    def __init__(self, data_dir, history, outputs, bus=None, mode=None):
        self.path = os.path.join(data_dir, "calendar.json")
        self.history, self.outputs, self.bus, self.mode = history, outputs, bus, mode
        self._lock = threading.Lock()

    def _rows(self):
        r = read_json(self.path, []) or []
        return [x for x in r if isinstance(x, dict) and x.get("id")]

    # ------------------------------------------------------------------ read
    def _clips(self, cache, item):
        if item not in cache:
            try:
                cache[item] = {c["id"]: c for c in self.outputs.clips(item)["clips"]}
            except Exception:  # noqa: BLE001  (project moved / hidden: the post keeps what it stored)
                cache[item] = {}
        return cache[item]

    def decorate(self, rows, cache=None, everything=None):
        """rows + status, effective caption, limit / length, project, warnings (clashes against ``everything``)."""
        cache = {} if cache is None else cache
        everything = rows if everything is None else everything
        names = {}
        try:
            for e in (self.history.recent() if hasattr(self.history, "recent") else self.history.list()["items"]):
                names[e["id"]] = e.get("name")
        except Exception:  # noqa: BLE001
            pass
        slots = {}
        for r in everything:
            if r.get("enabled", True) is not False:
                slots.setdefault((r["platform"].split(":")[0], r["at"]), []).append(r["id"])
        out = []
        for r in rows:
            r = dict(r)
            token = update_token(r)
            clip = self._clips(cache, r["item"]).get(r["clip"]) or {}
            title = clip.get("title") or r.get("title") or r["clip"]      # one title per clip: the clip's own
            own = r.get("caption")
            # the platform's own post copy when the clip has one (a photo story's B站 post.md), else the clip's
            mine = (clip.get("posts") or {}).get(r["platform"].split(":")[0]) or clip.get("post")
            text = own if isinstance(own, str) else post_text(mine, r["platform"])
            n, lim = text_limit(r["platform"], text)
            pf = r["platform"].split(":")[0]
            warn = []
            if r.get("enabled", True) is not False and r.get("state") not in DELIVERED:
                if not text.strip():
                    warn.append(dict(kind="no_caption", platform=pf))
                elif lim and n > lim:
                    warn.append(dict(kind="caption_too_long", platform=pf, n=n, max=lim))
                tn, tlim = title_limit(r["platform"], r.get("platform_title") or title)
                if tlim and tn > tlim:
                    warn.append(dict(kind="title_too_long", platform=pf, n=tn, max=tlim))
                clash = [x for x in slots.get((pf, r["at"]), []) if x != r["id"]]
                if clash:
                    warn.append(dict(kind="slot_clash", platform=pf, at=r["at"], other=clash[0]))
            tn, tlim = title_limit(r["platform"], r.get("platform_title") or title)
            r.update(update_token=token, status=STATUS.get(r.get("state"), "draft"), enabled=r.get("enabled", True) is not False,
                     title_limit=tlim, title_length=tn, title_custom=bool(r.get("platform_title")),
                     caption=text, caption_custom=isinstance(own, str), length=n, limit=lim, warnings=warn,
                     project=names.get(r["item"]), duration=clip.get("duration"),
                     cover=clip.get("cover") or r.get("cover"), title=title)
            out.append(r)
        return out

    def list(self, start=None, days=7, queue=True):
        allrows = self._rows()
        rows = allrows
        if start:
            need(DAY_RE.match(start), "start: YYYY-MM-DD")
            ends = _iso(_day(start) + dt.timedelta(days=int(days)))
            rows = [r for r in rows if start <= r["at"][:10] < ends]
        cache = {}
        scheduled = {(r["item"], r["clip"]) for r in allrows}
        out_queue = []
        seen = set()            # a project is listed twice (the project, and its state/ batch): one set of clips
        for e in (self.history.list()["items"] if queue else []):
            if (e.get("live") or {}).get("state") in ("running", "waiting") or e.get("status") not in (
                    "done", "delivered", "packaged") or e["id"] in seen or e.get("recording_source"):
                continue                    # a raw take not finished yet is not a video ready to go
            seen.add(e["id"])
            try:
                cl = self.outputs.clips(e["id"])["clips"]
            except Exception:  # noqa: BLE001
                continue
            cache[e["id"]] = {c["id"]: c for c in cl}
            for c in cl:
                if c["state"] in ("done", "approved", "packaged") and not c.get("extra") and \
                        (e["id"], c["id"]) not in scheduled and c.get("files"):
                    out_queue.append(dict(item=e["id"], clip=c["id"], title=c["title"], project=e.get("name"),
                                      cover=c.get("cover"), aspects=[f["aspect"] for f in c["files"]],
                                      duration=c.get("duration"), has_post=bool(post_text(c.get("post")))))
                if len(out_queue) >= 200:
                    break
        posts = self.decorate(sorted(rows, key=lambda r: r["at"]), cache, allrows)
        return dict(posts=posts, queue=out_queue, at=time.time())

    # ------------------------------------------------------------------ write
    def _row(self, b, clips_cache):
        need(isinstance(b, dict), "post must be an object")
        need(isinstance(b.get("item"), str) and ITEM_RE.match(b["item"]), "item: project id")
        need(isinstance(b.get("clip"), str) and 0 < len(b["clip"]) <= 120, "clip: id")
        need(isinstance(b.get("at"), str) and AT_RE.match(b["at"]), "at: YYYY-MM-DDTHH:MM")
        pl = b.get("platform") or "xiaohongshu"
        need(isinstance(pl, str) and PLATFORM_RE.match(pl), "platform: id")
        cap = b.get("caption")
        need(cap is None or (isinstance(cap, str) and len(cap) <= MAX_CAPTION), f"caption: up to {MAX_CAPTION} chars")
        if b["item"] not in clips_cache:
            clips_cache[b["item"]] = {c["id"]: c for c in self.outputs.clips(b["item"])["clips"]}
        clip = clips_cache[b["item"]].get(b["clip"])
        need(clip is not None, "no such clip")
        row = dict(id=hashlib.sha1(f"{b['item']}{b['clip']}{pl}{b['at']}{time.time()}{os.urandom(4).hex()}".encode()).hexdigest()[:12],
                   item=b["item"], clip=b["clip"], title=clip["title"], cover=clip.get("cover"), platform=pl,
                   at=b["at"], state="planned")
        if cap is not None:
            row["caption"] = cap
        if b.get("video_path") is not None:
            row["video_path"] = video_path(b["video_path"], clip)
        if b.get("platform_title") is not None:
            row["platform_title"] = post_title(b["platform_title"], "platform_title")
        if b.get("account") is not None:
            need(isinstance(b["account"], str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", b["account"]), "account: session label")
            row["account"] = b["account"]
        return row

    def add(self, b):
        row = self._row(b, {})
        with self._lock:
            rows = self._rows()
            rows.append(row)
            write_json(self.path, rows)
        self._pub()
        return row

    def add_many(self, posts):
        """scheduleMany: every row or none (one validation pass first) -> {posts, ids} for a single undo."""
        need(isinstance(posts, list) and 0 < len(posts) <= MAX_MANY, f"posts: 1-{MAX_MANY} rows")
        cache = {}
        new = [self._row(p, cache) for p in posts]
        with self._lock:
            rows = self._rows()
            rows += new
            write_json(self.path, rows)
        self._pub()
        return dict(ok=True, posts=new, ids=[r["id"] for r in new])

    def schedule_clips(self, b):
        """All projects' bulk Schedule: each clip on the next free day (one a day, from the day after ``today``, a day
        that already has a post is skipped) at ``hour``, on its ``platforms``; a clip that already has a post is left
        as it is. Every row of the request or none, one write, one ``calendar`` event (``quiet``: none - the desk
        sends hundreds of clips in a few requests and announces the last one) -> {ids, clips, skipped, first, last}."""
        need(isinstance(b, dict), "body must be an object")
        clips = b.get("clips")
        need(isinstance(clips, list) and 0 < len(clips) <= MAX_CLIPS, f"clips: 1-{MAX_CLIPS}")
        need(isinstance(b.get("today"), str) and DAY_RE.match(b["today"]), "today: YYYY-MM-DD")
        hour = b.get("hour") or "19:00"
        need(isinstance(hour, str) and HM_RE.match(hour), "hour: HH:MM")
        for c in clips:
            need(isinstance(c, dict) and isinstance(c.get("platforms"), list) and 0 < len(c["platforms"]) <= 12,
                 "clips[]: {item, clip, platforms}")
        cache = {}
        for item in dict.fromkeys(c.get("item") for c in clips):     # read the projects before taking the lock
            need(isinstance(item, str) and ITEM_RE.match(item), "item: project id")
            cache[item] = {x["id"]: x for x in self.outputs.clips(item)["clips"]}
        with self._lock:
            rows = self._rows()
            have = {(r["item"], r["clip"]) for r in rows}
            used = {r["at"][:10] for r in rows}
            day = _day(b["today"])
            new, done, skipped = [], [], 0
            for c in clips:
                if (c.get("item"), c.get("clip")) in have:
                    skipped += 1
                    continue
                have.add((c.get("item"), c.get("clip")))
                for _ in range(SLOT_DAYS):
                    day += dt.timedelta(days=1)
                    if _iso(day) not in used:
                        break
                need(_iso(day) not in used, "no free day in the next ten years")
                used.add(_iso(day))
                at = f"{_iso(day)}T{hour}"
                new += [self._row(dict(item=c.get("item"), clip=c.get("clip"), platform=pf, at=at), cache)
                        for pf in dict.fromkeys(c["platforms"])]
                done.append(at)
            if new:
                write_json(self.path, rows + new)
        if new and not b.get("quiet"):
            self._pub()
        return dict(ok=True, ids=[r["id"] for r in new], clips=len(done), skipped=skipped,
                    first=done[0] if done else None, last=done[-1] if done else None)

    def remove_many(self, ids):
        """Unschedule (back to the queue). Only calendar rows go; the clips' files are never touched. Returns the
        removed rows so the desk's undo can put them back as they were (``restore``)."""
        need(isinstance(ids, list) and 0 < len(ids) <= MAX_IDS and all(isinstance(i, str) and ITEM_RE.match(i) for i in ids),
             "ids: post ids")
        ids = set(ids)
        with self._lock:
            rows = self._rows()
            gone = [r for r in rows if r["id"] in ids]
            write_json(self.path, [r for r in rows if r["id"] not in ids])
        self._pub()
        return dict(ok=True, removed=gone)

    def restore(self, posts):
        """Undo of remove_many: the same rows back (same ids, captions, states)."""
        need(isinstance(posts, list) and 0 < len(posts) <= MAX_IDS, f"posts: 1-{MAX_IDS} rows")
        keep = ("id", "item", "clip", "title", "cover", "platform", "at", "state", "caption", "enabled", "stats",
                "platform_title", "url", "posted_at", "via", "account", "api_result", "video_path")
        clean = []
        for p in posts:
            need(isinstance(p, dict) and isinstance(p.get("id"), str) and ITEM_RE.match(p["id"]), "post id")
            need(isinstance(p.get("item"), str) and ITEM_RE.match(p["item"]), "item: project id")
            need(isinstance(p.get("at"), str) and AT_RE.match(p["at"]), "at: YYYY-MM-DDTHH:MM")
            need(isinstance(p.get("platform"), str) and PLATFORM_RE.match(p["platform"]), "platform: id")
            need(p.get("state", "planned") in STATES, "state")
            need(p.get("account") is None or (isinstance(p["account"], str) and
                 re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", p["account"])), "account: session label")
            if "api_result" in p:
                need(p.get("state") == api_state(api_result(p["api_result"])), "state must match the platform response")
            row = {k: p[k] for k in keep if k in p}
            if not p.get("caption_custom", True):
                row.pop("caption", None)        # a decorated row: the clip's own copy is not her edit
            clean.append(row)
        with self._lock:
            rows = self._rows()
            have = {r["id"] for r in rows}
            rows += [r for r in clean if r["id"] not in have]
            write_json(self.path, rows)
        self._pub()
        return dict(ok=True, ids=[r["id"] for r in clean])

    def update(self, pid, b):
        need(isinstance(b, dict), "body must be an object")
        with self._lock:
            rows = self._rows()
            row = next((r for r in rows if r["id"] == pid), None)
            if row is None:
                raise KeyError(f"no post {pid}")
            if "expected_token" in b:
                need(isinstance(b["expected_token"], str) and b["expected_token"] == update_token(row),
                     "This post changed while publishing. Its current settings were preserved.")
            before = dict(row)
            if b.get("remove"):
                rows = [r for r in rows if r["id"] != pid]
            else:
                if row.get("state") in DELIVERED or row.get("api_result"):
                    if row.get("api_result") or row.get("state") != "posted":
                        need("state" not in b or b["state"] == row.get("state") or "api_result" in b or
                             (b["state"] == "posted" and b.get("via") == "manual"),
                             "An uploaded video requires a platform response or manual publication confirmation.")
                    for field in ("at", "account", "video_path", "platform", "caption", "platform_title", "title", "enabled"):
                        need(field not in b or b[field] == row.get(field),
                             "This video is already uploaded. Change its schedule or details on the platform.")
                if "api_result" in b:
                    need(not (row.get("state") == "posted" and row.get("via") == "manual"),
                         "Manual publication confirmation takes precedence over an old API response.")
                    result = api_result(b["api_result"])
                    need(b.get("state") == api_state(result), "state must match the platform response")
                    previous = row.get("api_result") or {}
                    if previous.get("checkedAt"):
                        # Compare inside the write lock: an older upload receipt or
                        # delayed status check must not replace newer platform evidence.
                        need(result.get("checkedAt"), "A newer platform response is already saved.")
                        old_time = dt.datetime.fromisoformat(previous["checkedAt"].replace("Z", "+00:00"))
                        new_time = dt.datetime.fromisoformat(result["checkedAt"].replace("Z", "+00:00"))
                        need(new_time > old_time or (new_time == old_time and result == previous),
                             "A newer platform response is already saved.")
                    row["api_result"] = result
                if "account" in b:
                    need(row.get("state") != "posted" or b["account"] == row.get("account"), "a published post cannot change its account")
                    account = b["account"]
                    need(account is None or (isinstance(account, str) and
                         re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", account)), "account: session label")
                    if account is None:
                        row.pop("account", None)
                    else:
                        row["account"] = account
                    if row.get("state") == "filled" and before.get("account") != account:
                        row["state"] = "planned"
                if "video_path" in b:
                    need(row.get("state") != "posted", "a published post cannot change its video")
                    chosen = b["video_path"]
                    if chosen is None:
                        row.pop("video_path", None)
                    else:
                        clip = self._clips({}, row["item"]).get(row["clip"]) or {}
                        row["video_path"] = video_path(chosen, clip)
                    if row.get("state") == "filled":
                        row["state"] = "planned"
                if b.get("at") is not None:
                    need(isinstance(b["at"], str) and AT_RE.match(b["at"]), "at: YYYY-MM-DDTHH:MM")
                    row["at"] = b["at"]
                if b.get("state") is not None:
                    need(b["state"] in STATES, "state: planned | ready | filled | uploaded | scheduled | posted")
                    need(b["state"] not in ("uploaded", "scheduled") or row.get("api_result"), "state needs a platform response")
                    if b["state"] == "posted" and row.get("state") != "posted":
                        row["posted_at"] = dt.datetime.now().isoformat(timespec="seconds")
                    elif b["state"] != "posted":
                        for k in ("posted_at", "url", "via"):
                            row.pop(k, None)
                    row["state"] = b["state"]
                    if "api_result" not in b and row.get("api_result") and b.get("via") == "manual":
                        row.pop("api_result", None)
                    if b["state"] == "scheduled" and row.get("api_result", {}).get("publishAt"):
                        row["at"] = dt.datetime.fromisoformat(row["api_result"]["publishAt"].replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%dT%H:%M")
                if "url" in b:
                    u = b["url"]
                    need(u is None or (isinstance(u, str) and URL_RE.match(u)), "url: https://...")
                    if u is None:
                        row.pop("url", None)
                    else:
                        row["url"] = u
                if b.get("via") is not None:
                    need(b["via"] in ("assisted", "api", "manual"), "via: assisted | api | manual")
                    row["via"] = b["via"]
                if "api_result" in b:
                    row["url"] = row["api_result"]["url"]
                    row["via"] = "api"
                for key in ("title", "platform_title"):
                    if key not in b:
                        continue
                    tt = post_title(b[key], key)
                    if key == "title":
                        # the card's title is the clip's title (one title per clip): renaming it renames the clip,
                        # so the editor header and every card of the clip follow; None = back to the AI's title
                        try:
                            got = self.outputs.set_title(row["item"], row["clip"], tt)
                            row["title"] = got.get("title") or row["clip"]
                        except (KeyError, OSError, ValueError):     # the project moved: the card keeps its own
                            row["title"] = tt.strip() if tt is not None else row["clip"]
                    elif tt is not None:
                        row[key] = tt.strip()
                    else:
                        row.pop("platform_title", None)     # back to the card's title
                if "caption" in b:
                    cap = b["caption"]
                    need(cap is None or (isinstance(cap, str) and len(cap) <= MAX_CAPTION), f"caption: up to {MAX_CAPTION} chars")
                    if cap is None:
                        row.pop("caption", None)          # back to the clip's own copy
                    else:
                        row["caption"] = cap
                if b.get("platform") is not None:
                    need(isinstance(b["platform"], str) and PLATFORM_RE.match(b["platform"]), "platform: id")
                    if b["platform"].split(":")[0] != row["platform"].split(":")[0] and "account" not in b:
                        row.pop("account", None)
                    row["platform"] = b["platform"]
                if b.get("enabled") is not None:
                    need(isinstance(b["enabled"], bool), "enabled: true | false")
                    if b["enabled"]:
                        row.pop("enabled", None)
                    else:
                        row["enabled"] = False
                if b.get("stats") is not None:
                    s = b["stats"]
                    need(isinstance(s, dict) and all(k in ("views", "likes") and isinstance(v, int) and 0 <= v < 10 ** 12
                                                     for k, v in s.items()), "stats: {views?, likes?} counts")
                    row["stats"] = {**(row.get("stats") or {}), **s}
            write_json(self.path, rows)
        self._pub()
        return dict(ok=True, post=row, before=before)

    def confirm_week(self, start):
        """确认本周排期: every planned post of the week (switched on) becomes ready."""
        need(isinstance(start, str) and DAY_RE.match(start), "start: YYYY-MM-DD")
        end = _iso(_day(start) + dt.timedelta(days=7))
        n = 0
        with self._lock:
            rows = self._rows()
            for r in rows:
                if start <= r["at"][:10] < end and r["state"] == "planned" and r.get("enabled", True) is not False:
                    r["state"] = "ready"
                    n += 1
            write_json(self.path, rows)
        self._pub()
        return dict(ok=True, ready=n)

    # ------------------------------------------------------------------ fill / plan
    def _week_args(self, b):
        need(isinstance(b, dict), "body must be an object")
        start = b.get("start")
        need(isinstance(start, str) and DAY_RE.match(start), "start: YYYY-MM-DD (the Monday of the week)")
        today = b.get("today") or _iso(dt.date.today())
        need(isinstance(today, str) and DAY_RE.match(today), "today: YYYY-MM-DD")
        pfs = b.get("platforms") or []
        need(isinstance(pfs, list) and len(pfs) <= 12 and all(isinstance(p, str) and PLATFORM_RE.match(p) for p in pfs),
             "platforms: [platform id]")
        times = b.get("times") or {}
        need(isinstance(times, dict) and all(isinstance(v, str) and HM_RE.match(v) for v in times.values()),
             "times: {platform: HH:MM}")
        clips = b.get("clips")
        need(clips is None or (isinstance(clips, list) and len(clips) <= MAX_MANY and all(
            isinstance(c, dict) and isinstance(c.get("item"), str) and isinstance(c.get("clip"), str) for c in clips)),
            "clips: [{item, clip}]")
        return start, today, pfs, times, clips

    def _source(self, clips):
        """The clips to place, in order: her selection, else the queue (oldest project first, as listed)."""
        q = self.list()["queue"]
        if clips:
            byk = {(c["item"], c["clip"]): c for c in q}
            return [byk.get((c["item"], c["clip"])) or dict(item=c["item"], clip=c["clip"], title=c["clip"], cover=None)
                    for c in clips]
        return q

    def fill_week(self, b):
        """一键排满本周: each free day of the week (today on) gets the next clip, on every platform at that
        platform's default time. Written in one go -> {posts, ids} (one undo)."""
        start, today, pfs, times, clips = self._week_args(b)
        need(pfs, "platforms: connect a platform first")
        per_day = int(b.get("per_day") or 1)
        need(1 <= per_day <= 4, "per_day: 1-4")
        rows = [r for r in self._rows() if r.get("enabled", True) is not False]
        taken = {r["at"][:10] for r in rows}
        src = self._source(clips)
        d0 = max(_day(start), _day(today))
        new = []
        k = 0
        for i in range(7):
            day = _day(start) + dt.timedelta(days=i)
            if day < d0 or _iso(day) in taken:
                continue
            for j in range(per_day):
                if k >= len(src):
                    break
                c = src[k]
                k += 1
                for pf in pfs:
                    at = f"{_iso(day)}T{times.get(pf) or '19:00'}"
                    new.append(dict(item=c["item"], clip=c["clip"], platform=pf, at=_plus_hours(at, 2 * j) if j else at))
        if not new:
            return dict(ok=True, posts=[], ids=[], reason="no_clips" if not src else "no_free_days")
        return self.add_many(new)

    def plan(self, b):
        """「一句话排期」 preview: text -> proposed rows (never written). Apply = add_many(drafts).

        ``platform_defaults`` (the week plan, weekplan.py): every connected platform, and what the words leave
        open comes from each platform's default rule (schedule_text.DEFAULT_RULES: its days, and its time when the
        account has no usual time); the text may then be empty."""
        need(isinstance(b, dict), "body must be an object")
        defaults = b.get("platform_defaults") is True
        text = b.get("text") if b.get("text") is not None or not defaults else ""
        need(isinstance(text, str) and len(text.strip()) <= 300 and (defaults or text.strip()), "text: 1-300 chars")
        start, today, connected, times, clips = self._week_args(b)
        rule = schedule_text.parse(text)
        base = dict(text=text.strip(), rule=rule, drafts=[], adjustments=[], start=start)
        if not rule["understood"] and not (defaults and not text.strip()):
            return dict(base, ok=False, reason="not_understood")
        pfs = rule["platforms"] or (connected if defaults else connected[:1]) or ["xiaohongshu"]
        pf_rule = {pf: schedule_text.default_rule(pf) for pf in pfs} if defaults else {}
        pf_days = {pf: r["days"] for pf, r in pf_rule.items()} if rule["days"] is None else {}
        days = rule["days"] if rule["days"] is not None else (
            sorted(set().union(*pf_days.values())) if pf_days else list(range(7)))
        wk = _day(start) + dt.timedelta(days=7 if rule["next_week"] else 0)
        d0 = max(wk, _day(today) + dt.timedelta(days=0 if rule["next_week"] else 1))
        if not rule["next_week"] and not any(wk + dt.timedelta(days=i) >= d0 and i in days for i in range(7)):
            wk = wk + dt.timedelta(days=7)        # nothing left this week: the plan is for next week
        src = self._source(clips)
        if not src:
            return dict(base, ok=False, reason="no_clips", start=_iso(wk))
        busy = {(r["platform"].split(":")[0], r["at"]) for r in self._rows() if r.get("enabled", True) is not False}
        drafts, adj = [], []
        k = 0
        for i in range(7):
            day = wk + dt.timedelta(days=i)
            if i not in days or day < d0:
                continue
            for j in range(rule["per_day"]):
                if k >= len(src):
                    break
                c = src[k]
                k += 1
                for pf in pfs:
                    if pf_days and i not in pf_days[pf]:
                        continue
                    at = f"{_iso(day)}T{rule['time'] or times.get(pf) or (pf_rule.get(pf) or {}).get('time') or '19:00'}"
                    if j:
                        at = _plus_hours(at, 2 * j)
                    first = at
                    while (pf, at) in busy and at[:10] == first[:10] and at[11:13] < "23":
                        at = _plus_hours(at, 1)
                    if at != first:
                        adj.append(dict(kind="moved", platform=pf, frm=first, to=at))
                    busy.add((pf, at))
                    drafts.append(dict(item=c["item"], clip=c["clip"], title=c.get("title"), cover=c.get("cover"),
                                       project=c.get("project"), platform=pf, at=at))
        used = {(d["item"], d["clip"]) for d in drafts}
        out = dict(base, ok=bool(drafts), reason=None if drafts else "no_days", drafts=drafts, adjustments=adj,
                   start=_iso(wk), platforms=pfs, time=rule["time"], days=days, per_day=rule["per_day"],
                   clips=len(used), from_selection=bool(clips))
        if defaults:                                # what each platform ended up with, for the preview's words
            out["rules"] = [dict(platform=pf, days=pf_days.get(pf, days),
                                 time=rule["time"] or times.get(pf) or pf_rule[pf]["time"]) for pf in pfs]
            out["left"] = len([c for c in src if (c["item"], c["clip"]) not in used])
        return out

    # ------------------------------------------------------------------ 「为 X 缩短」
    def shorten(self, b):
        """A post text that fits ``platform``'s limit. Real engine: the model routed for post copy (task "copy",
        with its fallbacks); without one (or when it fails / still does not fit): rules - drop whole sentences from
        the end, keep the hashtags that fit, cut with … only as the last resort. Nothing is saved here."""
        need(isinstance(b, dict), "body must be an object")
        text = b.get("text")
        need(isinstance(text, str) and 0 < len(text) <= MAX_CAPTION, "text: the caption")
        pf = b.get("platform")
        need(isinstance(pf, str) and PLATFORM_RE.match(pf), "platform: id")
        n, lim = text_limit(pf, text)
        lim = int(b.get("max") or lim or 0)
        need(lim > 0, "this platform has no text limit")
        if n <= lim:
            return dict(text=text, provider="none", length=n, limit=lim)
        if self.mode == "real":
            try:
                from vstudio import llm
                system = ("You shorten social media post captions. Keep the language, voice and the most important "
                          "hashtags; never add facts. Reply as JSON {\"text\": \"...\"}.")
                unit = "weighted characters (CJK and emoji count 2, a URL 23)" if pf.split(":")[0] == "x" else "characters"
                r = llm.complete("copy", system, f"Platform: {pf}. Limit: {lim} {unit}. Make it fit with a little room "
                                 f"to spare.\n\nCaption:\n{text}", schema={"type": "object", "properties": {
                                     "text": {"type": "string"}}, "required": ["text"]}, max_tokens=2000, timeout=120,
                                 cli_timeout=90)
                out = (r.get("json") or {}).get("text") if isinstance(r, dict) else None
                if isinstance(out, str) and out.strip() and text_limit(pf, out)[0] <= lim:
                    return dict(text=out.strip(), provider=r.get("provider") or "ai", length=text_limit(pf, out)[0], limit=lim)
            except Exception:  # noqa: BLE001  (no model / failed: the rules below still make it fit)
                pass
        out = shorten_rules(pf, text, lim)
        return dict(text=out, provider="rules", length=text_limit(pf, out)[0], limit=lim)

    def _pub(self):
        if self.bus:
            self.bus.publish("calendar")
