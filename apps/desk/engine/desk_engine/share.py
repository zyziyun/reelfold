"""Share for review (the desk side of ``vstudio.project.share``): the share dialog's options (clips, versions,
privacy warnings from mask metadata), building the static review folder off the request thread, and importing a
reviewer's feedback into Inbox items (approve -> mark ready; change -> the comment pinned in the clip's chat).

Routes (app.py):
  GET  /api/share/<item>             {item, title, clips [{id, title, cover, versions [label]}], privacy, out_root}
  POST /api/share/<item>             {clips?[], quality?, footer?, title?, expiry_note?, owner_name?, reply_to?,
                                      zip?, ack?} -> {job}; events ``share`` {job, state, done, total}
  GET  /api/share-jobs/<job>         {state running|done|failed, done, total, result?, error?}
  POST /api/feedback/import          {text} -> {share, title, project, items, duplicates, unknown}

The engine library does the work in-process (the desk puts lib/ on PYTHONPATH in both modes); its review store
lives in the project (``state/review``) or work folder (``.vstudio/review``). The desk keeps only the list of
folders that have feedback (``<DESK_DATA_DIR>/feedback_owners.json``) so the Inbox can find them.
"""
import os
import re
import threading
import time
import uuid

from .common import need, read_json, write_json
from .outputs import EngineMessage, list_clips

JOB_RE = re.compile(r"^[0-9a-f]{12}$")
QUALITIES = ("small", "standard", "high")


def _sh():
    from vstudio.project import share as SH
    return SH


def _engine_msg(e):
    info = getattr(e, "info", None) or {}
    return EngineMessage(dict(code=info.get("code") or "share-error", params=info.get("params") or {},
                              message=info.get("message") or str(e), message_zh=info.get("message_zh")))


def _label(f):
    plat = (f.get("platform") or "").split(":")[0]
    names = {"xiaohongshu": "Xiaohongshu", "douyin": "Douyin", "tiktok": "TikTok", "youtube": "YouTube",
             "youtube-shorts": "Shorts", "bilibili": "Bilibili", "instagram": "Instagram"}
    asp = f.get("aspect") if f.get("aspect") and f.get("aspect") != "原尺寸" else None
    return " · ".join(x for x in (asp, names.get(plat) or (plat.title() if plat and plat != "None" else None)) if x) or "Video"


def _caption(post):
    if not post:
        return None
    tags = " ".join(f"#{t}" for t in post.get("tags") or [] if t)
    txt = "\n\n".join(x.strip() for x in (post.get("title") or "", post.get("body") or "", tags) if x and x.strip())
    return txt or None


def _stamp(path):
    stat = os.stat(path)
    return f"{stat.st_size}/{stat.st_mtime_ns}"


def _same_output(saved, current):
    # The importer uses native paths and the clip list can use forward slashes.
    return bool(saved) and os.path.normpath(saved) == os.path.normpath(current)


def _unchanged(record):
    try:
        return bool(record and _stamp(record["path"]) == record["stamp"])
    except OSError:
        return False


def _locate(trace, at):
    """Walk the saved render and review passes, never the current edit document."""
    if not trace or not _unchanged(trace):
        return None
    for layer in trace["layers"]:
        parts = [p for p in layer if p["offset"] <= at and ("end" not in p or at < p["end"])]
        if len(parts) != 1:  # no source, or two frames blended across a transition
            return None
        part = parts[0]
        if part.get("inserted") or part["rate"] <= 0:
            return None
        at = part["start"] + (at - part["offset"]) * part["rate"]
    return dict(file=trace["path"], at=round(at, 6))


def _layer(timeline):
    """Output -> editor input. Preserve overlaps for ambiguity detection."""
    rate = timeline["speed"]
    joins = {j["index"]: j["duration"] for j in timeline["joins"]}
    layer, offset = [], 0
    for i, (start, end) in enumerate(timeline["segments"]):
        layer.append(dict(offset=offset/rate, start=start, end=(offset+end-start)/rate, rate=rate))
        offset += end-start-joins.get(i, 0)
    return layer


def _point_option(ref, point):
    previews, sources = ref.get("previews", []), ref.get("sources", [])
    k, at = (point["version"], point["ms"]/1000) if point else (0, None)
    option = dict(version_label=str(k+1))
    if point:
        option["at"] = at
    if k < len(previews):
        preview = previews[k]
        option["version_label"] = preview["label"]
        if (at is None or at < preview["duration"]) and _unchanged(preview):
            option["file"] = preview["path"]
            if point and k < len(sources):
                option["before"] = _locate(sources[k], at)
    return option


