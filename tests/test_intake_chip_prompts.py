"""Every Home start chip routes to its recipe in every UI language (dogfood 2026-12-08 F2: the English "Clips from a long
video" prompt was planned as one polished video because the phrase table only knew Chinese). The prompts are read from
the desk's own locale files, so a reworded chip is tested as it ships."""
import os
import re

import pytest

from vstudio.intake import rules as R

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOC = os.path.join(ROOT, "apps", "desk", "src", "renderer", "src", "i18n", "locales")
HOME = os.path.join(ROOT, "apps", "desk", "src", "renderer", "src", "v4", "HomeCreate.tsx")
LANGS = ("en", "zh", "fr")


def _value(src, key):
    m = re.search(r"'" + re.escape(key) + r"':\s*'((?:[^'\\]|\\.)*)'", src)
    return m.group(1).replace("\\'", "'") if m else None


def _blocks(path):
    """A locale file with one object per language (``export const xEn / xZh / xFr``) -> {lang: source}."""
    src = open(path, encoding="utf-8").read()
    parts = re.split(r"export const \w*?(En|Zh|Fr)\b", src)
    return {parts[i].lower(): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def chip_prompt(key, lang):
    blocks = _blocks(os.path.join(LOC, "prune.ts"))
    if _value(blocks.get("en", ""), key):
        return _value(blocks[lang], key)
    one = {"en": "en.ts", "zh": "zh-CN.ts", "fr": "fr.ts"}[lang]
    return _value(open(os.path.join(LOC, one), encoding="utf-8").read(), key)


def _files(*fs):
    return dict(files=[dict(id=f"f{k + 1}", path=f"/m/{k}.mp4", rel=f"{k}.mp4", **f) for k, f in enumerate(fs)])


TALK = _files(dict(kind="video", duration=113, speech=True, talking_head=True, width=1080, height=1920))
LONG = _files(dict(kind="video", duration=371, speech=True, width=1920, height=1080))
LONG_CAPTIONED = _files(dict(kind="video", duration=371, speech=True, burned_captions=True, width=1920, height=1080))
CLIPS = _files(*[dict(kind="video", duration=11, speech=False, width=3840, height=2160) for _ in range(5)])

# chip id (HomeCreate.tsx HOME_STARTS) -> (recipe, materials it is used with)
CHIPS = {"talking": ("talkinghead", [TALK]), "long": ("longform-to-short", [LONG, LONG_CAPTIONED, TALK]),
         "vlog": ("vlog", [CLIPS]), "promo": ("promo-recut", [TALK])}


def home_starts():
    src = open(HOME, encoding="utf-8").read()
    return dict(re.findall(r"\{ id: '(\w+)'.*?prompt: '([\w.]+)' \}", src))


def test_the_home_chips_are_the_ones_tested():
    assert set(home_starts()) == set(CHIPS)


@pytest.mark.parametrize("chip", sorted(CHIPS))
@pytest.mark.parametrize("lang", LANGS)
def test_chip_prompt_routes_to_its_recipe(chip, lang):
    prompt = chip_prompt(home_starts()[chip], lang)
    assert prompt, f"{chip} has no {lang} prompt"
    want, materials = CHIPS[chip]
    for analysis in materials:
        got = [r for r, _ in R.choose_recipes(R.parse_prompt(prompt), analysis)]
        assert got == [want], f"{lang} {chip!r} prompt {prompt!r} -> {got}"
        # the words alone name the recipe (not only the materials' fallback)
    assert max(R.recipe_scores(prompt), key=R.recipe_scores(prompt).get) == want, prompt


@pytest.mark.parametrize("key,recipe", [("home.start.lessonPrompt", "lesson-clips"),
                                        ("home.start.qaPrompt", "interview-qa")])
@pytest.mark.parametrize("lang", LANGS)
def test_learning_starts_route_in_every_language(key, recipe, lang):
    src = _blocks(os.path.join(LOC, "uxcore.ts"))
    prompt = _value(src.get(lang) or "", key)
    assert prompt
    it = R.parse_prompt(prompt)
    assert max(it["scores"], key=it["scores"].get) == recipe, prompt
    assert it.get("subtitles") == "bilingual" and not it.get("language"), prompt


@pytest.mark.parametrize("text,count,target,mx", [
    ("Cut this long recording into 3 short vertical clips with captions, about 45 seconds each", 3, 45, None),
    ("把这个长视频切片成 3 条竖屏短视频，每条 45 秒左右，加字幕", 3, 45, None),
    ("Découpe ce long enregistrement en trois clips verticaux d'environ 45 secondes", 3, 45, None),
    ("Cut it into five 30-second shorts", 5, 30, None),
    ("3 clips under 60 seconds", 3, None, 60),
    ("每条 60 秒以内，切 4 条", 4, None, 60),
    ("quatre extraits de moins d'une minute", 4, None, 60),
    ("make a vlog from these 3 clips", None, None, None),
    ("cut the first 2 s", None, None, None),
])
def test_count_and_length_in_three_languages(text, count, target, mx):
    it = R.parse_prompt(text)
    assert (it.get("count"), it.get("target_s"), it.get("max_s")) == (count, target, mx)


@pytest.mark.parametrize("text,recipe", [
    ("Turn my notes into an explainer video", "explainer"),
    ("Fais une vidéo explicative à partir de mes notes", "explainer"),
    ("Make a launch video for the new release", "launch-kit"),
    ("Write a script for my next video", "preproduction"),
    ("Écris un script pour ma prochaine vidéo", "preproduction"),
    ("Make a photo story from these pictures", "photo-story"),
    ("Cut this course into a series of course videos", "longform-course"),
    ("Make a cover for this video", "cover"),
    ("Fais une miniature", "cover"),
])
def test_english_and_french_phrases(text, recipe):
    sc = R.recipe_scores(text)
    assert sc and max(sc, key=sc.get) == recipe, (text, sc)


def test_a_podcast_cut_into_clips_is_call_clips():
    call = _files(dict(kind="video", duration=1800, speech=True, multi_person=True, width=1920, height=1080))
    it = R.parse_prompt("Cut this podcast into clips and hide the guest's face")
    assert [r for r, _ in R.choose_recipes(it, call)] == ["call-clips"] and it["mask"] is True


def test_latin_phrases_are_whole_words():
    assert "cover" not in R.recipe_scores("I discover new places on my trip")
    assert "vlog" not in R.recipe_scores("strip the silence")
    assert "call-clips" in R.recipe_scores("two podcasts")


def test_english_extract_and_negation():
    it = R.parse_prompt("Pull out the parts where I talk about pricing, no cover")
    assert it["extract"] and "cover" in it["exclude"]
    assert R.parse_prompt("Extrais les meilleurs moments")["extract"]
