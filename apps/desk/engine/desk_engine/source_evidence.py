"""One local pass over every decoded picture and every second of sound.

Keep image metrics in memory and transcripts local. Source timestamps, not frame number / average
fps, align the two streams. Uncertain intervals stay in the film.
"""
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time

import cv2
import numpy as np

from vstudio import media, shots
from .source_archive import checked


def sound(path, stopped, stream=0):
    cmd = [media.ffmpeg_bin(), "-v", "error", "-nostdin", "-xerror", "-threads", "1", "-i", path,
           "-map", f"0:a:{stream}", "-vn", "-af", "aresample=16000:async=1:first_pts=0",
           "-ac", "1", "-ar", "16000", "-f", "f32le", "-"]
    rows = []
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            while not stopped():
                block = proc.stdout.read(64000)
                if not block:
                    if proc.wait() or not rows:
                        raise ValueError("Incomplete audio scan")
                    return rows
                data = np.frombuffer(block, "<f4")
                power = abs(np.fft.rfft(data * np.hanning(len(data)), 16000)) ** 2
                rms = float(np.mean(data ** 2))
                envelope = np.sqrt(np.mean(np.pad(data, (0, -len(data) % 320)).reshape(-1, 320)**2, axis=1))
                rows.append(dict(envelope=envelope, seconds=len(data)/16000, db=10*math.log10(max(1e-12, rms)),
                                 peak=float(abs(data).max()), rumble=float(power[12:75].sum() /
                                 max(power[12:].sum(), 1)) if rms > .0001 else 0))
        finally:
            if proc.poll() is None:
                proc.terminate()
    return []


def frames(path, info, w, h, stopped):
    """Showinfo describes exactly the frames sent to the raw pipe, including VFR."""
    for vt in ([True, False] if shots._vt_ok(info) else [False]):
        cmd = shots._decode_cmd(path, info, None, w, h, vt)
        cmd[cmd.index("-v")+1] = "info"
        cmd[cmd.index("-vf")+1] += ",showinfo=checksum=0"
        cmd[1:1] = ["-nostats", "-hide_banner", "-xerror", "-threads", "2"]
        cmd[-1:-1] = ["-fps_mode", "passthrough"]
        count = 0
        with tempfile.TemporaryFile() as log, subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=log) as proc:
            try:
                while count % 12 or not stopped():
                    data = proc.stdout.read(w*h*3)
                    if not data:
                        break
                    if len(data) != w*h*3:
                        raise ValueError("Truncated picture")
                    count += 1
                    yield np.frombuffer(data, np.uint8).reshape(h, w, 3)
                if stopped():
                    return
                if proc.wait() or not count:
                    if not count and vt:
                        continue
                    raise ValueError("Incomplete picture scan")
                log.seek(0)
                pts = [float(m[1]) for line in log if (m := re.search(rb"\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:([\d.e+-]+)", line))]
                if len(pts) != count or any(a > b for a, b in zip(pts, pts[1:])):
                    raise ValueError("Invalid frame timestamps")
                yield pts
                return
            finally:
                if proc.poll() is None:
                    proc.terminate()


def analyze(source, info, w, h, stopped, progress):
    from vstudio.face_privacy import detector, detect
    try:
        net = detector()
    except (OSError, ValueError, RuntimeError, cv2.error):
        net = None
    audio_path = str(checked(source["track"])) if source.get("track") else None
    stream = 0 if audio_path else info.get("audio_index", 0)
    audio = sound(audio_path or source["path"], stopped, stream) if audio_path or info["has_audio"] else []
    previous = None
    signals, samples, times = [], [], []
    duration = source["duration"]
    estimate = max(1, round(duration * (info["fps"] or 30)))
    stride = max(1, round(estimate / max(3, min(12, duration/1.25))))
    checks = 0
    from .source_advice import hand_detector, hand_edge
    hands = hand_detector()
    observations = []
    hand_stride = max(1, round((info["fps"] or 30) / 2))
    try:
        for i, frame in enumerate(frames(source["path"], info, w, h, stopped)):
            if isinstance(frame, list):
                times = frame
                break
            gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
            small = cv2.resize(gray, (48, 48), interpolation=cv2.INTER_AREA)
            movement = float(cv2.absdiff(small, previous).mean()) if previous is not None else 0
            previous = small
            if i % stride == stride // 2 and len(samples) < (11 if source.get("pictures") else 12):
                samples.append((i, np.rot90(frame, -source.get("turns", 0)).copy()))
            face = False
            if net is not None and i % 3 == 0:
                view = np.rot90(frame, -source.get("turns", 0))
                face = bool(detect(net, cv2.cvtColor(view, cv2.COLOR_RGB2BGR)))
                checks += 1
            if hands and i % hand_stride == 0 and len(observations) < 12:
                try:
                    view = np.ascontiguousarray(np.rot90(frame, -source.get("turns", 0)))
                    for landmarks in hands.process(view).multi_hand_landmarks or []:
                        edge = hand_edge(landmarks.landmark)
                        if edge:
                            observations.append((i, *edge))
                except (OSError, RuntimeError, ValueError, AttributeError):
                    hands.close()
                    hands = None
            signals.append((float(gray.mean()), cv2.Laplacian(gray, cv2.CV_32F).var(), movement, face, float(gray.std())))
            if i and i % 600 == 0:
                progress(i+1, estimate)
    finally:
        if hands:
            hands.close()
    if stopped():
        return None
    if not times or len(times) != len(signals):
        raise ValueError("Missing video evidence")
    return dict(times=np.asarray(times), signals=np.asarray(signals), audio=audio, checks=checks, hands=observations,
                samples=[(times[i], f) for i, f in samples], stride=stride)


