"""Source/edited-clock provenance, real multi-canvas graphics and second-edit preservation."""
import shutil
import subprocess
import json

import numpy as np
import pytest

from vstudio import spoken
from vstudio.project import outfx


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("VSTUDIO_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("VSTUDIO_DEFAULT_PERSONA", "1")


CUES = [dict(start=i, end=i + 1, text=t) for i, t in enumerate([
    "这是我的经历。", "副业改变了我的想法。", "不只是收入。", "认识不同圈子的人。", "交流更深入。", "思路也更开阔。",
    "这对我很重要。", "这是新的可能。", "保持好奇。", "谢谢。", "结束。", "再见。"])]
BEAT = dict(**{"from": 3, "to": 5}, kind="chain", title="副业",
            items=["新圈子", "深交流", "新思路"], evidence="认识不同圈子的人。")


def test_plan_uses_actual_edited_cue_indices():
    seen = []
    def model(task, system, prompt, **kw):
        seen.append((task, prompt))
        return dict(provider="test", json=dict(beats=[BEAT]))
    plan = spoken.plan(CUES, 12, complete=model)
    assert seen[0][0] == "edit" and "[3] 3.000–4.000" in seen[0][1]
    assert plan["effects"][0]["start"] == 3 and plan["effects"][0]["end"] == 6
    assert plan["effects"][0]["params"]["kind"] == "chain"


@pytest.mark.parametrize("change", [{"from": -1}, {"from": True}, {"from": 0}, {"to": 100},
                                     {"evidence": "我赚了十万美元"}, {"title": "赚了100万元"},
                                     {"kind": "made-up"}, {"kind": "contrast"}, {"items": []}])
def test_rejects_unsupported_or_ungrounded_beats(change):
    with pytest.raises(ValueError):
        spoken.validate(dict(beats=[dict(BEAT, **change)]), CUES, 12)


@pytest.mark.parametrize("size", [(640, 360), (360, 640), (450, 600)])
def test_card_is_readable_seek_safe_and_animated_on_each_canvas(size):
    w, h = size
    inst = spoken.validate(dict(beats=[BEAT]), CUES, 12)[0]
    safe = (w * .07, h * .07, w * .92, h * .9)
    layer = outfx.make_layer(inst, w, h, safe)
    base = np.full((h, w, 3), 80, np.uint8)
    frames = []
    for t in (0, .6, 1.5, .6, 2.5):
        frame = base.copy(); layer.draw(frame, t, 3); frames.append(frame)
    assert np.array_equal(frames[0], base)
    assert np.array_equal(frames[1], frames[3])  # seeking backwards does not accumulate transforms
    assert not np.array_equal(frames[1], frames[2])
    assert np.mean(np.abs(frames[2].astype(float) - base)) > 30
    assert all(x >= 0 and y >= 0 and x + bw <= w and y + bh <= h * .76
               for x, y, bw, bh in layer.boxes)


def test_pipeline_second_edits_keep_and_can_remove_recipe_graphics(tmp_path):
    from vstudio.project.outputs import Doc
    source = tmp_path / "video.mp4"; source.write_bytes(b"source signature")
    effect = spoken.validate(dict(beats=[BEAT]), CUES, 12)[0]
    rec = dict(file=str(source), id="x", owner=str(tmp_path), kind="project", mode="pipeline",
               edit_dir=str(tmp_path / "edits"), baseline_effects=[effect])
    doc = Doc(rec)
    assert doc.state()["effects"] == [effect]
    doc.d["steps"] = [dict(id="s1", ops=[dict(op="effect_remove", id=effect["id"])])]
    assert doc.state()["effects"] == []
    assert rec["baseline_effects"] == [effect]
    doc.d["steps"].append(dict(id="s2", ops=[dict(op="reset")]))
    assert doc.state()["effects"] == [effect]
    rec["mode"] = "flattened"
    assert Doc(rec).state()["effects"] == []  # a flattened file already contains its graphics


def test_finishing_stage_uses_proofread_captions_and_routes_into_export(tmp_path, monkeypatch):
    from vstudio.batch import stages
    from vstudio.batch.recipes import Ctx
    raw = tmp_path / "raw.json"; raw.write_text(json.dumps(dict(cues=[dict(start=0, end=1, text="wrong")])))
    proof = tmp_path / "proof.json"; proof.write_text(json.dumps(dict(cues=CUES), ensure_ascii=False))
    source = tmp_path / "master.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "color=c=blue:s=320x180:r=15:d=12", "-c:v", "libx264", str(source)], check=True)
    params = dict(finishing="editorial", title="我的经历")
    ctx = Ctx(dict(params=params), {}, str(tmp_path),
              dict(compose=dict(master=str(source), cues=str(raw), duration=12), proofread=dict(cues=str(proof))), str(tmp_path))
    got = []
    real_plan = spoken.plan
    def local_plan(cues, duration, title, **kwargs):
        got.extend(cues)
        assert kwargs["images"] and "sampling gap" in kwargs["source_context"]
        return real_plan(cues, duration, title, **kwargs, complete=lambda *a, **kw: dict(json=dict(beats=[BEAT])))
    monkeypatch.setattr(spoken, "plan", local_plan)
    # The stage uses the same planner implementation; only the external text-model boundary is replaced.
    result = stages.run_finish(ctx)
    assert got == CUES
    assert result["effects"][0]["params"]["items"] == BEAT["items"]
    saved = json.loads((tmp_path / "editorial-plan.json").read_text())
    assert saved["effects"] == result["effects"]
    assert "sampling gap" in saved["source_visual_context"]
    dag = {s.name: s for s in stages.speech_stages()}
    assert "finish" in dag["export"].deps and dag["finish"].enabled(ctx.job, {})
    assert not dag["finish"].enabled(dict(params={}), {})


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_real_export_draws_graphics_even_with_captions_off_and_watermark_on(tmp_path, monkeypatch):
    import cv2
    from vstudio import export, platform, watermark
    source = tmp_path / "source.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x304050:s=640x360:r=15:d=8",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=8", "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", "-shortest", str(source)], check=True)
    # Real watermark callback with a tiny test image; this previously eligible fast path must still draw effects.
    from PIL import Image
    mark = tmp_path / "mark.png"; Image.new("RGBA", (30, 10), (30, 180, 140, 255)).save(mark)
    monkeypatch.setattr(watermark, "resolve", lambda *a, **k: dict(kind="image", image=str(mark)))
    prof = platform.profile("youtube", "horizontal", overrides=dict(w=640, h=360, safe=dict(left=25, right=25, top=20, bottom=20)))
    effect = spoken.validate(dict(beats=[BEAT]), CUES, 12)[0]
    out = tmp_path / "out"; out.mkdir()
    result = export.export_one(str(source), prof, str(out), captions=False, watermark=True,
                               effects=[effect], encoder="libx264", preset="ultrafast", mode="letterbox")
    cap = cv2.VideoCapture(str(out / result["file"]))
    cap.set(cv2.CAP_PROP_POS_MSEC, 1000); ok1, before = cap.read()
    cap.set(cv2.CAP_PROP_POS_MSEC, 4500); ok2, during = cap.read(); cap.release()
    assert ok1 and ok2 and during.mean() > before.mean() + 50
    from vstudio import media
    assert media.probe(str(out / result["file"]))["has_audio"]
    from vstudio.batch.qc import run_gates
    man = tmp_path / "manifest.json"; man.write_text(json.dumps(dict(exports=[result])))
    cues = tmp_path / "cues.json"; cues.write_text(json.dumps(dict(cues=[])))
    report = run_gates(dict(id="sample", recipe="longform-slices", params=dict(finishing="editorial")),
                       dict(qc=dict(verify=False)), dict(compose=dict(cues=str(cues)),
                       export=dict(manifest=str(man), exports=[dict(result, file=str(out / result["file"]))])))
    assert next(c for c in report["checks"] if c["name"] == "flicker")["ok"]


def test_invalid_external_plan_is_repaired_with_original_caption_context():
    calls = []
    def model(task, system, prompt, **kw):
        calls.append(prompt)
        return dict(json=dict(beats=[dict(BEAT, **({"from": 0} if len(calls) == 1 else {}))]),
                    provider="test", model="test")
    result = spoken.plan(CUES, 12, complete=model)
    assert result["effects"][0]["start"] == 3
    assert len(calls) == 2 and result["repairs"]
    assert "VALIDATION ERROR" in calls[1] and "[3] 3.000–4.000" in calls[1]


def test_invalid_plan_never_counts_as_applied_after_repair_limit():
    calls = []
    def model(*a, **kw):
        calls.append(a)
        return dict(json=dict(beats=["bad beat"]))
    with pytest.raises(ValueError, match="still invalid after one repair"):
        spoken.plan(CUES, 12, complete=model)
    assert len(calls) == 2


@pytest.mark.parametrize("texts,kind,title,items", [
    (["Start with the request.", "Then the server responds."], "chain", "Request / response", ["Request", "Response"]),
    (["录课先讲输入", "再演示输出"], "chain", "输入与输出", ["输入", "输出"]),
    (["The demo shows a saved draft.", "It does not show a published post."], "contrast", "What is demonstrated", ["Saved draft", "Publishing unverified"]),
    (["这是我的面试经历", "不代表每个人都一样"], "takeaway", "个人经历", ["结果因人而异"]),
])
def test_same_contract_accepts_different_topics_and_supplied_qualifiers(texts, kind, title, items):
    cues = [dict(start=0, end=3, text="Opening"), dict(start=3, end=5, text=texts[0]),
            dict(start=5, end=7, text=texts[1]), dict(start=7, end=10, text="Ending")]
    beat = dict(**{"from": 1, "to": 2}, kind=kind, title=title, items=items, evidence=texts[0])
    result = spoken.plan(cues, 10, complete=lambda *a, **kw: dict(json=dict(beats=[beat])))
    assert result["effects"][0]["params"]["items"] == items
    assert result["repairs"] == []


def test_provider_failure_does_not_trigger_a_plan_repair():
    calls = []
    def model(*a, **kw):
        calls.append(a)
        raise RuntimeError("AI login expired")
    with pytest.raises(RuntimeError, match="AI login expired"):
        spoken.plan(CUES, 12, complete=model)
    assert len(calls) == 1


@pytest.mark.parametrize("source,label", [
    ("我记录了100个案例。", "10个案例"),
    ("结果是12.5分。", "2.5分"),
    ("The sample has 1,000 entries.", "1 entry"),
    ("The rate is 0.05 percent.", "05 percent"),
])
def test_card_numbers_must_match_whole_source_values(source, label):
    cues = [dict(c) for c in CUES]
    cues[3]['text'] = source
    beat = dict(BEAT, kind='takeaway', title='Result', items=[label], evidence=source)
    with pytest.raises(ValueError, match='number absent'):
        spoken.validate(dict(beats=[beat]), cues, 12)


@pytest.mark.parametrize("source,label", [
    ("我记录了100个案例。", "100个案例"),
    ("结果是12.5分。", "12.5分"),
    ("The sample has 1,000 entries.", "1,000 entries"),
    ("Le taux est 2,5 pour cent.", "2,5 pour cent"),
])
def test_card_keeps_exact_source_quantities_across_languages(source, label):
    cues = [dict(c) for c in CUES]
    cues[3]['text'] = source
    beat = dict(BEAT, kind='takeaway', title='Result', items=[label], evidence=source)
    assert spoken.validate(dict(beats=[beat]), cues, 12)[0]['params']['items'] == [label]


def test_prior_argument_context_does_not_extend_display():
    cues = [dict(c) for c in CUES]
    cues[1]['text'] = 'Only in this 100-case sample.'
    beat = dict(BEAT, kind='takeaway', title='Sample only', items=['100 cases'],
                evidence_from=1, evidence='Only in this 100-case sample.')
    result = spoken.plan(cues, 12, complete=lambda *a, **kw: dict(json=dict(beats=[beat])))
    assert result['effects'][0]['start'] == 3
    assert result['effects'][0]['end'] == 6
    assert result['beats'][0]['evidence_from'] == 1


@pytest.mark.parametrize('extra', [dict(evidence_from=-1), dict(evidence_from=True),
                                  dict(evidence_from=4), dict(evidence_to=6)])
def test_context_cannot_borrow_future_or_invalid_cues(extra):
    with pytest.raises(ValueError, match='evidence must begin'):
        spoken.validate(dict(beats=[dict(BEAT, **extra)]), CUES, 12)


def test_context_cannot_reach_a_distant_argument():
    cues = [dict(c) for c in CUES]
    for c in cues[3:]:
        c['start'] += 20
        c['end'] += 20
    beat = dict(BEAT, evidence_from=0, evidence=CUES[0]['text'])
    with pytest.raises(ValueError, match='within 12 seconds'):
        spoken.validate(dict(beats=[beat]), cues, 32)


def test_future_number_is_not_available_to_context_card():
    cues = [dict(c) for c in CUES]
    cues[6]['text'] = 'Later we measured 100 cases.'
    beat = dict(BEAT, evidence_from=1, title='100 cases')
    with pytest.raises(ValueError, match='number absent'):
        spoken.validate(dict(beats=[beat]), cues, 12)


DENSE = dict(kind='chain', title='比较不同方案时需要同时考虑输入条件以及输出结果之间的差异',
             items=[lead + '用于检查手机上文字是否清晰的说明句子需要保留足够的字号让观众能够看清每个关键步骤和限定条件。'
                    for lead in ('输入条件', '输出结果', '操作步骤')])


@pytest.mark.parametrize('size', [(360, 640), (1080, 1920)])
def test_dense_card_cannot_hide_overflow_at_high_resolution(size):
    w, h = size
    layer = outfx.make_layer(dict(effect='explanation-card', params=DENSE), w, h,
                             (w*.07, h*.07, w*.92, h*.9))
    with pytest.raises(ValueError, match='shorten'):
        layer.setup()


def test_layout_overflow_repairs_wording_before_export():
    calls = []
    def model(task, system, prompt, **kw):
        calls.append(prompt)
        beat = dict(BEAT, **DENSE) if len(calls) == 1 else BEAT
        return dict(json=dict(beats=[beat]))
    result = spoken.plan(CUES, 12, complete=model)
    assert len(calls) == 2
    assert 'layout:' in result['repairs'][0]
    assert 'shorten' in calls[1]
    assert result['effects'][0]['params']['items'] == BEAT['items']


@pytest.mark.parametrize('size', [(1280, 720), (640, 360), (360, 640)])
def test_card_uses_shared_readable_word_boundaries(monkeypatch, size):
    from vstudio import draw as D
    lines = []
    original = D.runs
    def record(text, *args, **kwargs):
        lines.append(text)
        return original(text, *args, **kwargs)
    monkeypatch.setattr(D, 'runs', record)
    w, h = size
    layer = outfx.make_layer(dict(effect='explanation-card', params=dict(kind='takeaway',
        title='草稿保存在本地', items=['即使网络断开，我依然能继续编辑草稿'])), w, h,
        (w*.04, h*.05, w*.96, h*.95))
    layer.setup()
    assert any('依然' in line for line in lines)
    assert not any(line.endswith('依') or line.startswith('然') for line in lines)
    assert len(layer.texts) == 1


def test_reading_budget_repairs_labels_that_fit_the_canvas():
    calls = []
    dense = dict(BEAT, kind="takeaway", title="保留限制", items=["即使网络断开，我依然能继续编辑草稿"])
    concise = dict(dense, title="离线编辑", items=["断网也能改草稿"])
    def model(task, system, prompt, **kw):
        calls.append(prompt)
        return dict(json=dict(beats=[dense if len(calls) == 1 else concise]))
    cues = [dict(c) for c in CUES]
    cues[3]["text"] = "即使网络断开，我依然能继续编辑草稿"
    dense["evidence"] = concise["evidence"] = cues[3]["text"]
    result = spoken.plan(cues, 12, complete=model)
    assert len(calls) == 2
    assert "reading time" in result["repairs"][0]
    assert "qualifications" in calls[1]
    assert result["effects"][0]["params"]["items"] == concise["items"]


def test_reading_budget_rejects_repeatedly_unreadable_plan():
    dense = dict(BEAT, kind="takeaway", title="保留限制", items=["即使网络断开，我依然能继续编辑草稿"])
    with pytest.raises(ValueError, match="still invalid.*reading time"):
        spoken.plan(CUES, 12, complete=lambda *a, **k: dict(json=dict(beats=[dense])))


@pytest.mark.parametrize("items", [["New circle", "new circle!"], ["新圈子", "新圈子。"]])
def test_rejects_duplicate_graphic_items(items):
    with pytest.raises(ValueError, match="repeat the same statement"):
        spoken.validate({"beats": [dict(BEAT, items=items)]}, CUES, 12)


def test_duplicate_graphic_items_repair_with_distinct_source_points():
    calls = []
    def model(task, system, prompt, **kwargs):
        calls.append(prompt)
        beat = dict(BEAT, items=["新圈子", "新圈子！"]) if len(calls) == 1 else BEAT
        return {"json": {"beats": [beat]}}
    result = spoken.plan(CUES, 12, complete=model)
    assert len(calls) == 2
    assert "repeat the same statement" in calls[1]
    assert result["effects"][0]["params"]["items"] == BEAT["items"]


def test_symbol_distinctions_are_not_duplicate_labels():
    effect = spoken.validate({"beats": [dict(BEAT, kind="contrast", items=["C++", "C#"])]}, CUES, 12)[0]
    assert effect["params"]["items"] == ["C++", "C#"]


def test_strict_optional_nulls_do_not_spend_the_repair_attempt():
    calls = []
    beat = dict(BEAT, evidence_from=None, panel=None, source_box=None,
                asset=None, offset=None, fit=None, detail_regions=None)
    def model(*args, **kwargs):
        calls.append(args)
        return dict(json=dict(beats=[beat]))
    result = spoken.plan(CUES, 12, complete=model)
    assert len(calls) == 1
    assert result['effects'] == spoken.validate(dict(beats=[BEAT]), CUES, 12)


def test_condense_keeps_other_beats_when_a_label_still_overflows():
    dense = dict(BEAT, **DENSE)
    other = dict(BEAT, **{"from": 8, "to": 10}, evidence=CUES[8]["text"])
    calls = []

    def model(task, system, prompt, **kw):
        calls.append(prompt)
        return dict(json=dict(beats=[dense, other] if len(calls) == 1 else [dense]))

    result = spoken.plan(CUES, 16, complete=model)
    assert result["beats"] == [other]
    assert result["effects"][0]["start"] == 8
    assert other["evidence"] not in calls[-1]


def test_condense_preserves_timing_and_rejects_number_change():
    dense = dict(BEAT, **dict(DENSE, title="50件起"))
    cues = [dict(c) for c in CUES]
    cues[4]["text"] = "50件起"
    for title in ["50件起", "5件起"]:
        short = dict(BEAT, **{"to": 7}, title=title, kind="takeaway", items=["批发"])
        answers = iter([dense, short])
        call = lambda *a, **k: dict(json=dict(beats=[next(answers)]))
        if title == "5件起":
            with pytest.raises(ValueError, match="still invalid"):
                spoken.plan(cues, 12, complete=call)
        else:
            short["items"] = ["甲", "乙", "丙"]
            assert spoken.plan(cues, 12, complete=call)["effects"][0]["end"] == 6


def test_long_draft_title_is_condensed_in_isolation():
    dense = dict(BEAT, title="测试标题" * 15)
    other = dict(BEAT, **{"from": 8, "to": 10}, evidence=CUES[8]["text"])
    answers = iter([[dense, other], [BEAT]])
    result = spoken.plan(CUES, 16, complete=lambda *a, **k: dict(json=dict(beats=next(answers))))
    assert result["beats"] == [BEAT, other]


def test_unaligned_audio_cannot_verify_captions():
    from vstudio import visual_proof
    segments = [dict(words=[dict(start=42, end=43, word="hello")])]
    assert visual_proof.compare(CUES, segments, None)[1]["status"] == "unavailable"
