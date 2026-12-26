#!/usr/bin/env python3
"""Synthesize every narration line in SCRIPT.md (via vstudio.tts, cached): the voice this machine has, or a named one.

Usage:  python3 tts.py [--project .] [--voice cedar] [--model gpt-4o-mini-tts] [--speed 1.0] [LINE ...]
Reads   <project>/SCRIPT.md  (sections "## Line N — ...", indented 4-space block = spoken text,
                              optional "**Delivery:** ..." line = per-line direction)
Writes  <project>/audio/vo/lineNN.wav  (48 kHz mono)
Engine  --engine auto (default) = persona tts.engine, else OpenAI when OPENAI_API_KEY is set, else the free local
        voice (kokoro on Apple Silicon, else edge; vstudio.tts.available_engine). Or name one: openai (needs
        OPENAI_API_KEY) / openai-compatible (your own TTS server, VSTUDIO_TTS_BASE_URL) / elevenlabs / kokoro / edge /
        clone (local Qwen3-TTS from persona tts.clone); see references/PROVIDERS.md. A paid engine without its key
        stops before any take with a plain message (which key, where to add it, or the free voice). Chinese narration
        (中文讲解) is detected from the script: the default English voice "cedar" is not sent to a non-OpenAI engine,
        Kokoro gets a Mandarin voice, and the check runs the ASR in Chinese. Takes are cached by text+voice+direction
        ($VSTUDIO_CACHE/tts), so re-running only pays for changed lines; --fresh forces new takes.
Check   every take is transcribed (vstudio.asr) and aligned to its script line sentence by sentence with
        numbers normalised on both sides (vo_check.py): a take that dropped a sentence is re-generated
        (--retries, default 2), and the run fails loudly if it still drops one. --no-check skips this
        (also skipped with a warning when no ASR backend is installed).
Errors  a line the voice errors on (not a missing key / download) is retried once said in two halves joined by a
        short pause (vstudio.tts.synth_split); if that fails too the run stops naming the line(s):
        "TTS failed on a line, also split in two (...):\n  line 03: ['<the line>'] <the engine's error>".
"""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "lib"))
import argparse, os, re

from vstudio import media, tts

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vo_check  # noqa: E402
from script_md import spoken_of, text_lang  # noqa: E402

BASE = ("Calm, curious, unhurried teacher thinking out loud at a whiteboard, like a 3Blue1Brown narrator. "
        "Warm and clear. Read numbers carefully and distinctly. Brief pause before each key insight.")

ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
ap.add_argument("lines", nargs="*", help="only these line numbers")
ap.add_argument("--project", "-C", default=".", help="project dir (default: current dir)")
ap.add_argument("--engine", default="auto",
                choices=["openai", "openai-compatible", "elevenlabs", "kokoro", "edge", "clone", "system", "auto"],
                help="auto (default: persona tts.engine, else openai with its key, else the free local voice) | "
                     "openai (per-line delivery direction) | openai-compatible (your own /v1/audio/speech "
                     "server: VSTUDIO_TTS_BASE_URL) | elevenlabs | kokoro | edge | clone (local Qwen3-TTS, "
                     "persona tts.clone)")
ap.add_argument("--voice", default="cedar")
ap.add_argument("--model", default="gpt-4o-mini-tts")
ap.add_argument("--speed", type=float, default=1.0)
ap.add_argument("--direction", default=BASE, help="global voice direction")
ap.add_argument("--fresh", action="store_true", help="ignore the TTS cache (new take)")
ap.add_argument("--no-check", dest="check", action="store_false", help="skip the per-take ASR sentence check")
ap.add_argument("--retries", type=int, default=2, help="new takes when the check finds a dropped sentence")
ap.add_argument("--asr-backend", default="auto", choices=["auto", "mlx", "faster", "openai", "openai-compatible"])
a = ap.parse_args()
failed, broke = [], []


def _why(e):
    """The last line of an engine error (the child's exception), short."""
    last = [ln.strip() for ln in str(e).strip().splitlines() if ln.strip()]
    why = f"{type(e).__name__}: {last[-1] if last else ''}".strip()
    return why if len(why) <= 200 else why[:199] + "…"


def take(n, text, out, **kw):
    """One take of line ``n`` -> None, or why it failed. A voice that errors on the line (Kokoro on some lengths) is
    retried once with the line said in two halves (tts.synth_split) before the line counts as failed."""
    try:
        tts.synth(text, out=out, **kw)
        return None
    except (tts.MissingKey, tts.VoiceNotDownloaded):
        raise
    except Exception as e:  # noqa: BLE001  (an engine failure on this text: retried split)
        first = _why(e)
    print(f"line {n:02d}: the voice failed ({first}); retrying it split in two", flush=True)
    try:
        tts.synth_split(text, out, **kw)
        return None
    except Exception as e:  # noqa: BLE001
        return f"{first}; split in two: {_why(e)}"

