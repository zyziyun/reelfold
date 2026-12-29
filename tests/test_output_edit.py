"""Output-level second-pass edits (vstudio.project outputs / outrender / outfx): every op on a pipeline-made output
(talkinghead project: clean master + cues) and on a flattened file (an adopted work folder), capability flags,
undo / redo, partial re-render caching, the AI op with a mocked model, the effect catalogue and the CLI JSON
contract. Synthetic media only, no network."""
import json
import os
import shutil
import subprocess
import sys

import pytest

import _batch_helpers as H
from vstudio import effects as E
from vstudio import llm
from vstudio.project import outfx as FX
from vstudio.project import outputs as O
from vstudio.project import outrender as R

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
HAS_FFMPEG = bool(shutil.which("ffmpeg"))
media = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")

WORDS = [("大家", .4), ("好", .3), ("今天", .4), ("我们", .35), ("讲", .3), ("一个", .35), ("方法", .4),
         ("这个", .3), ("方法", .4), ("很", .25), ("好用", .4), ("第二", .4), ("个", .25), ("例子", .4), ("也", .3),
         ("很", .25), ("重要", .4), ("最后", .4), ("总结", .4), ("一下", .35)]


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    monkeypatch.setenv("VSTUDIO_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("VSTUDIO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("VSTUDIO_BATCH_BENCH", str(tmp_path / "bench.json"))
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "VSTUDIO_CLIENTS", "VSTUDIO_LLM_PROVIDER",
              "VSTUDIO_LLM_OUTPUT_EDIT_PROVIDER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(O, "TRANSCRIBE", _fake_words)


_TRUTH = {}


def _fake_words(path, language=None):
    """A perfect ASR: the synthetic truth for the flattened clip, cue characters spread over the cue for a
    pipeline export."""
    if path in _TRUTH:
        return _TRUTH[path]
    raise RuntimeError(f"no fake transcript for {path}")


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg not installed")
    d = tmp_path_factory.mktemp("osynth")
    x, truth, dur = H.synth_speech(WORDS)
    src = H.make_video(str(d / "talk.mp4"), x, 48000, dur)
    tp = d / "truth.json"
    tp.write_text(json.dumps([{k: w[k] for k in ("w", "t", "te")} for w in truth], ensure_ascii=False))
    from vstudio import audio
    import numpy as np
    t = np.arange(int(48000 * 3)) / 48000
    audio.write_wav(str(d / "bgm.wav"), np.stack([0.1 * np.sin(2 * np.pi * 220 * t)] * 2, 1).astype(np.float32), 48000)
    from PIL import Image
    Image.new("RGBA", (200, 200), (255, 200, 0, 255)).save(d / "sticker.png")
    return dict(dir=d, video=src, truth=[{k: w[k] for k in ("w", "t", "te")} for w in truth], truth_path=str(tp),
                dur=dur, bgm=str(d / "bgm.wav"), sticker=str(d / "sticker.png"))


def _work(tmp_path, synth):
    w = tmp_path / "work"
    (w / "final").mkdir(parents=True)
    f = w / "final" / "clip.mp4"
    shutil.copy(synth["video"], f)
    (w / "REPORT.md").write_text("# clip\n")
    from vstudio.project import works
    works.adopt(str(w))
    _TRUTH[str(f)] = synth["truth"]
    return str(w), "final/clip.mp4"


@pytest.fixture(scope="module")
def th(tmp_path_factory, synth):
    """A talkinghead project run end to end with the fake transcriber: a pipeline-made output."""
    d = tmp_path_factory.mktemp("oth")
    old = {k: os.environ.get(k) for k in ("VSTUDIO_TEST_TRUTH", "VSTUDIO_HOME", "VSTUDIO_BATCH_BENCH")}
    os.environ.update(VSTUDIO_TEST_TRUTH=synth["truth_path"], VSTUDIO_HOME=str(d / "home"),
                      VSTUDIO_BATCH_BENCH=str(d / "bench.json"))
    try:
        from vstudio.project.core import Project
        p = Project.create(str(d / "th"), recipe="talkinghead", inputs=dict(video=[synth["video"]]),
                           params=dict(pipeline="fast", preset="ultrafast", speed=1.0, platforms=["xiaohongshu:full"]),
                           auto=["hook", "filler", "cover"],
                           spec=dict(plugins=["vstudio.project.registry", "_batch_helpers"],
                                     asr=dict(transcriber="_batch_helpers:fake_transcriber"),
                                     proofread=dict(enabled=False)))
        p.run()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return str(d / "th")


def _pipeline(th):
    lst = O.list_outputs(th)
    assert lst["kind"] == "project" and lst["outputs"], lst
    oid = lst["outputs"][0]["id"]
    rec = O.resolve(th, oid)
    W = []
    for c in rec["cues"]:
        chars = [ch for ch in c["text"] if ch.strip()]
        step = (c["end"] - c["start"]) / max(1, len(chars))
        W += [dict(w=ch, t=round(c["start"] + k * step, 3), te=round(c["start"] + (k + 0.9) * step, 3))
              for k, ch in enumerate(chars)]
    _TRUTH[rec["file"]] = W
    return oid, rec


# --------------------------------------------------------------------------- catalogue
def test_effect_catalogue_is_registry_backed(tmp_path):
    rows = FX.catalogue(thumbs=True, thumb_dir=str(tmp_path / "th"))
    ids = [r["id"] for r in rows]
    for want in ("pop-words", "stacking-stamps", "punch-in", "quote-card", "callout-bubble", "chapter-card",
                 "notes-panel", "overlay-images", "sfx-placement", "xfade-joins", "progress-bar-pil"):
        assert want in ids
    for r in rows:
        assert r["id"] in E.REGISTRY                      # never an effect the registry does not have
        assert r["label"]["en"] and r["label"]["zh"] and r["description"]["en"] and r["description"]["zh"]
        assert r["stage"] in ("frame", "audio", "timeline")
        assert r["thumbnail"] and os.path.getsize(r["thumbnail"]) > 0
    assert FX.resolve("stamp") == "stacking-stamps" and FX.resolve("贴纸") == "overlay-images"
    assert FX.resolve("sparkle-unicorn") is None
    clean, warns = FX.validate("pop-words", dict(text="重点", size=3, bogus=1))
    assert clean["size"] == 0.25 and any("bogus" in w for w in warns) and any("lowered" in w for w in warns)
    with pytest.raises(ValueError):
        FX.validate("pop-words", {})
    assert "output_edit" in llm.TASKS


# --------------------------------------------------------------------------- flattened
@media
def test_source_outline_precedes_timeline_and_invalidates_cache(tmp_path, synth):
    w, oid = _work(tmp_path, synth)
    params = dict(anchor="source", x=.3, y=.3, w=.2, h=.2, color="#FF0000", width=12)
    O.edit(w, oid, [dict(op="effect_add", effect="red-box", start=1, end=3, params=params),
                    dict(op="trim", start=.5, snap=False), dict(op="speed", value=1.5)])
    rec, doc = O._load(w, oid)
    tg = R.targets_of(rec, doc.state(), ["primary"])[0]
    first = R.plan(rec, doc, doc.state(), tg, "preview", watermark=False)
    assert first["source_annotations"]["effects"][0]["start"] == 1
    assert not first["final"]["visual"]["layers"]  # never also drawn after framing
    rendered = R.render(w, oid, watermark=False)
    stages = rendered["targets"][0]["stages"]
    assert [s["stage"] for s in stages][:2] == ["source-annotations", "timeline"]
    assert R.render(w, oid, watermark=False)["targets"][0]["cached"]
    fid = doc.state()["effects"][0]["id"]
    O.edit(w, oid, dict(op="effect_update", id=fid, params=dict(params, x=.7)))
    rec, doc = O._load(w, oid)
    updated = R.plan(rec, doc, doc.state(), tg, "preview", watermark=False)
    for stage in ("source_annotations", "canvas", "timeline", "audio", "final"):
        assert first[stage]["key"] != updated[stage]["key"]
    O.undo(w, oid)
    assert R.render(w, oid, watermark=False)["targets"][0]["cached"]


@media
def test_source_annotation_cache_tracks_replaced_intervals(tmp_path, synth, monkeypatch):
    w, oid = _work(tmp_path, synth)
    O.edit(w, oid, dict(op="effect_add", effect="red-box", start=1, end=3,
                        params=dict(anchor="source", x=.5, y=.2, w=.4, h=.1)))
    rec, doc = O._load(w, oid)
    tg = R.targets_of(rec, doc.state(), ["primary"])[0]
    unchanged = R.plan(rec, doc, doc.state(), tg, "preview", watermark=False)
    parts = [dict(kind="file", a=0, b=1), dict(kind="source", a=1, b=3),
             dict(kind="file", a=3, b=synth["dur"])]
    monkeypatch.setattr(R, "shot_pieces", lambda *a: dict(op="splice", pieces=parts))
    replaced = R.plan(rec, doc, doc.state(), tg, "preview", watermark=False)
    assert replaced["source_annotations"]["spans"] == [[0, 1], [3, synth["dur"]]]
    assert replaced["source_annotations"]["key"] != unchanged["source_annotations"]["key"]
    parts[:] = [dict(kind="source", a=0, b=synth["dur"])]
    rebuilt = R.plan(rec, doc, doc.state(), tg, "preview", watermark=False)
    assert rebuilt["source_annotations"]["spans"] == []  # no old footage, no old region
    assert rebuilt["source_annotations"]["key"] != replaced["source_annotations"]["key"]


@media
@pytest.mark.parametrize("factor", [.25, 4])
def test_review_speed_range_on_finished_outputs(tmp_path, synth, factor):
    from vstudio import media
    w, oid = _work(tmp_path, synth)
    O.edit(w, oid, dict(op="speed", value=factor))
    target = R.render(w, oid, quality="final", targets=["primary"])["targets"][0]
    info = media.probe(target["file"])
    assert info["has_audio"] and info["has_video"]
    assert abs(info["duration"] - media.probe(synth["video"])["duration"] / factor) < .25
    for invalid in (.24, 4.01):
        with pytest.raises(O.OutputError):
            O.edit(w, oid, dict(op="speed", value=invalid))


@media
def test_flattened_every_op_caps_and_render(tmp_path, synth):
    w, oid = _work(tmp_path, synth)
    s = O.show(w, oid)
    assert s["output"]["mode"] == "flattened"
    c = s["caps"]
    assert c["captions_ours"] is False and c["caption_text"] is False and c["caption_add"] is True
    assert c["caption_placements"] == ["band", "mask"] and c["relayout"] == "reframe-file"
    assert {n["code"] for n in s["caps_notes"]} >= {"flattened", "captions-add-only"}
    assert all("message" in n and "params" in n for n in s["caps_notes"])

    # refusals carry a stable code
    for op, code in ((dict(op="captions", enabled=False), "captions-not-ours"),
                     (dict(op="effect_add", effect="sparkle-unicorn", start=1), "unknown-effect"),
                     (dict(op="frobnicate"), "unknown-op"),
                     (dict(op="trim", start=2.0, end=2.4), "too-short"),
                     (dict(op="cut", start=2.0, end=1.0), "bad-time"),
                     (dict(op="export_add", target="myspace"), "unknown-target")):
        with pytest.raises(O.OutputError) as ei:
            O.edit(w, oid, op)
        assert ei.value.info["code"] == code, (op, ei.value.info)

    r = O.edit(w, oid, [dict(op="trim", start=0.3), dict(op="cut", start=2.1, end=2.6, why="aside")])
    cut = r["values"][1]["cut"]
    starts = {x["t"] for x in synth["truth"]}
    ends = {x["te"] for x in synth["truth"]}
    assert r["values"][1]["snapped"] and r["values"][1]["words"]
    assert any(abs(cut[0] - t) < 0.2 for t in ends | starts)          # word-snapped edges
    assert os.path.exists(os.path.join(r["paths"]["dir"], "transcript.json"))   # cached transcript
    ops = [dict(op="speed", value=1.1), dict(op="loudness", lufs=-16),
           dict(op="caption_add", start=0.5, end=1.5, text="新的字幕"),
           dict(op="caption_style", style=dict(size=1.2, color="#FFFFFF", highlight="#FFD60A", keywords=["字幕"])),
           dict(op="title", text="一个方法", sub="很好用"),
           dict(op="cover", t=1.0, text="一个方法|很好用", style="card")]
    fx = [("pop-words", dict(text="重点")), ("stacking-stamps", dict(text="亲测")), ("punch-in", {}),
          ("quote-card", dict(text="方法很好用", speaker="Speaker A")),
          ("callout-bubble", dict(text="看这里", arrow_x=0.7, arrow_y=0.6)),
          ("chapter-card", dict(title="第二部分", index=2, total=3)),
          ("notes-panel", dict(title="要点", bullets=["一", "二"])), ("overlay-images", dict(image=synth["sticker"],
                                                                                         style="image")),
          ("badge", dict(text="精选")), ("red-box", {}), ("progress-bar-pil", {}),
          ("sfx-placement", dict(name="pop")), ("music-bed", dict(file=synth["bgm"])),
          ("xfade-joins", dict(transition="fade")), ("end-fade", {}), ("vlog-grade", {})]
    for k, (eid, params) in enumerate(fx):
        start = 2.1 if eid == "xfade-joins" else 0.6 + 0.3 * k % 3
        ops.append(dict(op="effect_add", effect=eid, start=start, params=params))
    r = O.edit(w, oid, ops)
    assert {e["effect"] for e in r["state"]["effects"]} == {x[0] for x in fx}
    assert any(wn["code"] == "placement-auto" for wn in r["warnings"])          # flattened captions sit on a mask
    assert r["state"]["captions"]["placement"]["mode"] == "mask"
    assert r["timeline"]["joins"] and r["timeline"]["joins"][0]["transition"] == "fade"
    with pytest.raises(O.OutputError) as ei:                                     # burned captions: not ours
        O.edit(w, oid, dict(op="caption_text", cue="0", text="x"))
    assert ei.value.info["code"] == "unknown-cue"
    added = r["state"]["captions"]["added"][0]["id"]
    O.edit(w, oid, dict(op="caption_text", cue=added, text="改过的字幕"))
    fid = next(e["id"] for e in r["state"]["effects"] if e["effect"] == "pop-words")
    r = O.edit(w, oid, [dict(op="effect_update", id=fid, shift=0.2, params=dict(text="必看")),
                        dict(op="caption_placement", mode="band", band=0.22),
                        dict(op="export_add", target="9:16"), dict(op="export_add", target="16:9"),
                        dict(op="export_remove", target="16:9"), dict(op="cut_remove", index=0),
                        dict(op="cut", start=2.1, end=2.6)])
    e = next(e for e in r["state"]["effects"] if e["id"] == fid)
    assert e["params"]["text"] == "必看" and [x["target"] for x in r["state"]["exports"]] == ["douyin:vertical"]
    O.edit(w, oid, dict(op="effect_remove", id=next(e["id"] for e in r["state"]["effects"]
                                                     if e["effect"] == "badge")))

    res = R.render(w, oid, quality="preview", targets=["all"])
    tl = O.show(w, oid)["timeline"]
    assert [t["target"] for t in res["targets"]] == ["primary", "douyin:vertical"]
    from vstudio import media as M
    for t in res["targets"]:
        i = M.probe(t["file"])
        assert (i["w"], i["h"]) == tuple(t["canvas"])
        assert abs(i["duration"] - tl["duration"]) < 0.25, (i["duration"], tl)
        assert t["cover"] and os.path.exists(t["cover"])
    assert (M.probe(res["targets"][1]["file"])["w"], M.probe(res["targets"][1]["file"])["h"]) == (1080, 1920)
    assert os.path.exists(os.path.join(w, "final", "clip.mp4"))               # the original is never touched
    st = json.load(open(os.path.join(res["edit_dir"], ".vstudio", "status.json")))
    assert st["status"] == "done" and st["updated_by"] == "output-edit"
    assert json.load(open(os.path.join(w, ".vstudio", "status.json")))["heartbeat"]


# --------------------------------------------------------------------------- pipeline
@pytest.mark.slow  # a long real render: CI's full tier only (pyproject.toml)
@media
def test_pipeline_output_recomposes_from_master(th, monkeypatch):
    oid, rec = _pipeline(th)
    s = O.show(th, oid)
    assert s["output"]["mode"] == "pipeline" and s["output"]["master"]
    c = s["caps"]
    assert c["captions_ours"] and c["caption_text"] and c["caption_toggle"] and c["relayout"] == "master"
    assert s["captions"] and s["captions"][0]["id"] == "0"
    first = s["captions"][0]
    # a sound-alike fix is faithful; a rewrite is refused unless forced
    with pytest.raises(O.OutputError) as ei:
        O.edit(th, oid, dict(op="caption_text", cue="0", text="完全不同的一句新话"))
    assert ei.value.info["code"] == "not-faithful"
    O.edit(th, oid, dict(op="caption_text", cue="0", text="完全不同的一句新话", force=True))
    with pytest.raises(O.OutputError) as ei:
        O.edit(th, oid, dict(op="caption_placement", mode="mask"))
    assert ei.value.info["code"] == "placement-pipeline"
    r = O.edit(th, oid, [dict(op="caption_style", style=dict(position="middle", highlight="#00FF88", size=1.1)),
                         dict(op="caption_remove", cue="1") if len(s["captions"]) > 1 else dict(op="speed", value=1.0),
                         dict(op="cut", start=first["end"] + 0.05, end=first["end"] + 0.6),
                         dict(op="effect_add", effect="pop-words", start=0.5, params=dict(text="重点")),
                         dict(op="effect_add", effect="progress-bar", start=0),
                         dict(op="export_add", target="xiaohongshu:vertical")])
    assert r["state"]["captions"]["overrides"]["0"] == "完全不同的一句新话"
    res = R.render(th, oid, quality="final", targets="all")
    from vstudio import media as M
    sizes = {t["target"]: (M.probe(t["file"])["w"], M.probe(t["file"])["h"]) for t in res["targets"]}
    assert sizes["xiaohongshu:vertical"] == (1080, 1440)
    stages = {t["target"]: [x["stage"] for x in t["stages"]] for t in res["targets"]}
    assert "canvas" in stages["xiaohongshu:vertical"]                          # a fresh reframe of the master
    assert all(t["quality"] == "final" for t in res["targets"])
    # captions off is a pipeline-only toggle and changes only the final stage
    O.edit(th, oid, dict(op="captions", enabled=False))
    r2 = R.render(th, oid, quality="final")
    st = {x["stage"]: x["cached"] for x in r2["targets"][0]["stages"]}
    assert st.get("timeline", True) and st["final"] is False


# --------------------------------------------------------------------------- caching / undo
@media
def test_partial_rerender_cache_and_undo(tmp_path, synth):
    w, oid = _work(tmp_path, synth)
    O.edit(w, oid, [dict(op="trim", start=0.3, snap=False),
                    dict(op="effect_add", effect="stamp", start=1.0, params=dict(text="亲测")),
                    dict(op="effect_add", effect="sfx", start=1.0, params=dict(name="ding"))])
    r1 = R.render(w, oid)
    s1 = {x["stage"]: x["cached"] for x in r1["targets"][0]["stages"]}
    assert s1 == dict(timeline=False, audio=False, final=False)
    assert O.show(w, oid)["renders"][0]["fresh"] is True
    r2 = R.render(w, oid)                                                        # nothing changed: all cache hits
    assert r2["targets"][0]["cached"] is True
    fid = O.show(w, oid)["state"]["effects"][0]["id"]
    O.edit(w, oid, dict(op="effect_update", id=fid, params=dict(text="必看")))   # visual only
    assert O.show(w, oid)["renders"][0]["fresh"] is False
    s3 = {x["stage"]: x["cached"] for x in R.render(w, oid)["targets"][0]["stages"]}
    assert s3 == dict(timeline=True, audio=True, final=False)
    sid = O.show(w, oid)["state"]["effects"][1]["id"]
    O.edit(w, oid, dict(op="effect_update", id=sid, params=dict(name="pop")))    # audio only
    s4 = {x["stage"]: x["cached"] for x in R.render(w, oid)["targets"][0]["stages"]}
    assert s4 == dict(timeline=True, audio=False, final=False)

    # undo returns to the previous render (a cache hit), redo comes back; a new edit clears redo
    u = O.undo(w, oid)
    assert u["undone"]["ops"][0]["op"] == "effect_update" and u["history"]["redo"] == 1
    assert u["state"]["effects"][1]["params"]["name"] == "ding"
    assert R.render(w, oid)["targets"][0]["cached"] is True
    rd = O.redo(w, oid)
    assert rd["state"]["effects"][1]["params"]["name"] == "pop"
    O.undo(w, oid)
    O.edit(w, oid, dict(op="speed", value=1.2))
    with pytest.raises(O.OutputError) as ei:
        O.redo(w, oid)
    assert ei.value.info["code"] == "nothing-to-redo"
    for _ in range(len(O.show(w, oid)["history"]["steps"])):
        O.undo(w, oid)
    st0 = O.show(w, oid)["state"]
    assert st0["effects"] == [] and st0["trim"] == [None, None] and st0["speed"] == 1.0
    with pytest.raises(O.OutputError) as ei:
        O.undo(w, oid)
    assert ei.value.info["code"] == "nothing-to-undo"


# --------------------------------------------------------------------------- AI
@media
def test_ai_op_with_mocked_model(tmp_path, synth, monkeypatch):
    w, oid = _work(tmp_path, synth)
    monkeypatch.setenv("VSTUDIO_LLM_OUTPUT_EDIT_PROVIDER", "claude-code")
    seen = {}

    def fake_complete(task, system, prompt, schema=None, provider=None, model=None, **kw):
        seen.update(task=task, prompt=prompt)
        return dict(text="", json=dict(summary="punchier", ops=[
            dict(op="effect_add", effect="pop-words", start=1.0, params=dict(text="重点"), why="emphasis"),
            dict(op="effect_add", effect="laser-unicorn", start=2.0),              # invented: dropped
            dict(op="speed", value=9),                                             # out of range: dropped
            dict(op="export_add", target="douyin"),
            dict(op="caption_text", cue="0", text="x")]),                          # flattened: no such cue
            usage={}, cost_usd=0.0, provider="claude-code", model="m")
    monkeypatch.setattr(llm, "complete", fake_complete)
    r = O.ai(w, oid, "加个重点大字，再导出抖音版")
    assert seen["task"] == "output_edit" and "pop-words" in seen["prompt"] and "大家" in seen["prompt"]
    assert [p["normalized"]["op"] for p in r["proposed"]] == ["effect_add", "export_add"]
    assert all(p["describe"]["code"].startswith("op-") for p in r["proposed"])
    codes = sorted(d["error"]["code"] for d in r["dropped"])
    assert codes == ["bad-param", "unknown-cue", "unknown-effect"]
    assert r["applied"] is False and O.show(w, oid)["history"]["undo"] == 0
    r = O.ai(w, oid, "加个重点大字，再导出抖音版", apply=True)
    s = O.show(w, oid)
    assert r["applied"] and s["history"]["steps"][0]["by"] == "ai"
    assert s["state"]["exports"][0]["target"] == "douyin:vertical"
    # no model configured: literal phrases only, said so with a code
    monkeypatch.delenv("VSTUDIO_LLM_OUTPUT_EDIT_PROVIDER")
    monkeypatch.setattr(llm, "route", lambda *a, **k: llm.Route("none", None, {}, "test"))
    r = O.ai(w, oid, "1.2倍速，去掉开头1秒，导出小红书版")
    assert r["provider"] == "rules" and any(x["code"] == "no-model" for x in r["warnings"])
    assert {p["normalized"]["op"] for p in r["proposed"]} == {"speed", "trim", "export_add"}


# --------------------------------------------------------------------------- CLI
def _cli(*args, env=None):
    e = dict(os.environ)
    e["PYTHONPATH"] = os.pathsep.join([os.path.join(ROOT, "lib"), os.path.join(ROOT, "tests"), e.get("PYTHONPATH", "")])
    e.update(env or {})
    return subprocess.run([sys.executable, "-m", "vstudio.project", "output", *args], capture_output=True, text=True,
                          env=e)


@media
def test_cli_json_contract(tmp_path, synth):
    w, oid = _work(tmp_path, synth)
    r = _cli("list", "--project", w, "--json")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["outputs"][0]["id"] == oid
    r = _cli("show", "--project", w, "--output", oid, "--json")
    s = json.loads(r.stdout)
    assert s["ok"] and s["output"]["mode"] == "flattened" and "caps" in s and "history" in s
    r = _cli("edit", "--project", w, "--output", oid, "--ops", json.dumps([dict(op="speed", value=1.25)]), "--by",
             "ai", "--json")
    assert r.returncode == 0 and json.loads(r.stdout)["state"]["speed"] == 1.25
    assert json.loads(r.stdout)["step"]["by"] == "ai"            # a chat proposal applied: the AI's step
    r = _cli("edit", "--project", w, "--output", oid, "--op", "effect_add", "--param", "effect=stamp",
             "--param", "start=1", "--set", json.dumps(dict(params=dict(text="亲测"))), "--json")
    assert r.returncode == 0, r.stdout + r.stderr
    r = _cli("edit", "--project", w, "--output", oid, "--op", "effect_add", "--param", "effect=nope", "--param",
             "start=1", "--json")
    err = json.loads(r.stdout)
    assert r.returncode == 5 and err["ok"] is False and err["code"] == "unknown-effect" and err["message"]
    r = _cli("undo", "--project", w, "--output", oid, "--json")
    assert json.loads(r.stdout)["history"]["undo"] == 1
    r = _cli("render", "--project", w, "--output", oid, "--json-events")
    evs = [json.loads(x) for x in r.stdout.splitlines() if x.strip()]
    assert r.returncode == 0 and evs[-1]["event"] == "render-done" and os.path.exists(evs[-1]["targets"][0]["file"])
    r = _cli("effects", "--json", "--no-thumbs")
    assert len(json.loads(r.stdout)["effects"]) == len(FX.SPECS)
    r = _cli("show", "--project", w, "--output", "nope.mp4", "--json")
    assert r.returncode == 5 and json.loads(r.stdout)["code"] == "unknown-output"


# --------------------------------------------------------------------------- selective revert, chat, context, compare
@media
def test_revert_one_step_keeps_the_later_ones(tmp_path, synth):
    w, oid = _work(tmp_path, synth)
    s1 = O.edit(w, oid, dict(op="speed", value=1.1))["step"]["id"]
    r2 = O.edit(w, oid, dict(op="effect_add", effect="stamp", start=1.0, params=dict(text="亲测")))
    s2, fx = r2["step"]["id"], r2["state"]["effects"][0]["id"]
    O.edit(w, oid, dict(op="export_add", target="douyin"))
    r = O.revert(w, oid, s1)                                   # the OLDEST card only
    assert r["reverted"] == s1 and r["state"]["speed"] == 1.0
    assert len(r["state"]["effects"]) == 1 and r["state"]["exports"][0]["target"] == "douyin:vertical"
    hist = r["history"]["steps"]
    assert len(hist) == 4 and hist[0]["reverted"] is True and hist[-1]["revert_of"] == s1
    assert hist[-1]["describe"][0]["code"] == "op-revert"
    with pytest.raises(O.OutputError) as ei:
        O.revert(w, oid, s1)
    assert ei.value.info["code"] == "already-reverted"
    with pytest.raises(O.OutputError) as ei:
        O.revert(w, oid, "s99-nope")
    assert ei.value.info["code"] == "unknown-step"
    # the revert is a step: undo brings the speed back, redo cancels it again
    assert O.undo(w, oid)["state"]["speed"] == 1.1
    assert O.redo(w, oid)["state"]["speed"] == 1.0
    # reverting the revert step re-activates its target
    rv = O.show(w, oid)["history"]["steps"][-1]["id"]
    assert O.revert(w, oid, rv)["state"]["speed"] == 1.1
    # a later step that builds on the reverted one: refused with the blocking steps, nothing written
    O.edit(w, oid, dict(op="effect_update", id=fx, params=dict(text="必看")))
    n = O.show(w, oid)["history"]["undo"]
    with pytest.raises(O.OutputError) as ei:
        O.revert(w, oid, s2)
    assert ei.value.info["code"] == "revert-conflict" and ei.value.info["params"]["n"] == 1
    assert O.show(w, oid)["history"]["undo"] == n
    # ids stay unique when a reverted effect_add comes back
    w2, oid2 = _work(tmp_path / "b", synth)
    a = O.edit(w2, oid2, dict(op="effect_add", effect="badge", start=1.0, params=dict(text="A")))["step"]["id"]
    O.revert(w2, oid2, a)
    O.edit(w2, oid2, dict(op="effect_add", effect="badge", start=2.0, params=dict(text="B")))
    rv = O.show(w2, oid2)["history"]["steps"][1]["id"]
    ids = [e["id"] for e in O.revert(w2, oid2, rv)["state"]["effects"]]
    assert len(ids) == 2 and len(set(ids)) == 2


@media
def test_ai_context_and_chat_transcript(tmp_path, synth, monkeypatch):
    w, oid = _work(tmp_path, synth)
    monkeypatch.setenv("VSTUDIO_LLM_OUTPUT_EDIT_PROVIDER", "claude-code")
    seen = {}

    def fake_complete(task, system, prompt, schema=None, provider=None, model=None, **kw):
        seen["prompt"] = prompt
        return dict(text="", json=dict(summary="cut it", ops=[dict(op="cut", start=2.1, end=2.6)]), usage={},
                    cost_usd=0.01, provider="claude-code", model="m")
    monkeypatch.setattr(llm, "complete", fake_complete)
    fx = O.edit(w, oid, dict(op="effect_add", effect="pop-words", start=1.0, params=dict(text="重点")))
    fid = fx["state"]["effects"][0]["id"]
    r = O.ai(w, oid, "剪掉这段", context=dict(range=[2.1, 2.6], effect=fid))
    assert r["context"] == dict(range=[2.1, 2.6], effect=fid)
    assert '"focus"' in seen["prompt"] and "pointing at" in seen["prompt"] and fid in seen["prompt"]
    assert r["turn"] and r["cost_usd"] == 0.01 and r["seconds"] >= 0
    for bad, code in ((dict(range=[3, 1]), "bad-context"), (dict(range=[0, 999]), "bad-context"),
                      ("x", "bad-context"), (dict(effect="fx99"), "unknown-effect-instance")):
        with pytest.raises(O.OutputError) as ei:
            O.ai(w, oid, "x", context=bad)
        assert ei.value.info["code"] == code
    turns = O.chat(w, oid)["turns"]
    assert len(turns) == 1 and turns[0]["status"] == "draft" and turns[0]["context"]["range"] == [2.1, 2.6]
    assert turns[0]["proposed"][0]["op"]["op"] == "cut" and turns[0]["provider"] == "claude-code"
    # applying the card marks the turn; reverting its step marks it reverted; all of it survives a reload
    e = O.edit(w, oid, [p["op"] for p in r["proposed"]], by="ai", turn=r["turn"])
    t = O.chat(w, oid)["turns"][0]
    assert t["status"] == "applied" and t["applied_step"] == e["step"]["id"]
    O.revert(w, oid, e["step"]["id"])
    t = O.show(w, oid)["chat"][0]
    assert t["status"] == "reverted" and t["reverted_by"]
    with pytest.raises(O.OutputError) as ei:
        O.edit(w, oid, dict(op="speed", value=1.1), turn="t9-none")
    assert ei.value.info["code"] == "unknown-turn"
    # the desk's own cards (slash commands, no model) go into the same transcript
    a = O.chat_add(w, oid, dict(role="user", text="/trim", card="trim", status="note", junk="dropped"))["turn"]
    assert "junk" not in a
    assert O.chat_update(w, oid, a["id"], dict(status="discarded"))["turn"]["status"] == "discarded"
    with pytest.raises(O.OutputError) as ei:
        O.chat_update(w, oid, a["id"], dict(status="bogus"))
    assert ei.value.info["code"] == "bad-param"
    assert [x["id"] for x in O.chat(w, oid)["turns"]] == [r["turn"], a["id"]]
    # no model: the selection makes "cut this" literal
    monkeypatch.delenv("VSTUDIO_LLM_OUTPUT_EDIT_PROVIDER")
    monkeypatch.setattr(llm, "route", lambda *a, **k: llm.Route("none", None, {}, "test"))
    r = O.ai(w, oid, "剪掉这段", context=dict(range=[1.0, 1.6]), record=False)
    assert [p["normalized"]["op"] for p in r["proposed"]] == ["cut"] and "turn" not in r
    assert len(O.chat(w, oid)["turns"]) == 2


@media
def test_ai_context_says_whether_anyone_speaks(tmp_path, synth, monkeypatch):
    """A music-only clip (a drone vlog) tells the model there is no voice, so it never says the music was "ducked
    under the voice" (2026-10-12 promo); a talk says it has speech."""
    w, oid = _work(tmp_path, synth)
    rec, doc = O._load(w, oid)
    ctx = O._ai_context(rec, doc, doc.state())
    assert ctx["output"]["speech"] is (len(ctx["transcript"]) > 0)
    monkeypatch.setattr(O, "words", lambda *a, **k: [])
    monkeypatch.setattr(O, "_cue_rows", lambda *a, **k: [])
    monkeypatch.setattr(O, "_heard", lambda doc, W: [])   # whisper's "Thank you." over music: no words
    ctx = O._ai_context(rec, doc, doc.state())
    assert ctx["output"]["speech"] is False and ctx["transcript"] == []
    assert "speech" in O.AI_SYSTEM and "ducked" in O.AI_SYSTEM


@media
def test_compare_render_does_not_apply(tmp_path, synth):
    w, oid = _work(tmp_path, synth)
    r = R.render(w, oid, with_ops=[dict(op="speed", value=1.5)])
    t = r["targets"][0]
    assert r["compare"] and t["compare"] and t["file"].endswith("primary.compare.mp4") and os.path.exists(t["file"])
    assert t["duration"] < synth["dur"] * 0.8
    trial = R.render(w, oid, with_ops=[dict(op="cover", t=.4, style="band", text="Opening")])
    cover = trial["targets"][0]["cover"]
    assert cover.endswith(".compare.cover.jpg") and os.path.exists(cover)
    assert not os.path.exists(cover.replace(".compare.cover.jpg", ".cover.jpg"))
    s = O.show(w, oid)
    assert s["history"]["undo"] == 0 and s["state"]["speed"] == 1.0 and s["renders"] == []
    with pytest.raises(O.OutputError) as ei:
        R.render(w, oid, quality="final", with_ops=[dict(op="speed", value=1.5)])
    assert ei.value.info["code"] == "bad-param"
    with pytest.raises(O.OutputError) as ei:
        R.render(w, oid, with_ops=[dict(op="speed", value=9)])
    assert ei.value.info["code"] == "bad-param"


@media
def test_cli_revert_chat_context(tmp_path, synth):
    w, oid = _work(tmp_path, synth)
    a = json.loads(_cli("edit", "--project", w, "--output", oid, "--ops", json.dumps(dict(op="speed", value=1.2)),
                        "--json").stdout)["step"]["id"]
    _cli("edit", "--project", w, "--output", oid, "--ops", json.dumps(dict(op="export_add", target="douyin")), "--json")
    r = _cli("revert", "--project", w, "--output", oid, "--step", a, "--json")
    s = json.loads(r.stdout)
    assert r.returncode == 0 and s["state"]["speed"] == 1.0 and s["state"]["exports"], r.stderr
    r = _cli("ai", "--project", w, "--output", oid, "--instruction", "1.1倍速", "--context",
             json.dumps(dict(range=[0.5, 1.5])), "--json", env=dict(VSTUDIO_LLM_OUTPUT_EDIT_PROVIDER="none"))
    j = json.loads(r.stdout)
    assert r.returncode == 0 and j["context"]["range"] == [0.5, 1.5] and j["turn"], r.stdout + r.stderr
    r = _cli("chat", "--project", w, "--output", oid, "--json")
    assert [t["id"] for t in json.loads(r.stdout)["turns"]] == [j["turn"]]
    r = _cli("chat", "--project", w, "--output", oid, "--turn", j["turn"], "--set", json.dumps(dict(status="discarded")),
             "--json")
    assert json.loads(r.stdout)["turn"]["status"] == "discarded"
    r = _cli("revert", "--project", w, "--output", oid, "--json")
    assert r.returncode == 5 and json.loads(r.stdout)["code"] == "bad-param"


# --------------------------------------------------------------------------- BB-15: English terms in Chinese speech
def test_join_subwords_mixed_chinese_english():
    from vstudio import asr
    raw = [dict(word="就是", start=14.0, end=14.06), dict(word="ind", start=14.06, end=15.24),
           dict(word="ex", start=15.24, end=15.44), dict(word="ing", start=15.44, end=15.58),
           dict(word=" pipeline,", start=15.58, end=15.82), dict(word="s", start=18.58, end=18.98, probability=0.4),
           dict(word="au", start=18.98, end=19.12, probability=0.9), dict(word="ce,", start=19.12, end=19.9),
           dict(word="然后", start=19.9, end=20.2), dict(word="E", start=26.8, end=27.18),
           dict(word="mb", start=27.18, end=27.28), dict(word="ed", start=27.28, end=27.34),
           dict(word="ded", start=27.34, end=27.42), dict(word="的话", start=27.42, end=27.6),
           dict(word="r", start=27.6, end=27.7)]
    got = asr.join_subwords(raw)
    assert [w["word"].strip() for w in got] == ["就是", "indexing", "pipeline,", "sauce,", "然后", "Embedded", "的话", "r"]
    s = next(w for w in got if w["word"] == "sauce,")
    assert (s["start"], s["end"], s["probability"]) == (18.58, 19.9, 0.4)
    # an English transcript keeps its words (whisper's leading space starts each one); a gap splits too
    en = [dict(word=" Hello", start=0, end=0.4), dict(word=" world", start=0.4, end=0.8), dict(word=" don", start=0.9, end=1.0),
          dict(word="'t", start=1.0, end=1.1), dict(word="go", start=2.0, end=2.2)]
    assert [w["word"].strip() for w in asr.join_subwords(en)] == ["Hello", "world", "don't", "go"]
    # separate words written without spaces (another tool's word list) keep their gap: never glued together
    sep = [dict(word="去给", start=0, end=0.3), dict(word="Lakeside", start=0.34, end=0.8),
           dict(word="City", start=0.84, end=1.1), dict(word="College，", start=1.14, end=1.6)]
    assert [w["word"] for w in asr.join_subwords(sep)] == ["去给", "Lakeside", "City", "College，"]


def test_editor_words_join_subwords_and_redo_old_split_cache():
    from vstudio.project import outputs as O
    W = O._flat_words(dict(segments=[dict(words=[dict(word="这个", start=0, end=0.3), dict(word="s", start=0.3, end=0.4),
                                                  dict(word="au", start=0.4, end=0.5), dict(word="ce", start=0.5, end=0.7)])]))
    assert [w["w"] for w in W] == ["这个", "sauce"]
    old = dict(words=[dict(w="这个", t=0, te=0.3), dict(w="s", t=0.3, te=0.4), dict(w="au", t=0.4, te=0.5)])
    assert O._split_terms(old) and not O._split_terms(dict(old, joined=1))
    assert not O._split_terms(dict(words=[dict(w="Hello", t=0, te=0.4), dict(w="world", t=0.4, te=0.8)]))  # English
    assert not O._split_terms(dict(words=[dict(w="这个", t=0, te=0.3), dict(w="RAG", t=0.3, te=0.6)]))


def test_pipeline_output_opens_with_its_words_without_asr(th, monkeypatch):
    """A pipeline-made output has its transcript at once: the source words mapped through the job's cuts, cached
    as the output's transcript - no second ASR pass (the editor used to wait for 「听一遍」)."""
    oid = O.list_outputs(th)["outputs"][0]["id"]
    rec, doc = O._load(th, oid)
    p = O.transcript_path(doc)
    if os.path.exists(p):
        os.remove(p)

    def boom(*a, **k):
        raise AssertionError("transcribed again")
    monkeypatch.setattr(O, "TRANSCRIBE", boom)
    s = O.show(th, oid)
    assert s["words_sig"] and os.path.exists(p)
    W = json.load(open(p, encoding="utf-8"))["words"]
    assert len(W) >= 10 and O.words(doc) == W
    body = [c for c in rec["cues"] if (c.get("meta") or {}).get("kind") != "hook"]
    assert body
    for c in body:                                           # captions and words come from the same cut
        assert min(abs(w["t"] - c["start"]) for w in W) < 0.05, c


@media
def test_fresh_finals_are_what_goes_out(tmp_path, synth):
    """The edited clip is published as edited: its FINAL render, while it matches the edit; nothing once edited
    again (the original must not go out as if it were the edit, nor a stale render)."""
    w, oid = _work(tmp_path, synth)
    assert R.fresh_finals(w, oid) == {}                                          # never edited: the original
    O.edit(w, oid, [dict(op="cover", t=1.0, text="封面", style="card")])
    assert R.fresh_finals(w, oid) == {}                                          # edited, not rendered yet
    R.render(w, oid, quality="preview")
    assert R.fresh_finals(w, oid) == {}                                          # a preview never goes out
    R.render(w, oid, quality="final")
    fin = R.fresh_finals(w, oid)
    assert list(fin) == ["primary"] and os.path.exists(fin["primary"]["file"])
    assert fin["primary"]["cover"] and os.path.exists(fin["primary"]["cover"])
    O.edit(w, oid, [dict(op="caption_style", style=dict(position="top"))])
    assert R.fresh_finals(w, oid) == {}


@media
def test_incomplete_mp4_reports_an_actionable_error_and_recovers_after_replacement(tmp_path):
    p = tmp_path / "unfinished.mp4"
    p.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    with pytest.raises(O.OutputError) as err:
        O._probe_cached(str(p))
    assert err.value.info["code"] == "output-incomplete"
    assert str(tmp_path) not in str(err.value)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=s=64x64:d=1",
                    "-c:v", "libx264", str(p)], check=True)
    assert O._probe_cached(str(p))["duration"] > 0


