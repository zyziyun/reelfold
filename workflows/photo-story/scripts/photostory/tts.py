#!/usr/bin/env python3
"""TTS narration -> <TTS.dir>/uNN.wav + timing.json (per-cue start/end from word timestamps).
Engines: OpenAI (default) or "clone" = your own voice cloned from a reference recording (Qwen3-TTS via
mlx-audio, offline, Apple Silicon):  VOICE = dict(engine="clone")  + persona.local.yaml tts.clone.ref_wav/ref_text
(or VOICE ref_wav= / ref_text= pointing OUTSIDE the repo; never commit your voice).

    python3 tts.py spec.py --sample            # one line in a few voices -> <dir>/samples/
    python3 tts.py spec.py                      # all units (cached by text+voice+instructions)
    python3 tts.py spec.py 3 7                  # only units 3 and 7

Reads OPENAI_API_KEY from the environment only (openai engine). Voice / model / instructions from spec TTS
(spec VOICE is merged over TTS). Clone takes: seed 1000*unit+try, 4 tries, RMS-levelled to -20 dBFS, and a
speech-rate sanity check (< 1.6 or > 4.2 words/s = stuck or garbled -> score -0.2).
Each unit is synthesised up to 3x and transcribed; the take whose words best match the script wins
(>= 0.93 stops early). Synthesis: ``vstudio.tts.synth`` (OpenAI engine, 48 kHz mono wav); transcription:
``vstudio.asr.transcribe`` (mlx_whisper -> faster_whisper -> OpenAI whisper-1); cue timing:
``vstudio.asr.align_script``. The chosen take per unit is cached in <dir>/cache/ by text+voice+model+instructions.
"""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4] / "lib"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import argparse
import difflib
import hashlib
import importlib.util
import json
import os
import re

import numpy as np
import soundfile as sf

from vstudio import asr, tts as vtts

from photostory.ctx import Ctx, load_spec
from photostory.timeline import tts_dir

DEFAULTS = dict(voice="marin", model="gpt-4o-mini-tts", tries=3, good=0.93, use_say=False,
                instructions="Voice: a warm, articulate narrator telling a friend a story. Tone: curious, gently "
                             "enthusiastic, never salesy. Pacing: calm and clear, slightly slower than conversation.",
                sample_voices=None, language="en")

# Share the same multilingual matching units as the caption timing pass.
norm = asr.alignment_tokens
OPENAI_VOICES = {"alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse",
                 "marin", "cedar"}


def narration_texts(chunks, say, language):
    """The words the narrator speaks for one unit's (en, zh) cues: the 中文 when the narration is Chinese
    (TTS language "zh"), else the primary slot; spoken overrides never change display text."""
    if str(language).lower().replace("_", "-").split("-")[0] == "zh":
        zh = [(z or e).replace("**", "") for e, z in chunks]
        return [spoken(text, say, cjk=True) for text in zh], zh
    return [spoken(en, say) for en, zh in chunks], [en.replace("**", "") for en, zh in chunks]


def spoken(en, say, cjk=False):
    s = en.replace("**", "")
    # Chinese prose need not put spaces around Latin terms. Still protect
    # larger Latin identifiers (API must not replace the middle of CAPITable).
    boundary = r"A-Za-z0-9_" if cjk else r"\w"
    for k in sorted(say, key=len, reverse=True):
        s = re.sub(rf"(?<![{boundary}]){re.escape(k)}(?![{boundary}])", lambda _: say[k], s)
    return s


def trim(a, sr, thr=0.012, pad=0.06):
    idx = np.where(np.abs(a) > thr)[0]
    if not len(idx):
        return a
    s, e = max(0, idx[0] - int(pad * sr)), min(len(a), idx[-1] + int(pad * sr))
    return a[s:e]


