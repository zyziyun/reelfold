"""One source clock per pass. The model can only propose bounded edit decisions."""
import json
import math
import os
import re

from .common import need


def number(x, low, high):
    need(type(x) in (float, int) and math.isfinite(x) and low <= x <= high,
         f"Choose a value between {low:g} and {high:g}")
    return x


def inspect(path):
    from vstudio import media
    need(isinstance(path, str) and os.path.isabs(path) and os.path.isfile(path)
         and os.path.splitext(path)[1].lower() in ('.mp4', '.mov', '.mkv', '.webm', '.m4v'),
         "Choose an available video file")
    info = media.probe(path)
    need(info["has_video"] and info["duration"] > 0, "This video has no playable duration")
    stat = os.stat(path)
    return dict(path=path, duration=info["duration"], stamp=f"{stat.st_size}/{stat.st_mtime_ns}")


def decision(n, duration):
    op = n.get("op")
    need(op in ("cut", "speed", "extend", "tilt", "insert"), "Choose an edit for each note")
    start = number(n.get("start"), 0, duration)
    if op == "insert":
        need(n.get("clip"), "Choose a clip to insert")
        return dict(op=op, start=start, clip=n["clip"])
    end = number(n.get("end"), 0, duration)
    need(end - start >= .1 - 1e-8, "Select at least 0.1 seconds")
    item = dict(op=op, start=start, end=end)
    if op == "speed":
        item["value"] = number(n.get("value"), .25, 4)
    if op == "extend":
        item["value"] = number(n.get("value"), .1, 60)
    return item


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


_NUM = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千]+)"
_RANGE = re.compile(rf"(?<![\d:.])({_NUM})\s*(?:秒|s(?:econds?)?)?\s*(?:到|至|–|-|to|à)\s*第?\s*"
                    rf"({_NUM})\s*(?:秒|s(?:econds?|econdes?)?\b)", re.I)


def seconds(value):
    if value[0].isdigit():
        return float(value)
    units = {"十": 10, "百": 100, "千": 1000}
    total, digit = 0, None
    for char in value.replace("两", "二").replace("〇", "零"):
        if char in units:
            total += (digit or 1) * units[char]
            digit = None
        else:
            digit = "零一二三四五六七八九".index(char)
    return total + (digit or 0)


def anchor(note, edit):
    """The model interprets intent. Explicit source times and quantities stay authoritative."""
    text = note["text"]
    ranges = _RANGE.findall(text)
    need(len(ranges) <= 1, "Use a separate note for each range")
    if ranges:
        edit["start"], edit["end"] = map(seconds, ranges[0])
    elif re.search(r"(?:开头|开始|起点)\s*(?:到|至)\s*(?:现在|这里|此处)|from (?:the )?start to (?:here|now)", text, re.I):
        edit.update(start=0, end=note["at"])
    elif note.get("scene") and not re.search(rf"{_NUM}\s*秒|[0-9]:", text):
        edit["start"], edit["end"] = note["scene"]
    if edit.get("op") == "extend":
        delta = re.search(rf"(?:拉长|延长|增加|加长|extend by)\s*({_NUM})\s*(?:秒|s)", text, re.I)
        if delta:
            edit["value"] = seconds(delta[1])
    if edit.get("op") == "speed":
        rate = re.search(rf"(?:调到|速度为|加速到|放慢到|变成|speed to)\s*({_NUM})\s*[倍x×]", text, re.I)
        if rate:
            edit["value"] = seconds(rate[1])


