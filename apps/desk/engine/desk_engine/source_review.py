"""Durable batches of independent source edits. A single worker owns all renders."""
import copy
import os
import shutil
import threading
import subprocess
import time
import uuid
from pathlib import Path

from . import source_edits as edits, source_advice
from .source_intent import WHOLE, frame_cut, frame_repair, matching_accent, cut_ranges
from .source_timeline import EditConflict, IMAGE_TYPES, image, number
from .source_photos import inspect_photo
from .common import BadRequest, need, read_json, write_json, sha1_json


def uid():
    return uuid.uuid4().hex[:12]


def needs_scan(row):
    source = current(row)
    scan = source.get("scan")
    # Retry legacy MOV failures once, through the normal screen queue. Leave
    # successful scans and any previously offered edits untouched.
    return row["state"] == "open" and (not scan or (
        scan.get("state") == "failed" and not scan.get("audioChecked") and not scan.get("hints")
        and source["path"].lower().endswith(".mov")))


def current(row):
    return row["versions"][row.get("selected", -1)]


def describe(note, duration, source=None):
    scope = note.get("scope")
    # Text-only, no inference, scene scan or media work while watching.
    try:
        if not scope and WHOLE.search(note["text"]) and edits.bounds(note, duration) == (0, duration):
            note["scope"] = "clip"
        proposal = frame_repair(note, source)
        if not proposal:
            proposal = frame_cut(note, source) or edits.suggest(note, duration) or matching_accent(note, source or {})
        if proposal:
            note["proposal"] = edits.decision(proposal, duration)
            if not scope and proposal["op"] in ("denoise", "separate") and proposal.get("start") == 0 and proposal.get("end") == duration:
                note["scope"] = "clip"
    except (ValueError, OverflowError):
        note["review"] = True


def expand_cuts(notes, note, duration):
    if note["op"] != "ai" or note.get("voice") or note.get("scope") == "clip":
        return
    try:
        spans = cut_ranges(note["text"], duration)
    except BadRequest:
        note["review"] = True
        return
    if not spans or len(notes)+len(spans)-1 > 40:
        return
    index = notes.index(note)
    cuts = [dict(id=uid(), at=a, text=note["text"], op="cut", start=a, end=b) for a, b in spans]
    if note.get("audio"):
        cuts[0]["audio"] = note["audio"]
    notes[index:index+1] = cuts


def waiting_for_voice(row):
    return any(n.get("voice") for n in row["notes"])


def voice_failed(note):
    return note.get("voice") in ("failed", "silence")


