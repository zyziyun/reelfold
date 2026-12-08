"""The engine's offline rules (no model): a version for an international platform in its own profile, the Douyin
and Chinese asks as before, and a named platform's "9:16" is that platform's version, not a second Douyin one."""
import pytest

from vstudio.project import outputs as O


def targets(text):
    return [o["target"] for o in O._rule_ops(text, 20.0) if o["op"] == "export_add"]


@pytest.mark.parametrize("text, want", [
    ("TikTok version", ["tiktok:vertical"]),
    ("export a TikTok 9:16 version", ["tiktok:vertical"]),
    ("Make a 9:16 version for TikTok", ["tiktok:vertical"]),
    ("a Shorts version", ["youtube-shorts:vertical"]),
    ("YouTube Shorts version", ["youtube-shorts:vertical"]),
    ("Reels version", ["instagram:reels"]),
    ("export for YouTube", ["youtube:horizontal"]),
    ("Douyin version", ["douyin:vertical"]),
    ("导出抖音版", ["douyin:vertical"]),
    ("export a 9:16 version", ["douyin:vertical"]),
    ("make it shorter", []),
    ("add captions for youtube", []),
])
def test_version_asks(text, want):
    assert targets(text) == want