@media
def test_failed_project_hides_partial_movie_but_keeps_playable_sibling(th, synth, tmp_path, monkeypatch):
    from vstudio.batch.store import Store
    from vstudio.project import manifests
    clone = tmp_path / 'project'
    shutil.copytree(th, clone)
    st = Store(str(clone / 'state'))
    try:
        st.x("UPDATE jobs SET state='failed'")
    finally:
        st.close()
    broken = tmp_path / 'partial.mp4'
    broken.write_bytes(b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 64)
    monkeypatch.setattr(manifests, 'resolve_ref', lambda _ref: lambda _p, _j, _rows: [
        dict(file=str(broken)), dict(file=synth['video'])])
    outputs = O._project_outputs(str(clone))
    assert outputs and all(o['file'] == synth['video'] for o in outputs)
    original = O._project_outputs(str(clone), playable=False)
    broken_id = next(o['id'] for o in original if o['file'] == str(broken))
    with pytest.raises(O.OutputError) as err:
        O.resolve(str(clone), broken_id)
    assert err.value.info['code'] == 'output-incomplete'

@media
def test_cover_aspect_changes_cover_only(tmp_path):
    from PIL import Image
    w = tmp_path / "cover-only"
    (w / "final").mkdir(parents=True)
    file = w / "final" / "landscape.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=320x180:rate=10", "-t", "0.5", "-pix_fmt", "yuv420p", str(file)], check=True)
    from vstudio.project import works
    works.adopt(str(w))
    oid = O.list_outputs(str(w))["outputs"][0]["id"]
    O.edit(str(w), oid, [dict(op="cover", t=0, text="Landscape", aspect="3:4")])
    state = O.show(str(w), oid)["state"]
    assert state["exports"] == [] and state["cover"]["aspect"] == "3:4"
    events = []
    r = R.render(str(w), oid, quality="preview", targets=["primary"], on_event=events.append)
    assert any(e.get("event") == "stage-start" and e.get("stage") == "final" for e in events)
    assert any(e.get("event") == "stage-start" and e.get("stage") == "cover" for e in events)
    assert len(r["targets"]) == 1
    target = r["targets"][0]
    assert target["canvas"][0] / target["canvas"][1] == pytest.approx(16 / 9)
    assert Image.open(target["cover"]).size == (1080, 1440)
    assert file.exists()



