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


ATTACHMENT = re.compile(
    r"图片|(?<!像)照片|相片|相册|叠图|插入|穿插|[插加]一小?段|加一个.*片段|\binsert\b|photo|picture|image|insérer", re.I)
CORNER_PUSH = re.compile(r"(?:往|向|朝)(?:左|右)[上下](?:角)?(?:慢慢|逐渐|缓缓)?靠近")
STRIPS = re.compile(r"三屏|3屏|三个一样的格子|triptych", re.I)
CORNER = {"nw": "左上|top.left", "ne": "右上|top.right", "sw": "左下|bottom.left", "se": "右下|bottom.right"}


LOOK_PATTERNS = {
    "warm": r"暖色|暖调|warm tone|warm filter|tons chauds",
    "cool": r"冷色|冷调|cool tone|cool filter|tons froids",
    "mono": r"黑白|去掉色彩|去色|monochrome|black and white|noir et blanc",
}
LIGHTS = re.compile(r"过曝|过暴|亮得刺眼|太亮|白得刺眼|高光|亮部|overexpos|highlights|hautes lumières", re.I)
LEVEL = re.compile(r"水平线|扶正|转正|摆正|纠偏|拉直|变正|保持直立|校正倾斜|straighten|level (?:the )?horizon|redresser", re.I)
TURN = re.compile(r"(?:转|旋转)(?:一|1)圈|360\s*[°度]|\bspin\b|full turn", re.I)
ANGLE = re.compile(rf"([+-]?{_NUM})\s*(?:度|°|degrees?)", re.I)
NEGATE = re.compile(r"不要|不用|别|不删|取消|保留|不想|don't|do not|\bkeep\b", re.I)


def looks(text):
    return [k for k, pattern in LOOK_PATTERNS.items() if re.search(pattern, text, re.I)]


def rotation(text, measured=None):
    spin = TURN.search(text)
    degree = ANGLE.search(TURN.sub("", text))
    if degree:
        raw = degree[1]
        measured = seconds(raw.lstrip("+-")) * (-1 if raw.startswith("-") or re.search(
            r"逆时针|向左|counter.?clockwise|anticlockwise", text, re.I) else 1)
    if measured is None and (not spin or LEVEL.search(text)):
        return None
    if spin:
        motion = "spinBack" if re.search(r"逆时针|向左|counter.?clockwise|anticlockwise", text, re.I) else "spin"
    elif re.search("放大|缩小|zoom", text, re.I):
        motion = "levelPulse"
    elif re.search("慢慢|渐|逐|缓|变正|ease|gradual", text, re.I):
        motion = "settle"
    else:
        motion = "straight"
    return dict(op="level", motion=motion, value=measured or 0)


def matching_accent(note, source):
    """Reuse only an active suggestion on this version, honoring explicit time bounds."""
    text = note["text"]
    if ATTACHMENT.search(text) or NEGATE.search(text) or COMPOSITE.search(text) or re.search(r"转[两二三四五六七八九十]+圈", text):
        return None
    if LEVEL.search(text) and not mixed(text) and not ANGLE.search(TURN.sub("", text)):
        for hint in (source.get("scan") or {}).get("hints", []):
            edit = hint["edit"]
            if hint["reason"] == "horizon" and edit["start"] <= note["at"] <= edit["end"]:
                span = bounds(note, source["duration"])
                start, end = span or (note["at"], min(source["duration"], note["at"]+3))
                if edit["start"] <= start < end <= edit["end"]:
                    return dict(rotation(text, edit["value"]), start=start, end=end)
        return None
    if (note.get("scope") == "clip" or not IDEA.search(text) or not needs_design(text)
            or re.search(r"不|删|剪|去掉|裁|放大|三屏|zoom|cut|滤镜|高光|过曝|旋转|转圈", text, re.I)):
        return None
    for hint in (source.get("scan") or {}).get("hints", []):
        edit = hint["edit"]
        if hint["reason"] in ("pattern", "focus") and edit["start"] <= note["at"] < edit["end"]:
            return edit
    return None


