"""Rule-based intake: the SKILL.md phrase table + material heuristics, no model needed.

    intent = parse_prompt("把这节课切成 20 条竖屏，发小红书")
    projects = rule_projects(intent, analysis, ctx)      # draft sub-projects (normalised / validated by plan.py)

Also the follow-up edits ``revise_rules(plan, "只要小红书")`` for when no model is routed.
"""
import copy
import os
import re

from vstudio import messages as MSG

from . import docs as D
from . import inventory as I

# --------------------------------------------------------------------------- phrase table (SKILL.md section 1)
# (recipe, phrases, weight). Longer / more specific phrases first; weights break ties between recipes.
PHRASES = [
    ("learning-commentary", ["学习分享", "边学边讲", "边学习边介绍", "读书分享", "读书感想", "原片加讲解",
        "访谈加口播", "播客加感想", "learn and share", "learning commentary", "book commentary", "reaction video",
        "book review video", "apprendre et partager", "commentaire de lecture", "vidéo de réaction",
        "partage de lecture"], 5),
    ("ai-video", ["ai短剧", "ai 短剧", "aigc", "ai生成", "ai 生成", "可灵", "即梦", "seedance", "海螺", "定妆照", "分镜prompt",
                  "积分", "连载", "ai skit", "ai-generated", "ai generated", "ai short", "text-to-video", "ai series",
                  "ai drama", "série ia", "court métrage ia", "généré par ia", "généré par l'ia", "généré par l’ia"], 3),
    ("explainer", ["讲解视频", "讲解短视频", "讲解", "3b1b", "3blue1brown", "解释一个概念", "原理讲解", "科普", "explainer",
                   "explain a concept", "explain how", "how it works", "concept breakdown", "vidéo explicative",
                   "explique", "expliquer", "vulgarisation"], 2),
    ("lesson-clips", ["切成知识点", "按知识点", "知识点切片", "知识点", "教学点", "今日短语", "每日短语", "每个短语", "学习笔记",
                      "单词卡", "knowledge point", "knowledge-point", "teaching point", "today's phrase", "study notes",
                      "phrase of the day", "vocab clips", "clips par notion", "par notion", "fiche de révision",
                      "expression du jour", "point de cours"], 3),
    ("interview-qa", ["问答切片", "一问一答", "问答", "q&a", "q & a", "qa clips", "q&a clips", "question and answer",
                      "questions and answers", "提问和回答", "questions-réponses", "questions réponses",
                      "question-réponse", "questions et réponses"], 3),
    ("longform-course", ["剪成课程", "做成课程", "课程视频", "上课实录", "教学长视频", "完整课程", "剪成一节课",
                         "into a course", "course video", "full course", "course into a series", "cut a course",
                         "class recording", "en un cours", "vidéo de cours", "cours complet", "cours en série",
                         "cours en une série"], 3),
    ("longform-to-short", ["切片", "切成", "分几集", "分集", "竖屏切片", "长视频切", "拆成", "拆条", "剪成多条", "批量切",
                           "cut into", "into clips", "into short clips", "into short videos", "vertical clips",
                           "short vertical", "clips from", "long recording", "long video", "split into", "chop",
                           "repurpose", "slice into", "en clips", "clips courts", "clips verticaux", "long enregistrement",
                           "longue vidéo", "découpe en", "découper en", "extraits courts"], 2),
    ("call-clips", ["播客切", "访谈切", "对话切", "采访切", "podcast", "播客", "对话", "访谈", "采访", "嘉宾", "遮脸", "打码", "放个小猫",
                    "三人同框", "zoom", "会议", "连麦", "interview", "conversation", "guest", "meeting", "video call",
                    "entretien", "invité", "réunion", "visio", "appel vidéo"], 2),
    ("photo-story", ["文艺片", "看展", "照片做成", "照片和视频", "胶片感", "双语字幕故事", "照片故事", "配旁白", "photo story",
                     "photo essay", "photos into a video", "art film", "film look", "exhibition", "histoire en photos",
                     "récit photo", "photos en vidéo", "film d'auteur", "exposition"], 2),
    ("vlog", ["vlog", "旅游", "旅行", "卡点", "快节奏", "无人机", "dji", "调色", "转场", "travel", "trip", "drone", "beat sync",
              "color grade", "colour grade", "voyage", "étalonnage", "rythmé"], 2),
    ("launch-kit", ["发布视频", "上线视频", "产品发布", "更新视频", "版本更新", "演示视频", "更新日志", "launch video",
                    "launch kit", "launch-kit", "product hunt", "release video", "changelog", "release notes",
                    "demo video", "update video", "vidéo de lancement", "lancement produit", "notes de version",
                    "vidéo de démo", "vidéo de démonstration"], 3),
    ("promo-recut", ["宣传", "左右分栏", "分屏", "截图放进去", "高亮这句", "定格", "插一段精选", "精选插片", "promo",
                     "promotional", "split screen", "side by side", "freeze frame", "highlight this line",
                     "publicité", "écran partagé", "arrêt sur image"], 2),
    ("polish", ["收尾", "第一帧黑", "响度", "导出后", "descript", "capcut", "剪映导出", "final touches", "black first frame",
                "loudness", "after export", "finitions", "première image noire", "volume sonore", "après l'export"], 2),
    ("cover", ["做封面", "封面", "缩略图", "thumbnail", "make a cover", "new cover", "cover image", "cover", "couverture",
               "miniature"], 1),
    ("slides", ["幻灯片", "slides", "做ppt", "做 ppt", "slide deck", "powerpoint", "diapositives"], 2),
    ("preproduction", ["写稿", "口播稿", "写脚本", "脚本", "发音练习", "跟读", "shadowing", "口播脚本", "write a script",
                       "write the script", "draft a script", "script for", "teleprompter", "pronunciation",
                       "écrire un script", "écris un script", "rédige un script", "scénario", "prononciation"], 2),
    ("talkinghead", ["口播", "复盘", "合并剪辑", "二次剪辑", "精剪", "剪干净", "去气口", "去嗯啊", "加 hook", "加hook", "高光预告",
                     "快剪", "进度条", "气泡", "记笔记", "修图", "美颜", "瘦脸", "talking-head", "talking head", "filler",
                     "remove the pauses", "remove pauses", "cut the pauses", "and pauses", "clean up", "tighten",
                     "add a hook", "progress bar", "retouch", "face caméra", "hésitations", "les pauses",
                     "tics de langage", "resserre", "nettoie", "ajoute un hook", "barre de progression", "retouche"], 1),
]
EXTRACT = re.compile(r"剪出来|截取|截出|挑出|摘出|单独(剪|发|拿)|有意思的(部分|片段|地方)|精彩(片段|部分)|高光片段|把.{1,30}(部分|片段|内容|那段|几段)|"
                     r"\b(?:cut|pull|clip|take) out\b|\bextract\b|\bthe (?:part|parts|bit|bits|section|sections|moments?) "
                     r"(?:where|about|on|when)\b|\b(?:best|interesting|funniest|key) (?:moments|parts|bits)\b|\bhighlight clips\b|"
                     r"\bextrai(?:s|re|t)\b|meilleurs moments|moments forts|\bles passages?\b|\bla partie (?:où|sur)\b", re.I)
POSITIONS = [("前面", (0.0, 0.4)), ("开头", (0.0, 0.3)), ("前半", (0.0, 0.5)), ("中间", (0.25, 0.75)),
             ("后半", (0.5, 1.0)), ("后面", (0.55, 1.0)), ("最后", (0.7, 1.0)), ("结尾", (0.75, 1.0)),
             ("at the beginning", (0.0, 0.3)), ("first half", (0.0, 0.5)), ("in the middle", (0.25, 0.75)),
             ("second half", (0.5, 1.0)), ("at the end", (0.7, 1.0)), ("au début", (0.0, 0.3)),
             ("première moitié", (0.0, 0.5)), ("au milieu", (0.25, 0.75)), ("seconde moitié", (0.5, 1.0)),
             ("deuxième moitié", (0.5, 1.0)), ("à la fin", (0.7, 1.0))]