class Share:
    def __init__(self, data_dir, history, outputs, inbox, bus=None, reviews=None):
        self.reviews = reviews
        self.history, self.outputs, self.inbox, self.bus = history, outputs, inbox, bus
        self.owners_path = os.path.join(data_dir, "feedback_owners.json")
        self.jobs = {}
        self._lock = threading.Lock()
        inbox.extra.append(self.inbox_items)
        inbox.handlers["feedback"] = self._answered
        inbox.undo_hooks.append(self._undone)

    # ---------------------------------------------------------- the dialog
    def _trace(self, e, c, file):
        path, layers = file["path"], []
        if c.get("edited"):  # freshly rendered output, including alternate aspects
            from vstudio.project import outrender
            oid = c.get("oid")
            if not oid:
                return None
            doc = self.outputs._read("show", e["dir"], oid)
            if doc.get("pickups"):
                return None
            need(any(r["key"] == file["v"] and _same_output(r["file"], path)
                    for r in outrender.fresh_finals(e["dir"], oid).values()), "Render changed during sharing")
            layers.append(_layer(doc["timeline"]))
            path = doc["output"]["file"]
        if self.reviews:
            with self.reviews.lock:
                for batch in self.reviews.data["batches"]:
                    for row in batch["rows"]:
                        versions = row["versions"]
                        for i, v in enumerate(versions):
                            editor = v.get("editor") or {}
                            if (editor.get("clip") != c["id"] or editor.get("item") != e["id"]
                                    or not _same_output(editor.get("file"), path)):
                                continue
                            while i > 0:
                                mapping = versions[i].get("mapping")
                                if not mapping:
                                    return None
                                layers.append([dict(p, end=mapping[j+1]["offset"]) if j+1 < len(mapping) else p
                                               for j, p in enumerate(mapping)])
                                parent = versions[i].get("parent", i-1)
                                if not 0 <= parent < i:
                                    return None
                                i = parent
                            original = versions[0]
                            if original.get("kind") == "photo" or not _unchanged(original):
                                return None
                            path = original["path"]
        # When there were no edits, the input to the preview is its direct source.
        return dict(path=path, stamp=_stamp(path), layers=layers)

    def _done_clips(self, e, want=None):
        """Never trust the UI's cached output list for a review export."""
        SH = _sh()
        clips = [c for c in list_clips(e) if c.get("files") and c.get("state") not in ("queued", "running", "failed")
                 and not c.get("extra") and (want is None or c["id"] in want)]
        need(want is None or {c["id"] for c in clips} == set(want), "Selected clips changed. Reopen sharing.")
        reason = "Cannot verify the latest edit. Check the project and try again."
        try:
            with self.outputs._list_lock(os.path.realpath(e["dir"])):
                tracked = e["kind"] != "batch"
                rows = self.outputs._read("list", e["dir"])["outputs"] if tracked and clips else []
                by_file = {os.path.realpath(r["file"]): r for r in rows}
                edited = {r["id"] for r in rows if r["steps"]}
                for c in clips:
                    files = [f["path"] for f in c["files"]]
                    records = [by_file[os.path.realpath(path)] for path in files] if tracked else []
                    edits = [os.path.join(r["edit_dir"], "edit.json") for r in records]
                    c["revision"] = SH.revision(files, edits)
                    for path, row in zip(edits, records):
                        need(c["revision"]["edits"][path][0] == row["steps"], reason)
                    if records:
                        c["oid"] = records[0]["id"]
                        need(not any(r["steps"] for r in records[1:]), "Share separately edited versions individually")
                index = ({path: row["id"] for path, row in by_file.items()}, edited)
                self.outputs._as_published(e, self.outputs._titled(e, clips), index=index)
                for c in clips:
                    if c.get("edited"):
                        finals = SH.revision([f["path"] for f in c["files"]], [])
                        c["revision"]["media"].update(finals["media"])
                return clips
        except SH.ShareError as ex:
            raise _engine_msg(ex) from ex
        except EngineMessage:
            raise
        except (OSError, KeyError, TypeError, ValueError, AttributeError) as ex:
            raise EngineMessage(dict(code="unverified-edit", message=reason, params={},
                                     message_zh="无法核实最新剪辑，请检查工程后重试。")) from ex

    def options(self, item_id):
        e = self.history.find(item_id)
        clips = self._done_clips(e)
        SH = _sh()
        scan = SH.privacy_scan(e["dir"], [dict(id=c["id"]) for c in clips])
        self.history.allow_media([c["cover"] for c in clips if c.get("cover")])
        return dict(item=item_id, title=e.get("name") or os.path.basename(e["dir"]), privacy=scan,
                    out_root=os.path.join(e["dir"], "review-links"),
                    clips=[dict(id=c["id"], title=c["title"], cover=c.get("cover"), duration=c.get("duration"),
                                versions=[_label(f) for f in c["files"]], caption=bool(c.get("post"))) for c in clips])

    def start(self, item_id, b):
        need(isinstance(b, dict), "body must be an object")
        e = self.history.find(item_id)
        want = b.get("clips")
        if want is not None:
            need(isinstance(want, list) and 0 < len(want) <= 500 and all(isinstance(x, str) for x in want),
                 "clips: a list of clip ids")
        clips = self._done_clips(e, want)
        need(clips, "nothing to share: no finished clips")
        need(not any(c.get("edited_stale") for c in clips), "Render the edited clips before sharing")
        q = b.get("quality") or "standard"
        need(q in QUALITIES, f"quality: {' | '.join(QUALITIES)}")
        for k in ("title", "expiry_note", "owner_name", "reply_to"):
            need(b.get(k) is None or (isinstance(b[k], str) and len(b[k]) <= 200), f"{k}: text up to 200 characters")
        need(b.get("footer") in (None, True, False) and b.get("zip") in (None, True, False), "footer / zip: booleans")
        scan = _sh().privacy_scan(e["dir"], [dict(id=c["id"]) for c in clips])
        need(not scan["needs_ack"] or b.get("ack") is True, "check the privacy warnings first (ack)")
        SH = _sh()
        sc = [dict(id=c["id"], title=c["title"], title_custom=c.get("title_custom"), caption=_caption(c.get("post")), cover=c.get("cover"),
                   versions=[dict(file=f["path"], platform=f.get("platform") if f.get("platform") and
                                  not str(f.get("platform")).startswith("None") else None, label=_label(f))
                             for f in c["files"]],
                   ref=dict(item=c["id"], revision=c["revision"], desk_item=item_id, desk_clip=c["id"], outputs=[])) for c in clips]
        for c, saved in zip(clips, sc):
            saved["ref"]["sources"] = [self._trace(e, c, f) for f in c["files"]]
        title = (b.get("title") or "").strip() or e.get("name") or os.path.basename(e["dir"])
        opts = dict(title=title, footer=b.get("footer", True) is not False, quality=q, lang="auto",
                    expiry_note=(b.get("expiry_note") or "").strip() or None, reply_to=(b.get("reply_to") or "").strip() or None,
                    owner_name=(b.get("owner_name") or "").strip() or None)
        try:
            # Separate receipts even for identical files: their source mappings may differ.
            sid = SH.share_id_of(sc, dict(receipt=uuid.uuid4().hex, title=title, footer=opts["footer"], quality=q, lang="auto",
                                          expiry=opts["expiry_note"], reply_to=opts["reply_to"], owner=opts["owner_name"]))
        except SH.ShareError as ex:
            raise _engine_msg(ex) from ex
        job = uuid.uuid4().hex[:12]
        st = dict(id=job, item=item_id, state="running", done=0, total=sum(len(c["versions"]) + 1 for c in sc),
                  started=time.time(), result=None, error=None)
        with self._lock:
            self.jobs[job] = st

        def work():
            try:
                def prog(p):
                    st.update(done=p["done"], total=p["total"])
                    self._emit(st)
                dest = SH.default_out(e["dir"], title, sid)

                def verify():
                    current = self._done_clips(e, [c["id"] for c in clips])
                    for old, new in zip(clips, current):
                        need(not new.get("edited_stale") and old["id"] == new["id"]
                             and old["revision"] == new["revision"]
                             and [f.get("v") for f in old["files"]] == [f.get("v") for f in new["files"]],
                             "The video changed during sharing. Make a new review.")
                    need(not os.path.exists(dest) and not os.path.exists(dest + ".zip"), "Review already exists")

                r = SH.build_page(sc, dest, title=title, footer=opts["footer"],
                                  quality=q, expiry_note=opts["expiry_note"], reply_to=opts["reply_to"],
                                  owner_name=opts["owner_name"], make_zip=b.get("zip", True) is not False,
                                  on_progress=prog, share_id=sid, before_publish=verify)
                SH.remember(e["dir"], r, sc)
                r["privacy"] = scan
                st.update(state="done", result=r, done=st["total"])
            except Exception as ex:  # noqa: BLE001
                info = getattr(ex, "info", None) or getattr(ex, "doc", None)
                st.update(state="failed", error=dict(info) if info else dict(code="share-error", message=str(ex),
                                                                            message_zh=str(ex), params={}))
            self._emit(st)
        threading.Thread(target=work, daemon=True).start()
        return dict(ok=True, job=job, total=st["total"])

    def job(self, job):
        need(JOB_RE.match(job or ""), "bad job id")
        st = self.jobs.get(job)
        need(st is not None, f"no share job {job}")
        return {k: v for k, v in st.items()}

    def _emit(self, st):
        if self.bus:
            self.bus.publish("share", job=st["id"], state=st["state"], done=st["done"], total=st["total"])

    # ---------------------------------------------------------- feedback
    def _owners(self):
        v = read_json(self.owners_path, [])
        return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []

    def import_feedback(self, b):
        need(isinstance(b, dict) and isinstance(b.get("text"), str) and 0 < len(b["text"]) <= 200_000,
             "text: the feedback code or file contents")
        SH = _sh()
        try:
            r = SH.import_feedback(b["text"], pin=False)
        except SH.ShareError as ex:
            raise _engine_msg(ex) from ex
        owners = self._owners()
        if r["owner"] not in owners:
            write_json(self.owners_path, owners + [r["owner"]])
        entry = self._entry_of(r["owner"])
        for it in r["items"]:
            if it["decision"] != "change":
                continue
            ref = it.get("ref") or {}
            pid = ref.get("desk_item") or (entry or {}).get("id")
            if not pid:
                continue
            try:
                self.outputs.chat_add(pid, ref.get("desk_clip") or it["clip"], dict(
                    role="user", status="note",
                    text=f"{it['reviewer'] or 'Reviewer'}: {it['comment']}" if it["comment"] else it["reviewer"] or "Reviewer"))
            except Exception:  # noqa: BLE001  (the inbox item still carries the comment)
                pass
        if self.bus:
            self.bus.publish("inbox")
        return dict(ok=True, share=r["share"], title=r["title"], reviewer=r["reviewer"],
                    project=(entry or {}).get("id"), items=len(r["items"]), duplicates=r["duplicates"],
                    unknown=r["unknown"])

    def _entry_of(self, owner):
        real = os.path.realpath(owner)
        for e in self.history.list()["items"]:
            if os.path.realpath(e["dir"]) == real:
                return e
        return None

    def inbox_items(self):
        SH = _sh()
        out = []
        for owner in self._owners():
            if not os.path.isdir(owner):
                continue
            items = SH.feedback_items(owner)
            if not items:
                continue
            e = self._entry_of(owner) or {}
            proj = dict(id=e.get("id"), name=e.get("name") or os.path.basename(owner), kind=e.get("kind"),
                        thumb=e.get("thumb"), type=e.get("type"))
            covers = {}
            if e.get("id"):
                try:
                    covers = {c["id"]: c.get("cover") for c in list_clips(e)}
                except Exception:  # noqa: BLE001
                    covers = {}
            for it in items:
                ref = it.get("ref") or {}
                cid = ref.get("desk_clip") or it["clip"]
                appr = it["decision"] == "approve"
                point = it.get("point")
                points = point if isinstance(point, list) else [point]
                stale = not SH.is_current(ref)
                options = [dict(id=it["clip"] if i == 0 else f"{it['clip']}:{i}",
                                clip_id=cid if e.get("id") else None, clip_title=it.get("title"),
                                text=it.get("comment") or it.get("title") or cid, quote=None, cover=covers.get(cid),
                                kind="feedback", checked=True, review_stale=stale, **_point_option(ref, p))
                           for i, p in enumerate(points)]
                out.append(dict(
                    key=it["id"], kind="feedback-approve" if appr else "feedback-change", group="review" if appr else "choose",
                    project=proj, code="inbox.feedbackApproved" if appr else "inbox.feedbackChange",
                    params=dict(who=it.get("reviewer") or "", clip=it.get("title") or cid), text=it.get("comment") or None,
                    options=options,
                    minutes=1 if appr else 3, source="feedback", feedback=dict(owner=owner, id=it["id"]),
                    at=_ts(it.get("imported"))))
        self.history.allow_media([p for i in out for o in i["options"]
                                  for p in (o.get("cover"), o.get("file"), (o.get("before") or {}).get("file")) if p])
        return out

    def _answered(self, item, answer):
        f = item.get("feedback") or {}
        _sh().resolve(f["owner"], f["id"])

    def _undone(self, keys):
        SH = _sh()
        for owner in self._owners():
            if not os.path.isdir(owner):
                continue
            for it in SH.feedback_items(owner, status="all"):
                if it["id"] in keys and it.get("status") == "done":
                    SH.reopen(owner, it["id"])


def _ts(iso):
    try:
        return time.mktime(time.strptime(iso, "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return None
