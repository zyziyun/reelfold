"""Subtitles: cue model, CJK-aware balanced wrapping, highlight markup, SRT/ASS writers,
bilingual pairing and retiming through a cut.

    from vstudio import subs
    cues = subs.cues_from_words(tr["words"])                 # draft lines from ASR words
    cues = subs.retime(cues, timemap)                         # source -> final seconds
    subs.wrap_cjk("我们用Claude Code做了一个HyperFrames视频", 12)
    subs.caption_chunks(long_text, 22, max_lines=2)            # THE caption splitter: cue texts, never mid-word
    subs.join_caption(["any", "way"]); subs.split_two(title)  # seams / two-line titles, same rules
    subs.fit_caption(text, "cjk-bold", box=(x0, y0, x1, y1), max_lines=2)   # -> size + lines, fits w AND h
    subs.srt_write(cues, "out/zh.srt"); subs.ass_write(cues, "work/subs.ass", w=1080, h=1920)

Width rule (same as ``vstudio.config.xhs_len``): CJK/full-width = 1, latin/digit/space = 0.5.
Highlight markup: ``【term】`` (persona subtitles.highlight_markup) or ``**term**``.
Unified from longform ``subs_lib.wrap/srt_ts/ass_ts/ass_header``, call-clips ``export_srt.ts/write``
(integer-ms rounding: never ",1000"), ``render_vertical._toks/_wrap/wrap_sub`` (latin runs whole,
balanced two lines), photo-story ``subtitles.wrap/bwrap`` (balanced, markers kept per line) and
``export.ts``, call-clips ``build_clips.load_subs`` / ``build_subs`` (retime, merge, linger).
"""
import math
import re
import unicodedata
from dataclasses import dataclass, field

# ------------------------------------------------------------------ model


@dataclass
class Cue:
    """One subtitle: start/end seconds, text (may carry 【】/** markup), alt = second language."""
    start: float
    end: float
    text: str
    alt: str = ""
    meta: dict = field(default_factory=dict)

    def to_dict(self):
        d = dict(start=round(self.start, 3), end=round(self.end, 3), text=self.text)
        if self.alt:
            d["alt"] = self.alt
        if self.meta:
            d["meta"] = self.meta
        return d

    @classmethod
    def from_dict(cls, d):
        return cls(float(d["start"]), float(d["end"]), d.get("text") or d.get("zh") or "",
                   d.get("alt") or d.get("en") or "", d.get("meta") or {})


def _persona_subs():
    try:
        from .config import persona
        return persona().get("subtitles", {}) or {}
    except Exception:
        return {}


# ------------------------------------------------------------------ markup
_HI = re.compile(r"【([^】]*)】|\*\*(.+?)\*\*", re.S)


CUE_FADE = 0.0       # spoken captions switch at the cue boundary for legibility
_ZH = re.compile(r"[\u3400-\u9fff]")


def bilingual_wanted(request=None):
    """Bilingual stacked captions only when asked: persona ``subtitles.bilingual: true`` or a request that says so
    ("bilingual subtitles", "双语字幕", "中英字幕"). Default: one language per platform (2026-10-12)."""
    if _persona_subs().get("bilingual") is True:
        return True
    return bool(re.search(r"bilingual|dual[- ]language|双语|中英(?:文)?字幕|中英双", str(request or ""), re.I))


def pick_lang(text, alt, lang):
    """One caption in ``lang`` ("en" | "zh") from a cue's ``text`` / ``alt`` (either may be the translation):
    -> (text, alt="", found). A cue with no line in that language keeps its text (found False)."""
    text, alt = text or "", alt or ""
    is_zh = lambda x: bool(_ZH.search(x))
    want_zh = lang == "zh"
    if text and is_zh(text) == want_zh:
        return text, "", True
    if alt and is_zh(alt) == want_zh:
        return alt, "", True
    return text or alt, "", False


def cue_opacity(a, b, t, fade=CUE_FADE):
    """Caption opacity within [a, b). Optional fades stay inside that interval.

    Spoken text switches directly by default: crossfading different words at the
    same position makes both unreadable. Decorative titles may opt into a fade.
    """
    if not a <= t < b:
        return 0.0
    if fade <= 0:
        return 1.0
    fade = min(fade, (b - a) / 2)
    u = min(1.0, (t - a) / fade, (b - t) / fade)
    return 0.5 - 0.5 * math.cos(math.pi * u)


def parse_highlight(text):
    """Split ``text`` into [(segment, highlighted)] for 【x】 and **x** markup."""
    out, i = [], 0
    for m in _HI.finditer(text):
        if m.start() > i:
            out.append((text[i:m.start()], False))
        out.append((m.group(1) if m.group(1) is not None else m.group(2), True))
        i = m.end()
    if i < len(text):
        out.append((text[i:], False))
    return [(s, h) for s, h in out if s]


_PUNCT_RUN = re.compile(r"([，。、！？；：,!?;:])(?:\s*(?:\*\*|【|】)?\s*[，。、,;；:：])+")


def tidy_punct(text):
    """Doubled punctuation a drafted line or a join of two lines can leave ("一片，，松开手", "，。", ",,") -> one
    mark: the stronger one wins (。！？ over ，、；：), highlight markup between them is kept. Ellipses (……, ...) and
    ?! / ！？ pairs are left alone."""
    if not text:
        return text

    def one(m):
        run = m.group(0)
        marks = [c for c in run if c in "，。、！？；：,!?;:"]
        keep = next((c for c in marks if c in "。！？!?"), marks[0])
        mk = "".join(x for x in re.findall(r"\*\*|【|】", run))
        return keep + mk
    return _PUNCT_RUN.sub(one, str(text))


def strip_markup(text):
    """Text with 【】 / ** markers removed."""
    return "".join(s for s, _ in parse_highlight(text))


# ------------------------------------------------------------------ wrapping
# a latin-script word (accented / Greek / Cyrillic letters too: "café", "Ελλάδα") is one unbreakable unit
_LATIN = re.compile(r"[A-Za-z0-9\u00C0-\u024F\u0370-\u03FF\u0400-\u04FF\u1E00-\u1EFF%/+.\-'’&@#_$€£]+")


def word_end(text, start=0):
    """End of a space-delimited word run, preserving Unicode letters and combining marks.

    Chinese/Japanese characters retain per-character wrapping; Korean keeps its spaced words.
    This is not dictionary
    segmentation for scripts without spaces, such as Thai; do not split their combining marks.
    """
    match = _LATIN.match(text, start)
    end = match.end() if match else start
    while end < len(text):
        ch = text[end]
        if (not _cjk(ch) or unicodedata.name(ch, "").startswith("HANGUL")) and unicodedata.category(ch)[0] in "LMN":
            end += 1
        elif end > start and ch in "'’\u200c\u200d":
            end += 1
        else:
            break
    return end