PLATFORM_WORDS = [("小红书", "xiaohongshu"), ("红书", "xiaohongshu"), ("xhs", "xiaohongshu"), ("xiaohongshu", "xiaohongshu"),
                  ("rednote", "xiaohongshu"), ("抖音", "douyin"),
                  ("douyin", "douyin"), ("tiktok", "tiktok"), ("youtube shorts", "youtube-shorts"),
                  ("shorts", "youtube-shorts"), ("油管", "youtube"), ("youtube", "youtube"), ("b站", "bilibili"),
                  ("bilibili", "bilibili"), ("哔哩", "bilibili"), ("视频号", "wechat-channels"),
                  ("wechat channels", "wechat-channels"), ("instagram", "instagram"), ("reels", "instagram"),
                  ("twitter", "x"), ("推特", "x"), ("x.com", "x")]
UNSUPPORTED_PLATFORMS = [("快手", "快手")]
# short names that are only platform names as a whole token: "ins" / "ig" -> Instagram, "x" -> X (not "1.2x")
TOKEN_PLATFORMS = {"ins": "instagram", "ig": "instagram", "insta": "instagram", "x": "x"}
NUM = r"(\d+|[一二两三四五六七八九十百]+)"
# number words of English / French requests ("three clips", "trois clips")
WORD_NUMS = {w: k for k, ws in enumerate([
    "", "one|a single|un|une", "two|a couple of|deux", "three|trois", "four|quatre", "five|cinq", "six", "seven|sept",
    "eight|huit", "nine|neuf", "ten|dix", "eleven|onze", "twelve|douze", "thirteen|treize", "fourteen|quatorze",
    "fifteen|quinze", "sixteen|seize", "seventeen|dix-sept", "eighteen|dix-huit", "nineteen|dix-neuf", "twenty|vingt"])
    for w in ws.split("|") if w}
WNUM = r"(\d+|" + "|".join(sorted(map(re.escape, WORD_NUMS), key=len, reverse=True)) + r")"
# what a request counts: "3 short vertical clips", "five videos", "trois extraits" (up to 3 words in between)
COUNT_NOUN = (r"clips?|videos?|shorts|reels|parts|segments?|pieces|posts|cuts|highlights|stories|"
              r"vidéos?|extraits?|courts?|morceaux|parties|publications")


def _num(s):
    s = (s or "").strip().lower()
    return WORD_NUMS[s] if s in WORD_NUMS else D.cn_num(s)


_SEC = r"(s|secs?|seconds?|secondes?|sec\.?|秒)"
_MIN = r"(m|mins?|minutes?|分钟|分)"
_UNIT = rf"(?:{_SEC}|{_MIN})(?![a-z])"
_APPROX = (r"about|around|roughly|approximately|approx\.?|~|circa|environ|autour de|à peu près|vers|"
           r"大约|大概|左右")
_UPTO = (r"under|less than|at most|max(?:imum)?|up to|no (?:more|longer) than|not (?:more|longer) than|within|"
         r"moins de|au maximum|au plus|pas plus de|maximum|jusqu'à|jusqu’à|不超过|以内|之内|以下|控制在")
_EACH = (r"each|apiece|per (?:clip|video|short|part|segment|episode)|long|clips?|videos?|shorts?|segments?|"
         r"chacun|chacune|par clip|par vidéo|par extrait|每条|每个|每集|单条")


def durations_of(t):
    """A clip length a request asks for, in en / zh / fr -> {target_s} ("about 45 seconds each", "45 秒左右",
    "environ 45 secondes", "45-second clips", "30-60 s") or {max_s} ("under 60 seconds", "60 秒以内", "moins d'une
    minute"); {} when the request names none. A bare number of seconds ("cut the first 2 s") is an edit, not a
    length: it needs one of the words above."""
    t = (t or "").lower().replace("moins d'une minute", "moins de 1 minute").replace("moins d’une minute",
                                                                                   "moins de 1 minute")
    t = re.sub(r"\b(?:a|one|une) (minute)\b", r"1 \1", t)
    num = r"(\d+(?:[.,]\d+)?)"

    def secs(v, unit_min):
        v = float(v.replace(",", "."))
        return int(round(v * 60)) if unit_min else int(round(v))
    for m in re.finditer(rf"{num}\s*(?:-|–|to|à|~|到|至)\s*{num}\s*-?\s*{_UNIT}", t):
        lo, hi = secs(m.group(1), bool(m.group(4))), secs(m.group(2), bool(m.group(4)))
        if 3 <= lo < hi <= 3600:
            return dict(target_s=int(round((lo + hi) / 2)), min_s=lo, max_s=hi)
    for m in re.finditer(rf"{num}\s*-?\s*{_UNIT}", t):
        v = secs(m.group(1), bool(m.group(3)))
        if not 3 <= v <= 3600:
            continue
        before, after = t[max(0, m.start() - 24):m.start()], t[m.end():m.end() + 16]
        if re.search(rf"(?:{_UPTO})\s*$", before) or re.match(r"\s*(?:or (?:less|shorter)|ou moins|max\b|以内|之内|以下)",
                                                                after):
            return dict(max_s=v)
        if re.search(rf"(?:{_APPROX})\s*$", before) or re.search(rf"\b(?:{COUNT_NOUN})\s+(?:of|de|d'|d’)\s*$", before) or re.match(rf"\s*(?:{_EACH}|左右|chaque)", after) or \
                re.search(r"(?:每条|每个|每集|单条|chaque|each)\s*$", before) or re.match(r"-(?:second|minute)", t[m.start(2) - 1:] if m.start(2) else ""):
            return dict(target_s=v)
        if re.search(r"(?:时长|长度|length|durée)\s*[:：]?\s*$", before):
            return dict(target_s=v)
    return {}


def _norm(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower())


_WORDY = re.compile(r"^[a-z0-9].*[a-z0-9]$")
_PHRASE_RX = {}


def _hit(p, t):
    """A latin phrase is whole words (a plural allowed): "cover" is not in "discover", "trip" not in "strip"."""
    if not _WORDY.match(p):
        return p in t
    rx = _PHRASE_RX.get(p)
    if rx is None:
        rx = _PHRASE_RX[p] = re.compile(r"(?<![a-zà-ÿ])" + re.escape(p) + r"(?:s|es)?(?![a-zà-ÿ])")
    return p in t and bool(rx.search(t))


def recipe_scores(text):
    """{recipe: score} from the phrase table (longest phrase wins within a recipe)."""
    t = _norm(text)
    out = {}
    for rid, phrases, w in PHRASES:
        hits = [p for p in phrases if _hit(p, t)]
        if hits:
            out[rid] = out.get(rid, 0) + w * (1 + 0.1 * max(len(h) for h in hits)) + 0.2 * (len(hits) - 1)
    return out


def clauses(text):
    """Split a request into clauses that may each name a deliverable ("…切成 20 条，另外用 PDF 做 5 条讲解")."""
    parts = re.split(r"[；;。\n]|，?(?:另外|还有|再|同时|以及|然后|并且|plus|and also|et aussi|ainsi que)(?=[^的]{2})",
                     text or "")
    return [p.strip(" ，,") for p in parts if p and p.strip(" ，,")]