def test_cover_of_a_render_has_the_render_shape():
    """Dogfood 2026-12-08: a 16:9 YouTube render shipped a 1080x1920 cover. Her cover shape is for the clip's own
    video; an export target keeps its own shape, and a profile of the other orientation never decides the size."""
    from vstudio import platform as P
    yt = P.profile("youtube", "horizontal", use_persona=False)
    tt = P.profile("tiktok", "vertical", use_persona=False)
    assert R._cover_size(dict(target="youtube:horizontal", w=1920, h=1080, profile=yt)) == list(P.cover_size(yt))
    assert R._cover_size(dict(target="primary", w=1920, h=1080, profile=tt)) == [1920, 1080]
    assert R._cover_size(dict(target="primary", w=3840, h=2160, profile=None)) == [1920, 1080]
    assert R._cover_size(dict(target="primary", w=1080, h=1920, profile=tt)) == list(P.cover_size(tt))


@media
def test_ai_remote_sticker_is_local_before_apply_and_render(tmp_path, synth, monkeypatch):
    from vstudio.project import outassets
    w, oid = _work(tmp_path, synth)
    monkeypatch.setenv('VSTUDIO_LLM_OUTPUT_EDIT_PROVIDER', 'claude-code')
    def local_image(url, directory):
        assert url == 'https://example.com/cat.png'
        os.makedirs(os.path.join(directory, 'assets'), exist_ok=True)
        path = os.path.join(directory, 'assets', 'cat.png')
        shutil.copy(synth['sticker'], path)
        return path
    monkeypatch.setattr(outassets, 'image', local_image)
    monkeypatch.setattr(llm, 'complete', lambda *a, **k: dict(
        json=dict(summary='Sticker', ops=[dict(op='effect_add', effect='sticker', start=1, end=3,
                  params=dict(image='https://example.com/cat.png', x=.5, y=.4))]),
        provider='claude-code', model='test', cost_usd=0))
    result = O.ai(w, oid, 'add the cat sticker at the specified position', apply=True)
    assert result['applied'] and not result['dropped']
    state = O.show(w, oid)['state']
    assert os.path.isfile(state['effects'][0]['params']['image'])
    # Replay / rendering only sees a local file. No live URL is needed after applying.
    monkeypatch.setattr(outassets, 'image', lambda *a: pytest.fail('replay must not fetch again'))
    rendered = R.render(w, oid, quality='preview')
    assert rendered['ok'] and rendered['targets']


