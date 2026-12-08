"""A drafted story must not show the same source seconds again and again while supplied footage goes unused."""
from vstudio import footage
from vstudio.project import drafts as DR
from vstudio.project.adapters import photostory as PS

BY_ID = {"wide": dict(dur=13.5), "close": dict(dur=36.4)}


def spec(shots, length=12):
    script = [(0, [("Line", "台词")], [(f"v{cid}", w, "still", dict(off=off))]) for cid, w, off in shots]
    return f'MUSIC=dict(grid="seconds", length={length})\nSCRIPT={script!r}\n'


def test_reuse_counts_repeated_seconds_and_unused_ranges():
    r = PS.source_reuse(spec([("wide", 4, 5.0), ("close", 4, 8.0), ("wide", 4, 5.0)]), BY_ID, 12)
    assert r["repeated"] == 4.0 and r["shown"] == 12.0 and r["needs_repair"]
    assert r["overlaps"] == [(0, 2, "wide", 5.0, 9.0)]
    assert r["unused"] == {"wide": [[0.0, 5.0], [9.0, 13.5]], "close": [[0.0, 8.0], [12.0, 36.4]]}
    assert "SCRIPT[0] and SCRIPT[2] both show clip vwide at 5.0-9.0 s" in PS.reuse_note(r)


def test_distinct_moments_and_weight_shares_do_not_trigger():
    assert not PS.source_reuse(spec([("wide", 4, 0.0), ("close", 4, 8.0), ("wide", 4, 6.0)]), BY_ID, 12)["needs_repair"]
    # without a seconds grid the target length is shared by weight: 2 + 2 + 2 s, no overlap
    text = spec([("wide", 1, 0.0), ("wide", 1, 2.0), ("wide", 1, 4.0)]).replace('grid="seconds", ', "")
    assert PS.source_reuse(text, BY_ID, 6)["repeated"] == 0
    # nothing else to show: repeating is not a planning error
    assert not PS.source_reuse(spec([("wide", 4, 0.0), ("wide", 4, 0.0)], 8), {"wide": dict(dur=4.0)}, 8)["needs_repair"]


def _ctx(tmp_path, monkeypatch):
    paths = []
    for name in BY_ID:
        p = tmp_path / f"{name}.mp4"
        p.write_bytes(name.encode())
        paths.append(str(p))
    monkeypatch.setattr(footage, "context", lambda files, folder, ids, **kw: (
        "Two clips", [], [dict(id=i, path=p, dur=BY_ID[i]["dur"]) for i, p in zip(ids, files)]))
    monkeypatch.setenv("VSTUDIO_CACHE", str(tmp_path / "cache"))
    ctx = DR.Ctx(str(tmp_path), "main", dict(_inputs=dict(videos=paths), _item_dir=str(tmp_path / "item"),
                                              mode="music"), "photo-story")
    ctx.request_text = "Twelve-second company film, no background music or voice-over"
    return ctx


def test_planner_gets_one_reuse_repair_and_its_better_spec_is_kept(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    replies = [spec([("wide", 4, 5.0), ("close", 4, 8.0), ("wide", 4, 5.0)]),
               spec([("wide", 4, 5.0), ("close", 4, 8.0), ("close", 4, 20.0)])]
    asked = []

    def complete(role, system, body, **kw):
        asked.append(body)
        return dict(provider="test", json=dict(content=replies[min(len(asked), len(replies)) - 1]))
    dest = tmp_path / "item/work/spec.py"
    assert PS.draft_spec(ctx, dict(id="story", author={}), str(dest), complete=complete)
    assert len(asked) == 2 and "repeats the same source seconds" in asked[1] and "vclose: 0.0-8.0 s" in asked[1]
    assert PS.source_reuse(dest.read_text(), BY_ID, 12)["repeated"] == 0


def test_a_repair_that_repeats_as_much_is_discarded(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    first = spec([("wide", 4, 5.0), ("close", 4, 8.0), ("wide", 4, 5.0)])
    asked = []

    def complete(role, system, body, **kw):
        asked.append(body)
        return dict(provider="test", json=dict(content=first if len(asked) == 1 else
                                               spec([("close", 4, 8.0), ("close", 4, 8.0), ("wide", 4, 5.0)])))
    dest = tmp_path / "item/work/spec.py"
    assert PS.draft_spec(ctx, dict(id="story", author={}), str(dest), complete=complete)
    assert len(asked) == 2
    assert PS._spec_value(dest.read_text(), "SCRIPT") == PS._spec_value(first, "SCRIPT")
