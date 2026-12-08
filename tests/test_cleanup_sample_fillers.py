"""vstudio.cleanup on the built-in sample (apps/desk/packaging/sample/reelfold-sample.mp4): its English take has
"Um," "uh," "um," and a "like" that is a real word. The 2026-12-08 dogfood run left an audible "Um" in the edited
video: the cut ended where whisper ended the word (early), inside the hesitation. Every um / uh goes whole, never
into the kept neighbours; "like the ones in this very sample" stays. Real audio, recorded word times
(tests/fixtures/sample_asr), no ASR run.

    python3 -m pytest tests/test_cleanup_sample_fillers.py -q
"""
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))

from vstudio import cleanup  # noqa: E402

SAMPLE = ROOT / "apps/desk/packaging/sample/reelfold-sample.mp4"
WORDS = json.loads((ROOT / "tests/fixtures/sample_asr/reelfold-sample.words.json").read_text(encoding="utf-8"))

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg") or not SAMPLE.exists(), reason="ffmpeg / sample missing")


@pytest.fixture(scope="module")
def audio(tmp_path_factory):
    wav = tmp_path_factory.mktemp("sample") / "sample.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(SAMPLE), "-ac", "1", "-ar", "16000", str(wav)], check=True)
    return str(wav)


@pytest.fixture(scope="module", autouse=True)
def _tight_persona(tmp_path_factory):
    """The sample is made with the tight profile (its talking-head recipe); a creator's persona must not change it."""
    from vstudio import config as _config
    p = tmp_path_factory.mktemp("persona") / "persona.yaml"
    p.write_text("cleanup:\n  profile: tight\n", encoding="utf-8")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("VSTUDIO_PERSONA", str(p))
        _config.persona.cache_clear()
        yield
    _config.persona.cache_clear()


def _hesitations(words):
    return [(i, w) for i, w in enumerate(words) if cleanup.norm(w["w"]) in cleanup.HESITATION]


@pytest.mark.parametrize("key", ["en", "forced_zh"])
def test_every_um_and_uh_is_cut_whole(audio, key):
    words = WORDS[key]
    edits = cleanup.detect(words, audio=audio, profile="tight")
    hes = _hesitations(words)
    assert len(hes) >= 3
    for i, w in hes:
        e = next((x for x in edits if x["kind"] == "filler" and i in x["words"]), None)
        assert e is not None, f"{w['w']} at {w['t']} not found"
        assert e["action"] == "auto", e
        # the whole word goes (whisper's own span at least) ...
        assert e["t0"] <= w["t"] + 0.02 and e["t1"] >= w["te"] - 0.02, (w, e)
        # ... and the kept neighbours stay (whisper's times run early: the cut may pass them a little, never their
        # middle)
        if i > 0:
            assert e["t0"] >= (words[i - 1]["t"] + words[i - 1]["te"]) / 2, (w, e)
        if i + 1 < len(words):
            assert e["t1"] <= (words[i + 1]["t"] + words[i + 1]["te"]) / 2, (w, e)


def test_like_as_a_real_word_stays_and_the_restart_goes(audio):
    words = WORDS["en"]
    edits = cleanup.detect(words, audio=audio, profile="tight")
    like = next(i for i, w in enumerate(words) if cleanup.norm(w["w"]) == "like")
    assert all(x["action"] != "auto" for x in edits if like in x["words"])
    first = next(i for i, w in enumerate(words) if cleanup.norm(w["w"]) == "first")
    restart = [x for x in edits if first in x["words"] and x["action"] == "auto"]
    assert restart and restart[0]["kind"] in ("repeat", "restart", "false-start")


def test_the_app_name_is_spelt_right_when_whisper_splits_it():
    """Chinese-mode whisper heard the sample's "Reelfold" as "Re" "alf" "old": the joined word went into the captions
    as "Realfold". The joined word gets the term fixes, and the app's own names are always in the glossary."""
    from vstudio import asr
    words = [dict(word=" ships", start=2.08, end=2.34), dict(word=" with", start=2.34, end=2.5),
             dict(word=" Re", start=2.5, end=2.6), dict(word="alf", start=2.6, end=2.75),
             dict(word="old", start=2.75, end=2.94), dict(word=" So", start=2.94, end=3.1)]
    W = cleanup.load_words([dict(start=2.0, end=3.2, text="ships with Realfold So", words=words)])
    assert [w["w"] for w in W] == ["ships", "with", "Reelfold", "So"]
    assert {"Reelfold", "千剪"} <= set(asr.glossary_terms())
    assert asr.apply_terms("made with Reelfoldd") == "made with Reelfold"