@pytest.mark.parametrize("lang,text", [("fr", "Bonjour tout le monde."),
                                      ("ja", "今日は字幕を確認します。"),
                                      ("ko", "오늘 자막을 확인합니다.")])
def test_translated_pipeline_uses_replacement_captions(th, lang, text, monkeypatch):
    from vstudio import platform as P
    # Caption timing is independent of the voices installed on the test machine.
    monkeypatch.setattr(R, "_voice_for", lambda *a: ("system", None))
    oid, _ = _pipeline(th)
    rec, doc = O._load(th, oid)
    st = O.empty_state()
    st["speed"] = 2.0
    st["captions"]["enabled"] = True
    st["captions"]["added"] = [dict(start=0, end=2, text="Editorial note")]
    tg = dict(target="youtube:horizontal", w=640, h=360, profile=P.profile("youtube"),
              layout="auto", lang=lang, lines=[[0, 2, "Original speech", text]])
    p = R.plan(rec, doc, st, tg, "preview")
    assert R.target_lang(tg) == lang
    assert p["audio"]["voice"]["lang"] == lang
    assert p["final"]["visual"]["captions"] == sorted([[0, 1, text], [0, 1, "Editorial note"]])
    # A normal version still retains the original captions.
    original = R.plan(rec, doc, st, dict(tg, lang=None, lines=[]), "preview")
    assert len(original["final"]["visual"]["captions"]) > 1