def negations(text):
    """'不要讲解视频' / '别做封面' / 'no explainer' -> recipes excluded."""
    out = set()
    # "no" as a word only ("notion", "notes" and "nothing" are not negations)
    for m in re.finditer(r"(?:不要|别做|不做|去掉|不需要|(?<![a-z])no(?![a-z])|(?<![a-z])without(?![a-z])|don'?t make|"
                         r"(?<![a-z])sans(?![a-z])|pas de|ne fais pas)\s*([^，,。；;]{1,14})", _norm(text)):
        frag = m.group(1)
        out |= set(recipe_scores(frag))
    return out


def platforms_of(text):
    """Platforms named in a request, in the platform registry's display order (international first, then Chinese,
    then the rest; ``vstudio.platform.ordered``), whatever order the request names them in."""
    from vstudio.platform import ordered
    t = _norm(text)
    out = []
    for w, p in PLATFORM_WORDS:
        if w in t and p not in out:
            if p == "youtube" and "youtube-shorts" in out and "shorts" in t and t.count("youtube") <= 1:
                continue
            out.append(p)
    toks = re.findall(r"[a-z0-9.]+|[^\sa-z0-9.]", t)
    for i, tok in enumerate(toks):
        p = TOKEN_PLATFORMS.get(tok)
        prev = toks[i - 1] if i else ""
        if p and p not in out and not (tok == "x" and re.fullmatch(r"[0-9.]+", prev or "")):
            out.append(p)
    unsup = [name for w, name in UNSUPPORTED_PLATFORMS if w in t]
    return ordered(out), unsup


def parse_prompt(text):
    """Natural-language request -> intent dict (what the rule planner and the summary need)."""
    t = _norm(text)
    plats, unsup = platforms_of(text)
    intent = dict(text=text, scores=recipe_scores(text), clauses=[], extract=bool(EXTRACT.search(text or "")),
                  platforms=plats, unsupported_platforms=unsup, exclude=sorted(negations(text)))
    for c in clauses(text):
        intent["clauses"].append(dict(text=c, scores=recipe_scores(c), count=_count(c)))
    intent["count"] = _count(text)
    m = re.search(rf"第?\s*{NUM}\s*季", text or "") or re.search(rf"\b(?:season|saison)\s*{WNUM}\b", t)
    if m:
        intent["season"] = _num(m.group(1))
    m = re.search(rf"{NUM}\s*集", text or "") or re.search(rf"\b{WNUM}\s+(?:\w+\s+)?(?:episodes|épisodes)\b", t)
    if m:
        intent["episodes"] = _num(m.group(1))
    zh = re.search(rf"(?:每条|每个|每集|单条)?\s*{NUM}\s*(秒|分钟)\s*(?:内|以内|之内|左右|以下)?", t)
    if zh and re.search(r"内|以内|之内|以下|不超过|左右|每条|每个|每集|时长|控制在", t) and _num(zh.group(1)):
        v = _num(zh.group(1))
        sec = v * 60 if zh.group(2) == "分钟" else v
        intent["target_s" if "左右" in t[zh.start():zh.end() + 2] else "max_s"] = sec
    else:
        intent.update(durations_of(t))
    m = re.search(r"(\d(?:\.\d+)?)\s*(?:倍|x|×)", t)
    if m and 0.5 <= float(m.group(1)) <= 2.0:
        intent["speed"] = float(m.group(1))
    elif re.search(r"不加速|原速|不要加速|(?:don'?t|do not|no) speed(?: it)? up|original speed|normal speed|"
                   r"vitesse (?:normale|d'origine)|sans accélérer", t):
        intent["speed"] = 1.0
    if re.search(r"竖屏|竖版|9:16|3:4|vertical|portrait|verticale?s?\b|verticaux", t):
        intent["orientation"] = "vertical"
    elif re.search(r"横屏|横版|16:9|horizontal|landscape|horizontale?s?\b|horizontaux|paysage", t):
        intent["orientation"] = "horizontal"
    if re.search(r"9:16|全屏|满屏", t):              # an explicit shape beats the persona's per-platform default
        intent["shape"] = "full"
    elif re.search(r"3:4|4:3竖", t):
        intent["shape"] = "vertical"
    if re.search(r"保留(原|旧)?字幕|不(要)?(加|换|重做)字幕|字幕不(要)?动|keep (?:the )?(?:existing |original |old )?"
                 r"(?:captions|subtitles)|(?:don'?t|do not|no need to) (?:add|change|redo) (?:the )?(?:captions|subtitles)|"
                 r"garde(?:r)? les sous-titres|sans nouveaux sous-titres", t):
        intent["keep_captions"] = True
    sub = subtitles_of(t)
    if sub:
        intent.update(sub)
    tl = SUB_LANG_AFTER_RX.sub(" ", SUB_LANG_RX.sub(" ", t))   # "中英字幕" / "字幕用英文" name captions, not speech
    if re.search(r"英文|英语|english|\banglais\b", tl):
        intent["language"] = "en"
    elif re.search(r"中文|普通话|mandarin|\bchinese\b|\bchinois\b", tl):
        intent["language"] = "zh"
    if re.search(r"剪干净|狠一点|去干净|tight|严格|clean (?:it )?up|resserr|nettoie|serré", t):
        intent["cleanup"] = "tight" if re.search(r"狠|tight|严格|resserr|serré", t) else "standard"
    elif re.search(r"轻一点|轻度|保留口癖|gentle|light(?:ly)? (?:edit|touch|cleanup)|léger|légère", t):
        intent["cleanup"] = "gentle"
    if re.search(r"不(用|要)?遮脸|露脸也行|同意露脸|不打码|(?:don'?t|do not|no need to) (?:mask|hide|blur)|no (?:face )?masks?\b|"
                 r"ne (?:pas )?(?:masquer|flouter)|sans flou", t):
        intent["mask"] = False
    elif re.search(r"遮脸|打码|放个小猫|挡住脸|遮一下|(?:mask|hide|blur)\b[^,.;，。]{0,24}\bfaces?\b|"
                   r"(?:masque|masquer|floute|flouter)[^,.;]{0,24}visages?", t):
        intent["mask"] = True
    if re.search(r"卡点|快节奏|燃|动感|fast[- ]paced|upbeat|energetic|beat[- ]?sync|on the beat|dynamique|rythmé|énergique", t):
        intent["style"] = "fun"
    elif re.search(r"舒缓|安静|慢节奏|治愈|\bcalm\b|relaxing|slow[- ]paced|chill|\bcalme\b|apaisant|doux", t):
        intent["style"] = "calm"
    if re.search(r"纯音乐|只要音乐|不要旁白|音乐卡点|sans (?:narration|voix off)|musique seulement|que de la musique", t):
        intent["narration"] = False
    elif re.search(r"旁白|配音|解说|avec (?:une )?(?:narration|voix off)", t):
        intent["narration"] = True
    else:                                   # "no narration, just music" / "with a voice-over" (vstudio.narration)
        from vstudio import narration as NR
        w = NR.wants_voice(text)
        if w is not None:
            intent["narration"] = w
    if re.search(r"不要\s*hook|不加\s*hook|不要开头预告|no hooks?\b|without (?:a )?hook|no (?:cold open|teaser)|sans (?:hook|accroche)", t):
        intent["hook"] = False
    elif re.search(r"加\s*hook|高光预告|冷开场|add (?:a )?hook|with (?:a )?hook|cold open|teaser|ajoute (?:un )?(?:hook|accroche)", t):
        intent["hook"] = True
    if re.search(r"三人同框|三人|three (?:people|speakers|guests)|trois (?:personnes|invités)", t):
        intent["trio"] = True
    intent["focus"] = focus_of(text) if intent["extract"] else []
    intent["positions"] = [dict(word=w, span=s) for w, s in POSITIONS if w in (text or "")]
    pl = cut_lengths(text)
    if pl:
        intent["platform_lengths"] = pl
    return intent