def _word(text):
    return bool(text) and word_end(text) == len(text)


def has_rtl(text):
    """Whether text contains strong right-to-left letters (Arabic, Hebrew, etc.)."""
    return any(unicodedata.bidirectional(ch) in ("R", "AL") for ch in str(text))
_CLOSE = set("，。、！？；：”’）》」』】〉〕｝,.!?;:)]}…%｡､｣،؛؟।॥")   # closing punctuation: a good place to break AFTER
_OPEN = set("“‘（《「『【〈〔｛([{｢")
# 避头尾 (kinsoku): marks that may never START a line (closing punctuation plus dashes, the middle dot and the tilde,
# which are glued to the token before them but are not a preferred break) and marks that may never END one.
# Half-width ' and " are left out: the same glyph opens and closes, so it cannot be judged from the character alone.
# JLREQ §3.1.7: small kana, iteration marks and prolonged sound marks
# stay with the preceding character (https://www.w3.org/TR/jlreq/#characters_not_starting_a_line).
_KANA_CONTINUATION = set("ぁぃぅぇぉっゃゅょゎゕゖァィゥェォッャュョヮヵヶー々〻ゝゞヽヾ")
NO_LINE_START = _CLOSE | set("—–·・~～‥") | _KANA_CONTINUATION
NO_LINE_END = set(_OPEN)


def char_width(c):
    """CJK/full-width = 1.0, everything else 0.5 (xhs_len rule)."""
    return 1.0 if _cjk(c) else 0.5


def text_width(s):
    return sum(char_width(c) for c in s)


def char_len(s):
    """Characters actually shown (markup removed): the unit of the per-platform ``max_chars_en`` limits."""
    return len(strip_markup(s))


def _tokens(text):
    """[(token, parts)] with latin/number runs whole, CJK per char, closing punctuation glued to
    the token before it and opening punctuation to the token after it (no line starts with ，).
    parts = [(substring, highlighted)]: a glued punctuation mark keeps its OWN highlight state, so
    ``**里**，`` never becomes ``**里，**``."""
    raw = []
    from .textbreak import dictionary_words
    for seg, hi in parse_highlight(text):
        dictionary = dictionary_words(seg)
        i = 0
        while i < len(seg):
            end = dictionary.get(i) or word_end(seg, i)
            if end > i:
                raw.append((seg[i:end], hi)); i = end
            else:
                raw.append((seg[i], hi)); i += 1
    out = []
    for t, hi in raw:
        if out and t and t[0] in NO_LINE_START and not out[-1][0].isspace():
            out[-1][0] += t; out[-1][1].append([t, hi])
        elif out and out[-1][0] and out[-1][0][-1] in NO_LINE_END and not t.isspace():
            out[-1][0] += t; out[-1][1].append([t, hi])
        else:
            out.append([t, [[t, hi]]])
    return [(t, [tuple(x) for x in parts]) for t, parts in out]


def reading_time(text, lang="en", lo=2.5, hi=6.0):
    """Rough card dwell time, using the same Unicode word boundaries as captions.

    Han/kana: six characters per second; spaced/dictionary words: 3.5 per
    second, plus one second to orient. These are layout heuristics, not measured
    language-specific reading speeds. ``lang`` remains accepted for callers.
    """
    text = unicodedata.normalize("NFKC", strip_markup(str(text or "")))
    characters, words = 0, 0
    for token, _ in _tokens(text):
        letters = [c for c in token if unicodedata.category(c)[0] in "LN"]
        counted = [c for c in letters if _cjk(c) and not unicodedata.name(c, "").startswith("HANGUL")]
        characters += len(counted)
        words += bool(len(letters) > len(counted))
    return round(max(lo, min(hi, 1.0 + characters / 6.0 + words / 3.5)), 2)


def _render(toks, style):
    a, b = ("【", "】") if style == "【】" else ("**", "**")
    s, open_ = "", False
    for _, parts in toks:
        for t, hi in parts:
            if hi and not open_:
                s += a; open_ = True
            elif not hi and open_:
                s += b; open_ = False
            s += t
    if open_:
        s += b
    return s


def _trim(toks):
    a, b = 0, len(toks)
    while a < b and toks[a][0].isspace():
        a += 1
    while b > a and toks[b - 1][0].isspace():
        b -= 1
    return toks[a:b]


_PARTICLE_AFTER = set("的了着过吗呢吧啊呀哦么嘛啦")       # a break right after these reads naturally
_BREAK_BEFORE = set("和与及或但而就都也还在是把被给让从到对向跟如")  # ... and right before these
# Phrase glue for caption breaks (a word is a jieba token, see ``_word_bounds``). A line or cue should not END
# with a word that leans on what follows (degree adverbs, negation, prepositions, conjunctions, demonstratives,
# numeral + measure word: "非常|抑郁", "一个|项目", "所以|当") and should not START with a particle that leans on
# what precedes ("样子|的", "大厂|的话", "做完|了").
_ZH_NO_END = frozenset("""
非常 特别 比较 十分 有点 稍微 相对 越来越 更加 尤其 格外 相当 那么 这么 多么 太 很 更 最 挺 超 蛮
依然 仍然 总是 经常 立刻 马上 反正 其实 当然 只要 只有 如果说 所以说 就是说 但是说 去 来
不 没 别 未 不是 没有 都 也 还 又 再 就 才 只 却 便 已经 正在 一直 可能 应该 必须 需要 能够 可以 会 要 想
在 把 被 对 跟 和 与 及 或 给 让 从 到 向 往 当 为 比 由 于 以 按 将 对于 关于 通过 除了 作为 根据 按照 为了
因为 所以 如果 但是 虽然 而且 并且 或者 还是 以及 还有 就是 然后 而 但 并 且 如 若 即使 不管 无论
这 那 每 哪 某 第 这个 那个 这种 那种 这些 那些 这样 那样 哪个 某个 每个 每一 一个 一些 一种 一点 一段 一位
我的 你的 他的 她的 它的 我们的 你们的 他们的
""".split())
_ZH_NO_START = frozenset("的 地 得 了 着 过 们 吗 呢 吧 啊 呀 么 嘛 啦 哦 呗 哈 的话 来说 之后 以后 时 似的 一样".split())
_ZH_CLAUSE_START = frozenset("""
所以 但是 因为 如果 然后 而且 其实 可是 不过 当然 虽然 因此 于是 另外 比如 比如说 就像 包括 以及 或者 甚至 只要
只是 那么 并且 同时 后来 最后 首先 其次 我 你 他 她 我们 你们 他们 大家 这 那 就是 也 还 都
""".split())
_ZH_MEASURE = re.compile(r"^[一二两三四五六七八九十百千万几这那每哪某多半第]+[个些种位件条张次本只样段份家点项天年月周回遍场批套句步]$")
_EN_NO_END = frozenset("""
a an the to of in on at for with from by into onto about as and or but nor so than that this these those
my your his her its our their very really just not no is are was were be been am will would can could should
shall may might must do does did have has had i i'm we you they he she it's there's if because when while
like than i've i'll you're we're they're
""".split())


