"""Recorder ingest (SPEC §1.6): a recorder session folder -> best take per line -> studio sound -> a talking-head
project, one shot's take, (target ``assembled``) just the cleaned file the desk starts an autopilot request with, or
(target ``edit``) the second pass: the WHOLE take (studio sound) as the session folder's own clip (``final/``,
adopted as a work), transcribed, with the automatic cleanup already applied as the first edit step (``by: auto``):
dropped attempts of a line (retakes), ums and long pauses are cuts she sees struck through and can bring back, and
pickups (``vstudio.project.outputs.pickup``) splice into it.

    <recordings>/<ts>-<slug>/session.json   {id, slug, created, script [lines], tracks {camera|mic|screen:
                                             {file, start_ms, mime}}, series?, episode?, shot?}
                             camera.webm mic.webm screen.webm?   (1 s chunks appended while recording)
                             (session.json studio: false = keep the raw sound, no studio-sound pass)
                             takes.json      [{t (s from the start), kind line|retake, line}]
                             recording.lock  (while live; left behind = the app quit mid-take -> recover())

Best take per line: every 'line' / 'retake' mark starts an attempt of that line, the next mark ends it; the LAST
attempt of each line is kept (a retake = "say it again"). With a transcript (real mode) an attempt without words
falls back to the previous one and the cut is tightened to the first / last word.
"""
import glob
import os
import shutil
import subprocess

from . import store
from .i18n import CreateError

TRACKS = ("camera", "mic", "screen")


def _ff():
    ff = shutil.which("ffmpeg")
    if not ff:
        raise CreateError("bad-input", field="ffmpeg", missing=True)
    return ff


def _run(args, timeout=1800):
    # never her stdin (like media.run's -nostdin): ffmpeg on Windows stalls on an inherited pipe nobody writes to (the
    # desk engine's own stdin), a take that never finishes
    subprocess.run(args, check=True, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)


def need_session(d):
    d = os.path.abspath(d)
    root = os.path.realpath(store.recordings_root())
    extra = [os.path.realpath(p) for p in (os.environ.get("VSTUDIO_RECORDINGS_EXTRA") or "").split(os.pathsep) if p]
    real = os.path.realpath(d)
    if not any(real == r or real.startswith(r + os.sep) for r in [root] + extra):
        raise CreateError("bad-input", field="session_dir")
    if not os.path.exists(os.path.join(d, "session.json")):
        raise CreateError("not-found", status=404, what="recording", id=os.path.basename(d))
    return d


def duration(path):
    try:
        from vstudio import media
        return float(media.duration(path))
    except Exception:  # noqa: BLE001
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True)
        try:
            return float(out.stdout.strip())
        except ValueError:
            return 0.0


def remux(path):
    """A crash-cut WebM (no cues / duration) -> the same file rewritten with -c copy (seekable)."""
    tmp = path + ".fix.webm"
    try:
        _run([_ff(), "-v", "error", "-y", "-i", path, "-c", "copy", "-cues_to_front", "1", tmp], timeout=600)
        os.replace(tmp, path)
        return True
    except (subprocess.SubprocessError, OSError):
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def recover(root=None):
    """Sessions left with recording.lock (the app quit while recording): remux every track, drop the lock."""
    root = root or store.recordings_root()
    out = []
    for lock in sorted(glob.glob(os.path.join(root, "*", "recording.lock"))):
        d = os.path.dirname(lock)
        fixed = [t for t in TRACKS if os.path.exists(os.path.join(d, f"{t}.webm")) and
                 remux(os.path.join(d, f"{t}.webm"))]
        os.remove(lock)
        out.append(dict(dir=d, id=os.path.basename(d), tracks=fixed))
    return out


def attempts(marks, total, n_lines):
    """marks [{t, kind, line}] -> {line: [(start, end), ...]} in recording order."""
    ms = sorted([m for m in marks if m.get("kind") in ("line", "retake") and isinstance(m.get("line"), int)],
                key=lambda m: float(m["t"]))
    out = {}
    if not ms:
        return {0: [(0.0, total)]} if total else {}
    if float(ms[0]["t"]) > 0.5:
        out.setdefault(0, []).append((0.0, float(ms[0]["t"])))
    for i, m in enumerate(ms):
        a = float(m["t"])
        b = float(ms[i + 1]["t"]) if i + 1 < len(ms) else total
        if b - a >= 0.3 and 0 <= m["line"] < max(n_lines, 1):
            out.setdefault(m["line"], []).append((a, b))
    return out