def mixed(text):
    rotate = bool(LEVEL.search(text) or ANGLE.search(text) or TURN.search(text))
    styles = len(looks(text)) + bool(STRIPS.search(text)) + bool(LIGHTS.search(text))
    if styles + rotate > 1:
        return True
    if styles and (CORNER_PUSH.search(text) or re.search(r"放大|推进|缩小|zoom|旋转|转圈|3D|视差|rotate", text, re.I)):
        return True
    return (styles or rotate) and re.search(
        r"裁|剪|去掉(?!色彩)|删|加速|叠|定格|变速|或者|降噪|不同|分别|滤镜.*滤镜|crop|cut|speed|freeze|denoise|去闪|延长|拉长", text, re.I)


SPLIT = re.compile(r"(?:音画|声画|音频(?:和|跟|与)视频|视频(?:和|跟|与)音频)(?:进行|做)?分离|"
                   r"(?:分离|提取)(?:出)?(?:视频的?)?(?:音轨|音频|原声)|"
                   r"\b(?:split|detach|extract|separate) (?:the )?audio\b|séparer (?:le son|l['’]audio)", re.I)


def needs_design(text):
    if SPLIT.search(text) and re.search(
            r"加速|倍|变速|裁|剪掉|删|降噪|同时|然后|速度|变快|慢放|定格|去闪|滤镜|不分离|"
            r"speed|cut|denoise| and |\bnot\b|\d[x×]|ne pas", text, re.I):
        return True
    if NEGATE.search(text) or mixed(text) or (LEVEL.search(text) and not ANGLE.search(TURN.sub("", text))):
        return True
    if LIGHTS.search(text) and re.search("调高|提高|增强|提亮|增加|加亮|boost|increase", text, re.I):
        return True
    if re.search(r"转[两二三四五六七八九十\d]+圈", text) and not TURN.search(text):
        return True
    if CORNER_PUSH.search(text) or re.search(r"放大|推进|zoom", text, re.I):
        anchors = sum(bool(re.search(p, text, re.I)) for p in CORNER.values())
        if anchors > 1 or (not anchors and re.search("角落|角度|从角|corner", text, re.I)):
            return True
        if re.search(r"(?:放大|zoom).*?(?:倍|[0-9][x×])", text, re.I):
            return True
    return COMPOSITE.search(text) or (IDEA.search(text) and re.search(
        r"动画|特效|运镜|效果|放大|三屏|zoom|effect|motion|animation", text, re.I))


def frame_repair(note, source):
    if not source or source.get("kind") == "photo" or note.get("scope") == "clip":
        return None
    text = note["text"].strip()
    if not re.search(r"(?:这|当前)(?:一|1)?[帧针]|(?:this|current) frame|cette image", text, re.I):
        return None
    if NEGATE.search(text) or re.search(r"不需要|不必|不要|不想|不去|不用|别|禁止|删|剪掉|到第|从第|not |ne pas", text, re.I):
        return None
    ops = []
    for pattern, edit in [
        (r"提亮|加亮|调亮|太暗|偏暗|brighten|too dark|éclaircir", dict(op="brightness", value=15)),
        (r"调暗|压暗|太亮|偏亮|darken|too bright|assombrir", dict(op="brightness", value=-15)),
        (r"降噪|噪点|颗粒|denoise|grain", dict(op="smooth")),
    ]:
        if re.search(pattern, text, re.I):
            ops.append(edit)
    if re.search("手|遮挡|hand|crop|裁边|裁掉", text, re.I):
        sides = [side for side, pattern in [("left", "左|left"), ("right", "右|right"),
                 ("top", "上边|顶部|top"), ("bottom", "下边|底部|bottom")] if re.search(pattern, text, re.I)]
        if len(sides) == 1:
            ops.append(dict(op="crop", side=sides[0], value=15))
    if len(ops) == 1 and not re.search("音频|声音|音轨|audio|同时|然后|或者|[％%]", text, re.I):
        span = frame_span(note, source)
        if span:
            return {**span, **ops[0]}