def _cjk(ch):
    return bool(ch) and unicodedata.east_asian_width(ch) in ("W", "F")


def _word_bounds(plain):
    """Character offsets that are word boundaries in ``plain`` (jieba when installed), else None."""
    try:
        import jieba  # noqa: WPS433 (optional)
    except ImportError:
        return None
    try:
        import logging
        jieba.setLogLevel(logging.WARNING)
        out, i = set(), 0
        for w in jieba.lcut(plain, HMM=True):
            i += len(w)
            out.add(i)
        return out
    except Exception:
        return None


def seam_bonus(plain, k, bounds=None):
    """Preference for a line / cue break at character offset ``k`` of ``plain`` (markup removed), in units of the
    target width: negative = a natural place to break, positive = it splits a phrase. Closing punctuation is
    scored by the callers. ``bounds``: ``_word_bounds(plain)`` (word ends; None = no dictionary).
    Chinese: inside a word, after a word that leans forward (``_ZH_NO_END``: 非常|, 一个|, 所以|) and before a
    particle that leans back (``_ZH_NO_START``: |的, |了, |的话) are penalised; after 的/了/吧..., before a
    conjunction / preposition and before a clause opener (所以, 但是, 我觉得...) are preferred.
    Latin: after an article, preposition, conjunction, auxiliary or possessive ("in|", "the|") is penalised."""
    a, b = plain[:k].rstrip(), plain[k:].lstrip()
    if not a or not b:
        return 0.0
    ca, cb = a[-1], b[0]
    bonus = 0.0
    if _cjk(ca) and _cjk(cb) and ca not in _CLOSE and cb not in NO_LINE_START:
        if bounds is not None:
            # a transliterated name after a middle dot is not in the dictionary (玛丽·安在: "安在" is no word)
            if k not in bounds and not (k >= 2 and plain[k - 2] in "·・"):
                return 3.0                                   # inside a word ("组|件", "副|业")
            lo = max([x for x in bounds if x < k] or [0])
            hi = min([x for x in bounds if x > k] or [len(plain)])
            left, right = plain[lo:k], plain[k:hi]
        else:
            left, right = ca, cb
        if left in _ZH_NO_END or _ZH_MEASURE.match(left):
            bonus += 1.5
        if right in _ZH_NO_START:
            bonus += 1.5
        if bonus:
            return bonus
        if ca in _PARTICLE_AFTER:
            bonus -= 0.25
        elif right in _ZH_CLAUSE_START and len(right) > 1:
            bonus -= 0.4
        elif cb in _BREAK_BEFORE or right in _ZH_CLAUSE_START:
            bonus -= 0.15
    elif _cjk(ca) != _cjk(cb) and not ca.isspace() and not cb.isspace():
        bonus -= 0.15                                        # CJK <-> latin transition
    elif not _cjk(ca) and not _cjk(cb) and (len(a) < k or len(b) < len(plain) - k):   # a space-delimited seam
        last = re.findall(r"[A-Za-z']+$", a)
        if last and last[0].lower() in _EN_NO_END and ca not in _CLOSE:
            bonus += 1.5
    return bonus


def _break_bonus(toks, word_aware=True):
    """Per-boundary preference (index j = break before toks[j]) in units of the target width:
    negative = a good place to break (``seam_bonus``). Punctuation is handled by the caller."""
    m = len(toks)
    bonus = [0.0] * (m + 1)
    if not word_aware or m < 2:
        return bonus
    plain = "".join(strip_markup(t) for t, _ in toks)
    offs, k = [], 0
    for t, _ in toks:
        k += len(strip_markup(t))
        offs.append(k)
    bounds = _word_bounds(plain) if any(_cjk(c) for c in plain) else None
    for j in range(1, m):
        a, b = strip_markup(toks[j - 1][0]), strip_markup(toks[j][0])
        if not a or not b:
            continue
        bonus[j] = seam_bonus(plain, offs[j - 1], bounds)
    return bonus


def _visible_len(s):
    """Characters of ``s`` that are not punctuation (the 避头尾 sets) or space."""
    return sum(1 for c in s if c not in NO_LINE_START and c not in NO_LINE_END and not c.isspace())


def kinsoku_violations(lines):
    """避头尾 problems in wrapped lines -> [{line, kind, char}] (empty = clean). kind: ``start`` (a line opens
    with closing punctuation, a dash, ·, ~), ``end`` (a line ends with an opening bracket / quote) or ``orphan``
    (the last of several lines is a single character, punctuation not counted). Markup is ignored. Used by
    ``vstudio.textlint`` on every on-screen line (a cue's first line counts too: a cue split before a ，);
    ``balanced_wrap`` never produces these."""
    out = []
    ls = [strip_markup(str(x or "")).strip() for x in lines]
    for i, ln in enumerate(ls):
        if not ln:
            continue
        if ln[0] in NO_LINE_START and (i > 0 or ln[0] not in "…‥—–"):   # a lead-in "……" may open a text
            out.append(dict(line=i, kind="start", char=ln[0]))
        if i < len(ls) - 1 and ln[-1] in NO_LINE_END:
            out.append(dict(line=i, kind="end", char=ln[-1]))
    nonempty = [i for i, ln in enumerate(ls) if ln]
    if len(nonempty) > 1:
        last = ls[nonempty[-1]]
        if _visible_len(last) == 1 and not _word(last.strip("".join(NO_LINE_START | NO_LINE_END))):
            out.append(dict(line=nonempty[-1], kind="orphan", char=last))
    return out


