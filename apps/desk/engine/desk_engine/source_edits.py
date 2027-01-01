"""One source clock per pass. The model can only propose bounded edit decisions."""
import json
import tempfile
import os
import re

from .source_archive import checked
from .common import BadRequest, need
from .source_intent import anchor, frame_cut, frame_repair, suggest, unambiguous, bounds, SCENE, ATTACHMENT, needs_design, matching_accent
from .source_timeline import number, decision, timeline
from .source_effects import effects, overlays
from . import source_proposals as proposals


def review_info(path):
    """Some phone MOVs put an unsupported spatial track before the stereo mix."""
    from vstudio import media
    info = media.probe(path)
    if info["has_audio"] and info.get("acodec") in (None, "", "unknown"):
        probe = media.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                           "stream=codec_name,channels,sample_rate", "-of", "json", path], capture=True)
        for i, stream in enumerate(json.loads(probe.stdout_text).get("streams", [])):
            codec = stream.get("codec_name")
            if codec and codec != "unknown" and int(stream.get("channels") or 0) > 0:
                info.update(audio_index=i, acodec=codec, channels=int(stream["channels"]),
                            sample_rate=int(stream.get("sample_rate") or 0))
                break
    return info


def _video_info(path):
    need(isinstance(path, str) and os.path.isabs(path) and os.path.isfile(path)
         and os.path.splitext(path)[1].lower() in ('.mp4', '.mov', '.mkv', '.webm', '.m4v'),
         "Choose an available video file")
    return review_info(path)


def inspect(path, info=None):
    if info is None:
        info = _video_info(path)
    need(info["has_video"] and info["duration"] > 0, "This video has no playable duration")
    stat = os.stat(path)
    return dict(path=path, hasAudio=info["has_audio"], width=info["display_w"], height=info["display_h"], duration=info["duration"], fps=info["fps"] or 30, stamp=f"{stat.st_size}/{stat.st_mtime_ns}")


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
                for hint in (source.get("scan") or {}).get("hints", []):
                    if hint["reason"] == "horizon" and hint["edit"]["start"] <= n["at"] < hint["edit"]["end"]:
                        n["correction"] = hint["edit"]["value"]
        r = llm.complete("output_edit", proposals.SYSTEM, json.dumps(dict(duration=duration, notes=pending),
                         ensure_ascii=False), schema=proposals.schema(len(pending)), timeout=120, cli_timeout=120,
                         retries=0, temperature=0)
        payload = r.get("json")
        edits = payload.get("edits") if isinstance(payload, dict) else None
        need(isinstance(edits, list) and len(edits) == len(pending), "Check the AI notes one by one")
        need(all(isinstance(e, dict) and isinstance(e.get("id"), str) for e in edits),
             "Check the AI notes one by one")
        by_id = {e["id"]: e for e in edits}
        need(set(by_id) == {n["id"] for n in pending}, "The AI did not match every note")
        for note in pending:
            key = note["id"]
            proposed[key] = proposals.proposal(note, by_id[key], duration)
    return [proposed[n["id"]] if n["op"] == "ai" else decision(n, duration) for n in notes]


def prepare(notes, source):
    """Analyze once on submission. Keep speculative choices separate from raw notes."""
    duration = source["duration"]
    ready, pending, scenes = {}, [], {}
    for n in notes:
        if n["op"] != "ai":
            ready[n["id"]] = decision(n, duration)
            continue
        if n.get("choice") in ("accept", "both") and n.get("proposal"):
            ready[n["id"]] = decision(n["proposal"], duration)
            continue
        if n.get("request") or (n.get("fromModel") and n.get("proposal") and n.get("choice") != "original"):
            n["review"] = True
            continue
        try:
            if candidate := matching_accent(n, source):
                n.update(proposal=decision(candidate, duration), review=True)
                continue
        except BadRequest:
            n["review"] = True
            continue
        if needs_design(n["text"]) or ATTACHMENT.search(n["text"]):
            n["review"] = True
            continue
        try:
            if repair := frame_repair(n, source):
                n.update(proposal=decision(repair, duration), review=True)
                continue
            direct = frame_cut(n, source) or unambiguous(n, duration)
            if direct:
                ready[n["id"]] = decision(direct, duration)
                continue
            # Reuse the same local scene analysis for notes on one frame.
            raw = dict(n)
            if SCENE.search(n["text"]) and not bounds(n, duration):
                if n["at"] not in scenes:
                    scenes[n["at"]] = scene_hint(source, n["at"])
                raw["scene"] = scenes[n["at"]]
            if candidate := suggest(raw, duration):
                n["proposal"] = decision(candidate, duration)
                n["review"] = True
            else:
                pending.append(n)
        except BadRequest:
            n["review"] = True
    if pending:
        for n, result in zip(pending, plan(pending, duration)):
            if result["op"] in ("photo", "insert"):
                n.update(request=result, review=True)
            else:
                n.update(proposal=result, review=True, fromModel=True)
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
            return render_photo(source, output, folder, edits)
        return _render(source, edits, output, folder)


