"""Caption breaks fall at phrase boundaries (talking-head 口播 captions, judge 2026-12-08 sheet3:
"所以 当你觉得没有那么舒服，非常" broke after a dangling 非常 and kept a stray space)."""
import pytest
from vstudio import proofread, subs as S


def chars(text, step=0.2, pauses=None):
    """Per-character timed words (Chinese ASR shape); ``pauses``: {index: extra gap before that word}."""
    out, t = [], 0.0
    for i, ch in enumerate(text):
        t += (pauses or {}).get(i, 0.0)
        out.append(dict(w=ch, t=round(t, 3), te=round(t + step, 3)))
        t += step
    return out


def latin(text, step=0.3):
    return [dict(w=w, t=round(i * step, 3), te=round((i + 1) * step, 3)) for i, w in enumerate(text.split())]


def test_seam_bonus_rules_with_fixed_segmentation():
    text = "没有那么舒服非常抑郁的时候"
    bounds = {2, 4, 6, 8, 10, 11, 13}          # 没有|那么|舒服|非常|抑郁|的|时候
    assert S.seam_bonus(text, 3, bounds) >= 3            # inside 那么
    assert S.seam_bonus(text, 8, bounds) > 0             # after 非常: the adverb leans on 抑郁
    assert S.seam_bonus(text, 10, bounds) > 0            # before 的
    assert S.seam_bonus(text, 6, bounds) <= 0            # 没有那么舒服 | 非常抑郁的时候
    assert S.seam_bonus("我们做了一个项目", 6, {2, 3, 4, 6, 8}) > 0   # 一个 | 项目
    assert S.seam_bonus("explain it in your own words", 13) > 0       # "in |"
    assert S.seam_bonus("explain it in your own words", 10) <= 0


def test_wrapped_lines_never_start_with_a_particle_or_split_a_word():
    pytest.importorskip("jieba")
    for text in ("你不知道什么样子的这种公司是OK的", "就是可能一个很小的需求就会做很久"):
        lines = S.balanced_wrap(text, 14)
        assert "".join(lines) == text
        assert len(lines) == 2
        assert not lines[1].startswith("的"), lines


def test_timed_cues_do_not_end_on_a_dangling_adverb():
    pytest.importorskip("jieba")
    text = "也不是说每一个项目做的都很舒服所以说当你觉得没有那么舒服非常抑郁的时候你会有其他的稻草可以去揪着"
    ws = chars(text)
    cues = S.cues_from_words(ws, max_chars=18, linger=0, fixes=False, language="zh")
    assert "".join(c.text for c in cues) == text
    assert all(S.text_width(c.text) <= 18 for c in cues)
    for a, b in zip(cues, cues[1:]):
        assert not a.text.endswith(("非常", "一个", "所以说", "都", "去")), [c.text for c in cues]
        assert not b.text.startswith(("的", "了")), [c.text for c in cues]
    # every cue sits on its own word clock: no time is shared out by text length
    starts, ends = {w["t"] for w in ws}, {w["te"] for w in ws}
    assert all(c.start in starts and c.end in ends for c in cues)


def test_punctuation_and_pauses_are_preferred_break_points():
    text = "所以当你觉得没有那么舒服，非常抑郁的时候你会有其他的稻草"
    cues = S.cues_from_words(chars(text), max_chars=18, linger=0, fixes=False, language="zh")
    assert cues[0].text == "所以当你觉得没有那么舒服，"
    plain = "我们今天先讲第一部分然后再讲第二部分的内容"
    k = plain.index("然后")
    cues = S.cues_from_words(chars(plain, pauses={k: 0.3}), max_chars=14, linger=0, fixes=False)
    assert cues[0].text == plain[:k] and cues[1].text == plain[k:]


def test_cue_lengths_stay_balanced_within_the_limit():
    text = "另外你有一些相对来说稍微稳定一点的副业的能力之后你会觉得我不是孤立无援的"
    cues = S.cues_from_words(chars(text), max_chars=18, linger=0, fixes=False, language="zh")
    widths = [S.text_width(c.text) for c in cues]
    assert max(widths) <= 18 and min(widths) >= 0.5 * max(widths), [c.text for c in cues]


def test_english_cues_do_not_end_on_function_words():
    ws = latin("check the captions and listen to the entire recording before you publish the video")
    cues = S.cues_from_words(ws, max_chars=14, linger=0, fixes=False)
    assert S.join_caption(c.text for c in cues) == S.join_caption(w["w"] for w in ws)
    for c in cues[:-1]:
        assert c.text.split()[-1] not in ("the", "to", "and", "you"), [c.text for c in cues]


def test_a_long_word_still_gets_its_own_cue():
    ws = latin("Supercalifragilisticexpialidocious is long")
    cues = S.cues_from_words(ws, max_chars=8, linger=0, fixes=False)
    assert S.join_caption(c.text for c in cues) == "Supercalifragilisticexpialidocious is long"


def test_stray_spaces_inside_chinese_are_removed():
    assert S.tidy_spaces("所以 当你觉得没有那么舒服 ，非常") == "所以当你觉得没有那么舒服，非常"
    assert S.tidy_spaces("我们用 Claude Code 做视频") == "我们用 Claude Code 做视频"
    assert S.tidy_spaces("이 영상에서는 화면을") == "이 영상에서는 화면을"
    assert S.tidy_spaces("【所以】 当你") == "【所以】当你"
    ws = [dict(w="所以 ", t=0, te=0.3), dict(w="当你觉得", t=0.3, te=0.9)]
    assert S.cues_from_words(ws, fixes=False)[0].text == "所以当你觉得"


def test_proofread_swap_leaves_no_space_between_chinese():
    text = "所以 so当你觉得"
    assert proofread._swap(text, text.index("so"), "so", "") == "所以当你觉得"
    assert proofread._swap("用query派篮", 6, "派篮", "pipeline") == "用query pipeline"
