"""Cheap suggestions during playback. Never open media or call a model here."""
import re

from .common import need

_NUM = r"(?:\d+(?:[.,]\d+)?|[零〇一二两三四五六七八九十百千]+)"
_SECOND = r"(?:秒钟?|(?:seconds?|secondes?|segundos?|s)\b)"
_CLOCK = rf"(?:\d+[:：]\d{{1,2}}(?:\.\d+)?|{_NUM}\s*分(?:钟)?(?:\s*{_NUM}\s*秒?)?|{_NUM}\s*{_SECOND}?)"
_RANGE = re.compile(rf"(?<![\d:.,：分])({_CLOCK})\s*(?:到|至|–|-|to|à|\ba\b|hasta)\s*第?\s*({_CLOCK})(?![\d.:：分倍x×]|,\d|\s*[x×倍])", re.I)
SCENE = re.compile(r"场景|镜头|这一幕|这段|这块|那块|\bscene\b|\bshot\b|scène|\bescena\b", re.I)


def seconds(value):
    if value[0].isdigit():
        return float(value.replace(",", "."))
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
    value = re.sub(rf"{_SECOND}|\s|钟", "", value.strip(), flags=re.I)
    parts = re.split("[分:：]", value)
    if len(parts) == 1:
        return seconds(value)
    rest = seconds(parts[1]) if parts[1] else 0
    need(rest < 60, "Check seconds in the timestamp")
    return seconds(parts[0]) * 60 + rest


WHOLE = re.compile(r"全片|全程|整片|整条|整部|整段(?:视频|素材|片子)?|整个(?:视频|片子|素材|短片)|全部视频|"
                   r"从头到尾|全局|整体|\b(?:whole|entire) (?:video|clip|shot|film)|throughout|tout le (?:clip|plan)|toute la vidéo|todo el (?:vídeo|video|clip)", re.I)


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
    if re.search(r"(?:开头|开始|起点|片头|从头)\s*(?:到|至)\s*(?:现在|这里|此处|这儿)|from (?:the )?start to (?:here|now)|"
                 r"du début jusqu['’]ici|desde el (?:inicio|principio) hasta aqu[ií]", text, re.I):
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
    text = re.sub(rf"(?:\bat|\bà|\ba los)\s+{_NUM}\s*{_SECOND}", "", text, flags=re.I)
    m = re.search(rf"({_NUM})\s*{_SECOND}", text, re.I)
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
        delta = re.search(rf"(?:拉长|延长|增加|加长|extend by|prolonger de|alargar)\s*({_NUM})\s*{_SECOND}", text, re.I)
        if delta:
            edit["value"] = seconds(delta[1])
    if edit.get("op") == "speed":
        rate = re.search(rf"({_NUM})\s*[倍x×]", text, re.I)
        if rate:
            edit["value"] = seconds(rate[1])


def suggest(note, duration):
    text, at = note["text"], note["at"]
    def has(pattern):
        return re.search(pattern, text, re.I)
    if has(r"不要|不用|别删|不删|取消|保留|不想|don't|do not|\bkeep\b|\b(?:ne|pas|no|sin|conserver|garder|mantener|conservar)\b|\bn['’]"):
        return None
    span = bounds(note, duration)
    if has("图片|照片|相片|photo|image|foto|imagen|insérer|insertar|插入|插一段|insert"):
        return None
    if has("定格|停一下|停留|暂停|freeze|hold here|figer|congelar") or (
            not span and has("延长|拉长") and has("放大|缩小|zoom")):
        need(note.get("scope") != "clip", "Choose a frame to freeze")
        return dict(op="freeze", start=at, value=amount(re.split("延长|定格|暂停|停留|freeze|hold here|figer|congelar", text, flags=re.I)[-1], 3),
                    motion="pulse" if has("放大|缩小|zoom") else "still")
    if has("降噪|杂音|噪音|噪声|denoise|noise reduction|réduire le bruit|débruiter|(?:reducir|eliminar) el ruido"):
        action = dict(op="denoise", value=12)
        span = span or ((0, duration) if note.get("scope") != "point" and not SCENE.search(text) else None)
    elif has("去闪|频闪|闪烁|闪闪|deflicker|flicker|scintillement|parpadeo") and (has("尝试|消除|去闪|变没|去掉闪|deflicker|remove flicker") or not has("剪掉|裁掉|删")):
        action = dict(op="deflicker")
    elif has("crop|recadrer|recortar|裁边|裁切|裁掉|裁剪") and has("左|右|上边|下边|手|crop|裁边|gauche|droite|izquierda|derecha|arriba|abajo|en haut|en bas"):
        size = re.search(r"(\d+(?:[.,]\d+)?)\s*[%％]", text)
        spoken = re.search(rf"百分之\s*({_NUM})", text)
        side = next((key for key, pattern in [("left", "左|left|gauche|izquierda"), ("right", "右|right|droite|derecha"),
                    ("top", "上边|顶部|top|en haut|arriba"), ("bottom", "下边|底部|bottom|en bas|abajo")] if has(pattern)), None)
        action = dict(op="crop", side=side or "right", value=seconds(size[1]) if size else seconds(spoken[1]) if spoken else 15)
    elif has("剪掉|删|干掉|去掉|裁掉|剪去|cut out|remove|trim .*here") or has(
            r"\b(?:couper|supprimer|eliminar|quitar)\s+(?:(?:le (?:plan|passage)|el (?:clip|fragmento))\s+)?"
            r"(?:du début|desde el (?:principio|inicio)|(?:de\s+)?\d)"):
        action = dict(op="cut")
    elif has("快一|慢一|加速|变速|放慢|倍速|变快|变慢|速度调|faster|slower|speed|accélérer|ralentir|acelerar|ralentizar"):
        action = dict(op="speed", value=.75 if has("慢|slower|ralentir|ralentizar") else 1.25)
    elif has("延长|拉长|加长|extend|prolonger|alargar"):
        action = dict(op="extend", value=3)
    elif has("3d|透视|推进|旋转|视差|放大|zoom|parallax|rotate"):
        motion = next((key for key, pattern in [("rotate", "旋转|rotate"), ("parallax", "视差|parallax"),
                       ("pulse", "缩小"), ("push", "放大|推进|zoom")] if has(pattern)), "tilt")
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
    # Conditional instructions are suggestions only, never automatic destructive cuts.
    if re.search(r"\b(?:si|sinon|if|otherwise|ou|o|or|puis|luego)\b", text, re.I):
        return None
    if re.search("如果|不行|或者|然后|顺便|同时|并且", text) and op not in ("freeze", "deflicker"):
        return None
    if op == "extend" and not re.search(rf"(?:延长|拉长|加长|extend by|prolonger de|alargar)\s*{_NUM}\s*{_SECOND}", text, re.I):
        return None
    if op == "freeze" or (op == "denoise" and not SCENE.search(text)):
        return action
    if not bounds(note, duration):
        return None
    if op == "crop" and not (re.search("左|右|上边|下边|left|right|top|bottom|gauche|droite|izquierda|derecha|en haut|en bas|arriba|abajo", text, re.I) and re.search("[%％]|百分之", text)):
        return None
    if op == "speed" and not re.search(r"倍|[×x]|快一点|慢一点|faster|slower", text, re.I):
        return None
    return action