def test_translated_voice_selection_invalidates_audio_cache(th, monkeypatch):
    from vstudio import platform as P, tts
    oid, _ = _pipeline(th)
    rec, doc = O._load(th, oid)
    tg = dict(target="youtube:horizontal", w=640, h=360, profile=P.profile("youtube"),
              layout="auto", lang="zh", lines=[[0, 2, "Original speech", "你好。"]])
    monkeypatch.setattr(R, "VOICE", None)
    monkeypatch.setattr(R, "_voice_for", lambda *a: ("qwen", "serena"))
    first = R.plan(rec, doc, O.empty_state(), tg, "preview")
    monkeypatch.setattr(R, "_voice_for", lambda *a: ("system", None))
    monkeypatch.setattr(tts, "prefs", lambda: dict(system_voice="Tingting"))
    second = R.plan(rec, doc, O.empty_state(), tg, "preview")
    monkeypatch.setattr(tts, "prefs", lambda: dict(system_voice="Lili (Premium)"))
    third = R.plan(rec, doc, O.empty_state(), tg, "preview")
    assert len({p["audio"]["key"] for p in (first, second, third)}) == 3
    assert len({p["final"]["key"] for p in (first, second, third)}) == 3
    assert len({p["timeline"]["key"] for p in (first, second, third)}) == 1