def frame_cut(note, source):
    """Match only a direct request for the frame at this note's playhead."""
    if not source or source.get("kind") == "photo" or note.get("scope") == "clip":
        return None
    if not re.fullmatch(
            r"(?:(?:请)?(?:把)?(?:删除|删掉|剪掉|去掉|截掉)(?:当前|这)(?:一|1)?帧|"
            r"(?:请)?(?:把)?(?:当前|这)(?:一|1)?帧(?:给我|给它|给)?(?:删掉|删除|剪掉|去掉|截掉)|"
            r"(?:delete|remove|cut) (?:this|the current) frame|supprimer cette image)[。.!！]?",
            note["text"].strip(), re.I):
        return None
    span = frame_span(note, source)
    return dict(op="cut", **span) if span else None


def frame_span(note, source):
    fps = min(120, source.get("fps") or 30)
    total = max(1, round(source["duration"] * fps))
    if total < 2:
        return None
    index = min(total - 1, int(note["at"] * fps + .0001))
    end = source["duration"] if index == total - 1 else (index + 1) / fps
    return dict(start=index / fps, end=end)


def suggest(note, duration):
    text, at = note["text"], note["at"]
    def has(pattern):
        return re.search(pattern, text, re.I)
    if needs_design(text):
        return None
    span = bounds(note, duration)
    if ATTACHMENT.search(text):
        return None
    if SPLIT.search(text):
        need((not span or span == (0, duration)) and not SCENE.search(text) and note.get("scope") != "point",
             "Separate audio for the entire clip")
        return dict(op="separate", start=0, end=duration)
    if TURN.search(text) or ANGLE.search(text) or LEVEL.search(text):
        action = rotation(text)
        if not action:
            return None
    elif has("画面降噪|画面噪点|视频画质降噪|去噪点|reduce grain|picture noise"):
        action = dict(op="smooth")
    elif has("太暗|有点暗|偏暗|加亮|调亮|提亮|调暗|压暗|brighten|darken|éclaircir|assombrir"):
        action = dict(op="brightness", value=-15 if has("调暗|压暗|darken|assombrir") else 15)
    elif LIGHTS.search(text):
        size = has(r"(\d+(?:\.\d+)?)\s*[%％]") or has(rf"百分之\s*({_NUM})")
        action = dict(op="highlights", value=seconds(size[1]) if size else 30)
    elif STRIPS.search(text) or looks(text):
        action = dict(op="triptych" if STRIPS.search(text) else looks(text)[0])
    elif has("定格|停一下|停留|暂停|freeze|hold here") or (
            not span and has("延长|拉长") and has("放大|缩小|zoom")):
        need(note.get("scope") != "clip", "Choose a frame to freeze")
        return dict(op="freeze", start=at, value=amount(re.split("延长|定格|暂停|停留|freeze", text)[-1], 3),
                    motion="pulse" if has("放大|缩小|zoom") else "push" if has("拉近|推近") else "still")
    elif has(r"帧融合|混帧|融合(?:相邻|视频)?帧|(?:视频)?帧合并|合并(?:相邻|视频)帧|blend (?:adjacent )?frames|fusionner les images"):
        if has("加速|降噪|剪掉|删|变速|speed|cut|denoise"):
            return None
        action = dict(op="blend")
    elif has("降噪|杂音|噪音|噪声|denoise|noise reduction"):
        action = dict(op="denoise", value=12)
        span = span or ((0, duration) if note.get("scope") != "point" and not SCENE.search(text) else None)
    elif has("去闪|频闪|闪烁|闪闪|deflicker|flicker") and (has("尝试|消除|去闪|变没|去掉闪|deflicker|remove flicker") or not has("剪掉|裁掉|删")):
        action = dict(op="deflicker")
    elif has("crop|裁边|裁切|裁掉|裁剪|有手|手挡|手入镜|hand") and has("左|右|上边|下边|手|crop|裁边"):
        size = re.search(r"(\d+(?:\.\d+)?)\s*[%％]", text)
        spoken = re.search(rf"百分之\s*({_NUM})", text)
        side = next((key for key, pattern in [("left", "左|left"), ("right", "右|right"),
                    ("top", "上边|顶部|top"), ("bottom", "下边|底部|bottom")] if has(pattern)), None)
        if not side and has(r"(?:这|当前)(?:一|1)?[帧针]|(?:this|current) frame|cette image"):
            return None
        action = dict(op="crop", side=side or "right", value=float(size[1]) if size else seconds(spoken[1]) if spoken else 15)
    elif has("剪掉|删|干掉|去掉|裁掉|剪去|cut out|remove|trim .*here|这段不太合适|这段不合适|这个片段不合适|这个片段不太合适"):
        action = dict(op="cut")
    elif has("快一|慢一|加速|变速|放慢|倍速|变快|变慢|速度调|faster|slower|speed") or (
            span == (0, duration) and re.fullmatch(
                rf"\s*(?:调到|调成|改为|改成|用|at|to|à)?\s*{_NUM}\s*[倍x×]\s*[。！.!]?", WHOLE.sub("", text), re.I)):
        action = dict(op="speed", value=.75 if has("慢|slower") else 1.25)
    elif has("延长|拉长|加长|extend"):
        action = dict(op="extend", value=3)
    elif CORNER_PUSH.search(text):
        action = dict(op="tilt", motion=next(key for key, pattern in CORNER.items() if has(pattern)), value=12)
    elif has("3d|透视|推进|推近|旋转|视差|放大|zoom|parallax|rotate"):
        motion = next((key for key, pattern in [("rotate", "旋转|rotate"), ("parallax", "视差|parallax"),
                       ("pulse", "缩小"), ("push", "放大|推进|推近|zoom")] if has(pattern)), "tilt")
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
    if op in ("smooth", "brightness", "level", "highlights", "cool", "mono") or IDEA.search(text) or CORNER_PUSH.search(text):
        return None
    if op == "extend" and not re.search(rf"(?:延长|拉长|加长|extend by)\s*{_NUM}\s*(?:秒|s)", text, re.I):
        return None
    if op in ("freeze", "separate") or (op == "denoise" and not SCENE.search(text)):
        return action
    if not bounds(note, duration):
        return None
    if op == "crop" and not (re.search("左|右|上边|下边|left|right|top|bottom", text, re.I) and re.search("[%％]|百分之", text)):
        return None
    if op == "speed" and not re.search(r"倍|[×x]|快一点|慢一点|faster|slower", text, re.I):
        return None
    return action


def cut_ranges(text, duration):
    """Split only explicit lists of cuts. Never extract destructive clauses from mixed prose."""
    text = re.sub(r"分(?:钟)?半", "分30秒", text)
    pairs = _RANGE.findall(text)
    if len(pairs) < 2 or not re.search(r"删|剪掉|去掉|\b(?:delete|remove|cut|supprimer)\b", text, re.I):
        return []
    rest = _RANGE.sub("", text)
    if re.sub(r"删除|删掉|删|剪掉|去掉|把|再|和|第|从|然后|以及|还有|给我|\b(?:delete|remove|cut|supprimer|and|et|from)\b|[\s,，、。.;；:：]", "", rest, flags=re.I):
        return []
    spans = []
    for left, right in pairs:
        a, b = sorted((clock(left), clock(right)))
        need(0 <= a < b <= duration, "Check the cut ranges")
        spans.append((a, b))
    return spans
