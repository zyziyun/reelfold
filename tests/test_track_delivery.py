"""Round-trip synthetic tracks with an independent player and check repeat delivery."""
import json
import shutil
import subprocess
from pathlib import Path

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
            previous = old.read_bytes()
        else:
            assert f"{2-count}/2" in err and "zh" in err
        if count == 1:
            assert old.read_bytes() == previous
            assert Path(json.loads(out)["zh"]["vtt"]).name == "demo.zh.PARTIAL_1_missing.vtt"
        if not count:
            assert "previous" in err and old.read_bytes() == previous


def test_project_sidecars_multiline_and_revision(tmp_path):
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


def test_delivery_isolates_each_revision_and_marks_forwarded_files(tmp_path, capsys):
    source = tmp_path / "input.json"
    stem = tmp_path / "exports" / "lesson.2"
    snapshots = {}
    for count in (3, 1, 0, 3):
        cues = [dict(start=i, end=i+1, text=str(i), alt=str(i) if i < count else " ") for i in range(3)]
        cues.append(dict(start=3, end=4, text=" ", alt=""))
        source.write_text(json.dumps(cues), encoding="utf-8")
        assert bilingual._cli(["tracks", str(source), "--from", "en", "--to", "fr",
                               "--stem", str(stem), "--delivery"]) == 0
        stdout, stderr = capsys.readouterr()
        tracks = json.loads(stdout)
        folder = Path(tracks["en"]["srt"]).parent
        assert folder.parent == stem.parent and folder not in snapshots
        assert set(folder.iterdir()) == {Path(p) for files in tracks.values() for p in files.values()}
        assert set(tracks) == ({"en", "fr", "bi"} if count else {"en"})
        assert Path(tracks["en"]["srt"]).name == "lesson.2.en.srt"
        if count:
            mark = ".PARTIAL_2_missing" if count == 1 else ""
            for lang, fmt in (("fr", "srt"), ("fr", "vtt"), ("bi", "srt")):
                assert Path(tracks[lang][fmt]).name == f"lesson.2.{lang}{mark}.{fmt}"
            assert len(subs.srt_read(tracks["fr"]["srt"])) == count
        if count == 3:
            assert not stderr
        else:
            assert f"{3-count}/3" in stderr
        (folder / "notes.txt").write_text("keep", encoding="utf-8")
        snapshots[folder] = {p: p.read_bytes() for p in folder.iterdir()}
    for files in snapshots.values():
        assert all(p.read_bytes() == data for p, data in files.items())


def test_failed_delivery_does_not_publish_a_half_written_set(tmp_path, monkeypatch):
    source = tmp_path / "input.json"
    source.write_text('[{"start":0,"end":1,"text":"Hi","alt":"Salut"}]', encoding="utf-8")

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(subs, "vtt_write", fail)
    with pytest.raises(OSError, match="disk full"):
        bilingual._cli(["tracks", str(source), "--from", "en", "--to", "fr",
                        "--stem", str(tmp_path / "demo"), "--delivery"])
    assert list(tmp_path.iterdir()) == [source]


def test_empty_revision_warns_without_overwriting_existing_tracks(tmp_path, capsys):
    old = tmp_path / "demo.bi.srt"
    old.write_text("keep", encoding="utf-8")
    source = tmp_path / "empty.json"
    source.write_text("[]", encoding="utf-8")
    bilingual._cli(["tracks", str(source), "--from", "en", "--to", "zh-Hant", "--stem", str(tmp_path / "demo")])
    out, err = capsys.readouterr()
    assert "previous" in err and old.read_bytes() == b"keep"
    assert set(json.loads(out)) == {"en"}
    assert Path(json.loads(out)["en"]["srt"]).parent != tmp_path


@pytest.mark.parametrize("target", ["EN", "bi", "../other"])
def test_conflicting_track_names_fail_before_writing(tmp_path, target):
    source = tmp_path / "input.json"
    source.write_text("[]", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        bilingual._cli(["tracks", str(source), "--from", "en", "--to", target, "--stem", str(tmp_path / "demo")])
    assert exc.value.code == 2
    assert list(tmp_path.iterdir()) == [source]


def test_translate_delivery_uses_original_cues_even_in_mono_mode(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    Path("input.json").write_text('[{"start":0,"end":1,"text":"Hi"}]', encoding="utf-8")
    monkeypatch.setattr(bilingual, "translate_cues", lambda *a, **kw: (
        [subs.Cue(0, 1, "Hi", "Salut"), subs.Cue(1, 2, "Bye")], {"missing": 1}))
    assert bilingual._cli(["translate", "input.json", "--mode", "mono", "--from", "en", "--to", "fr",
                           "--delivery", "--stem", "example/clip"]) == 0
    out, err = capsys.readouterr()
    path = Path(json.loads(out)["tracks"]["fr"]["srt"])
    assert "1/2" in err and not path.is_absolute()
    assert path.name == "clip.fr.PARTIAL_1_missing.srt" and subs.srt_read(path)[0].text == "Salut"