def plan(notes, duration, source=None):
    from vstudio import llm
    pending = [{k: n[k] for k in ("id", "at", "text")} for n in notes if n["op"] == "ai"]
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
        Unsupported, ambiguous, multiple actions, or missing media: op unclear. Never invent other edits."""
        r = llm.complete("output_edit", system, json.dumps(dict(duration=duration, notes=pending),
                         ensure_ascii=False), schema=schema, timeout=120, cli_timeout=120, retries=0, temperature=0)
        payload = r.get("json")
        edits = payload.get("edits") if isinstance(payload, dict) else None
        need(isinstance(edits, list) and len(edits) == len(pending), "Check the AI notes one by one")
        need(all(isinstance(e, dict) and isinstance(e.get("id"), str) for e in edits),
             "Check the AI notes one by one")
        proposed = {e["id"]: e for e in edits}
        need(set(proposed) == {n["id"] for n in pending}, "The AI did not match every note")
        for note in pending:
            anchor(note, proposed[note["id"]])
        # Only the file picker can supply a path.
        need(all(e.get("op") != "insert" for e in edits), "Choose a clip to insert")
    return [decision(proposed.get(n["id"], n), duration) for n in notes]


def timeline(source, edits):
    """Split at original boundaries. Reject conflicting instructions before encoding."""
    spans = sorted((e for e in edits if e["op"] != "insert"), key=lambda e: e["start"])
    inserts = [e for e in edits if e["op"] == "insert"]
    parts = []
    pos = 0

    def plain(end):
        nonlocal pos
        if end > pos:
            parts.append((source, pos, end, 1, False))
        pos = end

    for e in sorted(inserts + spans, key=lambda e: e["start"]):
        need(e["start"] >= pos, "Overlapping edits. Adjust the ranges or move the insertion point.")
        plain(e["start"])
        op = e["op"]
        if op == "insert":
            parts.append((e["clip"], 0, e["clip"]["duration"], 1, False))
            continue
        length = e["end"] - pos
        if op != "cut":
            rate = length / (length + e["value"]) if op == "extend" else e.get("value", 1)
            parts.append((source, pos, e["end"], rate, op == "tilt"))
        pos = e["end"]
    plain(source["duration"])
    need(parts, "Keep at least one shot")
    return parts


def render(source, edits, output):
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
    fps = min(120, base["fps"] or 30)
    cmd = ["ffmpeg", "-filter_complex_threads", "2"]
    graph, labels = [], []
    total = 0
    frames = 0
    mapping = []
    for i, (clip, a, b, rate, tilt) in enumerate(parts):
        path = clip["path"]
        meta = info[path]
        cmd.extend(["-threads", "2", "-ss", f"{a:.8f}", "-t", f"{b-a:.8f}", "-i", path])
        total += (b-a) / rate
        count = max(1, round(total * fps) - frames)
        mapping.append(dict(offset=frames/fps, start=a, rate=rate, inserted=clip is not source))
        frames += count
        length = count / fps
        video = [f"setpts=(PTS-STARTPTS)/{rate:.10f}", media.hdr_to_sdr_args(transfer=meta["transfer"]),
                 f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2",
                 f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2", "setsar=1"]
        if tilt:
            # Rectilinear camera yaw, with a tighter output field to keep edges in frame.
            video.append(f"v360=input=flat:output=flat:ih_fov=90:iv_fov=75:h_fov=70:v_fov=56:yaw=8:w={w}:h={h}")
        video.extend(["format=yuv420p", f"fps={fps:.8f}", "tpad=stop_mode=clone:stop=-1",
                      f"trim=end_frame={count}", "setpts=PTS-STARTPTS"])
        graph.append(f"[{i}:v:0]" + ",".join(filter(None, video)) + f"[v{i}]")
        audio = (f"[{i}:a:0]aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo"
                 if meta["has_audio"] else "anullsrc=r=48000:cl=stereo")
        if rate != 1 and meta["has_audio"]:
            audio += "," + media.atempo_chain(rate)
        graph.append(audio + f",apad,atrim=end={length:.9f},asetpts=PTS-STARTPTS[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    graph.append("".join(labels) + f"concat=n={len(parts)}:v=1:a=1[v][a]")
    media.run(cmd + ["-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]",
                     *media.delivery_args(crf=16, preset="fast"), output])
    result = media.probe(output)
    need(result["has_video"] and result["has_audio"] and abs(result["duration"] - frames/fps) < .15,
         "Could not verify the edited video duration")
    return mapping
