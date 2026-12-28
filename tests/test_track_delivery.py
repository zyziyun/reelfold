"""Round-trip synthetic tracks with an independent player and check repeat delivery."""
import json
import shutil
import subprocess

import pytest

from vstudio import bilingual, subs


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
@pytest.mark.parametrize("separator", ["\n", "\n\n", "\r\n\r\n", "\n  \n"])
@pytest.mark.parametrize("lang,fmt", [("en", "srt"), ("zh", "srt"), ("bi", "srt"), ("en", "vtt"), ("zh", "vtt")])
def test_multiline_track_survives_playback(tmp_path, separator, lang, fmt):
    cues = [subs.Cue(1.25, 3.5, "[Host] One" + separator + "Two", "[讲师] 一" + separator + "二"),
            subs.Cue(3.6, 7.25, "Next", "下句")]
    original = [c.to_dict() for c in cues]
    tracks = bilingual.write_tracks(cues, str(tmp_path / "demo"), "en", "zh")
    assert [c.to_dict() for c in cues] == original
    dest = tmp_path / "decoded.srt"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", tracks[lang][fmt], "-map", "0:s:0",
                    "-c:s", "srt", str(dest)], check=True)
    decoded = subs.srt_read(dest)
    assert [(c.start, c.end) for c in decoded] == [(1.25, 3.5), (3.6, 7.25)]
    en, zh = ["[Host] One\nTwo", "Next"], ["[讲师] 一\n二", "下句"]
    expected = {"en": en, "zh": zh, "bi": [x + "\n" + y for x, y in zip(en, zh)]}
    assert [c.text for c in decoded] == expected[lang]


def test_tracks_cli_repeated_partial_delivery(tmp_path, capsys):
    source = tmp_path / "in.json"
    old = tmp_path / "demo.zh.vtt"
    for count in (2, 1, 0):
        source.write_text(json.dumps([dict(start=i, end=i+1, text="word", alt="词" if i < count else "  ")
                                      for i in range(2)]), encoding="utf-8")
        assert bilingual._cli(["tracks", str(source), "--from", "en", "--to", "zh",
                               "--stem", str(tmp_path / "demo")]) == 0
        out, err = capsys.readouterr()
        assert set(json.loads(out)) == ({"en", "zh", "bi"} if count else {"en"})
        if count == 2:
            assert not err
        else:
            assert f"{2-count}/2" in err and "zh" in err
        if count == 1:
            previous = old.read_bytes()
        if not count:
            assert "previous" in err and old.read_bytes() == previous


def test_project_sidecars_multiline_and_revision(tmp_path):
    from pathlib import Path
    from vstudio.project.outrender import caption_sidecars

    lines = [[0, 1, "One\n  \nTwo"], [1, 2, "Next"]]
    final = dict(key="v1", visual=dict(captions=lines), speech=dict(lang="en", lines=lines))
    first = caption_sidecars(dict(final=final), tmp_path, "same", 2)
    assert len(first) == 4
    for track in first:
        assert track["cues"] == 2
        text = Path(track["file"]).read_text(encoding="utf-8")
        assert "One\nTwo" in text and "Next" in text
    second = caption_sidecars(dict(final=dict(key="v2", visual=dict(captions=[]))), tmp_path, "same", 2)
    assert second == []
    assert all(Path(t["file"]).is_file() for t in first)