def intervals(evidence, duration):
    """Suggest short faults only. Protect faces and audible material around cuts."""
    times = evidence["times"]
    light, sharp, move, faces, contrast = evidence["signals"].T
    audio = evidence["audio"]
    blurry = (sharp < min(16, np.median(sharp)*.06)) & (contrast < 24)
    blank = ((light < 9) | (light > 248)) & (contrast < 6)
    impaired = blank | blurry
    if np.mean(impaired) > .3 or evidence.get("asr") == "failed":
        return
    breaks = np.flatnonzero(np.diff(np.r_[False, impaired, False]))
    for i, j in breaks.reshape(-1, 2):
        a = 0 if i == 0 else times[i]
        b = times[j] if j < len(times) else duration
        if b-a < min(.45, duration*.09) or b-a > min(duration*.15, 5 if not a or b == duration else 30):
            continue
        if faces[max(0, i-3):j+3].any() or speech(evidence, a, b):
            continue
        if audio:
            lo, hi = max(0, math.floor(a-.2)), math.ceil(min(duration, b+.2))
            if hi > len(audio) or any(x["peak"] > .018 or x["db"] > -48 for x in audio[lo:hi]):
                continue
        yield float(a), float(b)


def beat(rows):
    """20 ms onsets. A steady pulse can also be machinery, never proof of music."""
    if len(rows) < 6:
        return None
    envelope = np.concatenate([r["envelope"] for r in rows])
    onset = np.maximum(0, np.diff(envelope))
    if onset.std() < .0005:
        return None
    onset -= onset.mean()
    scores = [(float(onset[:-lag] @ onset[lag:]), lag) for lag in range(17, 51)]
    value, lag = max(scores)
    if value > .3 * float(onset @ onset):
        return round(3000 / lag)


