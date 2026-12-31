"""Preview and save subtitle files for the saved edit of one clip."""
import base64
import os

from .common import need, safe_name


def _tracks(rec, state):
    from vstudio.project import outputs as out
    from vstudio.subs import Cue, strip_markup, vtt_ts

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
        cue = Cue(*span, row["text"], alt if strip_markup(alt).strip() else "")
        cues.append((cue, row["start"], row["end"]))
    cues.sort(key=lambda pair: pair[0].start)
    samples = []
    if cues:
        for i in sorted({0, len(cues) // 2, len(cues) - 1}):
            cue, start, end = cues[i]
            # Audition the longest retained part at normal speed on the source clock.
            parts = [(max(a, start), min(b, end)) for a, b in timeline.segs if a < end and b > start]
            if parts:
                a, b = max(parts, key=lambda pair: pair[1] - pair[0])
                samples.append(dict(at=vtt_ts(cue.start), start=a, end=min(b, a + 8),
                                    text=strip_markup(cue.text), alt=strip_markup(cue.alt)))
    return [c for c, _, _ in cues], bilingual, samples


def _audition(path, sample):
    # Decode only retained sound into a bounded buffer. A UI timer can overshoot short cuts.
    from vstudio.audio import decode_audio

    start, end = sample["start"], sample["end"]
    rate = 24000
    pcm = decode_audio(path, sr=rate, channels=1, start=start, dur=end - start,
                       af=f"atrim=duration={end - start:.9f}")[:round((end - start) * rate)]
    need(len(pcm), "No audio in this excerpt")
    return dict(rate=rate, pcm=base64.b64encode(pcm.astype("<f4").tobytes()).decode("ascii"))


def caption_delivery(outputs, item, clip, body):
    from vstudio.project import outputs as out

    entry, current = outputs._clip(item, clip)
    with outputs._list_lock(os.path.realpath(entry["dir"])):
        oid = outputs._owned(entry, current)
        rec, doc = out._load(entry["dir"], oid)
        cues, bilingual, samples = _tracks(rec, doc.state())
        revision = out.sha1_json([item, oid, out._tsig(doc), bilingual, samples, [c.to_dict() for c in cues]], 24)
        if "sample" in body:
            index = body["sample"]
            need(body.get("revision") == revision, "Captions changed. Reopen the preview.")
            need(rec["info"]["has_audio"] and type(index) is int and 0 <= index < len(samples),
                 "No such audio sample")
            path, sample = rec["file"], samples[index]
        else:
            return _deliver(clip, body, revision, cues, bilingual, samples if rec["info"]["has_audio"] else [])
    # Decoding a late cue may take time. Do not hold the project lock during playback preparation.
    return _audition(path, sample)


def _deliver(clip, body, revision, cues, bilingual, samples):
    from vstudio.bilingual import deliver_tracks
    from vstudio.subs import vtt_ts

    gaps = [vtt_ts(c.start) for c in cues if bilingual and not c.alt]
    summary = dict(revision=revision, total=len(cues), bilingual=bilingual, gaps=gaps, samples=samples)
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