class Reviews:
    def __init__(self, data_dir, history, dictate=None, bus=None):
        self.bus = bus
        self.path = Path(data_dir) / "source-review" / "batches.json"
        self.history = history
        self.lock = threading.RLock()
        self.data = read_json(self.path, {"batches": [], "revision": 0})
        self.active = False
        self.exporting = False
        self.dictate = dictate
        self.transcribing = False
        self.screening = False
        self.priority = None
        self.screen_batch = None
        self.imports_in_progress = {}
        # Resume already-submitted local work once. Never repeat a model request after a crash.
        for batch in self.data["batches"]:
            for row in batch["rows"]:
                for note in row["notes"]:
                    if note.get("voice") in ("queued", "running"):
                        note["voice"] = "queued"
                        self.transcribing = True
                for version in row["versions"]:
                    if version.get("scan", {}).get("state") == "checking":
                        self._interrupt_scan(version)
                if row["state"] not in ("queued", "running"):
                    continue
                if row["state"] == "queued" and waiting_for_voice(row):
                    continue
                if row.get("resumed") or (row["state"] == "running" and any(
                        n["op"] == "ai" and n.get("choice") not in ("accept", "both") for n in row["notes"])):
                    row.update(state="failed", error="interrupted")
                else:
                    row.update(state="queued", resumed=True)
                    self.active = True
        with self.lock:
            if self.active:
                threading.Thread(target=self.worker, daemon=True).start()
            if self.transcribing:
                threading.Thread(target=self._transcribe, daemon=True).start()

    @staticmethod
    def _interrupt_scan(version):
        # A visible suggestion might already be in an unfinished adjustment draft.
        # Preserve its identity, and never resurrect a dismissed/accepted suggestion.
        scan = version["scan"]
        scan.pop("progress", None)
        if scan.get("hints") or scan.get("consumed"):
            scan.update(state="ready", vision=any(h["reason"] in ("edge", "edgeAll", "blocked", "focus", "pattern") for h in scan["hints"]))
            scan.pop("consumed", None)
        else:
            version.pop("scan")

    def _next_scan(self):
        batch = next((b for b in self.data["batches"] if b["id"] == self.screen_batch), None)
        if batch:
            for row in sorted(batch["rows"], key=lambda r: (r["id"] != self.priority, not current(r).get("poster"))):
                if needs_scan(row):
                    return row
        return None

    def _screen_loop(self):
        from .source_screen import screen
        while True:
            with self.lock:
                row = self._next_scan()
                if not row:
                    self.screening = False
                    return
                source = current(row)
                scan = source["scan"] = dict(state="checking", hints=[], audioChecked=True)
                batch = self.screen_batch
                peers = next(b["rows"] for b in self.data["batches"] if b["id"] == batch)
                pictures = [r["versions"][0] for r in peers if r["state"] != "rejected"
                            and r["versions"][0].get("kind") == "photo"]
                self.data["revision"] += 1

            def stopped():
                with self.lock:
                    focused = next((r for r in self.data["batches"] if r["id"] == batch), None)
                    urgent = focused and self.priority != row["id"] and any(
                        r["id"] == self.priority and needs_scan(r)
                        for r in focused["rows"])
                    return (urgent or batch != self.screen_batch or row["state"] != "open"
                            or current(row) is not source or source.get("scan") is not scan)

            def publish(items):
                with self.lock:
                    if not stopped():
                        if request.get("checkingModel"):
                            scan["progress"] = dict(model=request["checkingModel"], sampled=request["sampled"],
                                                    total=request["total"])
                        scan.update(hints=[item for item in items if item["id"] not in scan.get("consumed", [])])
                        self.data["revision"] += 1

            try:
                request = dict(source, turns=row.get("turns", 0), pictures=pictures)
                hints, vision = screen(request, stopped, publish)
                state = "ready"
            except Exception:
                # A failed preflight must not prevent manual review or stop the next clip.
                hints, vision, state = [], False, "failed"
            with self.lock:
                if stopped():
                    if source.get("scan") is scan:
                        self._interrupt_scan(source)
                        self.data["revision"] += 1
                    continue
                if state == "ready" and source.get("pendingInset"):
                    pending = source.pop("pendingInset")
                    if any(current(r)["path"] == pending["edit"]["clip"]["path"] and r["state"] != "rejected" for r in peers):
                        hints.append(pending)
                        scan["paired"] = True
                if state == "ready" and request.get("pair") and not any(h["edit"]["op"] == "reject" for h in hints):
                    at, photo = request["pair"]
                    peer = next((r for r in peers if r["versions"][0] is photo and r["state"] != "rejected"), None)
                    if peer:
                        from .source_pairs import hint
                        hints.append(hint("detail", at, op="photo", start=at, value=3,
                                          side=request.get("placement", "right"),
                                          photos=[dict(path=photo["path"])]))
                        if request.get("pairAI"):
                            hints[-1]["fromModel"] = True
                        other = photo.get("scan", {})
                        if (current(peer) is photo and peer["state"] == "open" and "pendingInset" not in photo
                                and not other.get("paired") and source["duration"] >= .1):
                            start = max(0, min(at - 1.5, source["duration"] - 3))
                            inset = hint("inset", 0, op="insert", start=0, side="right",
                                         clip=dict(path=source["path"], duration=source["duration"]),
                                         trimIn=start, trimOut=min(start+3, source["duration"]))
                            if request.get("pairAI"):
                                inset["fromModel"] = True
                            if other.get("state") == "ready":
                                other["hints"].append(inset)
                                other["paired"] = True
                            else:
                                photo["pendingInset"] = inset
                scan.pop("progress", None)
                consumed = set(scan.pop("consumed", []))
                if vision and request.get("checkedBy"):
                    scan["provider"] = request["checkedBy"]
                    scan["sampled"] = request.get("sampled", 1)
                    if request.get("checkedModel"):
                        scan["model"] = request["checkedModel"]
                elif request.get("localRequested"):
                    scan["localUnavailable"] = True
                if state == "ready" and request.get("analysis"):
                    scan["analysis"] = request["analysis"]
                scan.update(state=state, vision=vision, hints=[h for h in hints if h["id"] not in consumed])
                try:
                    if state == "ready" and not source.get("poster"):
                        source_advice.supplemental(scan, source["duration"])
                    if state == "ready" and request.get("lines"):
                        key = sha1_json([source["path"], source["stamp"], source.get("track"), request["lines"]])
                        write_json(str(self.path.parent / "transcripts" / (key+".json")), request["lines"])
                        scan["analysis"]["transcript"] = key
                    self.save()
                except OSError:
                    scan.update(state="failed")
                    self.screening = False
                    return

    def background(self):
        with self.lock:
            return int(self.active) + int(self.transcribing) + int(self.exporting)

    def save(self, notify=True):
        self.data["revision"] += 1
        write_json(str(self.path), self.data)
        if notify and self.bus:
            self.bus.publish("source-review", revision=self.data["revision"])

    def transcript(self, key):
        with self.lock:
            need(len(key) == 40 and all(c in "0123456789abcdef" for c in key) and any(
                v.get("scan", {}).get("analysis", {}).get("transcript") == key
                for b in self.data["batches"] for r in b["rows"] for v in r["versions"]), "Check the transcript")
            return read_json(self.path.parent / "transcripts" / (key+".json"), [])

    def _range_source(self, ref):
        need(isinstance(ref, dict), "Check the selected range")
        batch = next((b for b in self.data["batches"] if b["id"] == ref.get("batch")), None)
        row = batch and next((r for r in batch["rows"] if r["id"] == ref.get("row")), None)
        need(row and row["state"] != "rejected" and
             row.get("selected", len(row["versions"])-1) == ref.get("index"), "Review the selected clip again")
        v = current(row)
        need(not v.get("discarded") and not v.get("poster") and v["stamp"] == ref.get("stamp") and
             (not ref.get("transcript") or v.get("scan", {}).get("analysis", {}).get("transcript") == ref["transcript"]),
             "Review the selected range again")
        return v

    def story(self, request, *, proofread=False, recommend=False):
        from .source_story import plan
        with self.lock:
            batch = next((b for b in self.data["batches"] if b["id"] == request.get("batch")), None)
            need(batch and batch["round"] == request.get("round"), "Refresh the current review")
            row = next((r for r in batch["rows"] if r["id"] == request.get("row")), None)
            need(row and row["state"] in ("open", "failed", "done"), "Select an idle clip")
            source = current(row)
            need(source["stamp"] == request.get("stamp") and not source.get("poster"), "Refresh the clip")
            key = source.get("scan", {}).get("analysis", {}).get("transcript")
            lines = self.transcript(key) if key else []
            snapshot = copy.deepcopy(source)
        # Never hold the queue lock during inference or media I/O.
        if recommend:
            return source_advice.recommend(snapshot, lines, request)
        if proofread:
            return source_advice.correct(snapshot, lines, request)
        return plan(snapshot, lines, request)

    def read_count(self, key):
        with self.lock:
            return self.imports_in_progress.get(key, 0)

    def progress(self, batch_id):
        """Home needs counts only. Avoid copying all edit histories and granting media access."""
        with self.lock:
            batches = self.data["batches"]
            if not batches:
                return None
            batch = next((b for b in batches if b["id"] == batch_id), batches[0])
            rows = batch["rows"]
            return dict(round=batch["round"], total=len(rows),
                        seen=sum(r["state"] in ("done", "rejected") for r in rows),
                        working=any(r["state"] in ("queued", "running") for r in rows))

    def get(self, since=None):
        with self.lock:
            if since == str(self.data["revision"]):
                return None
            paths = [v.get("poster", v["path"]) for b in self.data["batches"] for r in b["rows"] for v in r["versions"]]
            paths.extend(n["audio"] for b in self.data["batches"] for r in b["rows"] for n in r["notes"]
                         if n.get("audio"))
            paths.extend(v["track"]["path"] for b in self.data["batches"] for r in b["rows"]
                         for v in r["versions"] if v.get("track"))
            self.history.allow_media(paths)
            return copy.deepcopy(self.data)

    def from_output(self, item, clip, path, title, cover=None):
        """Freeze this revision. Project renders reuse their filename on every edit."""
        from vstudio.project.imports import _clone
        source = edits.inspect(path)
        origin = dict(item=item, clip=clip, path=path, stamp=source["stamp"])
        label = str(title or Path(path).stem)[:100]
        def existing():
            return next((b for b in self.data["batches"] if b.get("origin") == origin
                         and os.path.isfile(b["rows"][0]["versions"][0]["path"])), None)
        with self.lock:
            batch = existing()
            if batch:
                return dict(self.get(), nextBatch=batch["id"])
        key = uid()
        folder = self.path.parent / key
        folder.mkdir(parents=True)
        try:
            dest = folder / ("review" + Path(path).suffix)
            _clone(path, str(dest))
            copy_info = edits.inspect(str(dest))
            if cover and os.path.isfile(cover):
                picture = folder / "cover.jpg"
                _clone(cover, str(picture))
                copy_info["firstCover"] = str(picture)
            need(edits.inspect(path)["stamp"] == source["stamp"], "The render changed. Open the latest version.")
            with self.lock:
                batch = existing()
                if batch:
                    shutil.rmtree(folder)
                    return dict(self.get(), nextBatch=batch["id"])
                row = dict(id=uid(), state="open", versions=[copy_info], notes=[])
                batch = dict(id=key, origin=origin, title=label, rows=[row], round=1)
                self.data["batches"].insert(0, batch)
                try:
                    self.save()
                except Exception:
                    self.data["batches"].remove(batch)
                    raise
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return dict(self.get(), nextBatch=key)

    def open_editor(self, request, imports):
        """Use only the selected, committed version. Reopening it resumes the same project."""
        from .source_archive import checked
        with self.lock:
            batch = next((b for b in self.data["batches"] if b["id"] == request.get("batch")), None)
            need(batch and batch["round"] == request.get("round"), "Refresh the review")
            row = next((r for r in batch["rows"] if r["id"] == request.get("row")), None)
            need(row and row["state"] == "done", "Finish reviewing this clip first")
            version = current(row)
            need(version["path"] == request.get("path"), "Refresh the selected version")
            if version.get("editor") and os.path.isfile(version["editor"]["file"]):
                return dict(state="done", **version["editor"])
            video = str(checked(version))
            audio = str(checked(version["track"])) if version.get("track") else None
            def remember(item, clip, file):
                with self.lock:
                    version["editor"] = dict(item=item, clip=clip, file=file)
                    self.save()
            title = batch.get("title") or Path(row["versions"][0]["path"]).stem
            return imports.start([video], title=title, reviewed=remember, audio=audio)

    def archive(self, b):
        from .source_archive import pack
        ids = b.get("batches")
        need(isinstance(ids, list) and ids and all(isinstance(x, str) for x in ids), "Choose completed batches")
        with self.lock:
            by_id = {batch["id"]: batch for batch in self.data["batches"]}
            need(len(set(ids)) == len(ids) and all(x in by_id for x in ids), "Check the selected batches")
            groups = copy.deepcopy([by_id[x] for x in ids])
            need(all(r["state"] in ("done", "rejected") for batch in groups for r in batch["rows"]),
                 "Finish the selected batches first")
        try:
            folder, clips = pack(groups, b.get("directory"))
        except OSError as exc:
            raise BadRequest("Check the original files, destination and free space") from exc
        with self.lock:
            new_id = None
            if clips and b.get("continue") is True:
                rows = [dict(id=uid(), state="open", versions=[clip], notes=[]) for clip in clips]
                new_id = uid()
                self.data["batches"].insert(0, dict(id=new_id, rows=rows, round=1))
                try:
                    self.save()
                except OSError:
                    self.data["batches"].pop(0)
                    raise
            return dict(self.get(), archived=folder, nextBatch=new_id)

    def update(self, b):
        action = b.get("action")
        if action == "voice":
            from .learning import voice_path
            audio = voice_path(b.get("session_dir"))
        if action == "archive":
            return self.archive(b)
        if action == "exportRange":
            from .source_archive import export_range
            span = b.get("span")
            with self.lock:
                need(not self.exporting, "Wait for the current export")
                source = dict(self._range_source(span))
                start = number(span.get("start"), 0, source["duration"])
                end = number(span.get("end"), start + .1 - 1e-8, source["duration"])
                self.exporting = True
            try:
                return dict(files=export_range(source, start, end, span.get("text"), b.get("directory")))
            finally:
                with self.lock:
                    self.exporting = False
        if action in ("new", "add"):
            paths = b.get("paths")
            need(isinstance(paths, list) and paths
                 and all(isinstance(p, str) for p in paths), "Select videos or photos")
            clips, skipped = [], []
            from vstudio.media import FFmpegError
            from concurrent.futures import ThreadPoolExecutor

            def inspect_one(path):
                try:
                    if Path(path).suffix.lower() in IMAGE_TYPES:
                        return inspect_photo(path, self.path.parent / "posters")
                    return edits.inspect(path)
                except (ValueError, OSError, FFmpegError, subprocess.SubprocessError):
                    return None

            unique = list(dict.fromkeys(paths))
            key = b.get("progressId")
            track = isinstance(key, str) and 0 < len(key) <= 64
            try:
                with ThreadPoolExecutor(max_workers=3) as pool:
                    for start in range(0, len(unique), 48):
                        group = unique[start:start + 48]
                        for path, clip in zip(group, pool.map(inspect_one, group)):
                            if clip:
                                clips.append(clip)
                            else:
                                skipped.append(os.path.basename(path))
                            if track:
                                with self.lock:
                                    self.imports_in_progress[key] = len(clips) + len(skipped)
            finally:
                if track:
                    with self.lock:
                        self.imports_in_progress.pop(key, None)
            need(clips, "No playable videos or photos found")
        if action == "note" and b.get("op") == "photo":
            paths = b.get("paths")
            need(isinstance(paths, list) and paths, "Choose photos")
            photos = [image(path) for path in paths]
        if action == "note" and b.get("op") == "insert":
            clip = edits.inspect(b.get("path"))
        with self.lock:
            if action == "new":
                batch = dict(id=uid(), rows=[], round=1)
            else:
                batch = next((x for x in self.data["batches"] if x["id"] == b.get("batch")), None)
                need(batch and batch["round"] == b.get("round"), "Refresh the current review")
            if action == "screen":
                target = next((r for r in batch["rows"] if r["id"] == b.get("row")), None)
                need(target, "Select a clip")
                self.screen_batch = batch["id"] if b.get("enabled") else None
                self.priority = target["id"]
                if self.screen_batch and b.get("retry") and current(target).get("scan", {}).get("state") in ("failed", "ready"):
                    current(target).pop("scan")
                    self.data["revision"] += 1
                if (self.screen_batch and target["state"] == "open" and not current(target).get("poster")
                        and source_advice.supplemental(current(target).get("scan", {}), current(target)["duration"])):
                    self.save()
                if not self.screening and self._next_scan():
                    self.screening = True
                    threading.Thread(target=self._screen_loop, daemon=True).start()
                return self.get(b.get("since"))
            old = copy.deepcopy(batch)
            rows = batch["rows"]
            if action in ("new", "add"):
                known = {r["versions"][0]["path"] for r in rows}
                new = [dict(id=uid(), state="open", versions=[v], notes=[]) for v in clips if v["path"] not in known]
                need(new, "These clips are already in this review")
                rows.extend(new)
                batch["skipped"] = skipped
                if action == "new":
                    self.data["batches"].insert(0, batch)
            elif action in ("reject", "undoReject"):
                target = next((r for r in rows if r["id"] == b.get("row")), None)
                need(target, "Select a clip")
                if action == "reject":
                    need(target["state"] in ("open", "failed", "done"), "Wait for processing to finish")
                    target.update(priorState=target["state"], state="rejected")
                    removed = {v["path"] for v in target["versions"]}
                    for peer in rows:
                        check = current(peer).get("scan")
                        if check:
                            check["hints"] = [h for h in check["hints"] if not any(
                                item.get("path") in removed for item in
                                [h["edit"].get("clip") or {}, *h["edit"].get("photos", [])])]
                else:
                    need(target["state"] == "rejected", "Select an excluded clip")
                    target["state"] = target.pop("priorState", "open")
            elif action == "story":
                from .source_story import brief
                target = next((r for r in rows if r["id"] == b.get("row")), None)
                need(target and target["state"] in ("open", "failed", "done"), "Select an idle clip")
                v = current(target)
                need(v["stamp"] == b.get("stamp"), "Refresh the clip")
                text = b.get("text")
                need(isinstance(text, str) and len(text) <= 1500, "Check the narration")
                at = number(b.get("at"), 0, v["duration"])
                batch["brief"] = brief(b.get("brief"))
                if text.strip() or b.get("remove") is True:
                    cues = [c for c in v.get("story", []) if abs(c["at"]-at) >= .0005]
                    if text.strip():
                        cues.append(dict(at=at, text=text.strip()))
                    v["story"] = sorted(cues, key=lambda c: c["at"])
            elif action in ("annotate", "correctText"):
                target = next((r for r in rows if r["id"] == b.get("row")), None)
                need(target and target["state"] in ("open", "failed", "done"), "Select an idle clip")
                v = current(target)
                key = v.get("scan", {}).get("analysis", {}).get("transcript")
                need(key and key == b.get("key"), "Refresh the transcript")
                lines = self.transcript(key)
                index, text = b.get("index"), b.get("text")
                need(type(index) is int and 0 <= index < len(lines) and lines[index]["text"] == b.get("original")
                     and isinstance(text, str) and len(text) <= 1500, "Check the transcript note")
                if action == "correctText":
                    need(v["stamp"] == b.get("stamp"), "Refresh the clip")
                if action == "correctText" and b.get("resolve") and text.strip() and text.strip() != lines[index]["text"]:
                    pending = next((n for n in target["notes"] if n["id"] == b["resolve"]), None)
                    need(pending and pending["op"] == "ai" and not pending.get("voice"), "Refresh the edit list")
                    target["notes"].remove(pending)
                notes = v.setdefault("corrections" if action == "correctText" else "annotations", {})
                if text.strip():
                    notes[str(index)] = dict(original=lines[index]["text"], text=text.strip())
                    if action == "correctText":
                        notes[str(index)]["key"] = key
                else:
                    notes.pop(str(index), None)
            elif action in ("next", "revise", "restore", "recut", "restart", "discardVersion", "undoDiscard"):
                targets = [r for r in rows if r["state"] != "rejected" and (action == "next" or r["id"] == b.get("row"))]
                need(targets and all(r["state"] == "done" for r in targets), "Finish the selected clips first")
                if action in ("discardVersion", "undoDiscard"):
                    target = targets[0]
                    versions = target["versions"]
                    idx = b.get("version")
                    need(type(idx) is int and 0 < idx < len(versions), "Choose a rendered version")
                    if action == "undoDiscard":
                        versions[idx].pop("discarded", None)
                    else:
                        need(versions[idx] is current(target), "Refresh the current version")
                        prior = next((i for i in range(idx-1, -1, -1) if not versions[i].get("discarded")
                                      and versions[i].get("kind") != "photo"), None)
                        need(prior is not None, "Select a previous video")
                        versions[idx]["discarded"] = True
                        target["selected"] = prior
                elif action == "restore":
                    idx = b.get("version")
                    need(type(idx) is int and 0 <= idx < len(targets[0]["versions"])
                         and not targets[0]["versions"][idx].get("discarded")
                         and targets[0]["versions"][idx].get("kind") != "photo", "Choose a video version")
                    targets[0]["selected"] = idx
                else:
                    bump = action == "next" or all(r["state"] in ("done", "rejected") for r in rows)
                    for r in targets:
                        previous = current(r)
                        pending = []
                        if action == "restart":
                            r["selected"] = 0
                            r.pop("turns", None)
                            current(r).pop("scan", None)
                        if action == "recut":
                            need(previous.get("notes") or previous.get("settings"), "Choose an edited version")
                            pending = copy.deepcopy(previous["notes"])
                            if b.get("cutInstead") is not None:
                                i = b["cutInstead"]
                                need(type(i) is int and 0 <= i < len(pending), "Select a repair")
                                effect = previous["edits"][i]
                                need(effect["op"] == "deflicker", "Choose a deflicker edit")
                                pending[i] = dict(id=uid(), at=effect["start"], op="cut", text=pending[i]["text"],
                                                  start=effect["start"], end=effect["end"])
                            parent = previous.get("parent", r["versions"].index(previous)-1)
                            need(not r["versions"][parent].get("discarded"), "Restore the parent first")
                            r["selected"] = parent
                            r["turns"] = previous.get("settings", {}).get("turns", 0)
                            if current(r).get("kind") == "photo":
                                current(r).update({k: previous["settings"][k] for k in ("duration", "motion")})
                            current(r).pop("scan", None)
                        r.update(state="open", notes=pending, error=None,
                                 editingRound=max(batch["round"]+int(bump), max(v.get("round", 0) for v in r["versions"])+1))
                    batch["round"] += int(bump)
            else:
                row = next((r for r in rows if r["id"] == b.get("row")), None)
                need(row and row["state"] in ("open", "failed"), "This clip has already been submitted")
                notes = row["notes"]
                if action == "note" and b.get("op") == "insert" and isinstance(b.get("clip"), dict):
                    ref = b["clip"].get("ref")
                    if ref:
                        pinned = next((n.get("clip") for n in notes if n["id"] == b.get("replace")), None)
                        v = pinned if pinned and pinned.get("ref") == ref else self._range_source(ref)
                        need(clip["path"] == v["path"] and clip["stamp"] == v["stamp"], "Video changed. Select it again.")
                        clip["ref"] = ref
                        if v.get("track"):
                            clip["track"] = v["track"]
                still = current(row).get("kind") == "photo"
                need(not still or action in ("configure", "submit", "dismiss", "remove") or
                     (action == "note" and b.get("op") in ("level", "crop", "highlights", "brightness", "warm", "cool", "mono", "insert")),
                     "Choose a photo adjustment or a video inset")
                duration = current(row)["duration"]
                scan = current(row).get("scan", {})
                hint = None
                if b.get("hint"):
                    hint = next((h for h in scan.get("hints", []) if h["id"] == b["hint"]), None)
                    need(hint and action in ("note", "dismiss"), "Refresh the suggestions")
                if action == "configure":
                    turns = b.get("turns", row.get("turns", 0))
                    need(type(turns) is int and 0 <= turns < 4, "Choose an orientation")
                    if still:
                        motion = b.get("motion", current(row)["motion"])
                        need(motion in ("still", "pulse", "push"), "Choose a photo animation")
                        length = number(b.get("duration", duration), .1, 60)
                        current(row).update(duration=length, motion=motion)
                        for edit in notes + [h["edit"] for h in scan.get("hints", [])]:
                            if "end" in edit:
                                edit["end"] = length
                    if turns != row.get("turns", 0):
                        current(row).pop("scan", None)
                    row.update(turns=turns, state="open", error=None)
                elif action == "retain":
                    start = number(b.get("start"), 0, duration)
                    end = number(b.get("end"), start + .1 - 1e-8, duration)
                    parts = [(a, z) for a, z in ((0, start), (end, duration)) if z > a]
                    need(parts and len(notes) + len(parts) <= 40 and not any(n["op"] == "cut" for n in notes),
                         "Check the selected range and any existing cuts")
                    cuts = [dict(id=uid(), at=a, text="", **edits.decision(dict(op="cut", start=a, end=z), duration))
                            for a, z in parts]
                    notes.extend(cuts)
                    row.update(state="open", error=None)
                elif action == "retryVoice":
                    note = next((n for n in notes if n["id"] == b.get("note")), None)
                    need(note and voice_failed(note), "Select an unfinished voice note")
                    note.update(voice="queued", recorded=time.time_ns())
                    if row.get("error") == "speech":
                        row.update(state="open", error=None)
                elif action in ("note", "voice"):
                    spoken = action == "voice"
                    if spoken and any(n.get("audio") == audio for n in notes):
                        return self.get()  # retry after the acknowledgement was lost
                    text = b.get("text", "")
                    need(isinstance(text, str) and len(text) <= 1000, "Use up to 1000 characters")
                    note = dict(id=uid(), at=number(b.get("at"), 0, duration), text=text.strip())
                    if spoken or b.get("op") == "ai":
                        note["op"] = "ai"
                        scope = b.get("scope")
                        need(scope in (None, "point", "clip"), "Choose a time or the whole clip")
                        if scope:
                            note["scope"] = scope
                        if spoken:
                            note.update(audio=audio, recorded=time.time_ns(), voice="queued")
                        else:
                            need(note["text"], "Describe an edit")
                            describe(note, duration, current(row))
                    else:
                        note.update(edits.decision(dict(b, clip=clip if b.get("op") == "insert" else None,
                                                        photos=photos if b.get("op") == "photo" else None), duration))
                    if note["op"] == "separate":
                        need(current(row).get("hasAudio", True), "There is no audio to separate")
                    if still:
                        need(note["start"] == 0, "Photo edits start at zero")
                        if note["op"] == "insert":
                            note["side"] = b.get("side", "right")
                            need(note["side"] in ("left", "right", "center"), "Choose a placement")
                            need(not any(n["op"] == "insert" and n["id"] != b.get("replace") for n in notes),
                                 "Use one video inset per photo")
                        else:
                            need(note["end"] == duration, "Apply adjustments to the full photo")
                    if note.get("start") == 0 and note.get("end") == duration:
                        note["scope"] = "clip"
                    if b.get("replace"):
                        index = next((i for i, n in enumerate(notes) if n["id"] == b["replace"]), None)
                        need(index is not None, "Select an existing note")
                        prior = notes[index]
                        need(prior.get("voice") not in ("queued", "running"), "Wait for this voice note")
                        if spoken:
                            note["previous"] = prior.get("previous", prior)
                        elif prior.get("audio"):
                            note["audio"] = prior["audio"]
                        if prior.get("fromModel") or prior.get("request"):
                            note["fromModel"] = True
                        if prior.get("origin"):
                            note["origin"] = prior["origin"]
                        notes[index] = note
                    else:
                        need(len(notes) < 40, "Apply these edits before adding more")
                        notes.append(note)
                    if hint:
                        note["origin"] = hint["reason"]
                        if hint.get("fromModel"):
                            note["fromModel"] = True
                    expand_cuts(notes, note, duration)
                    row.update(state="open", error=None)
                elif action == "dismiss":
                    need(hint, "Select a suggestion")
                elif action == "choice":
                    note = next((n for n in notes if n["id"] == b.get("note")), None)
                    need(note and note.get("proposal"), "Choose a suggestion")
                    choice = b.get("choice")
                    need(choice in ("accept", "original", "both"), "Check your choice")
                    note.update(choice=choice, review=False)
                    row.update(state="open", error=None)
                elif action == "remove":
                    for index, note in enumerate(notes):
                        if note["id"] == b.get("note"):
                            if note.get("previous"):
                                notes[index] = note["previous"]
                            else:
                                notes.pop(index)
                            break
                    row.update(state="open", error=None)
                elif action == "keep":
                    need(not notes and not row.get("turns"), "Remove pending edits before keeping this version")
                    row.update(state="done", error=None)
                elif action == "submit":
                    need(notes or still or row.get("turns"), "Add at least one edit")
                    need(not any(voice_failed(n) for n in notes), "Retry or replace failed voice notes")
                    if still:
                        current(row)["duration"] = number(b.get("duration", duration), .1, 60)
                        for n in notes:
                            if "end" in n:
                                n["end"] = current(row)["duration"]
                    if b.get("confirmCut"):
                        need(row.get("error") == "overcut" and row.get("cutKey") == b["confirmCut"],
                             "Check how much of this version will remain")
                        row["approvedCut"] = row["cutKey"]
                    row.pop("cutKey", None)
                    row.update(state="queued", queued=time.time_ns(), error=None, resumed=False)
                else:
                    need(False, "Unknown review action")
                if hint:
                    scan["hints"].remove(hint)
                    if scan["state"] == "checking":
                        scan.setdefault("consumed", []).append(hint["id"])
            try:
                self.save(notify=False)  # the command returns the full updated snapshot
            except OSError:
                if action == "new":
                    self.data["batches"].pop(0)
                else:
                    # Restore rows in place so the current worker keeps its references.
                    if "brief" in old:
                        batch["brief"] = old["brief"]
                    else:
                        batch.pop("brief", None)
                    batch["round"] = old["round"]
                    batch["skipped"] = old.get("skipped", [])
                    del rows[len(old["rows"]):]
                    for current_row, saved in zip(rows, old["rows"]):
                        current_row.clear()
                        current_row.update(saved)
                raise
            if action in ("voice", "retryVoice") and not self.transcribing:
                self.transcribing = True
                threading.Thread(target=self._transcribe, daemon=True).start()
            if action == "submit" and not waiting_for_voice(row):
                self._start_render()
            return self.get()

    def _start_render(self):
        if not self.active:
            self.active = True
            threading.Thread(target=self.worker, daemon=True).start()

    def _transcribe(self):
        """One local decoder owns the model. Never hold the review lock during inference."""
        while True:
            with self.lock:
                pending = [(n["recorded"], r, n) for b in self.data["batches"] for r in b["rows"]
                           for n in r["notes"] if n.get("voice") == "queued"]
                if not pending:
                    self.transcribing = False
                    return
                _, row, note = min(pending, key=lambda x: x[0])
                note["voice"] = "running"
                self.data["revision"] += 1
                ident, audio = note["id"], note["audio"]
            try:
                result = self.dictate(None, os.path.dirname(audio))
                words = result["text"].strip()
                failure = None if words else "silence"
            except Exception:
                failure = "failed"
            with self.lock:
                # The creator may have removed the slot or changed clips while we listened.
                note = next((n for n in row["notes"] if n["id"] == ident and n.get("voice") == "running"), None)
                if not note:
                    continue
                if failure:
                    note["voice"] = failure
                    if row["state"] == "queued":
                        row.update(state="failed", error="speech")
                else:
                    note["text"] = " ".join(filter(None, (note["text"], words)))
                    note.pop("voice")
                    note.pop("recorded")
                    note.pop("previous", None)
                    describe(note, current(row)["duration"], current(row))
                    expand_cuts(row["notes"], note, current(row)["duration"])
                try:
                    self.save()
                except OSError:
                    # Do not render a request that could not be committed to disk.
                    if row["state"] != "rejected":
                        row.update(state="failed", error="interrupted")
                    self.data["revision"] += 1
                if row["state"] == "queued" and not waiting_for_voice(row):
                    self._start_render()

    def worker(self):
        try:
            self._drain()
        except OSError:
            # Even a failed status write (e.g. disk full) must release the queue.
            with self.lock:
                for batch in self.data["batches"]:
                    for row in batch["rows"]:
                        if row["state"] in ("running", "queued"):
                            row.update(state="failed", error="interrupted")
                self.active = False
                self.data["revision"] += 1

    def _drain(self):
        while True:
            with self.lock:
                pending = [(r["queued"], b, r) for b in self.data["batches"]
                           for r in b["rows"] if r["state"] == "queued" and not waiting_for_voice(r)]
                if not pending:
                    self.active = False
                    return
                _, batch, row = min(pending, key=lambda x: x[0])
                row["state"] = "running"
                source, notes = current(row), copy.deepcopy(row["notes"])
                approval = row.pop("approvedCut", None)
                parent = row["versions"].index(source)
                source = dict(source, turns=row.get("turns", 0))
                generation = row.get("editingRound", batch["round"])
                self.save()
            dest = self.path.parent / batch["id"] / (row["id"] + "-" + uid() + ".mp4")
            temp = dest.with_suffix(".partial.mp4")
            sound = temp.with_suffix(".m4a")
            stage = "plan"
            try:
                for note in notes:
                    note.pop("review", None)
                # Attached clips are snapshots. The renderer checks the pinned
                # file and audio stamps even if another row has since advanced.
                ops = edits.prepare(notes, source)
                if ops is None:
                    with self.lock:
                        row.update(notes=notes, state="failed", error="clarify", detail="")
                    continue
                edits.timeline(source, ops)
                cuts = [op for op in ops if op["op"] == "cut"]
                removed = sum(op["end"]-op["start"] for op in cuts)
                if removed >= source["duration"]*.5:
                    signature = sha1_json([parent, source["stamp"], ops])
                    if signature != approval:
                        with self.lock:
                            remaining = source["duration"]-removed
                            row.update(state="failed", notes=notes, error="overcut", cutKey=signature,
                                       detail=f'{source["duration"]:.2f} s → {remaining:.2f} s')
                        continue
                if any(op["op"] == "separate" for op in ops) and not source.get("hasAudio", True):
                    with self.lock:
                        for note, op in zip(notes, ops):
                            if op["op"] == "separate":
                                note["review"] = True
                        row.update(notes=notes, state="failed", error="noAudio", detail="")
                    continue
                stage = "render"
                dest.parent.mkdir(parents=True, exist_ok=True)
                mapping, info = edits.render(source, ops, str(temp))
                version = dict(edits.inspect(str(temp), info), notes=notes, edits=ops, mapping=mapping, round=generation, parent=parent)
                version["path"] = str(dest)
                if source.get("firstCover"):
                    version["firstCover"] = source["firstCover"]
                if sound.exists():
                    track = dest.with_suffix(".m4a")
                    stat = sound.stat()
                    version["track"] = dict(path=str(track), stamp=f"{stat.st_size}/{stat.st_mtime_ns}")
                    os.replace(sound, track)
                try:
                    os.replace(temp, dest)
                except OSError:
                    if "track" in version:
                        track.unlink(missing_ok=True)
                    raise
                with self.lock:
                    if source["turns"] or source.get("kind") == "photo":
                        version["settings"] = {k: source[k] for k in ("turns", "motion", "duration") if k in source}
                    row.pop("turns", None)
                    row["versions"].append(version)
                    row.update(state="done", notes=[], error=None, selected=len(row["versions"])-1)
            except EditConflict as exc:
                with self.lock:
                    for index in exc.indices:
                        notes[index]["review"] = True
                    numbers = ", ".join(str(i + 1) for i in exc.indices)
                    row.update(notes=notes, state="failed", error="conflict", detail=numbers)
            except Exception as exc:
                with self.lock:
                    row.update(state="failed", error=stage, detail=str(exc) if isinstance(exc, BadRequest) else "")
            finally:
                with self.lock:
                    self.save()
                try:
                    temp.unlink(missing_ok=True)
                    sound.unlink(missing_ok=True)
                except OSError:
                    pass
