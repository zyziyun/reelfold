"""Cheap suggestions during playback. Never open media or call a model here."""
import re

from .common import need

_NUM = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千]+)"
_CLOCK = rf"(?:\d+[:：]\d{{1,2}}(?:\.\d+)?|{_NUM}\s*分(?:钟)?(?:\s*{_NUM}\s*秒?)?|{_NUM}\s*(?:秒|s(?:econds?|econdes?)?\b)?)"
_RANGE = re.compile(rf"(?<![\d:.：分])({_CLOCK})\s*(?:到|至|–|-|to|à)\s*第?\s*({_CLOCK})(?![\d.:：分倍])", re.I)
SCENE = re.compile(r"场景|镜头|这一幕|这段|这块|那块|\bscene\b|\bshot\b|scène", re.I)


def seconds(value):
    if value[0].isdigit():
        return float(value)
    units = {"十": 10, "百": 100, "千": 1000}
    total, digit = 0, None
    for char in value.replace("两", "二").replace("〇", "零"):
        if char in units:
            total += (digit or 1) * units[char]
            digit = None
        else:
            digit = "零一二三四五六七八九".index(char)
    return total + (digit or 0)


def clock(value):
    value = re.sub(r"\s|秒|钟|s(?:econds?|econdes?)?", "", value.strip(), flags=re.I)
    parts = re.split("[分:：]", value)
    if len(parts) == 1:
        return seconds(value)
    rest = seconds(parts[1]) if parts[1] else 0
    need(rest < 60, "Check seconds in the timestamp")
    return seconds(parts[0]) * 60 + rest


WHOLE = re.compile(r"全片|全程|整片|整条|整部|整段(?:视频|素材|片子)?|整个(?:视频|片子|素材|短片)|全部视频|"
                   r"从头到尾|全局|整体|\b(?:whole|entire) (?:video|clip|shot|film)|throughout|tout le (?:clip|plan)|toute la vidéo", re.I)