def balanced_wrap(text, max_width, measure=None, max_lines=None, word_aware=True, language=None, keep_words=False):
    """Wrap into the FEWEST lines that fit ``max_width``, then balance them (similar lengths, breaks
    preferred after punctuation, never a one-character orphan line, latin words never split).
    word_aware: CJK breaks avoid splitting a word (jieba segmentation when installed: "前端组件|库"
    rather than "前端组|件库") and prefer breaks after particles (的/了/吧...), before conjunctions /
    prepositions (和/在/把...) and at CJK<->latin changes.
    keep_words: keep fitting CJK words intact even when this needs extra lines (graphic cards).
    language: a declared language code; English noun phrases that fit on a line
    remain intact using the speech runtime's installed parser.

    Args: measure(str) -> width (default ``text_width``: CJK 1, latin 0.5; pass a PIL textlength for
    pixel wrapping); max_lines caps automatic lines (lines may then overflow), but
    explicit line breaks are preserved even when they exceed that cap. Markup is preserved on
    every line (a highlight spanning a break is closed and reopened).
    Returns [line, ...]. From photo-story ``subtitles.bwrap`` + call-clips ``wrap_sub`` (balanced, no orphan).
    """
    measure = measure or text_width
    style = "**" if "**" in text and "【" not in text else "【】"
    toks = _tokens(text)
    if not toks:
        return []
    # Hard line breaks are authored layout, not a token for PIL.textlength.
    # Re-render token groups so highlights spanning a break close/reopen safely.
    if any("\n" in token or "\r" in token for token, _ in toks):
        groups = [[]]
        normalized = _tokens(text.replace("\r\n", "\n").replace("\r", "\n"))
        for token in normalized:
            if token[0] == "\n":
                groups.append([])
            else:
                groups[-1].append(token)
        lines = []
        for i, group in enumerate(groups):
            remaining = None if max_lines is None else max(1, max_lines - len(lines) - (len(groups) - i - 1))
            paragraph = _render(_trim(group), style)
            lines.extend(balanced_wrap(paragraph, max_width, measure, remaining,
                                       word_aware, language, keep_words) or [""])
        return lines
    widths = [measure(t) for t, _ in toks]
    total = measure(strip_markup(text).strip())
    if total <= max_width:
        return [text.strip()]
    m = len(toks)
    # Pixel measurements scale the squared balance cost; scale linguistic
    # preferences too, so a larger font cannot erase word-boundary preferences.
    unit_scale = total / max(text_width(strip_markup(text).strip()), 1)

    span_w, span_orphan = {}, {}   # the DP asks for the same spans O(n*m^2) times: measure each token once

    def _span(i, j):
        a, b = i, j
        while a < b and toks[a][0].isspace():
            a += 1
        while b > a and toks[b - 1][0].isspace():
            b -= 1
        span_w[i, j] = sum(widths[a:b]) if a < b else 0.0
        # one CJK character on its own line, punctuation not counted ("了。" is still an orphan)
        span_orphan[i, j] = b - a == 1 and _visible_len(toks[a][0]) == 1 and not _word(toks[a][0])

    def lw(i, j):
        if (i, j) not in span_w:
            _span(i, j)
        return span_w[i, j]

    def is_orphan(i, j):
        if (i, j) not in span_orphan:
            _span(i, j)
        return span_orphan[i, j]

    bonus = _break_bonus(toks, word_aware)
    from .textbreak import phrase_spans
    plain = strip_markup(text)
    phrases = [(a, b) for a, b in phrase_spans(plain, language) if measure(plain[a:b]) <= max_width]
    # A readable word must not be split merely to balance line lengths. Protect
    # only words that fit, so narrow layouts can still wrap an oversized token.
    if word_aware and keep_words and any(_cjk(c) for c in plain):
        bounds = _word_bounds(plain)
        start = 0
        for end in sorted(bounds or []):
            word = plain[start:end]
            if any(_cjk(c) for c in word) and measure(word) <= max_width:
                phrases.append((start, end))
            start = end
    blocked, offset = set(), 0
    for j, (token, _) in enumerate(toks, 1):
        offset += len(token)
        if any(a < offset < b for a, b in phrases):
            blocked.add(j)
    n0 = max(2, math.ceil(total / max_width))
    best = None
    for n in range(n0, min(m, max_lines or m) + 1):
        target = total / n
        INF = float("inf")
        dp = [[INF] * (m + 1) for _ in range(n + 1)]
        bk = [[-1] * (m + 1) for _ in range(n + 1)]
        dp[0][0] = 0.0
        for L in range(1, n + 1):
            for j in range(1, m + 1):
                if j in blocked:
                    continue
                for i in range(L - 1, j):
                    if dp[L - 1][i] == INF:
                        continue
                    w = lw(i, j)
                    if w == 0:
                        continue
                    c = (w - target) ** 2
                    if w > max_width:
                        c += 1e6 * (w - max_width + 1)
                    if is_orphan(i, j):
                        c += 1e5
                    last = toks[j - 1][0]
                    if j < m and last and last[-1] in _CLOSE:
                        c -= 0.5 * target * unit_scale      # break after punctuation
                    elif j < m and last and last[-1] in "·・":
                        c += 3.0 * target * unit_scale      # inside a name (玛丽·安): keep it on one line
                    elif j < m:
                        c += bonus[j] * target * unit_scale
                    if dp[L - 1][i] + c < dp[L][j]:
                        dp[L][j], bk[L][j] = dp[L - 1][i] + c, i
        if dp[n][m] < float("inf"):
            cuts, j = [], m
            for L in range(n, 0, -1):
                i = bk[L][j]; cuts.append((i, j)); j = i
            lines = [_render(_trim(toks[i:j]), style) for i, j in reversed(cuts)]
            fits = all(lw(i, j) <= max_width for i, j in cuts)
            if best is None or fits:
                best = lines
            if fits:
                break
    return best or [text.strip()]


def split_two(text, measure=None):
    """``text`` as at most two balanced lines (cover titles, title bands, hook lines): the same breaks as
    ``balanced_wrap`` - latin words never split, no line starting with closing punctuation, CJK words kept
    together where possible. One unbreakable word stays one line."""
    t = (text or "").strip()
    if not t:
        return []
    m = measure or text_width
    return balanced_wrap(t, m(strip_markup(t)) / 2, measure=measure, max_lines=2)


def _seam_space(a, b):
    """True when caption pieces ``a`` + ``b`` join with a space: latin on both sides of the seam ("the" +
    "word", "Claude" + "Code做"), never next to CJK or before closing / after opening punctuation."""
    x, y = strip_markup(a).rstrip(), strip_markup(b).lstrip()
    if not x or not y:
        return False
    from .textbreak import dictionary_script
    if dictionary_script(x[-1]) and dictionary_script(y[0]):
        return False
    if (_cjk(x[-1]) and not _word(x[-1])) or (_cjk(y[0]) and not _word(y[0])):
        return False
    if x[-1] in "-'’/‐‑_" or y[0] in "-/‐‑_":
        return False
    if len(x) > 1 and x[-2].isdigit() and x[-1] in ",." and y[0].isdigit():
        return False                         # decimal / thousands pieces: 3 + . + 5, 1, + 000
    return y[0] not in _CLOSE and x[-1] not in _OPEN


