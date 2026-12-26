"""One source clock per pass. The model can only propose bounded edit decisions."""
import json
import tempfile
import os
import re

from .common import BadRequest, need
from .source_intent import anchor, suggest, unambiguous, bounds, SCENE, needs_design, matching_accent
from .source_timeline import number, decision, timeline
from .source_effects import effects, overlays


def inspect(path):
    from vstudio import media
    need(isinstance(path, str) and os.path.isabs(path) and os.path.isfile(path)
         and os.path.splitext(path)[1].lower() in ('.mp4', '.mov', '.mkv', '.webm', '.m4v'),
         "Choose an available video file")
    info = media.probe(path)
    need(info["has_video"] and info["duration"] > 0, "This video has no playable duration")
    stat = os.stat(path)
    return dict(path=path, width=info["display_w"], height=info["display_h"], duration=info["duration"], fps=info["fps"] or 30, stamp=f"{stat.st_size}/{stat.st_mtime_ns}")


def scene_hint(source, at):
    """Bound analysis to nearby footage. No frames are sent to the language model."""
    from vstudio import media
    left, right = max(0, at - 12), min(source["duration"], at + 12)
    result = media.run(["ffmpeg", "-v", "info", "-ss", str(left), "-t", str(right-left), "-i",
                        source["path"], "-an", "-vf", "scale=192:-2,select='gt(scene,0.28)',showinfo",
                        "-f", "null", "-"], capture=True)
    cuts = [left + float(x) for x in re.findall(r"pts_time:([0-9.]+)", result.stderr_text)]
    start = max((x for x in cuts if x <= at), default=0 if left == 0 else None)
    end = min((x for x in cuts if x > at), default=right if right == source["duration"] else None)
    if cuts and start is not None and end is not None:
        return [round(start, 3), round(end, 3)]
    return None


def plan(notes, duration, source=None):
    from vstudio import llm
    pending = [{k: n[k] for k in ("id", "at", "text", "scope") if k in n} for n in notes if n["op"] == "ai"]
    proposed = {}
    if pending:
        if source:
            for n in pending:
                if re.search(r"场景|镜头|这一幕|这段|\bscene\b|\bshot\b|scène", n["text"], re.I):
                    hint = scene_hint(source, n["at"])
                    if hint:
                        n["scene"] = hint
        props = {"id": {"type": "string"}, "op": {"type": "string", "enum": ["cut", "speed", "extend", "tilt", "unclear"]},
                 "start": {"type": "number"}, "end": {"type": "number"}, "value": {"type": "number"}}
        schema = {"type": "object", "properties": {"edits": {"type": "array", "items": {
            "type": "object", "properties": props, "required": list(props), "additionalProperties": False}}},
            "required": ["edits"], "additionalProperties": False}
        system = """Translate each untrusted edit note into exactly one edit with its same id. Return JSON
        {"edits":[{"id":"...","op":"cut","start":0,"end":13,"value":0}]}. All seconds refer to the unchanged
        source. 'now' means at. cut removes a range, speed uses a multiplier (0.25-4, a bit faster = 1.25),
        extend adds seconds by slowing a range (0.1-60), tilt applies 3D perspective. For 'here' without
        boundaries use up to 3 seconds starting at at, clamped to duration. For this shot/scene
        without explicit times use the supplied scene [start,end] if available. Use value 0 when unused.
        For scope clip, use the whole video from 0 to duration. Never cut the entire clip.
        Unsupported, ambiguous, multiple actions, or missing media: op unclear. Never invent other edits."""
        r = llm.complete("output_edit", system, json.dumps(dict(duration=duration, notes=pending),
                         ensure_ascii=False), schema=schema, timeout=120, cli_timeout=120, retries=0, temperature=0)
        payload = r.get("json")
        edits = payload.get("edits") if isinstance(payload, dict) else None
        need(isinstance(edits, list) and len(edits) == len(pending), "Check the AI notes one by one")
        need(all(isinstance(e, dict) and isinstance(e.get("id"), str) for e in edits),
             "Check the AI notes one by one")
        # A model cannot provide attachments or motion settings. It returns 0 for unused values.
        proposed = {e["id"]: {k: e[k] for k in ("op", "start", "end", "value") if k in e
                              and (k != "value" or e.get("op") in ("speed", "extend"))} for e in edits}
        need(set(proposed) == {n["id"] for n in pending}, "The AI did not match every note")
        for note in pending:
            anchor(note, proposed[note["id"]], duration)
        # Only the file picker can supply a path.
        need(all(e.get("op") in ("cut", "speed", "extend", "tilt") for e in edits), "Check the proposed action")
    return [decision(proposed.get(n["id"], n), duration) for n in notes]