@media
def test_translated_render_caption_toggle_preserves_voice(th, monkeypatch):
    from vstudio import audio as A
    import numpy as np
    oid, _ = _pipeline(th)
    monkeypatch.setattr(O, "TRANSLATE", lambda system, prompt:
                        ([dict(n=i + 1, t="Bonjour.") for i, _ in enumerate(prompt.splitlines())], dict(provider="test")))
    spoken = []
    def voice(text, lang, out):
        spoken.append((text, lang))
        t = np.arange(int(.12 * A.SR)) / A.SR
        A.write_wav(out, np.stack([.2 * np.sin(2 * np.pi * 440 * t)] * 2, 1), A.SR)
    monkeypatch.setattr(R, "VOICE", voice)
    O.edit(th, oid, [dict(op="reset"), dict(op="speed", value=1.2),
                     dict(op="export_add", target="youtube", lang="fr")])
    rec, doc = O._load(th, oid)
    st = doc.state()
    target = st["exports"][0]["target"]
    tg = R.targets_of(rec, st, target)[0]
    on = R.plan(rec, doc, st, tg, "preview")
    assert on["final"]["visual"]["captions"]
    first = R.render(th, oid, targets=target)
    assert first["ok"] and spoken and all(lang == "fr" for _, lang in spoken)
    from vstudio.subs import srt_read
    tracks = first["targets"][0]["sidecars"]
    assert len(tracks) == 4
    assert {t["lang"] for t in tracks if t["role"] == "speech"} == {"fr"}
    exported = srt_read(tracks[0]["file"])
    assert [(c.start, c.end, c.text) for c in exported] == [tuple(c) for c in on["final"]["visual"]["captions"]]
    manifest = json.load(open(R.manifest_path(doc)))
    assert manifest["renders"][target + ".preview"]["sidecars"] == tracks
    assert R.checked_sidecars(manifest["renders"][target + ".preview"], os.path.dirname(R.manifest_path(doc))) == (tracks, [])
    first_audio = A.decode_audio(first["targets"][0]["file"], sr=A.SR, channels=2)
    calls = len(spoken)
    O.edit(th, oid, dict(op="captions", enabled=False))
    rec, doc = O._load(th, oid)
    off = R.plan(rec, doc, doc.state(), tg, "preview")
    assert off["final"]["visual"]["captions"] == []
    assert off["audio"]["key"] == on["audio"]["key"]
    assert off["final"]["key"] != on["final"]["key"]
    second = R.render(th, oid, targets=target)
    assert second["ok"] and len(spoken) == calls
    off_tracks = second["targets"][0]["sidecars"]
    assert len(off_tracks) == 2 and all(t["role"] == "speech" and t["lang"] == "fr" for t in off_tracks)
    assert [c.text for c in srt_read(off_tracks[0]["file"])] == [c.text for c in exported]
    second_audio = A.decode_audio(second["targets"][0]["file"], sr=A.SR, channels=2)
    assert first_audio.shape == second_audio.shape
    assert np.allclose(first_audio, second_audio, atol=1e-5)
    assert any(s["stage"] == "audio" and s["cached"] for s in second["targets"][0]["stages"])
    assert abs(second["targets"][0]["duration"] - on["timeline"]["duration"]) < .1


@media
@pytest.mark.parametrize("source,target,text", [("fr", "en", "Bonjour tout le monde."),
                                               ("ja", "en", "今日はいい天気です。"),
                                               ("ko", "en", "오늘 날씨가 좋습니다."),
                                               ("fr", "fr", "Bonjour tout le monde.")])
def test_export_translation_preserves_asr_language(tmp_path, synth, monkeypatch, source, target, text):
    w, oid = _work(tmp_path, synth)
    monkeypatch.setattr(O, "TRANSCRIBE", lambda path, language=None:
                        dict(language=source, words=[dict(w=text, t=0, te=2)]))
    prompts = []
    def translate(system, prompt):
        prompts.append(system)
        return dict(lines=[dict(n=1, t="Hello everyone.")]), dict(provider="test")
    monkeypatch.setattr(O, "TRANSLATE", translate)
    rec, doc = O._load(w, oid)
    assert O.words(doc)
    # Reopening the edit must keep the ASR result's language without transcribing again.
    monkeypatch.setattr(O, "TRANSCRIBE", lambda *a, **k: pytest.fail("cached transcript must be reused"))
    O.edit(w, oid, dict(op="export_add", target="youtube", lang=target))
    rec, doc = O._load(w, oid)
    version = doc.state()["exports"][0]
    assert version["src_lang"] == source
    assert bool(prompts) == (source != target)
    assert version["lines"][0][3] == ("Hello everyone." if source != target else text)
    with open(O.transcript_path(doc)) as f:
        assert json.load(f)["language"] == source


def test_caption_sidecars_preserve_final_time_overlap_and_revision(tmp_path):
    import hashlib
    from vstudio.subs import srt_read
    p = dict(final=dict(key='revision-one', visual=dict(captions=[
        [-1, 1.5, 'First'], [1, 3, 'Second'], [4, 5, 'Outside'] ])))
    tracks = R.caption_sidecars(p, str(tmp_path), 'youtube.final', 2)
    assert {t['format'] for t in tracks} == {'srt', 'vtt'}
    for track in tracks:
        assert track['lang'] == 'und' and track['cues'] == 2
        assert track['sha256'] == hashlib.sha256(open(track['file'], 'rb').read()).hexdigest()
    cues = srt_read(tracks[0]['file'])
    assert [(c.start, c.end, c.text) for c in cues] == [(0, 1.5, 'First'), (1, 2, 'Second')]
    previous = open(tracks[0]['file']).read()
    p['final']['key'] = 'revision-two'
    p['final']['visual']['captions'] = [[0, 1, 'Changed']]
    new = R.caption_sidecars(p, str(tmp_path), 'youtube.final', 2)
    assert new[0]['file'] != tracks[0]['file']
    assert open(tracks[0]['file']).read() == previous
    p['final']['visual']['captions'] = []
    assert R.caption_sidecars(p, str(tmp_path), 'youtube.final', 2) == []


@pytest.mark.parametrize('damage,reason', [('subtitle', 'file-changed'), ('missing', 'file-missing'),
    ('revision', 'revision-mismatch'), ('video', 'video-changed'), ('outside', 'outside-render-directory')])
def test_publishing_caption_integrity(tmp_path, damage, reason):
    video = tmp_path/'video.mp4'
    video.write_bytes(b'video revision one')
    p = dict(final=dict(key='revision-one', visual=dict(captions=[[0, 1, 'Bonjour.']])))
    tracks = R.caption_sidecars(p, str(tmp_path), 'primary.final', 2)
    record = dict(file=str(video), video_sig=O.file_sig(str(video)), key='revision-one', sidecars=tracks)
    assert R.checked_sidecars(record, str(tmp_path)) == (tracks, [])
    from pathlib import Path
    if damage == 'subtitle':
        Path(tracks[0]['file']).write_text('stale subtitles')
    elif damage == 'missing':
        Path(tracks[0]['file']).unlink()
    elif damage == 'revision':
        tracks[0]['render_key'] = 'old-revision'
    elif damage == 'video':
        video.write_bytes(b'other video')
    else:
        record['sidecars'][0]['file'] = str(tmp_path.parent/'outside.srt')
    valid, issues = R.checked_sidecars(record, str(tmp_path))
    assert issues[0]['reason'] == reason
    assert len(valid) == (0 if damage == 'video' else 1)