_CUTS_RX = re.compile(r"\bCuts:\s*(.+?)(?:\.\s|\.$|$)", re.S)
_CUT_RX = re.compile(r"(\d+(?:\.\d+)?)\s*(s|sec|seconds?|min|minutes?)\s+for\s+(.+?)(?:\(([^)]*)\)|$)", re.I)
_PAIR_RX = re.compile(r"(?:^|[\s,，;；、(（])(youtube shorts|youtube|shorts|bilibili|b站|小红书|xiaohongshu|rednote|抖音|douyin|"
                      r"tiktok|instagram|reels|linkedin|视频号|快手|kuaishou|微博|weibo|知乎|zhihu|x)\s*[:：]?\s*"
                      r"(\d+(?:\.\d+)?)\s*(秒|s\b|sec\b|seconds?\b|分钟|min\b|minutes?\b)", re.I)


def cut_lengths(text):
    """Per-platform lengths a request names -> {platform: seconds} ({} when none): a goal video's
    "Cuts: 300 s for YouTube and Bilibili (long cut, chapters); 60 s for Xiaohongshu (short cut)." (vstudio.intake.goal),
    or her own pairs "YouTube 5 min, 小红书 60 秒" / "B站：8分钟". vstudio.intake.plan.split_by_cut makes one item (one
    render) per length."""
    out = {}
    m = _CUTS_RX.search(text or "")
    if m:
        for part in re.split(r"\s*;\s*", m.group(1)):
            c = _CUT_RX.search(part)
            if not c:
                continue
            secs = float(c.group(1)) * (60 if c.group(2).lower().startswith("min") else 1)
            for p in platforms_of(c.group(3))[0]:
                out[p] = int(secs)
    for w, n, unit in _PAIR_RX.findall(text or ""):
        ps = platforms_of(w)[0]
        if len(ps) == 1 and ps[0] not in out:
            out[ps[0]] = int(float(n) * (60 if unit.lower().startswith(("分", "min")) else 1))
    return {p: v for p, v in out.items() if 3 <= v <= 43200}


SUB_LANG_RX = re.compile(r"(?:中英(?:文)?|英中|中文和英文|英文和中文|双语|chinese\s*(?:and|&|/|\+)\s*english|"
                         r"english\s*(?:and|&|/|\+)\s*chinese|bilingual|中文|英文|chinese|english)\s*(?:双语)?"
                         r"(?:的)?\s*(?:字幕|subtitles?|captions?|subs)|"
                         r"sous-titr\w*\s*(?:en\s+)?(?:chinois|anglais|bilingues?|français)(?:\s+et\s+(?:chinois|anglais|français))?",
                         re.I)


SUB_LANG_AFTER_RX = re.compile(r"(?:字幕|subtitles?|captions?|subs)\s*(?:用|要|要用|是|in)\s*(?:中文|汉语|英文|英语|chinese|english)",
                               re.I)
_FR_SUB = r"sous-titr\w*\s*(?:en\s+)?"


def subtitles_of(t):
    """Caption language wishes -> {subtitles: mono|bilingual|translated, subtitle_lang?}."""
    t = (t or "").lower()
    if re.search(r"只要(?:中文|英文)?(?:翻译|译文)(?:字幕)?|只(?:要|放)(?:中文|英文)字幕|(?:translated|translation)[- ]only|"
                 r"only (?:the )?(?:chinese|english) (?:subtitles|captions)|(?:subtitles|captions) only in (?:chinese|english)", t):
        out = dict(subtitles="translated")
        m = re.search(r"中文|chinese", t)
        if m:
            out["subtitle_lang"] = "zh"
        elif re.search(r"英文|english", t):
            out["subtitle_lang"] = "en"
        return out
    if re.search(r"中英|英中|双语|bilingual|chinese\s*(?:and|&|/|\+)\s*english|english\s*(?:and|&|/|\+)\s*chinese|"
                 r"中文和英文|英文和中文|两种语言|" + _FR_SUB + r"(?:bilingues?|chinois et anglais|anglais et chinois)", t):
        return dict(subtitles="bilingual")
    if re.search(r"不要翻译|不用翻译|只要原文字幕|no translation|source[- ]language only|sans traduction", t):
        return dict(subtitles="mono")
    m = re.search(_FR_SUB + r"(chinois|anglais)\b", t)
    if m:
        return dict(subtitle_lang="zh" if m.group(1) == "chinois" else "en")
    # plain "加中文字幕" / "English captions": the language the captions are in (the speech may be another one -
    # the export translates then; same language = the transcript as it is)
    m = re.search(r"(中文|汉语|简体|chinese|英文|英语|english)\s*(?:的)?\s*(?:字幕|subtitles?|captions?|subs)\b", t) or \
        re.search(r"(?:字幕|subtitles?|captions?|subs)\s*(?:用|要|in)\s*(中文|汉语|chinese|英文|英语|english)", t)
    if m:
        return dict(subtitle_lang="zh" if re.match(r"中|汉|简|chinese", m.group(1)) else "en")
    return {}


LENGTH_SLACK = (0.85, 1.1)          # "about 45 s": segments of 38-50 s (the final cut, hook and speed included, ±25 %)


def length_bounds(intent):
    """(min_s, max_s) a request's clip length asks for, or None: "about 45 s" -> (38, 50) (``LENGTH_SLACK``), a range
    "30-45 s" -> (30, 45), "under 60 s" -> (None, 60) (the minimum stays the recipe's unless it is longer)."""
    t, lo, hi = intent.get("target_s"), intent.get("min_s"), intent.get("max_s")
    if t and not hi:
        lo, hi = max(10, int(round(t * LENGTH_SLACK[0]))), max(15, int(round(t * LENGTH_SLACK[1])))
        return (min(lo, hi - 5), hi)
    if hi:
        return (lo, hi)
    return None


def _count(text):
    m = re.search(rf"{NUM}\s*(条|个|段|支|篇|期)", text or "")
    if m:
        return _num(m.group(1))
    t = _norm(text)
    for m in re.finditer(rf"(?<![\w.]){WNUM}\s+((?:[\w'’-]+\s+){{0,3}}?)(?:{COUNT_NOUN})\b", t):
        # "3 short vertical clips" is what she wants; "these 3 clips" / "avec ces clips" is what she gave
        if re.search(r"(?:these|those|the|my|our|from|of|ces|mes|nos|les|de|des|du)\s*$", t[:m.start()]) or \
                set(m.group(2).split()) & _NOT_COUNTED:
            continue
        v = _num(m.group(1))
        if v and v <= 300:
            return v
    return None


_NOT_COUNTED = {"these", "those", "the", "my", "our", "from", "of", "with", "and", "ces", "mes", "nos", "les", "avec",
                "de", "des", "du", "et", "s", "sec", "seconds", "second", "min", "minutes", "minute", "secondes"}


FOCUS_RX = [re.compile(r"(?:对于|关于|讲|聊|说)([^，,。；;、]{1,16}?)的(思考|想法|看法|观点|部分|内容|经验|感悟|故事|建议|分析|总结)"),
            re.compile(r"([^，,。；;、把将]{1,12}?)的(思考|想法|看法|观点|感悟|故事|经验|建议|部分|片段|内容)"),
            re.compile(r"(感悟|心得|金句|干货|故事|观点|建议|吐槽|彩蛋)")]
STOP_FOCUS = {"一些", "有些", "其中", "后面", "前面", "中间", "开头", "最后", "结尾", "后半", "前半", "里面", "这段", "那段", "有意思",
              "比较", "这个", "那个", "这些", "那些", "部分", "剪", "出来", "他", "她", "我", "我们", "嘉宾", "单独"}