def join_caption(parts):
    """Caption pieces (lines, cue fragments, ASR segments) -> one text: a space between latin words, none
    between CJK characters ("我们用" + "Claude Code" -> "我们用Claude Code", "any" + "way" -> "any way")."""
    out = ""
    for p in parts:
        p = str(p or "").strip()
        if p:
            out = out + (" " if out and _seam_space(out, p) else "") + p
    return out


def caption_chunks(text, line_width, max_lines=2, measure=None, language=None):
    """Split one long caption into cue texts of at most ``max_lines`` lines of ``line_width`` (``text_width``
    units unless ``measure`` is given): the shared caption splitter. Lines come from ``balanced_wrap``
    (latin words whole, CJK per character with no-break punctuation, mixed text at script changes), then
    ``max_lines`` consecutive lines make one cue. Returns [text] when it already fits."""
    t = (text or "").strip()
    if not t:
        return []
    lines = balanced_wrap(t, line_width, measure=measure, language=language)
    n = max(1, int(max_lines))
    return [join_caption(lines[i:i + n]) for i in range(0, len(lines), n)]


def wrap_cjk(text, max_chars=None, max_lines=None):
    """CJK-aware subtitle wrap (width: CJK 1, latin 0.5; default persona subtitles.max_cjk_chars, 18).
    Latin runs stay whole ("Claude Code" never splits), no line starts with closing punctuation,
    no single-character last line. Returns [line, ...]. See ``balanced_wrap``.
    From longform ``subs_lib.wrap``, call-clips ``render_vertical._wrap/_toks/wrap_sub``."""
    max_chars = max_chars or _persona_subs().get("max_cjk_chars", 18)
    return balanced_wrap(text, max_chars, max_lines=max_lines)


def caption_block_height(n_lines, f, stroke, pad=6):
    """Pixel height of ``n_lines`` stroked caption rows as ``export.caption_overlay`` stacks them
    (each row ascent+descent + 2*(pad+stroke), rows overlapping by 12 % of the font size)."""
    if n_lines <= 0:
        return 0
    asc, desc = f.getmetrics()
    row = asc + desc + 2 * (pad + stroke)
    return n_lines * row - int(f.size * 0.12) * (n_lines - 1)


def fit_caption(text, font_role="cjk-bold", box=(1080, 220), max_lines=2, sizes=None, stroke=0.08,
                max_chars=None, step=2, pad=6):
    """Largest font size at which ``text`` wraps into <= ``max_lines`` lines that fit ``box`` in
    width AND height.

    box: (x0, y0, x1, y1) or (w, h). sizes: (min, max) px (default (20, min(110, h))). stroke: stroke
    width as a fraction of the size. max_chars: optional per-line width cap in CJK units (CJK 1,
    latin 0.5); lines are wrapped by whichever of pixel width / char cap binds first.
    Returns dict(size, lines, width, height, fits); falls back to the min size (fits=False, lines
    capped at max_lines) when nothing fits."""
    from . import draw
    if len(box) == 4:
        bw, bh = box[2] - box[0], box[3] - box[1]
    else:
        bw, bh = box
    lo, hi = sizes or (20, int(min(110, bh)))
    lo, hi = int(lo), int(max(lo, hi))
    text = text.replace("\n", " ").strip()

    def attempt(size, cap_lines=None):
        f = draw.load_font(font_role, size)
        st = max(2, int(size * stroke)) if stroke else 0
        avail = bw - 2 * int(size * stroke) - 8
        if max_chars:
            meas = lambda t: max(draw.text_width(t, f) / max(1.0, avail), text_width(draw.plain(t)) / max_chars)  # noqa: E731
            lines = balanced_wrap(text, 1.0, measure=meas, max_lines=cap_lines)
            w_ok = all(meas(ln) <= 1.0 + 1e-9 for ln in lines)
        else:
            lines = balanced_wrap(text, avail, measure=lambda t: draw.text_width(t, f), max_lines=cap_lines)
            w_ok = all(draw.text_width(ln, f) <= avail for ln in lines)
        if cap_lines and len(lines) > cap_lines:
            lines = lines[:cap_lines]
        width = int(max([draw.text_width(ln, f) for ln in lines] or [0])) + 2 * (pad + st)
        height = caption_block_height(len(lines), f, st, pad)
        ok = w_ok and len(lines) <= max_lines and height <= bh
        return dict(size=size, lines=lines, width=width, height=height, fits=bool(ok))

    for size in range(hi, lo - 1, -max(1, int(step))):
        r = attempt(size)
        if r["fits"]:
            return r
    r = attempt(lo, max_lines)
    r["fits"] = False
    return r


# ------------------------------------------------------------------ timestamps
def _ms(t):
    return max(0, int(round(float(t) * 1000)))


def srt_ts(t):
    """SRT time 'HH:MM:SS,mmm' from seconds; rounds once in integer ms (59.9996 -> 00:01:00,000,
    never ',1000'). From call-clips ``export_srt.ts``."""
    ms = _ms(t)
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def ass_ts(t):
    """ASS time 'H:MM:SS.cc' from seconds, integer centiseconds (never '60.00')."""
    cs = max(0, int(round(float(t) * 100)))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _clean_times(cues, no_overlap=True, min_ms=40):
    out = []
    cs = sorted(cues, key=lambda c: c.start)
    for i, c in enumerate(cs):
        a, b = _ms(c.start), _ms(c.end)
        if no_overlap and i + 1 < len(cs):
            b = min(b, _ms(cs[i + 1].start))
        if b - a < min_ms:
            b = a + min_ms
        out.append((a / 1000, b / 1000, c))
    return out


# ------------------------------------------------------------------ writers
def _track_lines(cue, which, wrap):
    """Blank lines end SRT/WebVTT blocks. Keep explicit breaks only between visible lines."""
    lines = []
    if which in ("text", "both"):
        for line in strip_markup(cue.text).strip().splitlines():
            if line.strip():
                lines.extend(wrap_cjk(line, wrap) if wrap else [line])
    if which in ("alt", "both"):
        lines.extend(strip_markup(cue.alt).strip().splitlines())
    return [line for line in lines if line.strip()]