@pytest.mark.parametrize('lang,text', [('fr', 'Bonjour.'), ('ja', 'こんにちは。'), ('ko', '안녕하세요.')])
def test_speech_caption_track_excludes_editorial_text_and_survives_burn_off(tmp_path, lang, text):
    from vstudio.subs import srt_read
    p = dict(final=dict(key='render', visual=dict(captions=[[0, 1, 'Editorial note']])),
             audio=dict(voice=dict(lang=lang, lines=[[0, 1, text]])))
    tracks = R.caption_sidecars(p, str(tmp_path), 'video', 2)
    speech = [t for t in tracks if t['role'] == 'speech']
    assert len(speech) == 2
    assert all(t['lang'] == lang for t in speech)
    assert [c.text for c in srt_read(speech[0]['file'])] == [text]
    p['final']['key'] = 'caption-off'
    p['final']['visual']['captions'] = []
    off = R.caption_sidecars(p, str(tmp_path), 'video', 2)
    assert len(off) == 2 and all(t['role'] == 'speech' for t in off)


@pytest.mark.parametrize('extra_lang,expected', [('fr', True), ('en', False), (None, False)])
def test_speech_captions_require_consistent_narration_language(tmp_path, extra_lang, expected):
    from vstudio.subs import srt_read
    p = dict(final=dict(key='render', visual=dict(captions=[])),
             audio=dict(voice=dict(lang='fr', lines=[[0, 1, 'Bonjour.']]),
                        vo=[dict(lang=extra_lang, lines=[[1, 2, 'Encore.']])]))
    tracks = R.caption_sidecars(p, str(tmp_path), 'video', 2)
    assert bool(tracks) == expected
    if expected:
        assert [c.text for c in srt_read(tracks[0]['file'])] == ['Bonjour.', 'Encore.']


@pytest.mark.parametrize('reader', ['job', 'file'])
def test_secondary_edit_keeps_bilingual_cue_payload(tmp_path, reader):
    path = tmp_path/'cues.json'
    path.write_text(json.dumps(dict(cues=[dict(start=1, end=3, text='你好', alt='Hello',
                                               meta=dict(kind='speech', language='zh'))])))
    cues = O._cues_of_job(dict(compose=dict(out=dict(cues=str(path)))), {}) if reader == 'job' else O._cues_file(str(path))
    assert cues[0]['alt'] == 'Hello'
    assert cues[0]['meta']['language'] == 'zh'
    assert R.mono_caption(cues[0]['text'], cues[0]['alt'], 'en') == 'Hello'
    assert R.mono_caption(cues[0]['text'], cues[0]['alt'], 'zh', both=True) == '你好\nHello'


def test_secondary_bilingual_cues_retime_with_speed(th, tmp_path, monkeypatch):
    from vstudio import platform as P, subs
    oid, _ = _pipeline(th)
    rec, doc = O._load(th, oid)
    path = tmp_path/'bilingual.json'
    path.write_text(json.dumps(dict(cues=[dict(start=0, end=4, text='你好', alt='Hello')])))
    rec['cues'] = O._cues_file(str(path))
    st = O.empty_state()
    st['speed'] = 2.0
    st['captions']['enabled'] = True
    tg = dict(target='youtube:horizontal', w=640, h=360, profile=P.profile('youtube'), layout='auto')
    plan = R.plan(rec, doc, st, tg, 'preview')
    assert plan['final']['visual']['captions'] == [[0, 2, 'Hello']]
    monkeypatch.setattr(subs, 'bilingual_wanted', lambda: True)
    plan = R.plan(rec, doc, st, dict(tg, profile=None), 'preview')
    assert plan['final']['visual']['captions'] == [[0, 2, '你好\nHello']]


@pytest.mark.parametrize('language', ['fr', 'ja', 'ko', 'zh'])
def test_original_speech_sidecars_follow_cut_speed_and_caption_off(th, tmp_path, language):
    from vstudio.subs import srt_read
    oid, _ = _pipeline(th)
    rec, doc = O._load(th, oid)
    O.write_words(doc, [dict(w='Bonjour.', t=0, te=1), dict(w='Removed.', t=1.1, te=1.9),
                        dict(w='Encore.', t=2, te=4)], language)
    st = O.empty_state()
    st['cuts'] = [[1, 2, 'aside']]
    st['speed'] = 2
    st['captions']['enabled'] = False
    tg = R.targets_of(rec, st, ['primary'])[0]
    p = R.plan(rec, doc, st, tg, 'preview', watermark=False)
    speech = p['final']['speech']
    assert speech['lang'] == language
    assert 'Removed' not in str(speech['lines'])
    assert speech['lines'][-1][1] == 1.5
    tracks = R.caption_sidecars(p, str(tmp_path), 'video', p['timeline']['duration'])
    assert len(tracks) == 2 and all(t['role'] == 'speech' for t in tracks)
    assert 'Encore.' in ' '.join(c.text for c in srt_read(tracks[0]['file']))
    old_key = p['final']['key']
    O.write_words(doc, [dict(w='Correction.', t=0, te=1)], language)
    assert R.plan(rec, doc, st, tg, 'preview', watermark=False)['final']['key'] != old_key


@pytest.mark.parametrize('case', ['stale', 'unknown', 'voice', 'narration', 'silent'])
def test_original_speech_never_labels_unverified_or_replaced_audio(tmp_path, case):
    from types import SimpleNamespace
    doc = SimpleNamespace(dir=str(tmp_path), d=dict(source_sig='current'),
                          rec=dict(file='source.mp4', info=dict(duration=3)))
    O.write_words(doc, [dict(w='Bonjour.', t=0, te=1)], None if case == 'unknown' else 'fr')
    if case == 'stale':
        doc.d['source_sig'] = 'other'
    audio = dict(has_audio=case != 'silent')
    if case == 'voice':
        audio['voice'] = dict(lang='en')
    if case == 'narration':
        audio['vo'] = [dict(lang='fr')]
    assert R.original_speech(doc, O.Timeline(O.empty_state(), 3), audio) is None


@media
def test_original_speech_track_is_bound_to_native_render(th):
    from vstudio.subs import srt_read
    oid, _ = _pipeline(th)
    rec, doc = O._load(th, oid)
    O.write_words(doc, [dict(w='大家好。', t=0, te=1), dict(w='介绍。', t=2, te=3)], 'zh')
    O.edit(th, oid, [dict(op='speed', value=2)])
    result = R.render(th, oid, quality='preview', watermark=False)['targets'][0]
    speech = [t for t in result['sidecars'] if t['role'] == 'speech']
    assert len(speech) == 2 and all(t['lang'] == 'zh' for t in speech)
    cues = srt_read(speech[0]['file'])
    assert cues[-1].end == 1.5
    subprocess.run(['ffmpeg', '-v', 'error', '-i', result['file'], '-f', 'null', '-'], check=True)


def test_tighter_without_a_model_uses_the_pause_and_filler_tools(tmp_path, synth, monkeypatch):
    """Dogfood 2026-12-08: the "Tighter" button under every clip answered "No AI model connected". With no model,
    "tighter" / "remove the pauses" / 紧凑 are the transcript's Pauses (each pause over 0.6 s -> 0.25 s) and the plain
    hesitations (um / 嗯) - the same cuts as its offline tools."""
    w, oid = _work(tmp_path, synth)
    f = os.path.join(w, "final", "clip.mp4")
    words = [dict(x) for x in synth["truth"]]
    for x in words[5:]:                              # a 1.2 s pause after word 4 (the audio is not asked: by gap)
        x["t"], x["te"] = round(x["t"] + 1.2, 3), round(x["te"] + 1.2, 3)
    _TRUTH[f] = words
    monkeypatch.setattr(llm, "route", lambda *a, **k: llm.Route("none", None, {}, "test"))
    assert O.wants_tighter("Make it tighter") and O.wants_tighter("再紧凑一点") and O.wants_tighter("cut the long pauses")
    assert not O.wants_tighter("make the captions bigger")
    for said in ("Make it tighter", "再紧凑一点"):
        r = O.ai(w, oid, said)
        assert r["provider"] == "rules"
        gaps = [p["normalized"] for p in r["proposed"] if p["normalized"]["op"] == "cut"]
        assert gaps and all(g["why"] == "pause" for g in gaps), r
        assert any(abs(g["start"] - (words[4]["te"] + 0.125)) < 0.01 for g in gaps), gaps
    O.ai(w, oid, "Make it tighter", apply=True)
    assert not [p for p in O.ai(w, oid, "Make it tighter")["proposed"] if p["normalized"]["op"] == "cut"]