root = pathlib.Path(a.project)
blocks = re.split(r"\n## Line ", (root / "SCRIPT.md").read_text())[1:]
engine = tts.available_engine(a.engine)
languages = {text_lang(spoken_of(b)) for b in blocks}
if languages == {"en"}:
    engine = tts.english_engine(a.engine)
elif a.engine == "auto" and tts.prefs().get("zh_engine") == "system":
    if languages == {"zh"} or tts.english_engine() == "system":
        engine = "system"
free = tts.local_engine() is not None
if tts.missing_key(engine):
    sys.exit(str(tts.MissingKey(engine, free=free)))  # before any take: the service, and the fix, in plain words
if engine in tts.LOCAL and not tts.installed(engine) and tts.missing_key("openai"):
    sys.exit(str(tts.MissingKey("openai", free=False)))     # no free voice here and no key: the key is the way
OPENAI_VOICES = {"cedar", "marin", "alloy", "ash", "coral", "sage", "verse", "ballad", "echo", "fable", "onyx", "nova",
                 "shimmer"}
# "cedar" / "gpt-4o-mini-tts" are OpenAI's: any other engine uses its own default unless a voice was given
voice = a.voice if engine == "openai" or a.voice not in OPENAI_VOICES else None
print(f"voice: {engine}" + (f" ({voice})" if voice else ""), flush=True)
model = a.model if engine == "openai" or a.model != "gpt-4o-mini-tts" else None

(root / "audio/vo").mkdir(parents=True, exist_ok=True)
warned_zh = False
for b in blocks:
    n = int(b.split(" ", 1)[0])
    if a.lines and str(n) not in a.lines:
        continue
    text = spoken_of(b)
    lang = text_lang(text)
    m = re.search(r"\*\*Delivery:\*\* (.+)", b)
    instr = a.direction + (" For this part: " + m.group(1) if m else "")
    out = str(root / f"audio/vo/line{n:02d}.wav")
    fresh = a.fresh
    # a Chinese line on the free voice: the free Chinese voice (qwen) when it is here; a voice she named stays hers
    eng = tts.zh_engine(engine) if lang == "zh" and not voice else engine
    if lang == "en" and a.engine == "auto" and a.voice in OPENAI_VOICES:
        eng = tts.english_engine()
    if lang == "zh" and a.engine == "auto" and a.voice in OPENAI_VOICES:
        eng = tts.zh_engine(engine)
    if lang == "zh" and eng == "kokoro" and not voice and not tts.zh_local_opt_in() and not warned_zh:
        # her script is Chinese, so it is read as written - but say why a Chinese version is usually English
        print("note: " + tts.ZH_LOCAL_NOTE["en"], flush=True)
        warned_zh = True
    for attempt in range(1 + max(0, a.retries)):
        v = voice or (tts.zh_voice(eng) if lang == "zh" else None)
        if eng != "openai" and v in OPENAI_VOICES:
            v = None
        if eng == "system" and not v:
            v = tts.system_speaker(lang)
        err = take(n, text, out, engine=eng, voice=v, speed=a.speed,
                   instructions=instr if eng in ("openai", "openai-compatible") else None,
                   model=model, cache=not fresh)
        if err:
            broke.append((n, text, err))
            break
        size = f"{len(text)} chars" if lang == "zh" else f"{len(text.split())} words"
        print(f"line {n:02d}: {media.duration(out):6.1f}s  {size}", flush=True)
        if not a.check:
            break
        try:
            r = vo_check.check_take(out, text, backend=a.asr_backend, lang=lang)
        except Exception as e:  # noqa: BLE001  (no ASR backend installed / reachable)
            print(f"WARN line {n:02d}: sentence check skipped ({type(e).__name__}: {e}); run vo_check.py later")
            break
        if not r["missing"]:
            break
        print(f"line {n:02d}: take dropped {len(r['missing'])} sentence(s): {r['missing']}"
              + ("; new take" if attempt < a.retries else ""), flush=True)
        fresh = True
    else:
        failed.append((n, r["missing"]))
if broke:
    # one row per line: proctail.voice_failed reads "  line NN: [<the line>]" (the scene and its words for the app)
    sys.exit("TTS failed on a line, also split in two (rephrase or split the line in SCRIPT.md):\n"
             + "\n".join(f"  line {n:02d}: [{t!r}] {why}" for n, t, why in broke))
if failed:
    sys.exit("TTS dropped sentences after retries (re-run with --fresh N, rephrase, or split the line):\n"
             + "\n".join(f"  line {n:02d}: {m}" for n, m in failed))