def srt_write(cues, path, which="text", wrap=None, no_overlap=True, trailing_newline=False):
    """Write an .srt. which: "text" | "alt" | "both" (text line(s) then alt). wrap: max chars per
    line (CJK-aware) or None. Markup stripped; empty cues skipped; times clamped >= 0, end > start,
    no overlap. trailing_newline=True ends the file with a blank line (conventional SRT ending).
    Returns the number of cues written. From call-clips ``export_srt.write``."""
    n, lines = 0, []
    for a, b, c in _clean_times(cues, no_overlap):
        parts = _track_lines(c, which, wrap)
        if not parts:
            continue
        n += 1
        lines.append(f"{n}\n{srt_ts(a)} --> {srt_ts(b)}\n" + "\n".join(parts) + "\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + ("\n" if trailing_newline and lines else ""))
    return n


def vtt_ts(t):
    """WebVTT time 'HH:MM:SS.mmm' (same integer-ms rounding as ``srt_ts``)."""
    return srt_ts(t).replace(",", ".")


def vtt_write(cues, path, which="text", wrap=None, no_overlap=True):
    """Write a WebVTT file (YouTube / web players). ``which`` / ``wrap`` as in ``srt_write``; markup stripped.
    Returns the number of cues written."""
    n, blocks = 0, []
    for a, b, c in _clean_times(cues, no_overlap):
        parts = _track_lines(c, which, wrap)
        parts = [p.replace("-->", "->") for p in parts]
        if not parts:
            continue
        n += 1
        blocks.append(f"{n}\n{vtt_ts(a)} --> {vtt_ts(b)}\n" + "\n".join(parts) + "\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("WEBVTT\n\n" + "\n".join(blocks))
    return n


_SRT_T = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")


def srt_read(path):
    """Parse an .srt into [Cue] (multi-line text joined with a newline)."""
    with open(path, encoding="utf-8-sig") as f:
        blocks = re.split(r"\n\s*\n", f.read().strip())
    out = []
    for b in blocks:
        ls = b.strip().splitlines()
        for k, line in enumerate(ls):
            m = _SRT_T.search(line)
            if m:
                g = [int(x) for x in m.groups()]
                a = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
                e = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
                out.append(Cue(a, e, "\n".join(ls[k + 1:])))
                break
    return out


def _ass_colour(hexstr):
    h = hexstr.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}".upper()


def _ass_text(text, hi_colour):
    out = ""
    for seg, hi in parse_highlight(text):
        seg = seg.replace("{", "(").replace("}", ")").replace("\n", r"\N")
        out += f"{{\\c{hi_colour}&}}{seg}{{\\r}}" if hi else seg
    return out


def font_family(role="cjk-bold"):
    """Family name of a vstudio font for ASS styles (fallback "Noto Sans SC")."""
    try:
        from PIL import ImageFont
        from .config import font
        return ImageFont.truetype(font(role), 10).getname()[0]
    except Exception:
        return "Noto Sans SC"


def ass_style(name, font_name=None, size=40, primary="#FFFFFF", outline_colour="#000000", back="#000000",
              back_alpha=0x88, bold=True, italic=False, border_style=1, outline=2.4, shadow=1, alignment=2,
              margin_l=60, margin_r=60, margin_v=42, encoding=1):
    """One ``Style:`` line for ``ass_write(extra_styles=...)``. alignment = numpad position (2 bottom
    centre, 8 top centre); border_style 3 = opaque box (``back``/``back_alpha`` is the box colour)."""
    font_name = font_name or font_family()
    ba = f"&H{int(back_alpha):02X}" + _ass_colour(back)[4:]
    return (f"Style: {name},{font_name},{int(size)},{_ass_colour(primary)},{_ass_colour(primary)},"
            f"{_ass_colour(outline_colour)},{ba},{-1 if bold else 0},{-1 if italic else 0},0,0,100,100,0,0,"
            f"{border_style},{outline:g},{shadow:g},{alignment},{int(margin_l)},{int(margin_r)},{int(margin_v)},{int(encoding)}")


def ass_write(cues, path, w=1920, h=1080, font_name=None, size=None, wrap=None, highlight=None,
              alt_scale=0.72, margin_v=None, outline=2.4, no_overlap=True, extra_styles=None, extra_events=None,
              encoding=None):
    """Write an .ass for burning with ffmpeg's ``ass`` filter (needs libass: ``media.ffmpeg_bin(need=["ass"])``).

    Style "Sub": bold white, black outline, bottom-centre; size defaults to 52 px at 1080 lines
    (scaled to ``h``). Highlights render in ``highlight`` (persona brand.highlight); ``alt`` goes on
    a smaller second line (alt_scale). wrap: max chars per line (CJK-aware) for the main text.
    Times clamped like ``srt_write``.
    extra_styles: more named styles - ``Style:`` lines (see ``ass_style``) or dicts of ``ass_style``
      kwargs (with "name"); extra_events: [(start, end, text, style)] or dicts {start, end, text,
      style, layer=1} drawn with them (e.g. a top-boxed "Note" style for 勘误); markup is honoured.
    Returns the number of events (Sub cues + extra events).
    RTL dialogue selects libass's Encoding=-1 for paragraph direction and whole-line shaping;
    for a sidecar intended for legacy VSFilter, explicitly pass encoding=1 (RTL layout may differ).
    From longform ``subs_lib.ass_header/ass_ts`` + ``build_subs``.
    """
    cues = list(cues)
    extra_events = list(extra_events or ())
    if encoding is None:
        texts = [c.text + "\n" + c.alt for c in cues]
        texts += [e.get("text", "") if isinstance(e, dict) else e[2] for e in extra_events]
        # libass's whole-line shaping and base-direction auto-detection keep RTL punctuation and
        # highlighted runs in their logical order. Encoding 1 forces legacy LTR paragraph layout.
        encoding = -1 if any(has_rtl(t) for t in texts) else 1
    k = min(w, h) / 1080.0
    size = size or int(52 * k)
    mv = margin_v if margin_v is not None else int(42 * k)
    font_name = font_name or font_family()
    if highlight is None:
        try:
            from .draw import brand
            highlight = "#%02X%02X%02X" % brand()["highlight"]          # follows vstudio.theme
        except Exception:
            highlight = "#FFD60A"
    hc = _ass_colour(highlight)
    extra = ""
    for st in extra_styles or ():
        if isinstance(st, dict):
            st = ass_style(**{"font_name": font_name, "encoding": encoding, **st})
        extra += st.strip() + "\n"
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{font_name},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H88000000,1,0,0,0,100,100,0,0,1,{outline},1,2,{int(60 * k)},{int(60 * k)},{mv},{int(encoding)}
{extra}
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    for a, b, c in _clean_times(cues, no_overlap):
        main = wrap_cjk(c.text, wrap) if wrap else [c.text]
        txt = r"\N".join(_ass_text(t, hc) for t in main if t.strip())
        if c.alt.strip():
            alt = _ass_text(c.alt.strip(), hc)
            txt = (txt + r"\N" if txt else "") + f"{{\\fs{int(size * alt_scale)}}}{alt}"
        if not txt:
            continue
        ev.append(f"Dialogue: 0,{ass_ts(a)},{ass_ts(b)},Sub,,0,0,0,,{txt}")
    for e in extra_events or ():
        if isinstance(e, dict):
            a, b, t, sty, layer = e["start"], e["end"], e["text"], e.get("style", "Sub"), e.get("layer", 1)
        else:
            a, b, t, sty = e[:4]
            layer = e[4] if len(e) > 4 else 1
        ev.append(f"Dialogue: {layer},{ass_ts(a)},{ass_ts(b)},{sty},,0,0,0,,{_ass_text(t, hc)}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(head + "\n".join(ev) + "\n")
    return len(ev)


# ------------------------------------------------------------------ building / timing
def _timed_phrase_units(ws, max_chars, max_gap, language):
    if str(language or '').lower().replace('_', '-').split('-')[0] != 'en':
        return [w for w in ws if w[0].strip()], set()
    # Keep phrase units on their original word clocks. A real pause always wins
    # over syntax; no interpolation or text-length allocation is introduced.
    from .textbreak import phrase_spans, sentence_ends
    groups = []
    for w in ws:
        if not w[0].strip():
            continue
        if not groups or w[1] - groups[-1][-1][2] > max_gap:
            groups.append([])
        groups[-1].append(w)
    units, stops = [], set()
    for group in groups:
        plain, ends = "", []
        for w in group:
            plain = join_caption([plain, w[0]])
            ends.append(len(plain))
        phrases = [(a, b) for a, b in phrase_spans(plain, language)
                   if text_width(plain[a:b]) <= max_chars]
        sentences = set(sentence_ends(plain, language))
        unit = []
        for i, w in enumerate(group):
            if unit and text_width(join_caption(t for t, _, _ in unit + [w])) > max_chars:
                units.append((join_caption(t for t, _, _ in unit), unit[0][1], unit[-1][2]))
                unit = []
            unit.append(w)
            boundary = ends[i]
            if not any(a < boundary < b for a, b in phrases):
                units.append((join_caption(t for t, _, _ in unit), unit[0][1], unit[-1][2]))
                unit = []
                if boundary in sentences:
                    stops.add(len(units) - 1)
        if unit:
            units.append((join_caption(t for t, _, _ in unit), unit[0][1], unit[-1][2]))
    return units, stops


_STRAY_SPACE = re.compile(r"(?<=[\u3400-\u9fff\u3040-\u30ff\uf900-\ufaff，。！？；：、）》」』】])[ \t\u3000\u00a0]+"
                          r"(?=[\u3400-\u9fff\u3040-\u30ff\uf900-\ufaff，。！？；：、（《「『【])")


def tidy_spaces(text):
    """Drop spaces between Chinese / Japanese characters and their punctuation ("所以 当你" -> "所以当你", "舒服 ，" ->
    "舒服，"); Latin words, Korean spacing and CJK<->Latin spacing are kept. Highlight markup is untouched."""
    return _STRAY_SPACE.sub("", str(text or ""))


PAUSE_BREAK_S = 0.2   # a pause this long inside a run is a natural cue break (shorter than the hard max_gap)


def _phrase_cuts(run, max_chars):
    """Cue spans [(a, b)] over one run of timed units [(text, t, te)] with no hard break inside: the FEWEST cues that
    fit ``max_chars`` (``text_width``), with breaks chosen at phrase boundaries - after punctuation, at short pauses,
    never inside a word or after a word that leans forward / before a particle (``seam_bonus``) - and similar cue
    lengths. One more cue is used only when it removes a phrase-splitting break. Units are never split, so every cue
    starts and ends on its own word clock."""
    k = len(run)
    if k <= 1:
        return [(0, k)] if k else []
    texts = [t for t, _, _ in run]
    plain = strip_markup(join_caption(texts))
    total = text_width(plain)
    if total <= max_chars:
        return [(0, k)]
    width = {}

    def lw(i, j):
        if (i, j) not in width:
            width[i, j] = text_width(strip_markup(join_caption(texts[i:j])))
        return width[i, j]

    ends, acc = [], ""
    for t in texts:
        acc = join_caption([acc, t])
        ends.append(len(strip_markup(acc)))
    bounds = _word_bounds(plain) if any(_cjk(c) for c in plain) else None
    seam = [0.0] * (k + 1)                      # seam[j]: break before run[j]
    for j in range(1, k):
        last = strip_markup(texts[j - 1]).rstrip()
        if last and last[-1] in _CLOSE:
            seam[j] = -1.2 if last[-1] in "。！？!?.…" else -0.9
        else:
            seam[j] = seam_bonus(plain, ends[j - 1], bounds)
        gap = run[j][1] - run[j - 1][2]
        if gap >= PAUSE_BREAK_S:
            seam[j] -= 0.5
        elif gap >= PAUSE_BREAK_S / 2:
            seam[j] -= 0.2

    starts = {}                                 # j -> the i a cue ending before run[j] may start at

    def options(j):
        if j not in starts:
            out, i = [j - 1], j - 2
            while i >= 0 and lw(i, j) <= max_chars:
                out.append(i); i -= 1
            starts[j] = out
        return starts[j]

    orphans = {}

    def orphan(i, j):
        if (i, j) not in orphans:
            t = strip_markup(join_caption(texts[i:j])).strip()
            orphans[i, j] = _visible_len(t) == 1 and not _word(t.strip("".join(NO_LINE_START | NO_LINE_END)))
        return orphans[i, j]

    def solve(n):
        target = total / n
        INF = float("inf")
        dp = [[INF] * (k + 1) for _ in range(n + 1)]
        bk = [[-1] * (k + 1) for _ in range(n + 1)]
        dp[0][0] = 0.0
        for L in range(1, n + 1):
            for j in range(L, k + 1):
                for i in options(j):
                    if i < L - 1 or dp[L - 1][i] == INF:
                        continue
                    w = lw(i, j)
                    c = (w - target) ** 2
                    if w > max_chars:
                        c += 1e6 * (w - max_chars + 1)
                    if orphan(i, j):
                        c += 1e5
                    if j < k:
                        c += seam[j] * target
                    if dp[L - 1][i] + c < dp[L][j]:
                        dp[L][j], bk[L][j] = dp[L - 1][i] + c, i
        if dp[n][k] == INF:
            return None
        cuts, j = [], k
        for L in range(n, 0, -1):
            i = bk[L][j]; cuts.append((i, j)); j = i
        cuts.reverse()
        fits = all(lw(i, j) <= max_chars for i, j in cuts)
        worst = max((seam[j] for _, j in cuts[:-1]), default=0.0)
        return cuts, fits, worst

    n0 = max(2, math.ceil(total / max_chars))
    best = None
    for n in range(n0, min(k, n0 + 4) + 1):
        got = solve(n)
        if got is None:
            continue
        if best is None or (got[1] and not best[1]):
            best = got
        if got[1]:
            break
    if best and best[1] and best[2] >= 0.9 and len(best[0]) < k:
        more = solve(len(best[0]) + 1)
        if more and more[1] and more[2] < 0.9:
            best = more
    return best[0] if best else [(0, k)]


def cues_from_words(words, max_chars=None, max_gap=0.45, linger=0.3, fixes=None, language=None):
    """Draft cues from ASR words: a new cue at every gap > max_gap; a run longer than max_chars (CJK width) is cut
    into the fewest cues that fit, at phrase boundaries (``_phrase_cuts``: after punctuation or a short pause, never
    inside a word, after 非常 / 一个 / "the" or before 的 / 了) with similar lengths; spaced-script words keep a space between them (also after punctuation,
    "everyone, welcome"; CJK punctuation and "3.5" / "1,000" stay tight); each cue lingers up to ``linger``
    s into the following pause. Declared English uses sentence/phrase boundaries
    without changing word timestamps; other languages retain gap/width splitting. fixes: passed to ``asr.apply_term_fixes`` (None = persona+generic,
    False = none). Words: {"w","t","te"} or whisper {"word","start","end"}.
    From promo ``tight_cut.draft_subs``, call-clips ``build_subs`` / ``build_clips.load_subs``."""
    max_chars = max_chars or _persona_subs().get("max_cjk_chars", 18)
    ws = []
    for w in words:
        if isinstance(w, dict) and "t" in w:
            ws.append((w["w"], w["t"], w["te"]))
        elif isinstance(w, dict):
            ws.append((w["word"].strip(), w["start"], w["end"]))
        else:
            ws.append(tuple(w))
    units, stops = _timed_phrase_units(ws, max_chars, max_gap, language)
    runs, cur = [], []
    for i, w in enumerate(units):
        if cur and (i - 1 in stops or w[1] - cur[-1][2] > max_gap):
            runs.append(cur); cur = []
        cur.append(w)
    if cur:
        runs.append(cur)
    cues = []
    for run in runs:
        for a, b in _phrase_cuts(run, max_chars):
            part = run[a:b]
            cues.append(Cue(part[0][1], part[-1][2], join_caption(t for t, _, _ in part)))
    if fixes is not False:
        from .asr import apply_term_fixes
        for c in cues:
            c.text = apply_term_fixes(c.text, fixes or None)
    for c in cues:
        c.text = tidy_spaces(c.text)
    for i, c in enumerate(cues[:-1]):
        c.end = min(cues[i + 1].start, c.end + linger)
    if language:
        for c in cues:
            c.meta["lang"] = language
    return [c for c in cues if c.text]


def retime(cues, timemap, min_dur=0.28, tag=None):
    """Map cues from source to final time through a ``cut.TimeMap``: the start snaps forward and the
    end back past removed material; cues with nothing left (or shorter than min_dur) are dropped.
    From call-clips ``build_clips.load_subs`` (+ ``src_to_final``), longform ``build_subs`` (``map_src``),
    promo ``common.raw2cut``."""
    out = []
    for c in cues:
        span = timemap.map_span(c.start, c.end, tag=tag, min_dur=min_dur)
        if span:
            out.append(Cue(span[0], span[1], c.text, c.alt, dict(c.meta)))
    return out


def trim_caption_words(text, words, start, end):
    """Trim authored text to whole timed words, preserving spelling and highlight markup.

    Words must match the caption (ignoring only spacing/punctuation), on the same clock.
    Return None for unverified alignment or a cut through a spoken word; an empty string
    means a verified interval contains no words. Never interpolate character timestamps.
    """
    import math
    import unicodedata
    runs = parse_highlight(text)
    chars = [(c, highlight) for run, highlight in runs for c in run]
    significant = lambda c: c.isalnum() or unicodedata.category(c).startswith('M')
    offsets = [i for i, (c, _) in enumerate(chars) if significant(c)]
    target = ''.join(chars[i][0] for i in offsets)
    tokens = [''.join(c for c in w['w'] if significant(c)) for w in words]
    if not tokens or any(not t for t in tokens) or ''.join(tokens) != target:
        return None
    if not all(math.isfinite(w['t']) and math.isfinite(w['te']) and w['te'] > w['t'] for w in words):
        return None
    if any(b['t'] < a['te'] - .001 for a, b in zip(words, words[1:])):
        return None
    chosen = [i for i, w in enumerate(words) if w['te'] > start + .001 and w['t'] < end - .001]
    if not chosen:
        return ''
    if any(words[i]['t'] < start - .001 or words[i]['te'] > end + .001 for i in chosen):
        return None
    first, last = chosen[0], chosen[-1]
    n0 = sum(len(t) for t in tokens[:first]); n1 = sum(len(t) for t in tokens[:last + 1])
    a = offsets[n0] if first else 0
    b = offsets[n1] if n1 < len(offsets) else len(chars)
    kept = chars[a:b]
    while kept and kept[0][0].isspace(): kept.pop(0)
    while kept and kept[-1][0].isspace(): kept.pop()
    out, run, previous = [], '', None
    for c, highlight in kept:
        if previous is not None and highlight != previous:
            out.append(f'【{run}】' if previous else run); run = ''
        previous = highlight; run += c
    if run: out.append(f'【{run}】' if previous else run)
    return ''.join(out)


def pair_bilingual(primary, secondary, min_overlap=0.1):
    """Attach ``secondary`` cues (other language) to ``primary`` as ``alt`` by largest time overlap;
    several secondaries landing on one primary are joined with a space. Returns new cues."""
    out = [Cue(c.start, c.end, c.text, "", dict(c.meta)) for c in primary]
    for s in secondary:
        best, bo = None, min_overlap
        for c in out:
            ov = min(c.end, s.end) - max(c.start, s.start)
            if ov > bo:
                best, bo = c, ov
        if best is not None:
            best.alt = (best.alt + " " + s.text).strip() if best.alt else s.text
    return out


def apply_translations(cues, mapping):
    """Set ``alt`` from {primary text: translation} (call-clips keys English by the final Chinese
    text so re-cutting never misaligns it). Returns (cues, n_missing)."""
    miss = 0
    for c in cues:
        c.alt = mapping.get(c.text, mapping.get(strip_markup(c.text), ""))
        miss += not c.alt
    return cues, miss