def best_align(variants, words, dur):
    """Align the variant (spoken forms vs display text) whose tokens best match the transcript."""
    got = [t for wd, _, _ in words for t in norm(wd)]
    v = max(variants, key=lambda tx: difflib.SequenceMatcher(None, norm(" ".join(tx)), got).ratio())
    return asr.align_script(v, words, dur)


def asr_words(path, cfg):
    """Word timestamps [(word, start, end)] of one take via vstudio.asr (no sidecar cache, no term fixes:
    alignment wants the raw words). Spec TTS ``whisper`` / ``faster_model`` override the backend model."""
    has = lambda m: importlib.util.find_spec(m) is not None
    model = cfg.get("whisper") if has("mlx_whisper") else cfg.get("faster_model") if has("faster_whisper") else None
    tr = asr.transcribe(path, language=cfg["language"].replace("_", "-").split("-")[0], model=model, cache=False, fix_terms=False)
    return [(w["w"], w["t"], w["te"]) for w in tr["words"]]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec")
    ap.add_argument("units", nargs="*", type=int, help="only these unit indices")
    ap.add_argument("--voice", help="override TTS voice")
    ap.add_argument("--speaker", help="the cast voice (vstudio.voicecast: a Qwen3-TTS / Kokoro speaker); wins over --voice")
    ap.add_argument("--style", help="the cast delivery instruction (Qwen3-TTS instruct; Kokoro has none)")
    ap.add_argument("--sample", action="store_true", help="synthesise one line in several voices")
    ap.add_argument("--engine", choices=["auto", "openai", "kokoro", "qwen", "clone", "system"],
                    help="override VOICE/TTS engine (auto: OpenAI with its key, else the free local voice)")
    a = ap.parse_args()

    if a.voice and a.voice.lstrip().startswith("{"):
        a.voice = None                        # a recorded cast ({engine, speaker, ...}) comes as --speaker / --style
    if a.speaker:
        a.voice = a.speaker
    spec = load_spec(a.spec)
    C = Ctx(spec)
    cfg = dict(DEFAULTS)
    cfg.update(getattr(spec, "TTS", {}) or {})
    cfg.update(getattr(spec, "VOICE", {}) or {})
    cfg["language"] = str(cfg["language"]).strip().lower().replace("_", "-")
    engine = a.engine if a.engine and a.engine != "auto" else cfg.get("engine") or "auto"
    if engine == "auto":
        engine = vtts.english_engine() if cfg["language"].split("-")[0] == "en" else vtts.available_engine()
    if cfg["language"].split("-")[0] == "zh" and vtts.prefs().get("zh_engine") == "system" and not (a.voice or a.speaker):
        engine = "system"
    clone = engine == "clone"
    local = engine not in ("openai", "clone")
    if clone:
        user_cfg = {**(getattr(spec, "TTS", {}) or {}), **(getattr(spec, "VOICE", {}) or {})}
        cfg["tries"] = user_cfg.get("tries", 4)
        lang = cfg.get("tts_language") or cfg["language"]
        um = user_cfg.get("model")
        um = um if um and not str(um).startswith(("gpt-", "tts-")) else None   # an OpenAI model name is not ours
        cc = vtts.clone_config(C.path(cfg.get("ref_wav")) if cfg.get("ref_wav") else None, cfg.get("ref_text"),
                               um, lang)
        cfg["model"] = cc["model"]
        print(f"clone voice: ref {os.path.basename(cc['ref_wav'])} ({cc['ref_hash']}), model {cc['model']}, {lang}")
    elif engine == "openai" and not os.environ.get("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY is not set in the environment")
    picked_zh = str(a.voice or cfg.get("voice") or "").startswith(("zf_", "zm_"))   # she named a Kokoro Chinese voice
    if cfg["language"].split("-")[0] == "zh" and engine == "kokoro" and not picked_zh:
        engine = vtts.zh_engine(engine)       # the free Chinese voice (qwen) when it is on this computer
    if cfg["language"].split("-")[0] == "zh" and engine == "kokoro" and not (picked_zh or vtts.zh_local_opt_in()):
        # the built-in Chinese voice is opt-in (it sounds robotic): the English lines are narrated, the 中文
        # subtitles still lead (Ctx.ZH_LEAD reads the spec's TTS language)
        print("note: " + vtts.ZH_LOCAL_NOTE["en"], flush=True)
        cfg["language"] = "en"
    voice = a.voice or cfg["voice"]
    explicit_voice = a.voice or a.speaker or (getattr(spec, "VOICE", {}) or {}).get("voice") or (getattr(spec, "TTS", {}) or {}).get("voice")
    if cfg["language"].split("-")[0] not in ("en", "zh") and engine != "system" and not explicit_voice:
        from vstudio.narration import voice_plan
        plan = voice_plan(cfg["language"], engine)
        voice = plan.get("voice")
    if engine == "system" and (not explicit_voice or explicit_voice in OPENAI_VOICES):
        voice = vtts.system_speaker(cfg["language"])
    if engine == "qwen" and str(voice or "").lower() not in vtts.QWEN_ZH_VOICES:
        voice = None                          # a Kokoro / OpenAI voice name means nothing to the Chinese voice
    if local and (not voice or voice in OPENAI_VOICES):   # an OpenAI voice name means nothing to the local voice
        voice = vtts.zh_voice(engine) if cfg["language"].split("-")[0] == "zh" else None
        voice = voice or vtts.DEFAULT_VOICE.get(engine)
    if local:
        cfg["tries"] = 1                      # a local voice says a line the same way every time: one take
    style = (a.style or cfg.get("style") or "").strip() or None if engine == "qwen" else None
    print(f"voice: {engine} {voice} ({cfg['language']})" + (f" style: {style}" if style else ""), flush=True)
    say_tts = dict(getattr(spec, "SAY_TTS", {}) or {})          # SAY_TTS: the drafter's respellings
    if engine == "kokoro":   # only Kokoro consumes this phoneme lexicon; other engines need their respellings
        from vstudio import kokoro_lexicon
        say_tts = {k: v for k, v in say_tts.items() if not kokoro_lexicon.known(k)}
    say = dict(getattr(spec, "SAY", {}) or {}, **say_tts)
    out = tts_dir(C)
    os.makedirs(os.path.join(out, "cache"), exist_ok=True)
    tmp = os.path.join(out, "cache", "_take.wav")

    def synth(text, v, path, fresh=False, seed=None):
        # fresh=True forces a new take (retries); the first take may come from the vstudio TTS cache
        if clone:   # each seed is its own cached take, so retries never repeat the same take
            vtts.synth(text, engine="clone", ref_wav=cc["ref_wav"], ref_text=cc["ref_text"], model=cc["model"],
                       language=cc["language"], seed=seed, out=path)
        elif local:
            vtts.synth(text, engine=engine, voice=v, speed=float(cfg.get("speed") or 1.0), out=path,
                       cache=not fresh, instructions=style, language=cfg["language"])
        else:
            vtts.synth(text, engine="openai", voice=v, instructions=cfg["instructions"], model=cfg["model"],
                       out=path, cache=not fresh, language=cfg["language"])
        x, sr = sf.read(path, dtype="float32")
        x = x.mean(1) if x.ndim > 1 else x
        if clone:     # level every take to ~-20 dBFS RMS (cloned takes vary a lot in level)
            x = np.clip(x * (10 ** (-20 / 20) / (np.sqrt(np.mean(x ** 2)) + 1e-9)), -0.98, 0.98)
        return x, sr

    if a.sample:
        os.makedirs(os.path.join(out, "samples"), exist_ok=True)
        sample = cfg.get("sample_line")
        chunks = [(sample, sample)] if sample else spec.SCRIPT[0][1]
        texts, disp = narration_texts(chunks, say, cfg["language"])
        line = ("" if cfg["language"].split("-")[0] == "zh" else " ").join(
            texts if (cfg["use_say"] or local) else disp)
        if clone:
            p = os.path.join(out, "samples", "clone.wav")
            x, sr = synth(line, voice, p, seed=0)
            sf.write(p, x, sr)
            print("sample", p)
            return
        for v in ([voice] if a.voice or a.speaker else cfg.get("sample_voices") or [voice]):
            synth(line, v, os.path.join(out, "samples", f"{v}.wav"))
            print("sample", v)
        return

    tpath = os.path.join(out, "timing.json")
    timing = {d["i"]: d for d in json.load(open(tpath))} if os.path.exists(tpath) else {}
    want = set(a.units) or None
    for i, (sec, chunks, _) in enumerate(spec.SCRIPT):
        if want is not None and i not in want:
            continue
        texts, disp = narration_texts(chunks, say, cfg["language"])
        # a local voice has no pronunciation for an unknown name (it would spell it): it always reads the spoken forms
        say_text = ("" if cfg["language"].split("-")[0] == "zh" else " ").join(texts if (cfg["use_say"] or local) else disp)
        exps = [norm(" ".join(texts)), norm(" ".join(disp))]
        if clone:
            key = hashlib.md5(f"clone|{cc['ref_hash']}|{cc['model']}|{cc['language']}|{say_text}".encode()).hexdigest()[:16]
        elif local:
            # Locale is part of the take: identical Latin text may be spoken differently.
            key = hashlib.md5((f"{engine}|{cfg['language']}|{voice}|{cfg.get('speed') or 1.0}|{say_text}" +
                               (f"|{style}" if style else "")).encode()).hexdigest()[:16]
        else:
            key = hashlib.md5(f"{voice}|{cfg['language']}|{cfg['model']}|{cfg['instructions']}|{say_text}".encode()).hexdigest()[:16]
        cw, cj = os.path.join(out, "cache", f"{key}.wav"), os.path.join(out, "cache", f"{key}.json")
        if os.path.exists(cw) and os.path.exists(cj):
            c = json.load(open(cj))
            x, sr = sf.read(cw, dtype="float32")
            print(f"[{i:02d}] cache score={c['score']}", flush=True)
            save(out, timing, i, x, sr, c["score"], [tuple(w) for w in c["words"]], texts, disp, tpath)
            continue
        best = None
        for k in range(int(cfg["tries"])):
            x, sr = synth(say_text, voice, tmp, fresh=k > 0, seed=1000 * i + k)
            x = trim(x, sr)
            sf.write(tmp, x, sr)
            words = asr_words(tmp, cfg)
            got = [t for wd, _, _ in words for t in norm(wd)]
            score = max(difflib.SequenceMatcher(None, e, got).ratio() for e in exps)
            if clone:      # speech-rate sanity: very slow = stuck / repeating, very fast = garbled
                wps = len(exps[0]) / max(len(x) / sr, 0.1)
                if wps < 1.6 or wps > 4.2:
                    score -= 0.2
            print(f"[{i:02d}] try{k} score={score:.3f} dur={len(x) / sr:.1f}s", flush=True)
            if best is None or score > best[0]:
                best = (score, x, sr, words)
            if score >= cfg["good"]:
                break
        score, x, sr, words = best
        sf.write(cw, x, sr)
        json.dump(dict(score=round(score, 3), words=words, text=say_text), open(cj, "w"))
        save(out, timing, i, x, sr, score, words, texts, disp, tpath)


def save(out, timing, i, x, sr, score, words, texts, disp, tpath):
    p = os.path.join(out, f"u{i:02d}.wav")
    sf.write(p, x, sr)
    timing[i] = dict(i=i, path=p, dur=len(x) / sr, score=round(score, 3),
                     chunks=best_align([texts, disp], words, len(x) / sr))
    json.dump([timing[k] for k in sorted(timing)], open(tpath, "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