def test_final_cover_is_exactly_one_frame(tmp_path):
    import cv2
    import numpy as np
    from vstudio.project import works
    w = tmp_path / "intro"
    (w / "final").mkdir(parents=True)
    file = w / "final" / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:size=320x180:rate=10",
                    "-t", "1", "-pix_fmt", "yuv420p", str(file)], check=True)
    works.adopt(str(w))
    oid = O.list_outputs(str(w))["outputs"][0]["id"]
    O.edit(str(w), oid, [dict(op="cover", t=0, text="Example", style="card")])
    target = R.render(str(w), oid, quality="final", targets=["primary"])["targets"][0]
    cap = cv2.VideoCapture(target["file"])
    try:
        assert cap.get(cv2.CAP_PROP_FRAME_COUNT) == 10
        first, second = cap.read()[1], cap.read()[1]
        expected = cv2.resize(cv2.imread(target["cover"]), first.shape[1::-1], interpolation=cv2.INTER_AREA)
        assert np.mean(cv2.absdiff(first, expected)) < 5
        assert np.mean(second) < 2 and np.max(first) > 100
    finally:
        cap.release()


def test_shot_camera_keeps_subject_still_and_covers_corners():
    import numpy as np
    frame = np.full((80, 120, 3), 50, dtype=np.uint8)
    frame[30:34, 75:79] = 255
    def camera(x, mode):
        return FX.PunchIn(dict(params=dict(scale=1.5, x=x, y=.4, hold=mode)), 120, 80)
    cam = camera(.64, "frame")
    for t in (0, .5, .999):
        result = cam.draw(frame.copy(), t, 1)
        assert result[40, 60].min() > 200
        assert result.min() >= 50
    assert camera(1, "frame").draw(frame.copy(), .5, 1).min() >= 50
    assert camera(.64, "return").factor(0, 1) == 1
    assert camera(.64, "stay").factor(1, 1) == 1.5


@media
def test_fixed_shot_is_framed_once_on_vertical_export(tmp_path, synth, monkeypatch):
    samples, _, duration = H.synth_speech(WORDS)
    wide = H.make_video(str(tmp_path / "wide.mp4"), samples, 48000, duration, size="640x360")
    w, oid = _work(tmp_path, dict(synth, video=wide))
    O.edit(w, oid, [dict(op="effect_add", effect="punch-in", start=.5, end=1.5,
                         params=dict(x=.8, y=.35, scale=1.2, hold="frame")),
                    dict(op="export_add", target="9:16")])
    plans = {}
    original = R.plan

    def record(rec, doc, st, tg, quality, *args, **kw):
        p = original(rec, doc, st, tg, quality, *args, **kw)
        plans[tg["target"]] = p
        return p

    monkeypatch.setattr(R, "plan", record)
    rendered = R.render(w, oid, quality="preview", targets="all")
    assert len(rendered["targets"]) == 2
    assert plans[O.target_key("9:16")]["canvas"]["focus_windows"] == [[.5, 1.5, .8, .35, 1.2]]
    assert not plans[O.target_key("9:16")]["final"]["visual"]["layers"]
    assert plans["primary"]["final"]["visual"]["layers"][0]["effect"] == "punch-in"


@media
def test_literal_local_edits_skip_transcription_and_model(tmp_path, synth, monkeypatch):
    w, oid = _work(tmp_path, synth)
    monkeypatch.setenv("VSTUDIO_LLM_OUTPUT_EDIT_PROVIDER", "ollama")
    def unexpected(*args, **kwargs):
        pytest.fail("unexpected transcription or model")
    monkeypatch.setattr(llm, "complete", unexpected)
    monkeypatch.setattr(O, "_ai_context", unexpected)
    for prompt, key, value in [("1.2倍速", "value", 1.2), ("剪掉开头 1 秒", "start", 1),
                               ("cut the first 0.5 seconds", "start", .5)]:
        r = O.ai(w, oid, prompt)
        assert r["provider"] == "rules" and r["turn"] and not r["applied"]
        assert r["proposed"][0]["op"][key] == value
        assert not any(w["code"] == "no-model" for w in r["warnings"])
    assert O.ai(w, oid, "8倍速")["dropped"]
    assert O.ai(w, oid, "1.1x speed", provider="none")["provider"] == "rules"


@media
def test_local_compound_and_selection_still_use_model(tmp_path, synth, monkeypatch):
    w, oid = _work(tmp_path, synth)
    monkeypatch.setenv("VSTUDIO_LLM_OUTPUT_EDIT_PROVIDER", "ollama")
    calls = []

    def answer(task, system, prompt, **kwargs):
        calls.append(prompt)
        return dict(json=dict(ops=[]), provider="ollama", model="local", cost_usd=0.0)

    monkeypatch.setattr(llm, "complete", answer)
    O.ai(w, oid, "不要剪掉开头1秒，放大画面")
    O.ai(w, oid, "1.2倍速", context=dict(range=[1, 2]))
    O.ai(w, oid, "1.2倍速", provider="ollama")
    assert len(calls) == 3 and '"focus"' in calls[1]


@media
def test_failed_reexport_keeps_the_last_video_cover_and_manifest(tmp_path, synth, monkeypatch):
    from pathlib import Path

    w, oid = _work(tmp_path, synth)
    O.edit(w, oid, dict(op="cover", t=0, text="Before"))
    previous = R.render(w, oid, quality="final")["targets"][0]
    video, cover = Path(previous["file"]), Path(previous["cover"])
    manifest = video.parent / "manifest.json"
    saved = {p: p.read_bytes() for p in (video, cover, manifest, Path(w) / oid)}
    O.edit(w, oid, dict(op="cover", t=0, text="After"))
    link, copy, replace = os.link, shutil.copy2, os.replace

    def no_link(src, dst, **kw):
        if str(src).endswith(".jpg"):
            raise OSError("no hard links")
        return link(src, dst, **kw)

    def interrupted(src, dst, **kw):
        if str(src).endswith(".jpg"):
            Path(dst).write_bytes(b"partial")
            raise OSError("disk full")
        return copy(src, dst, **kw)

    def busy(src, dst):
        if Path(dst) == manifest and Path(src).name == "new.json":
            raise OSError("cannot install manifest")
        return replace(src, dst)

    for failure in ("copy", "manifest"):
        with monkeypatch.context() as patch:
            if failure == "copy":
                patch.setattr(os, "link", no_link)
                patch.setattr(shutil, "copy2", interrupted)
            else:
                patch.setattr(os, "replace", busy)
            with pytest.raises(O.OutputError, match="disk full|cannot install manifest"):
                R.render(w, oid, quality="final")
        assert all(p.read_bytes() == data for p, data in saved.items())
        status = O.show(w, oid)["renders"][0]
        assert status["exists"] and not status["fresh"]
        assert not R.fresh_finals(w, oid)
        assert not list(video.parent.glob(".publish-*"))

    preview = R.render(w, oid, quality="preview")["targets"][0]
    assert preview["cover"] != str(cover) and cover.read_bytes() == saved[cover]
    monkeypatch.setattr(os, "link", no_link)
    current = R.render(w, oid, quality="final")["targets"][0]
    assert current["file"] == previous["file"] and current["cover"] == previous["cover"]
    assert video.read_bytes() != saved[video] and cover.read_bytes() != saved[cover]
    assert R.fresh_finals(w, oid)["primary"]["key"] == current["key"]


def test_killed_export_child_leaves_previous_pair_readable(tmp_path):
    from pathlib import Path
    from types import SimpleNamespace

    doc = SimpleNamespace(dir=str(tmp_path))
    directory = tmp_path / "renders"
    directory.mkdir()
    video, cover = directory / "primary.final.mp4", directory / "primary.cover.jpg"
    video.write_bytes(b"old video")
    cover.write_bytes(b"old cover")
    key = "primary.final"
    R.write_json(R.manifest_path(doc), {"renders": {key: dict(file=str(video), cover=str(cover))}})
    script = """
import os, sys
from pathlib import Path
from types import SimpleNamespace
from vstudio.project import outrender as R
video, cover = sys.argv[1:]
def stop_after_video(src, dst):
    os.replace(src, dst)
    if dst == video:
        os._exit(77)
R.oscompat.replace = stop_after_video
doc = SimpleNamespace(dir=str(Path(video).parents[1]))
R._publish_render(doc, 'clip', 'primary.final', [(video+'.new', video), (cover+'.new', cover)],
                  dict(file=video, cover=cover))
"""
    files = [(str(p) + ".new", str(p)) for p in (video, cover)]
    for src, dst in files:
        Path(src).write_bytes(Path(dst).read_bytes().replace(b"old", b"new"))
    child = subprocess.run([sys.executable, "-c", script, str(video), str(cover)],
                           env=dict(os.environ, PYTHONPATH=os.path.join(ROOT, "lib")), timeout=30)
    assert child.returncode == 77
    last = R._render_manifest(doc)["renders"][key]
    assert Path(last["file"]).read_bytes() == b"old video"
    assert Path(last["cover"]).read_bytes() == b"old cover"
    R._publish_render(doc, "clip", key, files, dict(file=str(video), cover=str(cover)))
    assert R._render_manifest(doc)["renders"][key]["file"] == str(video)
    assert video.read_bytes() == b"new video" and cover.read_bytes() == b"new cover"


def test_unreadable_manifest_does_not_discard_any_render(tmp_path):
    from types import SimpleNamespace

    directory = tmp_path / "renders"
    directory.mkdir()
    manifest = directory / "manifest.json"
    manifest.write_bytes(b'{"renders":')
    video = directory / "primary.final.mp4"
    video.write_bytes(b"old")
    new = tmp_path / "new.mp4"
    new.write_bytes(b"new")
    with pytest.raises(ValueError):
        R._publish_render(SimpleNamespace(dir=str(tmp_path)), "clip", "primary.final",
                          [(str(new), str(video))], dict(file=str(video)))
    assert manifest.read_bytes() == b'{"renders":'
    assert video.read_bytes() == b"old"
    assert not list(directory.glob(".publish-*"))
