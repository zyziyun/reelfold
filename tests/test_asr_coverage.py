"""A forced ASR language that leaves the end of the speech untranscribed is heard again (dogfood 2026-12-08 F1:
an English take forced to Chinese was translated into invented Chinese and lost its last 28 s)."""
import shutil
import wave

import numpy as np
import pytest

from vstudio import asr


def _wav(path, seconds, voiced_until):
    sr = 16000
    t = np.arange(int(sr * seconds)) / sr
    x = (0.2 * np.sin(2 * np.pi * 220 * t) * (t < voiced_until)).astype(np.float32)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((x * 32767).astype(np.int16).tobytes())


def test_speech_end_and_coverage(tmp_path):
    p = tmp_path / "a.wav"
    _wav(p, 30.0, 25.0)
    end = asr.speech_end(str(p))
    assert 24.5 <= end <= 25.7
    assert asr.coverage([dict(start=0, end=24.0, text="hi")], end)["missing_s"] == 0.0
    c = asr.coverage([dict(start=0, end=12.0, text="hi"), dict(start=20, end=24, text=" ")], end)
    assert c["missing_s"] > 10 and c["transcribed_end"] == 12.0


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_forced_language_that_drops_the_tail_is_heard_again(tmp_path, monkeypatch):
    src = tmp_path / "take.wav"
    _wav(src, 40.0, 38.0)
    calls = []

    def run(wav, language, *a, **k):
        calls.append(language)
        if language == "zh":             # forced to the wrong language: stops early
            return [dict(start=0, end=20.0, text="這些拍子變成了一段落", words=[])]
        return [dict(start=0, end=37.5, text="these takes become one clip", words=[])]
    monkeypatch.setitem(asr._RUN, "mlx", run)
    monkeypatch.setitem(asr._DETECT, "mlx", lambda wav, model: "en")
    monkeypatch.setattr(asr, "_backend", lambda name="auto": "mlx")
    tr = asr.transcribe(str(src), language="zh", cache=False, drop_hallucinated=False)
    assert calls == ["zh", "en"]
    assert tr["language"] == "en" and tr["coverage"]["heard"] == "en" and tr["coverage"]["missing_s"] == 0.0
    # the right language covering the speech: decoded once, no second opinion
    calls.clear()
    tr = asr.transcribe(str(src), language="en", cache=False, drop_hallucinated=False)
    assert calls == ["en"] and tr["language"] == "en"
