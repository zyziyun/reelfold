"""Preview and save subtitle files for the saved edit of one clip."""
import os

from .common import need, safe_name


def _tracks(rec, state):
    from vstudio.project import outputs as out
    from vstudio.subs import Cue, strip_markup

    timeline = out.Timeline(state, rec["info"]["duration"])
    originals = rec.get("cues") or []
    bilingual = any(strip_markup(c.get("alt", "")).strip() or (c.get("meta") or {}).get("alt_lang")
                    for c in originals)
    cues = []
    for row in out._cue_rows(rec, state):
        if row["removed"] or (not row["added"] and rec["mode"] != "pipeline"):
            continue
        span = timeline.span(row["start"], row["end"])
        text = strip_markup(row["text"]).strip()
        if not span or not text:
            continue
        alt = ""
        if not row["added"]:
            original = originals[int(row["id"])]
            # A correction can leave the line count unchanged and invalidate its translation.
            if text == strip_markup(original["text"]).strip():
                alt = original.get("alt", "")
        cues.append(Cue(*span, row["text"], alt if strip_markup(alt).strip() else ""))
    return sorted(cues, key=lambda c: c.start), bilingual


def caption_delivery(outputs, item, clip, body):
    from vstudio.bilingual import deliver_tracks
    from vstudio.project import outputs as out
    from vstudio.subs import vtt_ts

    entry, current = outputs._clip(item, clip)
    with outputs._list_lock(os.path.realpath(entry["dir"])):
        oid = outputs._owned(entry, current)
        rec, doc = out._load(entry["dir"], oid)
        cues, bilingual = _tracks(rec, doc.state())
        revision = out.sha1_json([oid, bilingual, [c.to_dict() for c in cues]], 24)
        gaps = [vtt_ts(c.start) for c in cues if bilingual and not c.alt]
        summary = dict(revision=revision, total=len(cues), bilingual=bilingual, gaps=gaps)
        if "directory" not in body:
            return summary
        if body.get("revision") != revision:
            return dict(summary, changed=True)
        directory = body["directory"]
        need(isinstance(directory, str) and os.path.isabs(directory) and os.path.isdir(directory),
             "Choose an existing folder")
        need(cues, "No captions to export")
        target = "translation" if bilingual and not body.get("sourceOnly") else None
        stem = os.path.join(directory, safe_name(clip)[:80] or "captions")
        files = deliver_tracks(cues, stem, "source", target, len(gaps))
        return dict(summary, files=[p for track in files.values() for p in track.values()])