def _render(source, edits, output, folder):
    from vstudio import media
    parts = timeline(source, edits)
    info = {}
    for clip in [source] + [part[0] for part in parts]:
        path = clip["path"]
        if path not in info:
            info[path] = _video_info(path)
        need(inspect(path, info[path])["stamp"] == clip["stamp"], "A video has changed. Import it again.")
    base = info[source["path"]]
    main_audio = f"0:a:{base.get('audio_index', 0)}"
    # Always derive output from the decoded source, never the screening thumbnail.
    w, h = (int(base[k]) // 2 * 2 for k in ("display_w", "display_h"))
    if source.get("turns", 0) % 2:
        w, h = h, w

    def native(info):
        return (info["display_w"], info["display_h"]) == (w, h)

    track = checked(source["track"]) if source.get("track") else None
    separate = bool(track) or any(edit["op"] == "separate" for edit in edits)
    need(not separate or track or base["has_audio"], "There is no audio to separate")
    with_audio = any((clip.get("track") or info[clip["path"]]["has_audio"]) and not hold
                                    for clip, _, _, _, _, hold in parts)
    audio_path = os.path.splitext(output)[0] + ".m4a"
    # Whole-clip noise removal leaves the picture and the source clock
    # untouched. Preserve compressed frames unless a cover must be applied.
    if (not separate and not source.get("turns") and not source.get("firstCover") and len(edits) == 1
            and edits[0]["op"] == "denoise" and edits[0]["start"] == 0
            and edits[0]["end"] == source["duration"] and base["has_audio"]
            and base["vcodec"] == "h264" and base["pix_fmt"] == "yuv420p"
            and not base["hdr"] and not base["rotation"]
            and source["path"].lower().endswith((".mp4", ".mov", ".m4v"))):
        audio = ("aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo,"
                 f"highpass=f=75,afftdn=nr={edits[0]['value']}:nf=-36:tn=1")
        media.run(["ffmpeg", "-i", source["path"], "-map", "0:V:0", "-map", main_audio,
                   "-c:v", "copy", "-af", audio, "-c:a", "aac", "-b:a", "192k",
                   "-map_metadata", "-1", "-map_chapters", "-1", "-movflags", "+faststart", output])
        result = media.probe(output)
        if (result["has_video"] and native(result) and result["has_audio"]
                and abs(result["duration"] - base["duration"]) < .08):
            return [dict(offset=0, start=0, rate=1, inserted=False)], result
        os.remove(output)
    if (separate and not track and len(edits) == 1 and not source.get("turns")
            and base["vcodec"] == "h264" and base["acodec"] == "aac"
            and source["path"].lower().endswith((".mp4", ".mov", ".m4v"))):
        # Plain demux: avoid a generation of loss and a full video encode.
        media.run(["ffmpeg", "-i", source["path"], "-map", "0:V:0", "-c:v", "copy", "-an",
                   "-movflags", "+faststart", output, "-map", main_audio, "-c:a", "copy", "-vn", audio_path])
        picture, sound = media.probe(output), media.probe(audio_path)
        if (picture["has_video"] and native(picture) and not picture["has_audio"] and sound["has_audio"] and not sound["has_video"]
                and abs(picture["duration"] - sound["duration"]) < .08
                and abs(picture["duration"] - base["duration"]) < .08):
            return [dict(offset=0, start=0, rate=1, inserted=False)], picture
        # Rebuild unequal streams against the source clock.
        os.remove(output)
        os.remove(audio_path)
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
        has_audio = meta["has_audio"]
        stream = meta.get("audio_index", 0)
        sound = track if clip is source else checked(clip["track"]) if clip.get("track") else None
        if sound and not hold:
            # Follow the same cuts and timing as the silent video on later passes.
            index += 1
            cmd.extend(["-ss", f"{seek:.8f}", "-t", f"{span:.8f}", "-i", str(sound)])
            has_audio = True
            stream = 0
        audio = (f"[{index}:a:{stream}]aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo"
                 if has_audio and not hold else "anullsrc=r=48000:cl=stereo")
        for effect in fx:
            if effect["op"] == "denoise":
                need(has_audio, "There is no audio to clean")
                audio += f",highpass=f=75,afftdn=nr={effect['value']}:nf=-36:tn=1"
        if rate and rate != 1 and has_audio:
            audio += "," + media.atempo_chain(rate)
        index += 1
        if photos:
            index = overlays(folder, cmd, graph, hold, i, index, w, h, length, fps)
        if with_audio:
            graph.append(audio + f",apad,atrim=end={length:.9f},asetpts=PTS-STARTPTS[a{i}]")
        labels.append(f"[v{i}]" + (f"[a{i}]" if with_audio else ""))
    cover = source.get("firstCover")
    label = "[body]" if cover else "[v]"
    graph.append("".join(labels) + f"concat=n={len(parts)}:v=1:a={int(with_audio)}" + label + ("[a]" if with_audio else ""))
    if cover:
        # Keep the selected cover outside all edits. Replace frame zero only.
        cmd.extend(["-i", cover])
        graph.append(f"[{index}:v:0]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                     f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1[cover]")
        graph.append("[body][cover]overlay=enable='eq(n,0)':eof_action=pass[v]")
    cmd.extend([*media.filter_complex_args(";".join(graph), folder), "-map", "[v]"])
    if separate:
        cmd.extend([*media.delivery_args(crf=16, preset="fast", audio=False), output,
                    "-map", "[a]", "-vn", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", audio_path])
    else:
        if with_audio:
            cmd.extend(["-map", "[a]"])
        cmd.extend([*media.delivery_args(crf=16, preset="fast", audio=with_audio), output])
    media.run(cmd)
    result = media.probe(output)
    if separate:
        sound = media.probe(audio_path)
        need(sound["has_audio"] and not sound["has_video"] and abs(sound["duration"] - result["duration"]) < .08,
             "Could not verify the separated audio")
    need(result["has_video"] and native(result), "Edited video resolution differs from the original")
    need(result["has_audio"] == (with_audio and not separate) and abs(result["duration"] - frames/fps) < .15,
         "Could not verify the edited video duration")
    return mapping, result
