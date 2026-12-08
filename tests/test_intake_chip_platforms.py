"""The app's platform chip reaches the planner as platform ids (``plan --platforms``), never as words added to the
request (dogfood 2026-12-08 F4: "YouTube Shorts" was written into the request as "YouTube" and planned a 16:9 master;
the Chinese hint "（发布到：…）" leaked into English requests)."""
import pytest

from test_intake import build
from vstudio.intake import plan as PL

VERTICAL = ("youtube-shorts", "tiktok", "instagram", "xiaohongshu", "douyin")


@pytest.mark.parametrize("chip", [["youtube-shorts", "tiktok"], ["tiktok", "youtube-shorts"], ["tiktok"],
                                  ["xiaohongshu:full", "douyin"]])
def test_chip_platform_ids_plan_vertical_masters(tmp_path, chip):
    plan = PL.make_plan("Edit this talking-head video: remove fillers and pauses, add captions",
                        analysis=build("talk", tmp_path), asr="off", platforms=chip)
    p = plan["projects"][0]
    plats = p["params"]["platforms"]
    assert {x.split(":")[0] for x in plats} == {x.split(":")[0] for x in chip}, plats
    assert all(x.split(":")[0] in VERTICAL for x in plats) and "youtube" not in plats, plats
    assert p["param_sources"]["platforms"] in ("chip", "material"), p["param_sources"]
    assert "发布到" not in plan["prompt"] and plan["prompt"].startswith("Edit this")


def test_a_platform_the_request_names_wins_over_the_chip(tmp_path):
    plan = PL.make_plan("Edit this talking-head video for YouTube", analysis=build("talk", tmp_path), asr="off",
                        platforms=["youtube-shorts", "tiktok"])
    plats = plan["projects"][0]["params"]["platforms"]
    assert [x.split(":")[0] for x in plats] == ["youtube"], plats


def test_chip_platforms_come_in_display_order(tmp_path):
    plan = PL.make_plan("Cut this long recording into short vertical clips with captions",
                        analysis=build("lesson", tmp_path), asr="off", platforms=["douyin", "tiktok", "youtube-shorts"])
    plats = [x.split(":")[0] for x in plan["projects"][0]["params"]["platforms"]]
    assert plats == ["youtube-shorts", "tiktok", "douyin"], plats