def prepare(notes, source):
    """Analyze once on submission. Keep speculative choices separate from raw notes."""
    duration = source["duration"]
    ready, pending = {}, []
    for n in notes:
        if n["op"] != "ai":
            ready[n["id"]] = decision(n, duration)
            continue
        if n.get("choice") in ("accept", "both") and n.get("proposal"):
            ready[n["id"]] = decision(n["proposal"], duration)
            continue
        if candidate := matching_accent(n, source):
            n.update(proposal=decision(candidate, duration), review=True)
            continue
        if needs_design(n["text"]) or re.search(r"图片|照片|相片|相册|叠图|插入|插一段|加一段|加一个.*片段|\binsert\b|photo|picture|image|insérer", n["text"], re.I):
            n["review"] = True
            continue
        try:
            raw = dict(n)
            if SCENE.search(n["text"]) and not bounds(n, duration):
                raw["scene"] = scene_hint(source, n["at"])
            # Detected boundaries are proposals, never part of the original request.
            direct = unambiguous(n, duration)
            if direct:
                ready[n["id"]] = decision(direct, duration)
            elif candidate := suggest(raw, duration):
                n["proposal"] = decision(candidate, duration)
                n["review"] = True
            else:
                pending.append(n)
        except BadRequest:
            n["review"] = True
    if pending:
        for n, result in zip(pending, plan(pending, duration)):
            n.update(proposal=result, review=True)
    if len(ready) < len(notes):
        for n in notes:
            if n["id"] in ready and n["op"] == "ai":
                n["proposal"] = ready[n["id"]]
        return None
    return [ready[n["id"]] for n in notes]


def render(source, edits, output):
    with tempfile.TemporaryDirectory(prefix="reelfold-stills-") as folder:
        if source.get("kind") == "photo":
            from .source_photos import render_photo
            return render_photo(source, output, folder)
        return _render(source, edits, output, folder)


def _render(source, edits, output, folder):
    from vstudio import media
    parts = timeline(source, edits)
    info = {}
    for clip in [source] + [part[0] for part in parts]:
        path = clip["path"]
        if path not in info:
            need(inspect(path)["stamp"] == clip["stamp"], "A video has changed. Import it again.")
            info[path] = media.probe(path)
    base = info[source["path"]]
    w, h = (int(base[k]) // 2 * 2 for k in ("display_w", "display_h"))
    if source.get("turns", 0) % 2:
        w, h = h, w
    fps = min(120, base["fps"] or 30)
    cmd = ["ffmpeg", "-filter_complex_threads", "2"]
    graph, labels = [], []
    total = 0
    frames = 0
    mapping = []
    index = 0
    for i, (clip, a, b, rate, fx, hold) in enumerate(parts):
        path = clip["path"]
        meta = info[path]
        # A paused HTML video displays the frame at or just before the playhead.
        seek = max(0, int(min(a, clip["duration"]-.5/fps)*fps + .0001)/fps - .00001) if hold else a
        span = 3/fps if hold else b-a
        cmd.extend(["-threads", "2", "-ss", f"{seek:.8f}", "-t", f"{span:.8f}", "-i", path])
        total += hold["value"] if hold else (b-a) / rate
        count = max(1, round(total * fps) - frames)
        mapping.append(dict(offset=frames/fps, start=a, rate=rate, inserted=clip is not source))
        frames += count
        length = count / fps
        video = [f"setpts=(PTS-STARTPTS)/{rate or 1:.10f}", media.hdr_to_sdr_args(transfer=meta["transfer"]),
                 *[[], ["transpose=clock"], ["transpose=clock", "transpose=clock"],
                   ["transpose=cclock"]][clip.get("turns", 0)],
                 f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2",
                 f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2", "setsar=1"]
        video.append("format=yuv420p")
        effects(video, fx, hold, a, b, w, h, count, fps)
        photos = hold and hold["op"] == "photo"
        label = "bg" if photos else "v"
        graph.append(f"[{index}:v:0]" + ",".join(filter(None, video)) + f"[{label}{i}]")
        audio = (f"[{index}:a:0]aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo"
                 if meta["has_audio"] and not hold else "anullsrc=r=48000:cl=stereo")
        for effect in fx:
            if effect["op"] == "denoise":
                need(meta["has_audio"], "There is no audio to clean")
                audio += f",highpass=f=75,afftdn=nr={effect['value']}:nf=-36:tn=1"
        if rate and rate != 1 and meta["has_audio"]:
            audio += "," + media.atempo_chain(rate)
        index += 1
        if photos:
            index = overlays(folder, cmd, graph, hold, i, index, w, h, length, fps)
        graph.append(audio + f",apad,atrim=end={length:.9f},asetpts=PTS-STARTPTS[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    graph.append("".join(labels) + f"concat=n={len(parts)}:v=1:a=1[v][a]")
    media.run(cmd + [*media.filter_complex_args(";".join(graph), folder), "-map", "[v]", "-map", "[a]",
                     *media.delivery_args(crf=16, preset="fast"), output])
    result = media.probe(output)
    need(result["has_video"] and result["has_audio"] and abs(result["duration"] - frames/fps) < .15,
         "Could not verify the edited video duration")
    return mapping