def focus_of(text):
    """'把后面对于自媒体的思考，以及中间的一些感悟剪出来' -> [{topic: 自媒体的思考, terms: [自媒体], where: 后面},
    {topic: 感悟, terms: [感悟], where: 中间}]."""
    out = []
    for c in re.split(r"[，,；;。]|以及|还有|和(?=中间|后面|前面|开头|最后)", text or ""):
        c = c.strip()
        if not c:
            continue
        where = next((w for w, _ in POSITIONS if w in c), None)
        terms, topic = [], None
        for rx in FOCUS_RX:
            m = rx.search(c)
            if not m:
                continue
            g = [x for x in m.groups() if x]
            head = re.sub(r"^(把|将|对|我|在|从|中间|后面|前面|开头|最后|结尾|的|一些|其中)+", "", g[0])
            head = re.sub(r"(的|里|中)$", "", head)
            if head and head not in STOP_FOCUS:
                terms.append(head)
            if len(g) > 1 and g[1] not in ("部分", "片段", "内容"):
                terms.append(g[1])
            topic = "".join(g) if len(g) > 1 else g[0]
            topic = re.sub(r"^(把|将|对于|关于|后面|前面|中间|开头|最后|一些)+", "", topic)
            break
        if terms:
            out.append(dict(topic=topic, terms=list(dict.fromkeys(terms)), where=where))
    return out


# --------------------------------------------------------------------------- focus ranges from a transcript
GENERIC_TERMS = {
    "感悟": ["感悟", "体会", "觉得", "意识到", "发现", "其实", "我想说", "最大的", "学到", "反思", "成长", "心态", "认知"],
    "思考": ["思考", "我觉得", "我认为", "想法", "其实", "本质", "核心", "逻辑", "判断"],
    "故事": ["当时", "那时候", "有一次", "后来", "记得"],
    "建议": ["建议", "推荐", "一定要", "千万", "不要", "应该"],
    "金句": ["其实", "本质", "所以", "一定"],
    "干货": ["方法", "步骤", "第一", "第二", "技巧", "工具"],
}


def _terms_for(focus):
    out = []
    for t in focus.get("terms") or []:
        out.append((t, 3.0))
        for k, extra in GENERIC_TERMS.items():
            if k in t:
                out += [(e, 1.0) for e in extra]
    return out


