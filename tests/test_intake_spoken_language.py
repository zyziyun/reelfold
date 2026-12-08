"""The plan uses the language a recording is spoken in, never the persona's default (dogfood 2026-12-08 F1: an
English take planned as Chinese came back as invented Traditional Chinese with its last 28 s missing)."""
import pytest

from vstudio import asr
from vstudio.intake import plan as PL


def _ctx(**kw):
    return dict(dict(language=None, source="persona", request_lang=None), **kw)


def test_context_never_takes_the_persona_language(monkeypatch):
    import vstudio.config as CFG
    monkeypatch.setattr(CFG, "persona", lambda: {"creator": {"language": "zh"}})
    assert PL.context()["language"] is None


def test_spoken_language_order(monkeypatch):
    monkeypatch.setattr(asr, "detect_language", lambda path, *a, **k: pytest.fail("already heard"))
    assert PL.spoken_language(dict(language="en", kind="video"), _ctx(request_lang="zh")) == ("en", "material")
    # nothing heard and nothing to listen to: a client's setting, then the request's language
    assert PL.spoken_language(dict(kind="video", speech=False), _ctx(language="zh", source="client")) == ("zh", "client")
    assert PL.spoken_language(None, _ctx(request_lang="en")) == ("en", "request")


def test_spoken_language_listens_when_the_inventory_did_not(tmp_path, monkeypatch):
    f = tmp_path / "take.mp4"
    f.write_bytes(b"x")
    monkeypatch.setattr(asr, "detect_language", lambda path, *a, **k: "en")
    src = dict(kind="video", path=str(f), speech=None)
    assert PL.spoken_language(src, _ctx(request_lang="zh")) == ("en", "material")
    assert src["language"] == "en"
