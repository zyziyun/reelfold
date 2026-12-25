"""Durable batches of independent source edits. A single worker owns all renders."""
import copy
import os
import threading
import time
import uuid
from pathlib import Path

from . import source_edits as edits
from .common import BadRequest, need, read_json, write_json


def uid():
    return uuid.uuid4().hex[:12]


def current(row):
    return row["versions"][-1]


class Reviews:
    def __init__(self, data_dir, history):
        self.path = Path(data_dir) / "source-review" / "batches.json"
        self.history = history
        self.lock = threading.RLock()
        self.data = read_json(self.path, {"batches": [], "revision": 0})
        self.active = False
        for batch in self.data["batches"]:
            for row in batch["rows"]:
                if row["state"] in ("queued", "running"):
                    row.update(state="failed", error="interrupted")

    def background(self):
        with self.lock:
            return int(self.active)

    def save(self):
        self.data["revision"] += 1
        write_json(str(self.path), self.data)

    def get(self):
        with self.lock:
            paths = [v["path"] for b in self.data["batches"] for r in b["rows"] for v in r["versions"]]
            self.history.allow_media(paths)
            return copy.deepcopy(self.data)

    def update(self, b):
        action = b.get("action")
        if action in ("new", "add"):
            paths = b.get("paths")
            need(isinstance(paths, list) and 0 < len(paths) <= 100, "Select up to 100 videos")
            clips = [edits.inspect(path) for path in dict.fromkeys(paths)]
        if action == "note" and b.get("op") == "insert":
            clip = edits.inspect(b.get("path"))
        with self.lock:
            if action == "new":
                batch = dict(id=uid(), rows=[], round=1)
            else:
                batch = next((x for x in self.data["batches"] if x["id"] == b.get("batch")), None)
                need(batch and batch["round"] == b.get("round"), "Refresh the current review")
            old = copy.deepcopy(batch)
            rows = batch["rows"]
            if action in ("new", "add"):
                known = {r["versions"][0]["path"] for r in rows}
                new = [dict(id=uid(), state="open", versions=[v], notes=[]) for v in clips if v["path"] not in known]
                need(new, "These clips are already in this review")
                rows.extend(new)
                if action == "new":
                    self.data["batches"].insert(0, batch)
            elif action in ("next", "revise"):
                need(all(r["state"] == "done" for r in rows), "Finish every clip before starting another pass")
                targets = rows if action == "next" else [r for r in rows if r["id"] == b.get("row")]
                need(targets, "Choose a clip to revise")
                batch["round"] += 1
                for r in targets:
                    r.update(state="open", notes=[], error=None)
            else:
                row = next((r for r in rows if r["id"] == b.get("row")), None)
                need(row and row["state"] in ("open", "failed"), "This clip has already been submitted")
                notes = row["notes"]
                duration = current(row)["duration"]
                if action == "note":
                    text = b.get("text", "")
                    need(isinstance(text, str) and len(text) <= 1000, "Use up to 1000 characters")
                    note = dict(id=uid(), at=edits.number(b.get("at"), 0, duration), text=text.strip())
                    if b.get("op") == "ai":
                        need(note["text"], "Describe an edit")
                        note["op"] = "ai"
                    else:
                        note.update(edits.decision(dict(b, clip=clip if b.get("op") == "insert" else None), duration))
                    if b.get("replace"):
                        index = next((i for i, n in enumerate(notes) if n["id"] == b["replace"]), None)
                        need(index is not None, "Select an existing note")
                        notes[index] = note
                    else:
                        need(len(notes) < 40, "Apply these edits before adding more")
                        notes.append(note)
                    row.update(state="open", error=None)
                elif action == "remove":
                    row.update(notes=[n for n in notes if n["id"] != b.get("note")], state="open", error=None)
                elif action == "keep":
                    need(not notes, "Remove pending edits before keeping this version")
                    row.update(state="done", error=None)
                elif action == "submit":
                    need(notes, "Add at least one edit")
                    row.update(state="queued", queued=time.time_ns(), error=None)
                else:
                    need(False, "Unknown review action")
            try:
                self.save()
            except OSError:
                if action == "new":
                    self.data["batches"].pop(0)
                else:
                    # Restore rows in place so the current worker keeps its references.
                    batch["round"] = old["round"]
                    del rows[len(old["rows"]):]
                    for current_row, saved in zip(rows, old["rows"]):
                        current_row.clear()
                        current_row.update(saved)
                raise
            if action == "submit" and not self.active:
                self.active = True
                threading.Thread(target=self.worker, daemon=True).start()
            return self.get()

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
                           for r in b["rows"] if r["state"] == "queued"]
                if not pending:
                    self.active = False
                    return
                _, batch, row = min(pending, key=lambda x: x[0])
                row["state"] = "running"
                source, notes = current(row), row["notes"]
                self.save()
            dest = self.path.parent / batch["id"] / (row["id"] + "-" + uid() + ".mp4")
            temp = dest.with_suffix(".partial.mp4")
            stage = "plan"
            try:
                ops = edits.plan(notes, source["duration"], source)
                stage = "render"
                dest.parent.mkdir(parents=True, exist_ok=True)
                mapping = edits.render(source, ops, str(temp))
                os.replace(temp, dest)
                version = dict(edits.inspect(str(dest)), notes=notes, edits=ops, mapping=mapping, round=batch["round"])
                with self.lock:
                    row["versions"].append(version)
                    row.update(state="done", notes=[], error=None)
            except Exception as exc:
                with self.lock:
                    row.update(state="failed", error=stage, detail=str(exc) if isinstance(exc, BadRequest) else "")
            finally:
                with self.lock:
                    self.save()
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
