"""Literal, opt-in replacements across editable captions in one project."""
import copy
import os
import unicodedata

from .common import need
from .outputs import list_clips


def _word(char):
    # Keep CJK phrases searchable inside sentences without spaces.
    return char.isdigit() or char == "_" or unicodedata.name(char, "").startswith("LATIN ")


def _matches(doc, term, partial):
    from vstudio.project import outputs as out

    st = doc.state()
    timeline = out.Timeline(st, doc.rec["info"]["duration"])
    for row in out._cue_rows(doc.rec, st):
        if row["removed"] or (not row["added"] and doc.rec["mode"] != "pipeline"):
            continue
        span = timeline.span(row["start"], row["end"])
        if not span:
            continue
        text = row["text"]
        start = text.find(term)
        while start >= 0:
            end = start + len(term)
            inside = ((start > 0 and _word(term[0]) and _word(text[start-1]))
                      or (end < len(text) and _word(term[-1]) and _word(text[end])))
            if partial or not inside:
                yield row, start, span[0]
            start = text.find(term, end if partial or not inside else start + 1)


def _revision(doc):
    from vstudio.project.outputs import sha1_json
    return sha1_json([doc.d["source_sig"], [s["id"] for s in doc.d["steps"]], doc.rec.get("cues")], 24)


def _plans(doc, term, replacement, selected, partial):
    by_cue = {}
    for cue, pos, _ in _matches(doc, term, partial):
        if (cue["id"], pos) in selected:
            by_cue.setdefault(cue["id"], (cue["text"], []))[1].append(pos)
    need(sum(len(offsets) for _, offsets in by_cue.values()) == len(selected), "Search the captions again")
    for cue, (text, offsets) in by_cue.items():
        for offset in reversed(offsets):
            text = text[:offset] + replacement + text[offset+len(term):]
        yield dict(op="caption_text", cue=cue, text=text, force=True)


def caption_terms(outputs, item, body):
    """Check all selected revisions before the first write. Undo only our own last steps."""
    from vstudio.project import outputs as out

    need(isinstance(body, dict), "Check the caption request")
    action = body.get("action")
    need(action in ("find", "apply", "undo"), "Choose a caption action")
    term, replacement = body.get("term"), body.get("replacement")
    partial = body.get("partial", False)
    need(isinstance(partial, bool), "Check the matching mode")
    if action != "undo":
        need(isinstance(term, str) and 0 < len(term.strip()) <= 200 and term == term.strip(), "Check the term")
    if action == "apply":
        need(isinstance(replacement, str) and 0 < len(replacement.strip()) <= 200
             and replacement == replacement.strip() and replacement != term, "Check the replacement")
    selected = {}
    if action != "find":
        rows = body.get("rows")
        need(isinstance(rows, list) and rows, "Select a match")
        for r in rows:
            need(isinstance(r, dict) and isinstance(r.get("clip"), str), "Check the clip")
            selected.setdefault(r["clip"], []).append(r)

    e = outputs._entry(item)
    matches, skipped, pending, steps = [], 0, {}, []
    root = e["dir"]
    with outputs._list_lock(os.path.realpath(root)):
        clips = outputs._titled(e, list_clips(e))
        ids = outputs._engine_list(e) or {}
        for clip in clips:
            cid = clip["id"]
            if clip.get("extra") or not clip.get("files") or clip.get("state") in ("running", "queued", "failed"):
                continue
            if selected and cid not in selected:
                continue
            oid = ids.get(os.path.realpath(clip["files"][0]["path"]))
            if not oid:
                skipped += 1
                continue
            try:
                _, doc = out._load(root, oid)
            except (out.OutputError, OSError):
                if selected:
                    raise
                skipped += 1
                continue
            revision = _revision(doc)
            if action == "find":
                for cue, pos, at in _matches(doc, term, partial):
                    matches.append(dict(clip=cid, title=clip["title"], cue=cue["id"], at=at,
                                        left=cue["text"][:pos], right=cue["text"][pos+len(term):],
                                        position=pos, revision=revision,
                                        audio=dict(file=doc.rec["file"], start=cue["start"], end=cue["end"])
                                        if doc.rec["info"]["has_audio"] else None))
                continue

            choices = selected[cid]
            need(all(r.get("revision") == revision for r in choices), "Captions changed. Search again.")
            need(doc.path not in pending, "Duplicate clip")
            pending[doc.path] = (doc, copy.deepcopy(doc.d))
            history = doc.d["steps"]
            if action == "undo":
                need(len(choices) == 1 and history and history[-1].get("note") == "caption correction"
                     and history[-1]["id"] == choices[0].get("step"), "The last edit changed")
                doc.d["redo"].append(history.pop())
            else:
                need(all(isinstance(r.get("cue"), str) and type(r.get("position")) is int
                         for r in choices), "Check the matching lines")
                picks = {(r["cue"], r["position"]) for r in choices}
                ops = list(_plans(doc, term, replacement, picks, partial))
                step, _, _ = out.apply_ops(doc, ops, note="caption correction", dry=True)
                history.append(step)
                doc.d["redo"] = []
                steps.append(dict(clip=cid, step=step["id"], revision=_revision(doc)))
        need(len(pending) == len(selected), "A clip is no longer available. Search again.")
        saved = []
        try:
            for doc, previous in pending.values():
                doc.save()
                saved.append((doc, previous))
        except OSError:
            for doc, previous in reversed(saved):
                doc.d = previous
                doc.save()
            raise
        if saved:
            outputs._invalidate_list(e)
    if matches:
        outputs.history.allow_media(list({m["audio"]["file"] for m in matches if m["audio"]}))
    for cid in selected:
        outputs._publish(item, cid)
    return dict(ok=True, matches=matches, steps=steps, skipped=skipped)