def bounds(note, duration=None):
    text = note["text"]
    pairs = _RANGE.findall(text)
    need(len(pairs) <= 1, "Use a separate note for each range")
    if pairs:
        a, b = pairs[0]
        start, end = clock(a), clock(b)
        if re.search("[分:：]", a) and not re.search("[分:：]", b) and end < 60:
            end += int(start // 60) * 60
        return start, end
    if re.search(r"(?:开头|开始|起点|片头|从头)\s*(?:到|至)\s*(?:现在|这里|此处|这儿)|from (?:the )?start to (?:here|now)", text, re.I):
        return 0, note["at"]
    tail = re.search(rf"({_CLOCK})\s*(?:到|至|to)\s*(?:结尾|结束|片尾|the end)", text, re.I)
    if tail and duration:
        return clock(tail[1]), duration
    head = re.search(rf"(?:开头|开始|片头|从头)\s*(?:到|至)\s*第?({_CLOCK})", text)
    if head:
        return 0, clock(head[1])
    if duration and (note.get("scope") == "clip" or (not note.get("scope") and WHOLE.search(text))):
        return 0, duration
    if note.get("scene"):
        return tuple(note["scene"])
    return None


def amount(text, default):
    m = re.search(rf"({_NUM})\s*(?:秒|s\b)", text, re.I)
    return seconds(m[1]) if m else default


def anchor(note, edit, duration=None):
    text = note["text"]
    span = bounds(note, duration)
    if note.get("scope") == "clip":
        need(span == (0, duration) and edit.get("op") not in ("cut", "freeze", "insert", "photo"),
             "Choose a time for this edit")
    if span:
        edit["start"], edit["end"] = span
    if edit.get("op") == "extend":
        delta = re.search(rf"(?:拉长|延长|增加|加长|extend by)\s*({_NUM})\s*(?:秒|s)", text, re.I)
        if delta:
            edit["value"] = seconds(delta[1])
    if edit.get("op") == "speed":
        rate = re.search(rf"({_NUM})\s*[倍x×]", text, re.I)
        if rate:
            edit["value"] = seconds(rate[1])


# Do not flatten a compositing or privacy request into a destructive cut,
# a speed change or a generic zoom. Keep its original wording for review.
COMPOSITE = re.compile(
    r"抠|剪贴|剪切板|邮箱|邮件|隐私|打码|马赛克|代码|磨皮|美颜|表情|蒙版|遮罩|对比|下一[条段个]|"
    r"画中画|贴纸|换脸|分身|人像|二维码|截图|"
    r"cut ?out (?:the |a )?(?:person|subject|face)|clipboard|e-?mail|redact|mask|sticker|portrait|skin|"
    r"next clip|side.by.side|picture.in.picture|split.screen|\bcode\b", re.I)
IDEA = re.compile(r"推荐|建议|想(?:一想|一下)|适合|合适|suggest|recommend", re.I)


STRIPS = re.compile(r"三屏|3屏|triptych", re.I)
WARM = re.compile(r"暖色|暖调|warm tone", re.I)
CORNER = {"nw": "左上|top.left", "ne": "右上|top.right", "sw": "左下|bottom.left", "se": "右下|bottom.right"}


def matching_accent(note, source):
    """Reuse only an active suggestion at this playhead, from this version."""
    if (note.get("scope") == "clip" or not IDEA.search(note["text"])
            or COMPOSITE.search(note["text"]) or not needs_design(note["text"])
            or re.search(r"别|不|删|剪|去掉|裁|放大|三屏|zoom|cut|do not|don't", note["text"], re.I)):
        return None
    for hint in (source.get("scan") or {}).get("hints", []):
        edit = hint["edit"]
        if hint["reason"] in ("pattern", "focus") and edit["start"] <= note["at"] < edit["end"]:
            return edit
    return None


def needs_design(text):
    if ("滤镜" in text and not WARM.search(text)) or (STRIPS.search(text) and WARM.search(text)):
        return True
    if (STRIPS.search(text) or WARM.search(text)) and re.search(
            r"放大|裁|剪|去掉|加速|叠|定格|缩小|变速|同时|然后|或者|降噪|不同|分别|zoom|crop|cut|speed|freeze", text, re.I):
        return True
    if re.search(r"放大|推进|zoom", text, re.I):
        anchors = sum(bool(re.search(p, text, re.I)) for p in CORNER.values())
        if anchors > 1 or (not anchors and re.search("角落|角度|从角|corner", text, re.I)):
            return True
        if re.search(r"(?:放大|zoom).*?(?:倍|[0-9][x×])", text, re.I):
            return True
    return COMPOSITE.search(text) or (IDEA.search(text) and re.search(
        r"动画|特效|运镜|效果|放大|三屏|zoom|effect|motion|animation", text, re.I))


def suggest(note, duration):
    text, at = note["text"], note["at"]
    def has(pattern):
        return re.search(pattern, text, re.I)
    if needs_design(text) or has(r"不要|不用|别删|不删|取消|保留|不想|don't|do not|\bkeep\b"):
        return None
    span = bounds(note, duration)
    if has("图片|照片|相片|photo|image|插入|插一段|insert"):
        return None
    if STRIPS.search(text) or WARM.search(text):
        action = dict(op="triptych" if STRIPS.search(text) else "warm")
    elif has("定格|停一下|停留|暂停|freeze|hold here") or (
            not span and has("延长|拉长") and has("放大|缩小|zoom")):
        need(note.get("scope") != "clip", "Choose a frame to freeze")
        return dict(op="freeze", start=at, value=amount(re.split("延长|定格|暂停|停留|freeze", text)[-1], 3),
                    motion="pulse" if has("放大|缩小|zoom") else "still")
    elif has("降噪|杂音|噪音|噪声|denoise|noise reduction"):
        action = dict(op="denoise", value=12)
        span = span or ((0, duration) if note.get("scope") != "point" and not SCENE.search(text) else None)
    elif has("去闪|频闪|闪烁|闪闪|deflicker|flicker") and (has("尝试|消除|去闪|变没|去掉闪|deflicker|remove flicker") or not has("剪掉|裁掉|删")):
        action = dict(op="deflicker")
    elif has("crop|裁边|裁切|裁掉|裁剪") and has("左|右|上边|下边|手|crop|裁边"):
        size = re.search(r"(\d+(?:\.\d+)?)\s*[%％]", text)
        spoken = re.search(rf"百分之\s*({_NUM})", text)
        side = next((key for key, pattern in [("left", "左|left"), ("right", "右|right"),
                    ("top", "上边|顶部|top"), ("bottom", "下边|底部|bottom")] if has(pattern)), None)
        action = dict(op="crop", side=side or "right", value=float(size[1]) if size else seconds(spoken[1]) if spoken else 15)
    elif has("剪掉|删|干掉|去掉|裁掉|剪去|cut out|remove|trim .*here"):
        action = dict(op="cut")
    elif has("快一|慢一|加速|变速|放慢|倍速|变快|变慢|速度调|faster|slower|speed"):
        action = dict(op="speed", value=.75 if has("慢|slower") else 1.25)
    elif has("延长|拉长|加长|extend"):
        action = dict(op="extend", value=3)
    elif has("3d|透视|推进|旋转|视差|放大|zoom|parallax|rotate"):
        motion = next((key for key, pattern in [("rotate", "旋转|rotate"), ("parallax", "视差|parallax"),
                       ("pulse", "缩小"), ("push", "放大|推进|zoom")] if has(pattern)), "tilt")
        if motion == "push":
            motion = next((key for key, pattern in CORNER.items() if has(pattern)), motion)
        action = dict(op="tilt", motion=motion, value=12)
    else:
        return None
    action["start"], action["end"] = span or (max(0, min(at, duration - .1)), min(duration, at + 3))
    anchor(note, action, duration)
    return action


def unambiguous(note, duration):
    """Only direct requests can skip the review of inferred parameters."""
    action = suggest(note, duration)
    if not action:
        return None
    text = note["text"]
    op = action["op"]
    if re.search("如果|不行|或者|然后|顺便|同时|并且", text) and op not in ("freeze", "deflicker"):
        return None
    if op == "extend" and not re.search(rf"(?:延长|拉长|加长|extend by)\s*{_NUM}\s*(?:秒|s)", text, re.I):
        return None
    if op == "freeze" or (op == "denoise" and not SCENE.search(text)):
        return action
    if not bounds(note, duration):
        return None
    if op == "crop" and not (re.search("左|右|上边|下边|left|right|top|bottom", text, re.I) and re.search("[%％]|百分之", text)):
        return None
    if op == "speed" and not re.search(r"倍|[×x]|快一点|慢一点|faster|slower", text, re.I):
        return None
    return action
