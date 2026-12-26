"""Desktop Ollama never inherits the text model for frames or executes a cloud alias."""
import json

import pytest

from vstudio import llm, llm_models, local_ollama


@pytest.fixture
def local(monkeypatch, tmp_path):
    routes = tmp_path / "routes.json"
    routes.write_text(json.dumps({"models": {"ollama": "writer:4b"}, "visionModel": "camera:8b",
                                  "ollamaModels": ["writer:4b", "camera:8b"]}))
    monkeypatch.setenv("VSTUDIO_LLM_ROUTES_FILE", str(routes))
    calls = []

    def request(endpoint, body=None, timeout=None):
        calls.append((endpoint, body))
        if endpoint == "tags":
            return {"models": [dict(name=name, size=size) for name, size in [
                ("camera:8b", 6_000_000_000), ("writer:4b", 2_500_000_000), ("camera:2b", 2_000_000_000),
                ("remote:cloud", 100), ("remote:alias", 100), ("vectors:latest", 100), ("bad id", 100)]]}
        if endpoint == "show":
            name = body["model"]
            if name == "remote:alias":
                return dict(remote_model="other", capabilities=["completion", "vision"])
            if name == "vectors:latest":
                return dict(capabilities=["embedding"])
            return dict(capabilities=["completion", "vision"] if name.startswith("camera") else ["completion"])
        assert endpoint == "chat"
        return dict(message=dict(content='{"ok":true}'))

    monkeypatch.setattr(local_ollama, "request", request)
    return routes, calls


def test_catalog_and_independent_picks(local):
    rows = llm_models.models("ollama")["models"]
    assert [(m["id"], m["vision"]) for m in rows] == [
        ("writer:4b", False), ("camera:8b", True), ("camera:2b", True)]
    assert local_ollama.choose({}) == "writer:4b"
    assert local_ollama.choose({"models": {"ollama": "writer:4b"}}, vision=True) == "camera:8b"
    assert local_ollama.choose({"ollamaModels": ["camera:2b"]}, vision=True) == "camera:2b"
    for config in ({"ollamaModels": []}, {"visionModel": "writer:4b"}, {"visionModel": "missing"},
                   {"visionModel": "camera:8b", "ollamaModels": ["camera:2b"]}):
        assert local_ollama.choose(config, vision=True) is None


def test_local_completion_honors_saved_settings_on_each_call(local):
    routes, calls = local
    args = dict(provider="ollama", schema=True, fallback=False, retries=0)
    out = llm.complete("test", "JSON", "test", **args)
    assert out["json"] == {"ok": True} and out["model"] == "writer:4b"
    routes.write_text(json.dumps({"ollamaModels": []}))
    with pytest.raises(llm.LLMError):
        llm.complete("test", "JSON", "test", model="writer:4b", **args)
    assert [b["model"] for e, b in calls if e == "chat"] == ["writer:4b"]