def transcript(path, duration, stopped, stream=0):
    """Only explicit installed models, no downloads, sidecars or provider fallback."""
    model = next(((backend, os.environ[key]) for backend, key in
                  (("mlx", "VSTUDIO_WHISPER_MLX"), ("faster", "VSTUDIO_WHISPER_FW"))
                  if os.path.isdir(os.environ.get(key, ""))), None)
    if not model:
        return "missing", []
    # Reclaim inference memory between clips and allow a foreground seek to preempt.
    script = """import json, sys
from vstudio.asr import transcribe
path, backend, model, out, stream = sys.argv[1:]
if int(stream):
    from vstudio import media
    wav = out + ".wav"
    media.run(["ffmpeg", "-nostdin", "-i", path, "-map", "0:a:" + stream, "-vn",
               "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav])
    path = wav
result = transcribe(path, language="auto", backend=backend, model=model, cache=False,
                    fix_terms=False, prompt="", word_timestamps=True)
with open(out, "w", encoding="utf-8") as f:
    json.dump([[s["start"], s["end"], s["text"]] for s in result["segments"]], f)
"""
    try:
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "segments.json")
            env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                       PYTHONPATH=os.pathsep.join(sys.path))
            with subprocess.Popen([sys.executable, "-c", script, path, *model, out, str(stream)], env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
                deadline = time.monotonic() + max(120, duration*2)
                while proc.poll() is None:
                    if stopped() or time.monotonic() > deadline:
                        proc.kill()
                        return "failed", []
                    time.sleep(.2)
                if proc.returncode:
                    return "failed", []
            with open(out, encoding="utf-8") as f:
                lines = text_review(json.load(f), duration)
            return ("ready" if lines else "silent"), lines
    except (OSError, ValueError, TypeError):
        return "failed", []


def text_review(segments, duration):
    lines = []
    for a, b, text in segments:
        text = text.strip()
        if not text or not 0 <= a < b or a >= duration:
            continue
        line = dict(start=a, end=min(duration, b), text=text)
        if re.search(r"\b[12]\d{3}|\d{3,4}年|世纪|建于|始于|历史|建成|起源|年代|朝代|century|siècle|founded|built in|history|historic|historia|siglo|fondé|construit", text, re.I):
            line["fact"] = True
        if (lines and lines[-1]["text"] == text) or re.fullmatch(r"[嗯呃啊]+|um+|uh+|euh+", text, re.I):
            line["repeat"] = True
        lines.append(line)
    return lines


def speech(evidence, a, b):
    return any(s["start"] < b+.3 and s["end"] > a-.3 for s in evidence.get("lines", []))


def pacing(evidence, duration):
    """Use source-clock seconds. A change of subject, speech or beat ends a run."""
    times = evidence["times"]
    light, _, motion, faces, contrast = evidence["signals"].T
    audio = evidence["audio"]
    boundaries = np.searchsorted(times, np.arange(math.floor(duration)+1))
    start = None
    for i in range(len(boundaries)):
        valid = False
        if i+1 < len(boundaries) and boundaries[i+1] > boundaries[i]:
            s = slice(boundaries[i], boundaries[i+1])
            valid = (not faces[s].any() and 15 < light[s].min() and light[s].max() < 241
                     and np.median(contrast[s]) > 12 and motion[s].max() < 18
                     and .1 < np.mean(motion[s]) < 5 and not speech(evidence, i, i+1))
            if audio:
                valid = (valid and i < len(audio) and not audio[i].get("pulse")
                         and audio[i]["db"] < (-22 if evidence.get("asr") == "ready" else -42)
                         and abs(audio[i]["db"] - audio[max(0, i-1)]["db"]) < 8)
        if valid and start is None:
            start = i
        if not valid and start is not None:
            if i-start >= 6:
                yield start+.3, i-.3
            start = None


def summarize(evidence, duration):
    audio = evidence["audio"]
    report = dict(frames=len(evidence["times"]), faceChecks=evidence["checks"],
                  audioSeconds=round(sum(r["seconds"] for r in audio), 3),
                  asr=evidence.get("asr", "none"), lines=len(evidence.get("lines", [])))
    if audio:
        power = sum(10**(r["db"]/10)*r["seconds"] for r in audio)
        report.update(db=round(10*math.log10(power/sum(r["seconds"] for r in audio)), 1),
                      rumble=sum(r["rumble"] > .18 for r in audio),
                      peaks=sum(r["peak"] >= .999 for r in audio))
        pulses = []
        for i in range(0, len(audio), 10):
            window = audio[i:i+10]
            bpm = beat(window)
            if bpm:
                pulses.append(dict(start=i, end=min(duration, i+10), bpm=bpm))
                for r in window:
                    r["pulse"] = True
        report["pulses"] = pulses
    # Align concise, local context to source PTS. Keep raw pictures, PCM and full
    # per-frame arrays out of the persisted batch and the model request.
    windows = []
    times = evidence["times"]
    for start in range(0, math.ceil(duration), 10):
        end = min(start+10, duration)
        i, j = np.searchsorted(times, (start, end))
        if i >= j:
            continue
        light, sharp, move, faces, _ = evidence["signals"][i:j].T
        window = dict(start=start, end=end, frames=int(j-i), brightness=round(float(light.mean()), 1),
                      brightnessRange=[round(float(light.min()), 1), round(float(light.max()), 1)],
                      movement=round(float(move.mean()), 2), faceDetected=bool(faces.any()))
        rows = audio[start:start+10]
        if rows:
            # Distinguish continuous background from a possible musical pulse.
            # A rhythmic machine or applause can produce the same evidence.
            envelope = np.concatenate([r["envelope"] for r in rows])
            floor = 20*math.log10(max(1e-6, float(np.percentile(envelope, 15))))
            window.update(backgroundDb=round(floor, 1), db=round(10*math.log10(sum(10**(r["db"]/10) for r in rows)/len(rows)), 1),
                          rumbleSeconds=sum(r["rumble"] > .18 for r in rows),
                          bpm=next((p["bpm"] for p in report["pulses"] if p["start"] == start), None))
            if window["bpm"] and floor > -58:
                window["possibleMusic"] = True
        windows.append(window)
    report["windows"] = windows
    if audio:
        report["backgroundDb"] = round(float(np.median([w["backgroundDb"] for w in windows
                                                         if "backgroundDb" in w] or [-120])), 1)
        for pulse in report["pulses"]:
            if any(w["start"] == pulse["start"] and w.get("possibleMusic") for w in windows):
                pulse["possibleMusic"] = True
    return report