def pick_best(atts, words=None):
    """The last attempt of each line; with words, the last one that has speech, tightened to its words."""
    edl = []
    for line in sorted(atts):
        cands = list(atts[line])
        chosen = cands[-1]
        if words is not None:
            spoken = [(a, b, [w for w in words if a <= w["start"] < b]) for a, b in cands]
            with_words = [x for x in spoken if x[2]]
            if with_words:
                a, b, ws = with_words[-1]
                chosen = (max(a, ws[0]["start"] - 0.15), min(b, ws[-1]["end"] + 0.25))
        edl.append(dict(line=line, start=round(chosen[0], 3), end=round(chosen[1], 3), attempts=len(cands)))
    return edl


def mux(d, sess, out):
    tracks = sess.get("tracks") or {}
    cam = os.path.join(d, (tracks.get("camera") or {}).get("file") or "camera.webm")
    mic = os.path.join(d, (tracks.get("mic") or {}).get("file") or "mic.webm")
    has_cam = os.path.isfile(cam) and os.path.getsize(cam) > 0
    if not has_cam and not tracks.get("screen"):
        raise CreateError("not-found", status=404, what="camera track", id=os.path.basename(d))
    screen = os.path.join(d, (tracks.get("screen") or {}).get("file") or "screen.webm")
    if tracks.get("screen"):
        if not os.path.isfile(screen) or os.path.getsize(screen) == 0:
            raise CreateError("not-found", status=404, what="screen track", id=os.path.basename(d))
        from vstudio import media
        info = media.probe(screen)
        w, h = int(info["w"]), int(info["h"])
        factor = min(1, 1920 / max(w, h))
        w, h = max(2, int(w * factor) // 2 * 2), max(2, int(h * factor) // 2 * 2)
        pw = max(2, int(w * .22) // 2 * 2)
        ph = max(2, int(pw * .75) // 2 * 2)
        gap = max(8, round(w * .015))
        args = [_ff(), "-v", "error", "-y", "-i", screen]
        if has_cam:
            camera_offset = ((tracks.get("camera") or {}).get("start_ms", 0) -
                             (tracks.get("screen") or {}).get("start_ms", 0)) / 1000
            args += ["-itsoffset", f"{camera_offset:.3f}", "-i", cam]
        has_mic = os.path.exists(mic) and os.path.getsize(mic) > 0
        mic_input = 2 if has_cam else 1
        if has_mic:
            off = ((tracks.get("mic") or {}).get("start_ms", 0) - (tracks.get("screen") or {}).get("start_ms", 0)) / 1000
            args += ["-itsoffset", f"{off:.3f}", "-i", mic]
        graph = f"[0:v]scale={w}:{h},setsar=1[{'screen' if has_cam else 'v'}]"
        if has_cam:
            graph += (f";[1:v]scale={pw}:{ph}:force_original_aspect_ratio=increase,crop={pw}:{ph},setsar=1[cam];"
                      f"[screen][cam]overlay=W-w-{gap}:H-h-{gap}:eof_action=pass:repeatlast=0[v]")
        # A screen may carry app playback audio, independently of the raw microphone file.
        # Mix only for the viewing copy; both original recordings remain available for editing.
        screen_audio = info.get("has_audio", False)
        audio_map = f"{mic_input}:a:0" if has_mic else None
        if not has_mic and not screen_audio and has_cam and media.probe(cam).get("has_audio"):
            audio_map = "1:a:0"
        if screen_audio and has_mic:
            # amix consumes samples, not the input timestamp gap. Materialize each
            # capture clock as silence/trim before mixing so late speech stays late.
            graph += (";[0:a:0]aresample=async=1:first_pts=0[screen_audio];"
                      f"[{mic_input}:a:0]aresample=async=1:first_pts=0[mic_audio];"
                      "[screen_audio][mic_audio]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95[a]")
            audio_map = "[a]"
        elif screen_audio:
            audio_map = "0:a:0"
        # Keep the screen as the recording's duration owner even if a device stops.
        # Pad only existing audio; a silent recording must not gain an audio track.
        if audio_map:
            audio_input = audio_map if audio_map.startswith("[") else f"[{audio_map}]"
            graph += f";{audio_input}aresample=async=1:first_pts=0,apad[recording_audio]"
            audio_map = "[recording_audio]"
        args += ["-filter_complex", graph, "-map", "[v]"]
        if audio_map:
            args += ["-map", audio_map]
        args += [
                 # Browser MediaRecorder WebMs often have no duration tag even after a normal Stop. Bound the
                 # mux by the screen's frames, not a zero metadata duration that creates an audio-only empty clip.
                 "-shortest", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                 "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", out]
        _run(args)
        return out
    args = [_ff(), "-v", "error", "-y", "-i", cam]
    has_mic = os.path.exists(mic) and os.path.getsize(mic) > 0
    if has_mic:
        off = ((tracks.get("mic") or {}).get("start_ms", 0) - (tracks.get("camera") or {}).get("start_ms", 0)) / 1000
        args += ["-itsoffset", f"{off:.3f}", "-i", mic, "-map", "0:v:0", "-map", "1:a:0"]
    else:
        args += ["-map", "0:v:0", "-map", "0:a?"]
    args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-ar", "48000", out]
    _run(args)
    return out


def cut(src, edl, out, studio=True):
    work = os.path.join(os.path.dirname(out), "segments")
    os.makedirs(work, exist_ok=True)
    parts = []
    for i, e in enumerate(edl):
        p = os.path.join(work, f"seg{i:03d}.mp4")
        _run([_ff(), "-v", "error", "-y", "-ss", f"{e['start']:.3f}", "-to", f"{e['end']:.3f}", "-i", src,
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac",
              "-ar", "48000", p])
        parts.append(p)
    lst = os.path.join(work, "concat.txt")
    with open(lst, "w") as f:
        f.writelines(f"file '{p}'\n" for p in parts)
    joined = os.path.join(work, "joined.mp4")
    _run([_ff(), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined])
    return _studio(joined, out, studio)


def transcript_words(path, language=None):
    """mlx-whisper (or the configured ASR) -> [{word, start, end}] or None when no ASR is available."""
    try:
        from vstudio import asr
        tr = asr.transcribe(path, language=language)
        # asr.words_of -> [{w, t, te}] (not whisper's word / start / end)
        return [dict(word=w.get("w"), start=float(w["t"]), end=float(w["te"]))
                for w in asr.words_of(tr) if w.get("t") is not None]
    except Exception:  # noqa: BLE001  (no ASR installed: the marks alone decide)
        return None


def prepare(session_dir, out):
    """A recorder session (e.g. a pickup) -> one mp4 with the same sound treatment as a recording (studio sound
    unless the session says ``studio: false``)."""
    d = need_session(session_dir)
    if os.path.exists(os.path.join(d, "recording.lock")):
        recover(os.path.dirname(d))
    sess = store.read_json(os.path.join(d, "session.json"), {}) or {}
    tmp = out + ".mux.mp4"
    mux(d, sess, tmp)
    _studio(tmp, out, sess.get("studio", True) is not False)
    return out


def _studio(src, out, on):
    from vstudio import media
    # A partial capture may contain usable video but no microphone track.
    # Sound processing cannot restore missing audio; preserve the silent video.
    if on and media.probe(src).get("has_audio"):
        from vstudio import studiosound
        studiosound.enhance(src, out, "standard", lufs=-16.0)
        if os.path.abspath(src) != os.path.abspath(out):
            os.remove(src)
    else:
        os.replace(src, out)
    return out


EDGE_KEEP_S = 0.25


def auto_cuts(W, total, kept):
    """The automatic first pass of a recording, as edit ops on the whole take: what is outside the kept attempts
    (``kept`` [(a, b)] in time order) -> ``retake`` cuts when someone spoke there, else ``pause`` cuts (leading /
    trailing silence too, keeping 0.25 s); then the ums (``filler``) and pauses over 0.6 s (shortened to 0.25 s)
    inside what is kept. -> (ops, counts)."""
    from vstudio.project import outputs as O
    from vstudio import cleanup
    ops, n = [], dict(retake=0, filler=0, pause=0)
    kept = sorted((float(a), float(b)) for a, b in kept)
    holes, t = [], 0.0
    for a, b in kept:
        if a > t:
            holes.append((t, a))
        t = max(t, b)
    if t < total:
        holes.append((t, total))
    mid = lambda w: (float(w["t"]) + float(w["te"])) / 2  # noqa: E731
    spans = []
    for a, b in holes:
        spoken = [w for w in W if a <= mid(w) < b]
        lead, trail = a <= 1e-3, b >= total - 1e-3
        s, e = a, b
        if not spoken:                              # silence: keep a breath between lines (none at the very edges)
            s, e = (a if lead else a + EDGE_KEEP_S / 2), (b if trail else b - EDGE_KEEP_S / 2)
        if e - s < 0.3:
            continue
        why = "retake" if spoken else "pause"
        ops.append(dict(op="cut", start=round(s, 3), end=round(e, 3), why=why, no_snap=not spoken))
        spans.append((s, e))
        n[why] += 1
    inside = lambda t: any(a - 1e-3 <= t <= b + 1e-3 for a, b in spans)  # noqa: E731
    for m in O.marks(W):
        if m["kind"] == "filler" and not inside(mid(W[m["i0"]])):
            # ASR can assign a filler an extremely short or overlapping span.
            # Keep it when the shared word-safe cutter cannot remove it; an
            # optional cleanup must not prevent opening the recorded take.
            if cleanup.snap_cut(W, None, float(W[m["i0"]]["t"]), float(W[m["i1"]]["te"])) is None:
                continue
            ops.append(dict(op="cut", words=[m["i0"], m["i1"]], why="filler"))
            n["filler"] += 1
        elif m["kind"] == "pause" and not inside(float(W[m["i0"]]["te"])) and not inside(float(W[m["i1"]]["t"])):
            ops.append(dict(op="cut", gap=m["i0"], keep=EDGE_KEEP_S, why="pause"))
            n["pause"] += 1
    return ops, n


def edit(session_dir, on_event=None):
    """Target ``edit``: see the module doc. -> {ok, session, dir, output (id), file, words, cuts {retake, filler,
    pause}, duration}."""
    from vstudio.project import outputs as O
    from vstudio.project import works as WKS
    d = need_session(session_dir)
    if os.path.exists(os.path.join(d, "recording.lock")):
        recover(os.path.dirname(d))
    sess = store.read_json(os.path.join(d, "session.json"), {}) or {}
    marks = store.read_json(os.path.join(d, "takes.json"), []) or []
    lines = [str(x) for x in sess.get("script") or []]

    def ev(stage, **kw):
        if on_event:
            on_event(dict(event="create.progress", stage=stage, session=os.path.basename(d), **kw))
    rel = "final/recording.mp4"
    out = os.path.join(d, rel)
    done = store.read_json(os.path.join(d, "ingest.json"), {}) or {}
    if done.get("target") == "edit" and done.get("ok") and os.path.isfile(out):
        ev("done")
        return {k: v for k, v in done.items() if k != "target"}       # opened again (Takes): nothing is redone
    ev("mux")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    mux(d, sess, out + ".src.mp4")
    ev("clean")
    _studio(out + ".src.mp4", out, sess.get("studio", True) is not False)
    total = duration(out)
    title = sess.get("title") or sess.get("slug") or os.path.basename(d)
    tracks = [os.path.join(d, (t or {}).get("file") or "") for t in (sess.get("tracks") or {}).values()]
    WKS.touch(d, recipe="talkinghead", title=title, outputs=[rel], sources=[p for p in tracks if os.path.isfile(p)])
    rec_path = WKS.record_path(d)
    wr = store.read_json(rec_path, {}) or {}
    wr["recording"] = dict(session=os.path.basename(d), created=sess.get("created"), script=bool(lines),
                           group=sess.get("group"))
    store.write_json(rec_path, wr)
    ev("transcribe")
    rec, doc = O._load(d, rel)
    W = O.words(doc, required=False) or []
    atts = attempts(marks, total, len(lines)) if marks else {0: [(0.0, total)]}
    kept = [(e["start"], e["end"]) for e in pick_best(atts, [dict(start=w["t"], end=w["te"]) for w in W] if W else None)]
    ops, counts = auto_cuts(W, total, kept) if W else ([], dict(retake=0, filler=0, pause=0))
    if ops and not doc.d["steps"]:
        O.apply_ops(doc, ops, by="auto", note="cleanup")
    res = dict(ok=True, session=os.path.basename(d), dir=d, output=rel, file=out, words=len(W), cuts=counts,
               duration=round(total, 2), transcript=bool(W))
    store.write_json(os.path.join(d, "ingest.json"), dict(res, target="edit"))
    ev("done")
    return res


def ingest(session_dir, target="project:talkinghead", series=None, on_event=None, run=False):
    if target == "edit":
        return edit(session_dir, on_event=on_event)
    d = need_session(session_dir)
    if os.path.exists(os.path.join(d, "recording.lock")):
        recover(os.path.dirname(d))
    sess = store.read_json(os.path.join(d, "session.json"), {}) or {}
    marks = store.read_json(os.path.join(d, "takes.json"), []) or []
    lines = [str(x) for x in sess.get("script") or []]

    def ev(stage, **kw):
        if on_event:
            on_event(dict(event="create.progress", stage=stage, session=os.path.basename(d), **kw))
    # An interrupted handoff may need the same assembly again. Keep its cache
    # independent of the editable work record and invalidate on any input change.
    stamp = []
    if target == "assembled":
        for f in ["session.json", "takes.json", "camera.webm", "mic.webm", "screen.webm",
                  *[(v or {}).get("file") for v in (sess.get("tracks") or {}).values()]]:
            if f and os.path.isfile(os.path.join(d, f)):
                stat = os.stat(os.path.join(d, f))
                stamp.append([f, stat.st_size, stat.st_mtime_ns])
        cached = store.read_json(os.path.join(d, "assembly.json"), {}) or {}
        result = cached.get("result") or {}
        if stamp and cached.get("stamp") == stamp and result.get("assembled") == os.path.join(d, "assembled.mp4") and os.path.isfile(result["assembled"]):
            stat = os.stat(result["assembled"])
            if cached.get("output") == [stat.st_size, stat.st_mtime_ns]:
                ev("done")
                return result
    ev("mux")
    work = os.path.join(d, "work")
    os.makedirs(work, exist_ok=True)
    take = mux(d, sess, os.path.join(work, "take_1.mp4"))
    total = duration(take)
    ev("transcribe")
    words = transcript_words(take, sess.get("language"))
    atts = attempts(marks, total, len(lines))
    edl = pick_best(atts, words)
    if not edl:
        edl = [dict(line=0, start=0.0, end=round(total, 3), attempts=1)]
    ev("clean")
    out = cut(take, edl, os.path.join(d, "assembled.mp4"), studio=sess.get("studio", True) is not False)
    res = dict(ok=True, session=os.path.basename(d), dir=d, assembled=out, duration=round(duration(out), 2),
               lines=[dict(e, text=lines[e["line"]] if e["line"] < len(lines) else "") for e in edl],
               retakes=sum(1 for m in marks if m.get("kind") == "retake"), transcript=words is not None)
    if str(target).startswith("shot:"):
        eid, no = target[5:].split("/")
        from . import jobs
        dst = os.path.join(work, f"{store.need_shot(no)}_rec.mp4")
        shutil.copy2(out, dst)
        res["imported"] = jobs.import_takes(store.need_eid(eid), [dst])["imported"]
    elif target == "assembled":
        stat = os.stat(out)
        store.write_json(os.path.join(d, "assembly.json"), dict(stamp=stamp, result=res, output=[stat.st_size, stat.st_mtime_ns]))
        ev("done")
        return res
    else:
        from vstudio.project.core import Project
        name = sess.get("title") or sess.get("slug") or os.path.basename(d)
        pdir = os.path.join(d, "project")
        ser = None
        if series:
            try:
                from vstudio.project import home as H
                H.load_series(series)
                ser = series
            except Exception:  # noqa: BLE001  (a Create series outside $VSTUDIO_HOME: no series link)
                ser = None
        p = Project.create(pdir, recipe="talkinghead", name=name, inputs={"video": [out]}, series=ser,
                           exist_ok=True, write_agent_files=False)
        res["project_dir"] = p.dir
        if run:
            ev("pilot")
    store.write_json(os.path.join(d, "ingest.json"), res)
    ev("done")
    return res
