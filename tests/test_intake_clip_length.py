"""A clip length the request asks for is planned and honoured within ±25 % (dogfood 2026-12-08 F8: "45 秒左右" was
planned as 45-160 s and cut into 123 / 82 / 86 s clips; the English request was not read at all)."""
import pytest

from test_batch_v02 import synth_transcript
from test_intake import build
from vstudio.batch import segplan as SP
from vstudio.intake import plan as PL
from vstudio.intake import rules as R

ASKS = ["Cut this long recording into 3 short vertical clips with captions, about 45 seconds each",
        "把这个长视频切片成 3 条竖屏短视频，每条 45 秒左右，加字幕",
        "Découpe ce long enregistrement en 3 clips verticaux d'environ 45 secondes chacun"]


@pytest.mark.parametrize("prompt", ASKS)
def test_requested_length_is_planned(tmp_path, prompt):
    plan = PL.make_plan(prompt, analysis=build("lesson", tmp_path), asr="off")
    p = plan["projects"][0]
    assert p["recipe"] == "longform-to-short", [x["recipe"] for x in plan["projects"]]
    assert p["params"]["count"] == 3
    lo, hi = p["params"]["min_s"], p["params"]["max_s"]
    assert 45 * 0.75 <= lo < 45 < hi <= 45 * 1.25, (lo, hi)
    assert p["param_sources"]["max_s"] == p["param_sources"]["min_s"] == "prompt"


@pytest.mark.parametrize("target", [30, 45, 60])
def test_segments_stay_within_a_quarter_of_the_target(tmp_path, target):
    tp = str(tmp_path / "tr.json")
    synth_transcript(tp, reps=6)
    lo, hi = R.length_bounds(dict(target_s=target))
    d = SP.plan_segments(None, transcript=tp, count=3, min_s=lo, max_s=hi, provider="none",
                         platforms=["youtube-shorts", "tiktok"], out=str(tmp_path / "plan"), echo=False)
    assert d["segments"]
    for s in d["segments"]:
        assert target * 0.75 <= s["end"] - s["start"] <= target * 1.25, (target, s["start"], s["end"])
        assert s["start"] >= 0


def test_revising_the_length_uses_the_same_bounds():
    plan = dict(projects=[dict(recipe="longform-to-short", params={"min_s": 45, "max_s": 160}, items={})])
    projects, _notes = R.revise_rules(plan, "make each clip about 45 seconds")
    assert (projects[0]["params"]["min_s"], projects[0]["params"]["max_s"]) == R.length_bounds(dict(target_s=45))
