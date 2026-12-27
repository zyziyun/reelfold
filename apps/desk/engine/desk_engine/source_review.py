"""Durable batches of independent source edits. A single worker owns all renders."""
import copy
import os
import shutil
import threading
import subprocess
import time
import uuid
from pathlib import Path

from . import source_edits as edits
from .source_intent import WHOLE, matching_accent
from .source_timeline import EditConflict, IMAGE_TYPES, image, number
from .source_photos import inspect_photo
from .common import BadRequest, need, read_json, write_json


def uid():
    return uuid.uuid4().hex[:12]


def needs_scan(row):
    return row["state"] == "open" and current(row).get("kind") != "photo" and not current(row).get("scan")


def current(row):
    return row["versions"][row.get("selected", -1)]


def describe(note, duration, source=None):
    scope = note.get("scope")
    # Text-only, no inference, scene scan or media work while watching.
    try:
        if not scope and WHOLE.search(note["text"]) and edits.bounds(note, duration) == (0, duration):
            note["scope"] = "clip"
        proposal = edits.suggest(note, duration) or matching_accent(note, source or {})
        if proposal:
            note["proposal"] = edits.decision(proposal, duration)
            if not scope and proposal["op"] in ("denoise", "separate") and proposal.get("start") == 0 and proposal.get("end") == duration:
                note["scope"] = "clip"
    except (ValueError, OverflowError):
        note["review"] = True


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
        self.dictate = dictate
        self.transcribing = False
        self.screening = False
        self.priority = None
        self.screen_batch = None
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
            for row in sorted(batch["rows"], key=lambda r: r["id"] != self.priority):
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
                scan = source["scan"] = dict(state="checking", hints=[])
                batch = self.screen_batch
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
                request = dict(source, turns=row.get("turns", 0))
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
                scan.pop("progress", None)
                consumed = set(scan.pop("consumed", []))
                if vision and request.get("checkedBy"):
                    scan["provider"] = request["checkedBy"]
                    if request.get("checkedModel"):
                        scan["model"] = request["checkedModel"]
                elif request.get("localRequested"):
                    scan["localUnavailable"] = True
                scan.update(state=state, vision=vision, hints=[h for h in hints if h["id"] not in consumed])
                try:
                    self.save()
                except OSError:
                    scan.update(state="failed")
                    self.screening = False
                    return

    def background(self):
        with self.lock:
            return int(self.active) + int(self.transcribing)

    def save(self, notify=True):
        self.data["revision"] += 1
        write_json(str(self.path), self.data)
        if notify and self.bus:
            self.bus.publish("source-review", revision=self.data["revision"])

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
            with ThreadPoolExecutor(max_workers=3) as pool:
                # Executor.map eagerly submits its iterable. Keep pending probes bounded, in picker order.
                for start in range(0, len(unique), 48):
                    group = unique[start:start + 48]
                    for path, clip in zip(group, pool.map(inspect_one, group)):
                        if clip:
                            clips.append(clip)
                        else:
                            skipped.append(os.path.basename(path))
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
                else:
                    need(target["state"] == "rejected", "Select an excluded clip")
                    target["state"] = target.pop("priorState", "open")
            elif action in ("next", "revise", "restore", "recut"):
                targets = [r for r in rows if r["state"] != "rejected" and (action == "next" or r["id"] == b.get("row"))]
                need(targets and all(r["state"] == "done" for r in targets), "Finish the selected clips first")
                if action == "restore":
                    idx = b.get("version")
                    need(type(idx) is int and 0 <= idx < len(targets[0]["versions"])
                         and targets[0]["versions"][idx].get("kind") != "photo", "Choose a video version")
                    targets[0]["selected"] = idx
                else:
                    bump = action == "next" or all(r["state"] in ("done", "rejected") for r in rows)
                    for r in targets:
                        previous = current(r)
                        pending = []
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
                            r["selected"] = previous.get("parent", r["versions"].index(previous)-1)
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
                still = current(row).get("kind") == "photo"
                need(not still or action in ("configure", "submit"), "Submit the photo before editing the resulting clip")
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
                    if turns != row.get("turns", 0):
                        current(row).pop("scan", None)
                    row.update(turns=turns, state="open", error=None)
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
                ops = edits.prepare(notes, source)
                if ops is None:
                    with self.lock:
                        row.update(notes=notes, state="failed", error="clarify", detail="")
                    continue
                edits.timeline(source, ops)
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