def focus_ranges(sentences, duration, focus_list, count=None, min_s=20.0, max_s=150.0, target_s=None):
    """Rule-based: score sentence windows by focus terms (and the position words), return ranges
    [{start, end, title, focus, score, why}] - one or more per focus, at most ``count`` overall."""
    if not sentences or not focus_list:
        return []
    duration = duration or sentences[-1]["te"]
    picks = []
    per = max(1, (count or len(focus_list) * 2) // max(1, len(focus_list))) if count else None
    for f in focus_list:
        span = dict(POSITIONS).get(f.get("where")) if f.get("where") else (0.0, 1.0)
        lo, hi = span[0] * duration, span[1] * duration
        terms = _terms_for(f)
        sc = []
        for k, s in enumerate(sentences):
            if s["te"] < lo or s["t"] > hi:
                sc.append(0.0)
                continue
            v = sum(w * s["text"].count(t) for t, w in terms)
            sc.append(v)
        if not any(sc):
            continue
        # grow windows around the best-scoring sentences
        order = sorted(range(len(sc)), key=lambda k: -sc[k])
        used = set()
        n_here = per or (2 if f.get("where") else 1)
        want = target_s or min(max_s, max(min_s, 60.0))
        for k in order:
            if sc[k] <= 0 or len([p for p in picks if p["focus"] == f["topic"]]) >= n_here:
                break
            if k in used:
                continue
            a = b = k
            while sentences[b]["te"] - sentences[a]["t"] < want:
                left = sc[a - 1] if a > 0 and (a - 1) not in used and sentences[a - 1]["t"] >= lo else -1
                right = sc[b + 1] if b + 1 < len(sentences) and (b + 1) not in used and sentences[b + 1]["te"] <= hi else -1
                if left < 0 and right < 0:
                    break
                if right >= left:
                    b += 1
                else:
                    a -= 1
                if sentences[b]["te"] - sentences[a]["t"] > max_s:
                    break
            if sentences[b]["te"] - sentences[a]["t"] < min(min_s, 0.5 * want):
                continue
            used |= set(range(a, b + 1))
            txt = "".join(sentences[x]["text"] for x in range(a, b + 1))
            picks.append(dict(start=round(sentences[a]["t"], 2), end=round(sentences[b]["te"], 2),
                              title=_title_from(txt, f), focus=f["topic"], score=round(sum(sc[a:b + 1]), 1),
                              why=f"关键词命中：{'、'.join(t for t, w in terms if w >= 3)}"))
    picks.sort(key=lambda p: p["start"])
    if count and len(picks) > count:
        keep = sorted(sorted(picks, key=lambda p: -p["score"])[:count], key=lambda p: p["start"])
        picks = keep
    return picks


def _title_from(text, focus):
    t = re.sub(r"[，。！？,.!?]", " ", text).split()
    first = next((x for x in t if 6 <= len(x) <= 18), (t[0] if t else focus.get("topic") or ""))
    return first[:18]


# --------------------------------------------------------------------------- material helpers
def roles(analysis):
    return {f["id"]: I.material_role(f) for f in analysis["files"]}


def _files(analysis, *rs):
    rmap = roles(analysis)
    return [f for f in analysis["files"] if rmap[f["id"]] in rs]


def _by_kind(analysis, kind):
    return [f for f in analysis["files"] if f["kind"] == kind]


# --------------------------------------------------------------------------- rule planner
def choose_recipes(intent, analysis):
    """-> [(recipe, clause or None)] in request order. Phrases first (per clause), then the materials."""
    rmap = roles(analysis)
    present = set(rmap.values())
    excl = set(intent.get("exclude") or [])
    out = []
    for c in intent["clauses"] or [dict(text=intent["text"], scores=intent["scores"], count=intent.get("count"))]:
        sc = {r: v for r, v in c["scores"].items() if r not in excl}
        from vstudio.content_kind import detect
        kind = detect(c["text"])
        # Purpose plus the actual material, before generic "promo" / "vlog".
        # Explicit launch and AI requests still own their specialised workflows.
        if kind and not (set(sc) & {"launch-kit", "ai-video", "preproduction"}):
            if kind == "sketch":
                picked = "performance-edit" if _by_kind(analysis, "video") else "preproduction"
            elif present & {"talking-head", "finished-edit"}:
                picked = "promo-recut"
            elif present & {"photo", "footage"}:
                picked = "photo-story"
            else:
                picked = "preproduction"  # a script first; never invent footage or a paid generation
            if picked not in excl:
                sc[picked] = max(sc.values(), default=0) + 1
        if not sc:
            continue
        r = _resolve(max(sc, key=sc.get), sc, intent, present, c)
        if r and r not in [x for x, _ in out]:
            out.append((r, c))
    if intent["extract"] and not any(r in ("talkinghead", "longform-to-short", "call-clips", "lesson-clips",
                                           "interview-qa", "learning-commentary") for r, _ in out):
        r = _extract_recipe(present)
        if r and r not in excl:
            out = [x for x in out if x[0] != "talkinghead"]
            out.insert(0, (r, dict(text=intent["text"], scores={}, count=intent.get("count"))))
    if not out:                                     # nothing named: one project per material family
        out = [(r, None) for r in material_recipes(analysis) if r not in excl]
    return out


def _extract_recipe(present):
    if "call" in present:
        return "call-clips"
    if "lecture" in present or "screen-recording" in present:
        return "longform-to-short"
    if present & {"finished-edit", "talking-head"}:
        return "talkinghead"
    return None


def _resolve(r, sc, intent, present, clause):
    """Phrase winner + materials -> the recipe (e.g. 切 + a finished horizontal 口播 -> talkinghead ranges)."""
    text = clause["text"]
    if r == "talkinghead" and intent["extract"]:
        return _extract_recipe(present) or r
    if r == "longform-to-short" and "call" in present and not ("lecture" in present or "screen-recording" in present):
        return "call-clips"
    if r == "explainer" and present & {"footage", "photo"} and not present & {"doc", "slides", "notes", "script"}:
        return "photo-story"        # "a history explainer from these drone shots": narrated over her own footage
    if r == "explainer" and not (present & {"doc", "slides", "notes", "script"}) and "讲解" not in text:
        return r
    if r == "longform-course" and not (present & RECORDING_ROLES) and (present & {"doc", "slides", "notes", "script"}):
        return "explainer"          # "做成课程视频" from lecture notes / a script, no recording: a course explainer
    from vstudio.content_kind import detect
    if r == "photo-story" and "photo" not in present and "footage" in present and detect(text) not in ("product", "company"):
        return "vlog"
    if r == "vlog" and "photo" in present and "footage" not in present:
        return "photo-story"
    return r


RECORDING_ROLES = {"lecture", "screen-recording", "talking-head", "finished-edit", "call", "footage", "podcast-audio",
                   "voice"}


def material_recipes(analysis):
    rmap = roles(analysis)
    present = list(dict.fromkeys(rmap.values()))
    out = []
    has = set(present)
    for role in present:
        r = {"call": "call-clips", "lecture": "longform-to-short", "screen-recording": "longform-to-short",
             "talking-head": "talkinghead", "finished-edit": "polish", "script": "ai-video", "slides": "explainer",
             "doc": "explainer", "notes": "preproduction", "podcast-audio": None, "voice": None,
             "subtitles": None, "telemetry": None, "music": None, "other": None}.get(role)
        if role in ("photo", "footage"):
            r = "photo-story" if "photo" in has and (len(_by_kind(analysis, "image")) >= len(_files(analysis, "footage"))) \
                else "vlog"
        if r and r not in out:
            out.append(r)
    return out


EDU_SOURCE = {"lesson-clips": ("lecture", "screen-recording", "talking-head", "finished-edit", "call"),
              "interview-qa": ("call", "talking-head", "lecture", "screen-recording", "finished-edit")}
FILE_INPUT = {"performance-edit": ("video", ("footage", "talking-head", "finished-edit")),
              "talkinghead": ("video", ("talking-head", "finished-edit")),
              "polish": ("video", ("finished-edit", "talking-head")),
              "cover": ("video", ("finished-edit", "talking-head")),
              "promo-recut": ("talk", ("talking-head", "finished-edit")),
              "longform-course": ("source", ("lecture", "screen-recording", "talking-head"))}


def _screen_and_camera(analysis, used=()):
    """(screen share, camera) of the same session: the longest screen recording + the talking-head video whose
    length is closest to it (within 25 %); None when the materials are not such a pair."""
    vids = [f for f in _by_kind(analysis, "video") if f["id"] not in used]
    screens = [f for f in vids if f.get("screen_share")]
    cams = [f for f in vids if f.get("talking_head") and not f.get("screen_share")]
    if not screens or not cams:
        return None
    src = max(screens, key=lambda f: f.get("duration") or 0)
    d = src.get("duration") or 0
    cam = min(cams, key=lambda f: abs((f.get("duration") or 0) - d))
    if d and not (0.8 <= (cam.get("duration") or 0) / d <= 1.25):
        return None
    return src, cam


def _pick_source(analysis, prefs):
    for r in prefs:
        fs = _files(analysis, r)
        if fs:
            return max(fs, key=lambda f: f.get("duration") or 0)
    return None


def rule_projects(intent, analysis, ctx):
    """-> (projects, questions, risks): draft projects in the plan's project shape (before validation)."""
    projects, questions, risks = [], [], []
    L = ctx.get("ui_lang") or "zh"                      # the language the plan card is read in (en | zh | fr)
    mask_opts = [MSG.cs(f"intake.option.mask.{k}", L) for k in ("all-but-me", "none", "pick")]
    narr_opts = [MSG.cs(f"intake.option.narration.{k}", L) for k in ("voice", "music")]
    rmap = roles(analysis)
    used = set()
    chosen = choose_recipes(intent, analysis)
    for rid, clause in chosen:
        p = dict(recipe=rid, materials=[], inputs={}, items={}, params={}, why="")
        ctext = (clause or {}).get("text") or ""
        from vstudio.content_kind import detect
        kind = detect(ctext or intent["text"])
        cnt = (clause or {}).get("count") or (intent.get("count") if len(chosen) == 1 else None)
        if rid == "learning-commentary":
            files = [f for f in analysis["files"] if f["id"] not in used]
            # Do not guess which speaker is the creator: the agent assigns takes explicitly at review.
            refs = [f for f in files if f.get("kind") == "video"]
            pages = [f for f in files if f.get("kind") == "image"]
            notes = [f for f in files if os.path.splitext(f["path"])[1].lower() in (".md", ".txt")]
            for key, rows in (("references", refs), ("pages", pages), ("notes", notes)):
                if rows:
                    p["inputs"][key] = [f["path"] for f in rows]
            p["materials"] = [f["id"] for f in refs + pages + notes]
            used.update(p["materials"])
            p["items"] = dict(method="single", count=1)
            p["why"] = {"zh": "原片或书页 → 我的理解、真实经历与应用；缺口播先补录",
                        "fr": "Extraits ou pages → votre point de vue et expérience ; ajoutez votre prise"}.get(
                            L, "Source excerpts or pages → your understanding, experience and application; add your take")
        elif rid in EDU_SOURCE:
            src, cam = _pick_source(analysis, EDU_SOURCE[rid]), None
            if rid == "lesson-clips":                  # a screen share + a camera of the same lesson: one project
                src, cam = _screen_and_camera(analysis, used) or (src, None)
            if not src:
                risks.append(MSG.cs("intake.risk.no-source", L, recipe=rid))
                continue
            p["materials"] = [src["id"]]
            p["inputs"] = {"source": [src["path"]]}
            used.add(src["id"])
            if cam:
                p["inputs"]["camera"] = cam["path"]
                p["materials"].append(cam["id"])
                used.add(cam["id"])
                p["params"]["layout"] = "pip"
            if rid == "interview-qa":
                if intent.get("mask") is True:
                    p["params"]["mask"] = "sticker"
                elif intent.get("mask") is None:
                    questions.append(dict(project=len(projects), text=MSG.cs("intake.question.mask-faces", L),
                                          options=mask_opts, default=mask_opts[0]))
            if cnt:
                p["params"]["count"] = cnt
            p["items"] = dict(method="per-file", count=1)
            what = "按知识点切段 + 回顾 + 学习笔记" if rid == "lesson-clips" else "按一问一答切段"
            p["why"] = f"{src['rel']}（{_fmt_dur(src.get('duration'))}，{_role_zh(rmap[src['id']])}）→ {what}" + \
                ("（加摄像头画中画）" if p["inputs"].get("camera") else "")
        elif rid in ("longform-to-short", "call-clips"):
            prefs = ("call",) if rid == "call-clips" else ("lecture", "screen-recording", "talking-head", "finished-edit", "call")
            src = _pick_source(analysis, prefs) or _pick_source(analysis, ("talking-head", "finished-edit", "lecture",
                                                                             "screen-recording", "call"))
            if not src:
                risks.append(MSG.cs("intake.risk.no-source", L, recipe=rid))
                continue
            p["materials"] = [src["id"]]
            p["inputs"] = {"source": src["path"]}
            used.add(src["id"])
            if rid == "longform-to-short":
                p["params"]["layout_mode"] = "split" if src.get("screen_share") else "reframe"
                if src.get("burned_captions"):
                    risks.append(MSG.cs("intake.risk.burned-longform", L, file=src["rel"]))
            if rid == "call-clips":
                if intent.get("mask") is False:
                    p["params"]["no_mask"] = True
                if intent.get("trio"):
                    p["params"]["renderer"] = "render_trio.py"
                if intent.get("mask") is not False:
                    questions.append(dict(project=len(projects), text=MSG.cs("intake.question.mask-faces", L),
                                          options=mask_opts, default=mask_opts[0]))
            p["why"] = f"{src['rel']}（{_fmt_dur(src.get('duration'))}，{_role_zh(rmap[src['id']])}）→ {'选段' if not intent['extract'] else '按你说的内容截取'}"
            p["items"] = dict(method="focus" if intent["extract"] and intent.get("focus") else "planner", count=cnt,
                              focus=_focus_text(intent))
            b = length_bounds(intent)
            if b:
                p["params"]["max_s"] = b[1]
                p["params"]["min_s"] = b[0] if b[0] is not None else min(p["params"].get("min_s", 30),
                                                                          max(10, b[1] // 2))
            if cnt:
                p["params"]["count"] = cnt
        elif rid in FILE_INPUT:
            key, prefs = FILE_INPUT[rid]
            fs = [f for f in analysis["files"] if rmap[f["id"]] in prefs and f["id"] not in used]
            if rid == "performance-edit" or not fs:
                fs = [f for f in _by_kind(analysis, "video") if f["id"] not in used]
            if not fs:
                risks.append(MSG.cs("intake.risk.no-video", L, recipe=rid))
                continue
            if rid == "performance-edit":
                p["params"]["speech"] = any(f.get("speech") is True for f in fs)
            if rid == "longform-course":
                fs = fs[:8]
            used |= {f["id"] for f in fs}
            p["materials"] = [f["id"] for f in fs]
            p["inputs"] = {key: [f["path"] for f in fs]}
            if rid == "talkinghead" and intent["extract"]:
                p["items"] = dict(method="focus", count=cnt, focus=_focus_text(intent))
                src = fs[0]
                p["materials"] = [src["id"]]
                p["inputs"] = {key: [src["path"]]}
                if src.get("burned_captions"):
                    p["params"].update(cleanup_profile="gentle", speed=1.0)   # layout: plan._burned_defaults
                p["why"] = f"从 {src['rel']}（{_fmt_dur(src.get('duration'))}）里截出你说的内容，每段一条"
            else:
                p["items"] = dict(method="per-file", count=len(fs))
                if rid == "performance-edit":
                    p["items"] = dict(method="list", count=len(fs), rows=[dict(id=f["id"],
                        inputs={"video": [f["path"]]}, params=dict(speech=f.get("speech") is True)) for f in fs])
                p["why"] = f"{len(fs)} 条{_role_zh(rmap[fs[0]['id']])}，每条一个视频"
        elif rid in ("explainer", "preproduction", "slides"):
            docs = [f for f in analysis["files"] if rmap[f["id"]] in ("doc", "slides", "notes", "script") and f["id"] not in used]
            if rid == "explainer":
                docs = [f for f in docs if rmap[f["id"]] in ("doc", "slides")] or docs
            if rid == "preproduction":
                docs = [f for f in docs if rmap[f["id"]] in ("notes", "doc")] or docs
            n = (intent.get("episodes") if len(chosen) == 1 else None) or cnt
            rows = []
            if docs:
                used |= {f["id"] for f in docs}
                p["materials"] = [f["id"] for f in docs]
                heads = [(f, h) for f in docs for h in (f.get("headings") or [])]
                if rid == "preproduction" and not cnt:
                    rows = [dict(id=None, inputs=_doc_input(rid, f), params=dict(title=f.get("title") or "")) for f in docs]
                else:
                    n = n or max(1, min(10, len(heads) or len(docs)))
                    src = heads[:n] if len(heads) >= n else heads + [(docs[k % len(docs)], None) for k in range(n - len(heads))]
                    for k, (f, h) in enumerate(src[:n]):
                        topic = f"{h or f.get('title') or os.path.basename(f['path'])}（素材：{os.path.basename(f['path'])}" + \
                                (f"，第 {k + 1} 部分" if not h else "") + "）"
                        ins = {"topic": topic}
                        if rid == "explainer" and str(f.get("path") or "").lower().endswith(".md"):
                            ins["script"] = [f["path"]]      # her notes: the script step drafts the scenes from them
                        rows.append(dict(id=f"{k + 1:02d}", inputs=ins, params=dict(title=(h or f.get("title") or "")[:30])))
            elif ctext:
                rows = [dict(id=f"{k + 1:02d}", inputs={"topic": ctext}, params={}) for k in range(n or 1)]
            p["items"] = dict(method="list", count=len(rows), rows=rows)
            if rid == "explainer":
                p["params"]["mode"] = "short" if (intent.get("orientation") == "vertical" or "短" in ctext or
                                                  set(intent.get("platforms") or []) & {"xiaohongshu", "douyin", "tiktok",
                                                                                        "youtube-shorts"}) else "long"
            p["why"] = (f"用 {len(docs)} 份文档做 {len(rows)} 条" if docs else f"{len(rows)} 条") + \
                {"explainer": "讲解视频", "preproduction": "口播稿", "slides": "幻灯片"}[rid]
        elif rid == "ai-video":
            scripts = [f for f in analysis["files"] if rmap[f["id"]] in ("script", "doc", "notes") and f["id"] not in used]
            n = intent.get("episodes") or cnt or (scripts[0].get("episodes") if scripts else None) or 1
            refs = [f for f in _by_kind(analysis, "image") if f["id"] not in used]
            if refs:
                p["inputs"]["refs"] = [f["path"] for f in refs]
            used |= {f["id"] for f in scripts + refs}
            p["materials"] = [f["id"] for f in scripts + refs]
            base = os.path.basename(scripts[0]["path"]) if scripts else None
            p["items"] = dict(method="episodes", count=n, rows=[
                dict(id=f"ep{k + 1:02d}", inputs={"premise": f"第 {k + 1} 集" + (f"（剧本：{base}）" if base else "")},
                     params=dict(title=f"第{k + 1}集")) for k in range(n)])
            p["why"] = f"{'按剧本 ' + base if base else '按你的设定'}做 {n} 集 AI 短剧，生成前先锁剧本和预算"
            risks.append(MSG.cs("intake.risk.aigc-credits", L))
        elif rid == "launch-kit":
            notes = [f for f in analysis["files"] if rmap[f["id"]] in ("doc", "notes") and f["id"] not in used][:1]
            shots = [f for f in analysis["files"] if f["id"] not in used and f not in notes and
                     (rmap[f["id"]] == "screen-recording" or f.get("kind") == "image")]
            if notes:
                p["inputs"]["notes"] = notes[0]["path"]
            if shots:
                p["inputs"]["shots"] = [f["path"] for f in shots]
            used |= {f["id"] for f in notes + shots}
            p["materials"] = [f["id"] for f in notes + shots]
            p["items"] = dict(method="single", count=1)
            p["why"] = ("用 " + os.path.basename(notes[0]["path"]) + " 起草功能列表，" if notes else "") + \
                "录制产品操作，做演示视频、README 动图、功能短片、配图和文案"
        elif rid in ("photo-story", "vlog"):
            imgs = [f for f in _by_kind(analysis, "image") if f["id"] not in used]
            clips = [f for f in _by_kind(analysis, "video") if f["id"] not in used and rmap[f["id"]] in ("footage", "talking-head")]
            music = [f for f in _by_kind(analysis, "audio") if rmap[f["id"]] == "music"]
            if rid == "vlog" and not clips:
                risks.append(MSG.cs("intake.risk.no-video", L, recipe="vlog"))
                continue
            if rid == "photo-story" and not (imgs or clips):
                risks.append(MSG.cs("intake.risk.no-photos", L, recipe="photo-story"))
                continue
            used |= {f["id"] for f in imgs + clips + music[:1]}
            p["materials"] = [f["id"] for f in imgs + clips + music[:1]]
            if rid == "photo-story":
                if imgs:
                    p["inputs"]["photos"] = [f["path"] for f in imgs]
                if clips:
                    p["inputs"]["clips"] = [f["path"] for f in clips]
                from vstudio import narration as NR
                if (kind in ("product", "company") and intent.get("narration") is not True) or intent.get("narration") is False or (music and intent.get("narration") is not True) or (
                        intent.get("narration") is None and NR.is_mood_piece(intent.get("text"))):
                    p["params"]["mode"] = "music"          # a mood piece: no voice-over by default
            else:
                p["inputs"]["footage"] = [f["path"] for f in clips]
                if imgs:
                    p["inputs"]["photos"] = [f["path"] for f in imgs]
                if intent.get("style"):
                    p["params"]["style"] = intent["style"]
            if music:
                p["inputs"]["music"] = music[0]["path"]
            p["items"] = dict(method="single", count=1)
            p["why"] = f"{len(imgs)} 张照片 + {len(clips)} 段视频" + ("（带配乐）" if music else "") + \
                ("做成一条文艺片" if rid == "photo-story" else "剪成一条 vlog")
            if rid == "photo-story" and p["params"].get("mode") != "music" and not music:
                questions.append(dict(project=len(projects), text=MSG.cs("intake.question.narration", L),
                                      options=narr_opts, default=narr_opts[0]))
        else:
            continue
        projects.append(p)
    return projects, questions, risks


def _doc_input(rid, f):
    ext = os.path.splitext(f["path"])[1].lower()
    if rid == "preproduction" and ext in (".md", ".txt"):
        return {"script": f["path"]}
    return {"topic": f"{f.get('title') or os.path.basename(f['path'])}（素材：{os.path.basename(f['path'])}）"}


def _focus_text(intent):
    fs = intent.get("focus") or []
    if not fs:
        return None
    return "；".join(f"{f.get('where') or ''}{f['topic']}" for f in fs)


def _fmt_dur(s):
    if not s:
        return "?"
    s = int(round(s))
    return f"{s // 3600}小时{s % 3600 // 60}分" if s >= 3600 else f"{s // 60}分{s % 60:02d}秒" if s >= 60 else f"{s}秒"


ROLE_ZH = {"call": "多人通话/播客录屏", "lecture": "长录播/课程", "screen-recording": "录屏", "talking-head": "口播素材",
           "finished-edit": "已剪成片", "footage": "空镜/素材", "podcast-audio": "播客音频", "voice": "人声音频", "music": "音乐",
           "photo": "照片", "script": "剧本", "slides": "幻灯片", "doc": "文档", "notes": "笔记", "subtitles": "字幕",
           "telemetry": "拍摄参数（无人机/相机）", "other": "其他"}


def _role_zh(r):
    return ROLE_ZH.get(r, r)


# --------------------------------------------------------------------------- follow-up edits (no model)
def revise_rules(plan, instruction):
    """Apply a follow-up instruction to a plan's projects with rules. -> (new projects, notes [what changed])."""
    projects = copy.deepcopy(plan["projects"])
    it = parse_prompt(instruction)
    notes = []
    t = _norm(instruction)
    excl = set(it.get("exclude") or [])
    if excl:
        keep = [p for p in projects if p["recipe"] not in excl]
        if len(keep) != len(projects):
            notes.append(f"去掉了 {len(projects) - len(keep)} 个子项目（{'、'.join(sorted(excl))}）")
        projects = keep
    only = re.search(r"只(要|发|做|保留)", t)
    if it["platforms"]:
        for p in projects:
            cur = p.get("params", {}).get("platforms") or []
            base = [x.split(":")[0] for x in cur]
            if only or not cur:
                p.setdefault("params", {})["platforms"] = list(it["platforms"])
            else:
                p.setdefault("params", {})["platforms"] = cur + [x for x in it["platforms"] if x not in base]
        notes.append(("只发 " if only else "平台加上 ") + "、".join(it["platforms"]))
    if it.get("max_s") or it.get("target_s"):
        lo, mx = length_bounds(it)
        for p in projects:
            pr = p.setdefault("params", {})
            if p["recipe"] in ("longform-to-short", "call-clips", "batch"):
                pr["max_s"] = mx
                pr["min_s"] = lo if lo is not None else min(pr.get("min_s") or 30, max(10, int(mx * 0.5)))
            for r in (p.get("items") or {}).get("rows") or []:
                rng = (r.get("params") or {}).get("range")
                if rng and rng[1] - rng[0] > mx:
                    r.setdefault("notes", []).append(f"超过 {mx}s，需要在选段时收紧")
            p.setdefault("items", {})["max_s"] = mx
        notes.append(f"每条控制在 {mx} 秒内")
    if it.get("count") and not excl:
        for p in projects:
            items = p.setdefault("items", {})
            if items.get("method") in ("planner", "focus", "list", "episodes"):
                items["count"] = it["count"]
                if items.get("rows") and len(items["rows"]) > it["count"]:
                    items["rows"] = items["rows"][: it["count"]]
                if p["recipe"] in ("longform-to-short", "call-clips", "batch"):
                    p.setdefault("params", {})["count"] = it["count"]
        notes.append(f"条数改为 {it['count']}")
    for key, param, recipes in (("speed", "speed", None), ("language", "language", None),
                                ("cleanup", "cleanup_profile", None), ("style", "style", ("vlog",))):
        if it.get(key) is not None:
            for p in projects:
                if recipes and p["recipe"] not in recipes:
                    continue
                p.setdefault("params", {})[param] = it[key]
            notes.append(f"{param} = {it[key]}")
    if it.get("subtitles"):
        for p in projects:
            if p["recipe"] in EDU_SOURCE:
                p.setdefault("params", {})["subtitles"] = it["subtitles"]
                if it.get("subtitle_lang"):
                    p["params"]["subtitle_lang"] = it["subtitle_lang"]
        notes.append(f"字幕 = {it['subtitles']}")
    if it.get("mask") is not None:
        for p in projects:
            if p["recipe"] == "call-clips":
                p.setdefault("params", {})["no_mask"] = not it["mask"]
            if p["recipe"] in EDU_SOURCE:
                p.setdefault("params", {})["mask"] = "sticker" if it["mask"] else "off"
        notes.append("遮脸" if it["mask"] else "不遮脸")
    if it.get("hook") is not None:
        for p in projects:
            if p["recipe"] == "talkinghead":
                p.setdefault("params", {})["hook_default"] = 0 if it["hook"] else -1
        notes.append("加 hook" if it["hook"] else "不加 hook")
    if it.get("orientation"):
        for p in projects:
            pr = p.setdefault("params", {})
            if p["recipe"] == "promo-recut":
                pr["orientation"] = it["orientation"]
            if p["recipe"] == "explainer":
                pr["mode"] = "short" if it["orientation"] == "vertical" else "long"
            pr["_orientation"] = it["orientation"]
        notes.append("竖屏" if it["orientation"] == "vertical" else "横屏")
    return projects, notes
