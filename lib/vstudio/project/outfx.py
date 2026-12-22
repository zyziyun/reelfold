"""Effects a finished output can get in a second-pass edit (``python -m vstudio.project output ...``).

Every entry is a row of the effects registry (``vstudio.effects.REGISTRY``; the id IS the registry id, so the
catalogue can never name an effect the registry does not have) plus what the output editor needs: a zh / en
label, the stage that renders it, a params schema (JSON-Schema subset: type, default, minimum, maximum, enum,
x-zh, required) and, for the frame pass, a layer class that draws one instance on a BGR frame.

    from vstudio.project import outfx as FX
    FX.catalogue()                              # -> [{id, labels, kind, stage, params, default_dur, ...}]
    FX.resolve("stamp")                         # alias -> "stacking-stamps" (None when unknown)
    clean, warns = FX.validate("pop-words", {"text": "重点", "size": 3})   # coerced + clamped
    layer = FX.make_layer(inst, W, H, safe)     # frame-pass layer; layer.draw(img_bgr, t_local, dur)
    FX.thumbnail("quote-card", out_png)         # a sample frame with the effect drawn on it

Stages (what re-renders when an instance changes; see outrender):
  frame     PIL / numpy layer drawn per frame (overlays, cards, punch-in, progress bar, red box)
  audio     mixed into the audio stem (SFX, music bed)
  timeline  ffmpeg on the cut timeline (transitions at cut joins, grade, end fade)

Positions are fractions of the canvas (x, y = the centre), so the same instance re-lays out on a 3:4, 9:16 or
16:9 export; layers are clamped into the platform safe box.
"""
import math
import os

import numpy as np
from PIL import Image, ImageDraw

from vstudio import draw as D
from vstudio import overlays as O
from vstudio import theme as TH

POS = dict(x={"type": "number", "default": 0.5, "minimum": 0.0, "maximum": 1.0, "x-zh": "水平位置"},
           y={"type": "number", "default": 0.4, "minimum": 0.0, "maximum": 1.0, "x-zh": "垂直位置"})


def _pos(x=0.5, y=0.4):
    return dict(x=dict(POS["x"], default=x), y=dict(POS["y"], default=y))


def _num(default, lo, hi, zh):
    return {"type": "number", "default": default, "minimum": lo, "maximum": hi, "x-zh": zh}


def _str(default, zh, required=False, enum=None):
    d = {"type": "string", "default": default, "x-zh": zh}
    if required:
        d["required"] = True
    if enum:
        d["enum"] = list(enum)
    return d


ANIMS = ("rise", "pop", "slam", "slide", "fade", "none")
COLOR = {"type": "string", "default": None, "x-zh": "颜色 (#RRGGBB, 空 = 主题色)", "format": "color"}
ANIM = {"type": "string", "default": None, "x-zh": "动画 (空 = 主题默认)", "enum": list(ANIMS)}
THEME = {"type": "string", "default": None, "x-zh": "主题 (空 = 当前主题)", "enum": list(O.THEMES)}


def _sfx_names():
    try:
        from vstudio import audio
        return sorted(audio.sfx_bank().keys())
    except Exception:  # noqa: BLE001
        return ["pop", "whoosh", "stamp", "ding", "thud", "swoosh", "sparkle", "riser", "impact"]


def _transitions():
    from vstudio import xfade
    return list(xfade.names())


# id -> spec. kind: overlay | camera | fullframe | progress | box | audio | join | look | end
SPECS = {
    "privacy-sticker": dict(
        zh="跟随人脸遮挡", en="Tracked face mask", kind="look", stage="frame", default_dur=3.0,
        what_zh="本地检测并跟踪指定人脸；不确定的帧会停止导出，不会猜测位置",
        params=dict(point=_str("", "画面坐标"), target=_str("center", "目标人脸", enum=("left", "center", "right")),
                    style=_str("mosaic", "遮挡样式", enum=("mosaic", "blur", "cat", "dog")),
                    margin=_num(1.65, 1.5, 3.0, "遮挡范围")), sample={}),
    "pop-words": dict(
        zh="弹出大字", en="Pop word", kind="overlay", stage="frame", default_dur=1.2, anim="pop",
        what_zh="一个大字 / 短词带描边弹出（重点词）",
        params=dict(text=_str("", "文字", True), color=COLOR, size=_num(0.09, 0.04, 0.25, "字号 (画面短边比例)"),
                    angle=_num(None, -30, 30, "角度 (空 = 主题)"), anim=ANIM, **_pos(0.5, 0.42)),
        sample=dict(text="重点")),
    "stacking-stamps": dict(
        zh="印章", en="Stamp", kind="overlay", stage="frame", default_dur=1.5, anim="slam",
        what_zh="细描边小标签浮现（亲测 / 划重点；旧版主题是砸入的红色印章）",
        params=dict(text=_str("", "文字", True), angle=_num(None, -30, 30, "角度 (空 = 主题)"),
                    scale=_num(1.0, 0.4, 3.0, "大小"), anim=ANIM, **_pos(0.72, 0.3)),
        sample=dict(text="亲测")),
    "punch-in": dict(
        zh="推镜放大", en="Punch-in zoom", kind="camera", stage="frame", default_dur=3.0,
        what_zh="画面缓推放大一段时间再回来（强调一句话）",
        params=dict(scale=_num(1.14, 1.02, 1.4, "放大倍数"), in_dur=_num(0.45, 0.1, 2.0, "推入时长"),
                    out_dur=_num(0.5, 0.1, 2.0, "拉回时长"), hold=_str("return", "结束方式", enum=("return", "stay", "frame")),
                    **_pos(0.5, 0.38)),
        sample=dict(scale=1.2)),
    "quote-card": dict(
        zh="金句卡", en="Quote card", kind="overlay", stage="frame", default_dur=3.0, anim="slide",
        what_zh="金句卡：粗细对比 + 悬挂引号 + 细线（不是大红引号）",
        params=dict(text=_str("", "金句", True), sub=_str("", "补充一句 (小字)"), speaker=_str("", "说话人"),
                    width=_num(0.84, 0.4, 0.96, "宽度"), theme=THEME, anim=ANIM, **_pos(0.5, 0.3)),
        sample=dict(text="把复杂的事情讲简单", speaker="Speaker A")),
    "callout-bubble": dict(
        zh="标注气泡 / 箭头", en="Callout (+ arrow)", kind="overlay", stage="frame", default_dur=2.5, anim="slide",
        what_zh="说明气泡，可加一根指向画面某点的箭头",
        params=dict(text=_str("", "文字", True), arrow_x=_num(None, 0.0, 1.0, "箭头指向 x (空 = 无箭头)"),
                    arrow_y=_num(None, 0.0, 1.0, "箭头指向 y"), follow=_str("fixed", "跟随目标", enum=("fixed", "motion")), theme=THEME, anim=ANIM, **_pos(0.5, 0.3)),
        sample=dict(text="这里是关键", arrow_x=0.75, arrow_y=0.55)),
    "chapter-card": dict(
        zh="章节卡", en="Chapter card", kind="fullframe", stage="frame", default_dur=1.6, anim="fade",
        what_zh="整屏章节卡（02 / 05 + 标题）",
        params=dict(title=_str("", "标题", True), index=_num(1, 1, 99, "序号"), total=_num(0, 0, 99, "总数 (0 = 不显示)"),
                    accent=COLOR),
        sample=dict(title="第二部分：怎么做", index=2, total=3)),
    "notes-panel": dict(
        zh="记笔记面板", en="Notes panel", kind="overlay", stage="frame", default_dur=4.0, anim="slide",
        what_zh="标题 + 要点的笔记卡片",
        params=dict(title=_str("", "标题", True), bullets={"type": "array", "items": {"type": "string"},
                                                          "default": [], "x-zh": "要点"},
                    theme=THEME, width=_num(0.8, 0.4, 0.95, "宽度"), anim=ANIM, **_pos(0.5, 0.3)),
        sample=dict(title="三个要点", bullets=["先定目标", "再拆步骤", "【每天复盘】"])),
    "explanation-card": dict(
        zh="观点图解", en="Argument card", kind="fullframe", stage="frame", default_dur=4.0,
        what_zh="按原话编排的对比、因果链或结论卡；保留原声，不伪造证据",
        params=dict(title=_str("", "标题", True),
                    panel_box={"type": "array", "default": None, "x-zh": "已核对空白区域 [left,top,width,height]，归一化画布坐标"},
                    preserve_source={"type": "boolean", "default": False, "x-zh": "分栏保留原画面"},
                    panel_aspect={"type": "number", "default": None, "x-zh": "面板已验证的画幅比例"},
                    kind=_str("takeaway", "图解形式", enum=("contrast", "chain", "takeaway")),
                    items={"type": "array", "items": {"type": "string"}, "default": [], "x-zh": "观点"}),
        sample=dict(title="副业带来的变化", kind="chain", items=["走进新圈子", "交流更深入", "思路更开阔"])),
    "media-insert": dict(
        zh="素材切入", en="Supporting footage", kind="fullframe", stage="frame", default_dur=4.0,
        what_zh="插入本地视频或截图，保留主视频原声；长截图按画幅滚动展示",
        params=dict(file=_str(None, "本地素材路径", True), offset=_num(0, 0, 86400, "素材起点（秒）"),
                    fit=_str("contain", "画面适配", enum=("contain", "cover", "card")),
                    detail_regions={"type": "array", "default": None, "x-zh": "原图像素区域 [x,y,width,height]"}),
        sample={}),
    "overlay-images": dict(
        zh="贴纸 / 标签", en="Sticker / label", kind="overlay", stage="frame", default_dur=2.0, anim="pop",
        what_zh="图片贴纸，或文字标签（chip / badge / tag）",
        params=dict(image=_str(None, "图片 (PNG 路径)"), text=_str("", "文字"),
                    style=_str("tag", "样式", enum=("tag", "chip", "badge", "star", "image")),
                    color=COLOR, scale=_num(1.0, 0.2, 4.0, "大小"), angle=_num(0, -45, 45, "角度"),
                    anim=ANIM, **_pos(0.8, 0.2)),
        sample=dict(text="新手必看", style="tag")),
    "badge": dict(
        zh="角标", en="Badge", kind="overlay", stage="frame", default_dur=3.0, anim="slide",
        what_zh="实心圆角标（精彩预告 / 精选）",
        params=dict(text=_str("", "文字", True), color=COLOR, scale=_num(1.0, 0.4, 3.0, "大小"),
                    anim=ANIM, **_pos(0.2, 0.12)),
        sample=dict(text="精彩预告")),
    "red-box": dict(
        zh="框选高亮", en="Red box", kind="box", stage="frame", default_dur=2.0, anim="pop",
        what_zh="圆角描边框圈出画面一块区域",
        params=dict(x=_num(0.5, 0.0, 1.0, "中心 x"), y=_num(0.5, 0.0, 1.0, "中心 y"), w=_num(0.4, 0.02, 1.0, "宽"),
                    h=_num(0.12, 0.02, 1.0, "高"), color=COLOR, width=_num(4, 2, 24, "线宽 (px, 1080 宽)"),
                    anim=ANIM, anchor=_str("canvas", "坐标空间", enum=("canvas", "source"))),
        sample=dict(x=0.5, y=0.55, w=0.6, h=0.12)),
    "progress-bar-pil": dict(
        zh="进度条", en="Progress bar", kind="progress", stage="frame", default_dur=None,
        what_zh="章节进度条（整条视频，可分章节）",
        params=dict(style=_str(None, "样式 (空 = 主题：细线)", enum=("line", "classic", "refined")),
                    chapters={"type": "array", "default": [], "x-zh": "章节 [{start, end, label}] (源时间秒)",
                              "items": {"type": "object"}},
                    y=_num(0.9, 0.0, 1.0, "垂直位置"), theme=THEME),
        sample=dict(chapters=[dict(start=0, end=4, label="问题"), dict(start=4, end=8, label="方法"),
                              dict(start=8, end=12, label="总结")])),
    "marker-sweep": dict(
        zh="马克笔划重点", en="Marker sweep", kind="overlay", stage="frame", default_dur=2.5, anim="rise",
        what_zh="一行字，关键词下面一笔马克笔底色从左扫到右（主题色，安静的强调）",
        params=dict(text=_str("", "文字 (用【】标关键词；不标 = 整句)", True), size=_num(0.06, 0.03, 0.14, "字号"),
                    surface=_str("auto", "底", enum=("auto", "paper", "card")), sweep=_num(0.45, 0.1, 1.5, "扫的时长 (秒)"),
                    anim=ANIM, **_pos(0.5, 0.72)),
        sample=dict(text="把复杂的事，【讲简单】")),
    "chapter-rule": dict(
        zh="章节细线", en="Chapter rule", kind="overlay", stage="frame", default_dur=2.4, anim="rise",
        what_zh="一根细线画出来 + 小号章节标签（02 · 第二部分）+ 可选标题；代替整屏章节卡",
        params=dict(label=_str("", "标签", True), title=_str("", "标题"), index=_num(None, 1, 99, "序号"),
                    width=_num(0.6, 0.2, 0.9, "宽度"), anim=ANIM, **_pos(0.36, 0.16)),
        sample=dict(label="第二部分", title="先跑通，再优化", index=2)),
    "number-counter": dict(
        zh="数字滚动", en="Number counter", kind="overlay", stage="frame", default_dur=2.5, anim="rise",
        what_zh="一个数字从 0 缓缓数到目标值（6-7 万粉丝 / 3 年），下面一行小字说明",
        params=dict(value=_num(0, -1e9, 1e9, "数值"), label=_str("", "说明"), prefix=_str("", "前缀"),
                    suffix=_str("", "后缀 (万 / % / 年)"), count=_num(0.9, 0.2, 3.0, "滚动时长 (秒)"),
                    size=_num(0.12, 0.05, 0.25, "字号"), anim=ANIM, **_pos(0.5, 0.4)),
        sample=dict(value=7, suffix="万", label="粉丝")),
    "lower-third": dict(
        zh="人名条", en="Lower third", kind="overlay", stage="frame", default_dur=3.0, anim="rise",
        what_zh="左下角人名 / 身份条（主题卡片 + 一道细强调线）",
        params=dict(name=_str("", "名字", True), role=_str("", "身份"), scale=_num(1.0, 0.5, 2.0, "大小"),
                    anim=ANIM, **_pos(0.3, 0.78)),
        sample=dict(name="Speaker A", role="Career coach")),
    "sfx-placement": dict(
        zh="音效", en="Sound effect", kind="audio", stage="audio", default_dur=0.5,
        what_zh="在某个时间点加一个合成音效（pop / whoosh / ding ...）",
        params=dict(name=_str("pop", "音效", enum=_sfx_names()), gain=_num(1.0, 0.0, 3.0, "音量倍数"))),
    "music-bed": dict(
        zh="背景音乐", en="Music bed", kind="audio", stage="audio", default_dur=None,
        what_zh="铺背景音乐，人声处自动压低（自己的音乐文件，或内置的免版权氛围音乐）",
        params=dict(file=_str(None, "音乐文件"), mood=_str(None, "内置音乐风格",
                                                         enum=["calm", "warm", "bright", "tech", "story"]),
                    duck_db=_num(-10, -30, 0, "压低 dB"), music_lufs=_num(-30, -45, -14, "音乐响度 LUFS"),
                    replace={"type": "boolean", "default": False,
                             "x-zh": "换掉原来的配乐（成片：只留说话的地方，其余用新音乐）"})),
    "studio-sound": dict(
        zh="人声增强", en="Studio sound", kind="audio", stage="audio", default_dur=None,
        what_zh="降噪、去回声、人声 EQ（整条片子，本地处理，不上传）",
        params=dict(strength=_str("standard", "强度", enum=["light", "standard", "strong"]))),
    "xfade-joins": dict(
        zh="转场", en="Transition", kind="join", stage="timeline", default_dur=0.4,
        what_zh="剪辑点上的转场（淡化 / 推移 / 闪白 ...）；不在剪辑点时做一次闪 / 黑场过渡",
        params=dict(transition=_str("fade", "转场", enum=_transitions()), duration=_num(0.4, 0.1, 1.5, "时长"))),
    "morph-cuts": dict(
        zh="平滑跳剪", en="Smooth jump cuts", kind="look", stage="timeline", default_dur=None,
        what_zh="口播跳剪处人几乎没动时，用几帧补帧（RIFE）平滑过渡；换机位 / 动作大的保持干净硬切（整条片子）",
        params=dict(max_move=_num(0.06, 0.02, 0.15, "动作幅度上限（眼距的比例，越大平滑得越多）"))),
    "end-fade": dict(
        zh="结尾淡出", en="End fade", kind="end", stage="timeline", default_dur=None,
        what_zh="结尾画面和声音淡出（从不淡入，首帧不黑）",
        params=dict(duration=_num(1.0, 0.2, 4.0, "时长"))),
    "vlog-grade": dict(
        zh="调色", en="Grade", kind="look", stage="timeline", default_dur=None,
        what_zh="整片调色：饱和度 / 对比度 / 暖色",
        params=dict(sat=_num(1.12, 0.5, 1.6, "饱和度"), contrast=_num(1.05, 0.7, 1.4, "对比度"),
                    warm={"type": "boolean", "default": True, "x-zh": "暖色"})),
    "portrait-retouch": dict(
        zh="磨皮美颜", en="Skin smoothing", kind="look", stage="frame", default_dur=None,
        what_zh="人脸磨皮（跟踪人脸、保留毛孔纹理、去油光、匀肤色）；beauty 模式再加提亮眼睛和淡妆（视频不瘦脸）。整片或一段",
        params=dict(strength=_num(0.5, 0.1, 1.0, "强度"), mode=_str("skin", "模式 (skin 只磨皮 / beauty 美颜)",
                                                                   enum=("skin", "beauty"))),
        sample=dict(strength=0.6)),
}

ALIASES = {
    "pop": "pop-words", "pop-word": "pop-words", "popword": "pop-words", "弹出大字": "pop-words", "大字": "pop-words",
    "stamp": "stacking-stamps", "stamp-hf": "stacking-stamps", "印章": "stacking-stamps",
    "punch": "punch-in", "zoom": "punch-in", "punch-and-stay": "punch-in", "推镜": "punch-in", "放大": "punch-in",
    "quote": "quote-card", "金句": "quote-card", "金句卡": "quote-card",
    "callout": "callout-bubble", "callout-arrow": "callout-bubble", "arrow": "callout-bubble", "气泡": "callout-bubble",
    "箭头": "callout-bubble",
    "chapter": "chapter-card", "章节": "chapter-card", "章节卡": "chapter-card",
    "notes": "notes-panel", "panel": "notes-panel", "记笔记": "notes-panel", "笔记": "notes-panel",
    "sticker": "overlay-images", "label": "overlay-images", "tag": "overlay-images", "贴纸": "overlay-images",
    "标签": "overlay-images", "角标": "badge",
    "box": "red-box", "highlight-box": "red-box", "框": "red-box", "框选": "red-box",
    "progress": "progress-bar-pil", "progress-bar": "progress-bar-pil", "progress-ffmpeg": "progress-bar-pil",
    "hf-progress": "progress-bar-pil", "进度条": "progress-bar-pil",
    "sfx": "sfx-placement", "sound": "sfx-placement", "sfx-bank": "sfx-placement", "音效": "sfx-placement",
    "music": "music-bed", "bgm": "music-bed", "配乐": "music-bed", "背景音乐": "music-bed",
    "studio": "studio-sound", "studio_sound": "studio-sound", "voice-enhance": "studio-sound",
    "denoise": "studio-sound", "降噪": "studio-sound", "人声增强": "studio-sound", "去噪音": "studio-sound",
    "去回声": "studio-sound", "人声优化": "studio-sound",
    "transition": "xfade-joins", "xfade": "xfade-joins", "转场": "xfade-joins", "light-leak": "xfade-joins",
    "fade-out": "end-fade", "淡出": "end-fade",
    "morph": "morph-cuts", "morph-cut": "morph-cuts", "smooth-cuts": "morph-cuts", "smooth-jump-cuts": "morph-cuts",
    "jump-cuts": "morph-cuts", "平滑跳剪": "morph-cuts", "跳剪": "morph-cuts", "补帧过渡": "morph-cuts",
    "grade": "vlog-grade", "look": "vlog-grade", "调色": "vlog-grade",
    "skin": "portrait-retouch", "skin-smooth": "portrait-retouch", "skin-smoothing": "portrait-retouch",
    "smooth-skin": "portrait-retouch", "beauty": "portrait-retouch", "beautify": "portrait-retouch",
    "retouch": "portrait-retouch", "磨皮": "portrait-retouch", "磨个皮": "portrait-retouch", "美颜": "portrait-retouch",
    "美颜磨皮": "portrait-retouch", "磨皮美颜": "portrait-retouch", "修图": "portrait-retouch", "美肤": "portrait-retouch",
    "marker": "marker-sweep", "highlight": "marker-sweep", "keyword": "marker-sweep", "划重点": "marker-sweep",
    "马克笔": "marker-sweep", "关键词": "marker-sweep",
    "rule": "chapter-rule", "chapter-line": "chapter-rule", "细线": "chapter-rule", "章节线": "chapter-rule",
    "counter": "number-counter", "number": "number-counter", "数字": "number-counter", "数字滚动": "number-counter",
    "lower_third": "lower-third", "name-tag": "lower-third", "人名条": "lower-third", "字幕条": "lower-third",
}


def resolve(name):
    """An effect id / alias / zh label -> the catalogue id, or None (never a guess outside the catalogue)."""
    if not name:
        return None
    n = str(name).strip()
    if n in SPECS:
        return n
    low = n.lower()
    if low in SPECS:
        return low
    if low in ALIASES:
        return ALIASES[low]
    for k, s in SPECS.items():
        if n in (s["zh"], s["en"]) or low == s["en"].lower():
            return k
    return None


def _registry():
    from vstudio import effects
    return effects.REGISTRY


def catalogue(thumbs=False, thumb_dir=None):
    """The output-edit effect catalogue: [{id, label {en, zh}, description {en, zh}, kind, stage, category, params,
    required, default_dur, energy, max_uses, pitfalls, aliases, thumbnail}]; registry fields come from the registry
    row (``labels`` / ``what`` / ``what_zh`` are kept as aliases of label / description)."""
    reg = _registry()
    out = []
    for k, s in SPECS.items():
        r = reg[k]
        row = dict(id=k, registry_id=k, label=dict(en=s["en"], zh=s["zh"]), labels=dict(en=s["en"], zh=s["zh"]),
                   description=dict(en=r["what"], zh=s["what_zh"]), what=r["what"], what_zh=s["what_zh"], kind=s["kind"],
                   stage=s["stage"], category=r["category"], params=s["params"],
                   required=[p for p, d in s["params"].items() if d.get("required")],
                   default_dur=s["default_dur"], energy=r["energy"], max_uses=r["max_uses"], when=r["when"],
                   pitfalls=r["pitfalls"], aliases=sorted(a for a, v in ALIASES.items() if v == k), thumbnail=None)
        if thumbs:
            try:
                row["thumbnail"] = thumbnail(k, os.path.join(thumb_dir or _thumb_dir(), f"{k}.png"))
            except Exception as e:  # noqa: BLE001  (a missing font must not hide the catalogue)
                row["thumbnail_error"] = str(e)[:160]
        out.append(row)
    return out


def _thumb_dir():
    from vstudio.config import cache_dir
    return cache_dir("output_fx")


def _coerce(name, d, v):
    t = d.get("type")
    if v is None:
        return None
    if t == "number":
        v = float(v)
        if not math.isfinite(v):
            raise ValueError("not a finite number")
        lo, hi = d.get("minimum"), d.get("maximum")
        if lo is not None and v < lo:
            return lo, f"{name}={v:g} raised to {lo:g}"
        if hi is not None and v > hi:
            return hi, f"{name}={v:g} lowered to {hi:g}"
        return v
    if t == "boolean":
        if isinstance(v, str):
            return v.strip().lower() in ("1", "true", "yes", "on", "是")
        return bool(v)
    if t == "array":
        if isinstance(v, str):
            import re
            v = [x.strip() for x in re.split(r"[|｜\n]", v) if x.strip()]
        if not isinstance(v, (list, tuple)):
            raise ValueError("expected a list")
        return list(v)
    if t == "string":
        if isinstance(v, (dict, list)):
            raise ValueError("expected text")
        v = str(v)
        if d.get("enum") and v not in d["enum"]:
            raise ValueError(f"one of {', '.join(map(str, d['enum'][:12]))}")
        return v
    return v


LANG_SUFFIXES = ("_zh", "_en")


def lang_variant(p, spec):
    """``text_zh`` / ``sub_en`` ...: the other-language version of a string param of the effect (or None)."""
    for suf in LANG_SUFFIXES:
        base = p[:-len(suf)] if p.endswith(suf) else None
        if base and base in spec and spec[base].get("type", "string") == "string" and "enum" not in spec[base]:
            return base
    return None


def localize(params, lang):
    """Params for one version: ``<p>_<lang>`` (when set) replaces ``<p>``; every language variant is dropped.
    ``lang`` None (the primary file in its own language) keeps the base texts."""
    out = {k: v for k, v in (params or {}).items() if not k.endswith(LANG_SUFFIXES)}
    if lang:
        for k, v in (params or {}).items():
            if k.endswith("_" + lang) and v not in (None, "") and k[:-len(lang) - 1] in out:
                out[k[:-len(lang) - 1]] = v
    return out


def validate(eid, params, partial=False):
    """-> (clean params with defaults filled, warnings). Unknown params are dropped (warned), values coerced /
    clamped, bad enum values reset to the default. Raises ValueError for an unknown effect or a missing required
    param (``partial``: a patch, required params are not checked and defaults are not filled)."""
    k = resolve(eid)
    if not k:
        raise ValueError(f"unknown effect {eid!r} (output effects --json lists them)")
    spec = SPECS[k]["params"]
    if k == "privacy-sticker":
        _face_point((params or {}).get("point"))
    if k == "media-insert" and (params or {}).get("detail_regions") is not None:
        from vstudio.clipkit import detail_rectangles
        detail_rectangles(params["detail_regions"])
    if k == "explanation-card" and (params or {}).get("panel_box") is not None:
        _panel_box(params["panel_box"])
    clean, warns = ({} if partial else {p: d.get("default") for p, d in spec.items()}), []
    for p, v in (params or {}).items():
        if p not in spec and lang_variant(p, spec):
            clean[p] = None if v is None else str(v)       # text_zh / sub_en ...: that language's version of a text
            continue
        if p not in spec:
            warns.append(f"{k}: unknown param {p!r} dropped")
            continue
        try:
            r = _coerce(p, spec[p], v)
        except (TypeError, ValueError) as e:
            warns.append(f"{k}: {p}: {e}; kept {'the old value' if partial else 'the default'}")
            continue
        if isinstance(r, tuple):
            r, w = r
            warns.append(f"{k}: {w}")
        clean[p] = r
    if not partial:
        for p, d in spec.items():
            if d.get("required") and clean.get(p) in (None, "", []):
                raise ValueError(f"{k}: {p} is required ({d.get('x-zh', p)})")
        if k == "music-bed" and clean.get("file") and not os.path.exists(str(clean["file"])):
            from vstudio import music as MU
            f = str(clean["file"])
            m = f.split(":", 1)[1] if f.startswith("builtin:") else f
            if m in MU.moods():                          # "calm" / "builtin:warm" given as the file
                clean["file"], clean["mood"] = None, m
            else:
                raise ValueError(f"music-bed: no file {clean.get('file')!r}")
        if k == "music-bed" and not clean.get("file") and not clean.get("mood"):
            raise ValueError("music-bed: file or mood is required (mood: calm / warm / bright / tech / story)")
        if k == "overlay-images" and clean.get("style") == "image" and not os.path.exists(str(clean.get("image") or "")):
            raise ValueError(f"overlay-images: style image needs an existing image file, got {clean.get('image')!r}")
        if k == "overlay-images" and not clean.get("image") and not clean.get("text"):
            raise ValueError("overlay-images: text or image is required")
        if k == "media-insert" and not os.path.isfile(str(clean.get("file") or "")):
            raise ValueError("media-insert: an existing local video or image file is required")
        if k == "explanation-card":
            items = clean.get("items") or []
            if not 1 <= len(items) <= 3 or any(not isinstance(x, str) or not x.strip() or len(x) > 54 for x in items):
                raise ValueError("explanation-card: use 1–3 short statements (at most 54 characters each)")
            if len(clean["title"]) > 44:
                raise ValueError("explanation-card: shorten the heading to at most 44 characters")
            if clean.get("kind") == "contrast" and len(items) != 2:
                raise ValueError("explanation-card: a contrast needs exactly two sides")
            if clean.get("kind") == "chain" and len(items) < 2:
                raise ValueError("explanation-card: a chain needs at least two steps")
    return clean, warns


def spec(eid):
    return SPECS[resolve(eid)]


# --------------------------------------------------------------------------- animation helpers
def ease_out_back(u, s=1.70158):
    u = min(1.0, max(0.0, u)) - 1.0
    return 1.0 + (s + 1) * u ** 3 + s * u ** 2


def ease_in_out(u):
    u = min(1.0, max(0.0, u))
    return 0.5 - 0.5 * math.cos(math.pi * u)


def anim_state(anim, t, dur, inn=0.22, out=0.18, T=None):
    """(scale, opacity, dy_px_frac) of an overlay ``t`` s into its window of ``dur`` s. ``rise`` (theme default):
    fade + a small rise, ease-out over the theme's in duration, no overshoot (STYLE_RULES S7)."""
    if anim == "none":
        return 1.0, 1.0, 0.0
    if anim == "rise":
        T = T or TH.current()
        m = T["motion"]
        o = float(m.get("out_s") or out)
        fade_out = min(1.0, max(0.0, (dur - t) / o)) if dur else 1.0
        u = TH.ease(dict(motion=dict(overshoot=False)), t / float(m.get("in_s") or 0.28))
        return 0.985 + 0.015 * u, u * fade_out, (1 - u) * float(m.get("rise") or 0.012)
    fade_out = min(1.0, max(0.0, (dur - t) / out)) if dur else 1.0
    if anim == "pop":
        u = t / inn
        return (0.6 + 0.4 * ease_out_back(u)) if u < 1 else 1.0, min(1.0, u * 2) * fade_out, 0.0
    if anim == "slam":
        u = t / 0.18
        return (2.2 - 1.2 * ease_in_out(u)) if u < 1 else 1.0, min(1.0, u * 1.6) * fade_out, 0.0
    if anim == "slide":
        u = min(1.0, t / 0.3)
        return 1.0, ease_in_out(u) * fade_out, (1 - ease_in_out(u)) * 0.0125
    u = min(1.0, t / 0.25)                               # fade
    return 1.0, u * fade_out, 0.0


# --------------------------------------------------------------------------- layers
class Layer:
    """One effect instance on a W x H canvas. ``draw(img, t, dur)``: img = BGR uint8 frame (modified in place),
    t = seconds since the instance start (edited timeline), dur = its edited duration."""
    camera = False

    def __init__(self, inst, W, H, safe=None):
        self.inst, self.W, self.H = inst, int(W), int(H)
        self.p = dict(inst.get("params") or {})
        self.safe = tuple(safe) if safe else (W * 0.05, H * 0.05, W * 0.95, H * 0.95)
        self.u = min(W, H) / 1080.0                      # design px (1080 short side) -> canvas px
        self.oscale = 1.5 * self.u                       # vstudio.overlays sizes are designed for 1920 landscape

    def draw(self, img, t, dur):
        raise NotImplementedError


class MediaInsert(Layer):
    """Full-canvas cutaway through the shared B-roll reader; main audio is untouched.

    Card fit scrolls tall documents at canvas width instead of shrinking all text
    into a small PiP. Contain preserves the complete image; cover is explicit.
    """
    def draw(self, img, t, dur):
        from vstudio import broll
        if self.inst.get("_media_spans"):
            edited = t + self.inst["a"]
            for a, b, sa, sb in self.inst["_media_spans"]:
                if a <= edited <= b:
                    t = sa + (edited - a) * (sb - sa) / (b - a)
                    break
            dur = self.inst["end"] - self.inst["start"]
        if not hasattr(self, "item"):
            self.item = broll.Item(dict(src=self.p["file"], ss=self.p.get("offset", 0),
                loop=False, fit=self.p.get("fit", "contain"), t0=0, t1=dur), {}, (34, 180, 150))
            src = self.item.src
            if not src.is_img and (src.ss >= src.n / src.fps or src.ss + dur > src.n / src.fps + 1 / src.fps):
                self.close()
                raise ValueError("media-insert: selected interval exceeds the source video; choose a shorter insert")
        try:
            picture = broll.detail_view(self.item.src.frame(t), self.W, self.H, self.p["detail_regions"],
                                        caption_band=self.inst.get("_caption_band")) \
                if self.p.get("detail_regions") is not None else self.item.view(t, self.W, self.H, t)
        except Exception:
            self.close()
            raise
        img[:] = np.clip(picture[..., ::-1], 0, 255).astype(np.uint8)

    def close(self):
        item = getattr(self, "item", None)
        if item is not None and not item.src.is_img:
            item.src.cap.release()


class ImageLayer(Layer):
    """An RGBA image placed at (x, y) centre, clamped into the safe box, animated (rise / pop / slam / slide /
    fade). anim None = the theme's default for this kind (``theme_anim``: stamp / pop / rise)."""
    anim_default = "pop"
    theme_anim = None              # "stamp" | "pop": read T[stamp|pop].anim; None: "rise" (legacy: anim_default)

    def anim(self):
        if self.p.get("anim"):
            return self.p["anim"]
        T = TH.current()
        if self.theme_anim:
            return T[self.theme_anim].get("anim") or self.anim_default
        return self.anim_default if TH.is_classic(T) else "rise"

    def image(self):
        raise NotImplementedError

    def setup(self):
        im = self.image()
        mw, mh = (self.safe[2] - self.safe[0]), (self.safe[3] - self.safe[1])
        if im.width > mw or im.height > mh:
            k = min(mw / im.width, mh / im.height)
            im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.LANCZOS)
        self.rgba = np.asarray(im.convert("RGBA"))
        self._scaled = {}
        h, w = self.rgba.shape[:2]
        cx, cy = float(self.p.get("x", 0.5)) * self.W, float(self.p.get("y", 0.4)) * self.H
        cx = min(max(cx, self.safe[0] + w / 2), self.safe[2] - w / 2) if w < mw else (self.safe[0] + self.safe[2]) / 2
        cy = min(max(cy, self.safe[1] + h / 2), self.safe[3] - h / 2) if h < mh else (self.safe[1] + self.safe[3]) / 2
        self.cx, self.cy = cx, cy

    def scaled(self, s):
        q = round(s, 2)
        if q == 1.0:
            return self.rgba
        if q not in self._scaled:
            h, w = self.rgba.shape[:2]
            self._scaled[q] = np.asarray(Image.fromarray(self.rgba).resize(
                (max(1, int(w * q)), max(1, int(h * q))), Image.BILINEAR))
        return self._scaled[q]

    def draw(self, img, t, dur):
        if not hasattr(self, "rgba"):
            self.setup()
        s, op, dy = anim_state(self.anim(), t, dur)
        if op <= 0.01:
            return img
        a = self.scaled(s)
        D.alpha_paste(img, a, (self.cx, self.cy + dy * self.H), opacity=op, center=True, bgr=True)
        return img


def _shadow(im, u, T=None):
    T = T or TH.current()
    b, dy, a = T["shadow"]
    return D.shadow(im, blur=max(1, int(b * u)), offset=(0, int(dy * u)), alpha=int(a))[0]


class PopWords(ImageLayer):
    theme_anim = "pop"

    def image(self):
        T = TH.current()
        size = max(16, int(float(self.p.get("size") or 0.09) * min(self.W, self.H)))
        ang = self.p.get("angle")
        ang = float(T["pop"].get("angle") or 0) if ang is None else float(ang)
        if T["pop"].get("style") == "stroke":            # classic: big stroked word
            f = D.load_font("cjk-bold", size)
            col = self.p.get("color") or D.brand()["highlight"]
            im = D.text_layer(str(self.p["text"]), f, fill=D.rgba(col), stroke=max(3, size // 12),
                              max_w=int(self.W * 0.86))
        else:                                             # white word, soft shadow, a thin accent bar under it
            f = D.load_font(T["font_strong"], size)
            txt = str(self.p["text"]).replace("【", "").replace("】", "")
            col = D.rgba(self.p.get("color")) if self.p.get("color") else (255, 255, 255, 255)
            im = D.emph_layer(txt, f, T, surface="video", fill=col, max_w=int(self.W * 0.86), align="center",
                              pad=int(size * 0.3))
            dr = ImageDraw.Draw(im)
            bh = max(3, int(size * 0.07))
            y = im.height - int(size * 0.3) + int(size * 0.02)
            dr.rectangle([int(size * 0.3), y, im.width - int(size * 0.3), y + bh], fill=TH.rgba(T, "accent"))
        return im.rotate(ang, expand=True, resample=Image.BICUBIC) if ang else im


class Stamp(ImageLayer):
    anim_default = "slam"
    theme_anim = "stamp"

    def image(self):
        a = self.p.get("angle")
        return O.stamp(str(self.p["text"]), angle=None if a is None else float(a),
                       scale=self.oscale * float(self.p.get("scale") or 1.0))


class QuoteCard(ImageLayer):
    anim_default = "slide"

    def image(self):
        T = TH.current() if not self.p.get("theme") or self.p.get("theme") in O.THEMES[:5] \
            else TH.resolve(self.p["theme"])
        W = int(self.W * float(self.p.get("width") or 0.84))
        u = self.u
        if T["quote"] != "glyph":
            lines = [(str(self.p["text"]), "main")] + ([(str(self.p["sub"]), "sub")] if self.p.get("sub") else [])
            im = O.quote_block(lines, W, theme=T["name"], card=True, speaker=self.p.get("speaker") or None,
                               scale=u, size=52)
            return _shadow(im, u, T)
        PT = O.get_theme(self.p.get("theme"))
        fq = D.load_font("cjk-bold", max(14, int(52 * u)))
        fm = D.load_font("serif", max(14, int(120 * u)))
        fs = D.load_font("cjk", max(12, int(30 * u)))
        pad = int(44 * u)
        lines = D.wrap(str(self.p["text"]), fq, W - 2 * pad, balance=True)
        lh = int(sum(fq.getmetrics()) * 1.25)
        sp = str(self.p.get("speaker") or "")
        H = pad * 2 + int(70 * u) + lh * len(lines) + (int(54 * u) if sp else 0)
        im = D.rounded_rect((W, H), int(26 * u), PT["bubble"])
        d = ImageDraw.Draw(im)
        d.text((pad - int(6 * u), pad - int(40 * u)), "“", font=fm, fill=PT["accent"] + (255,))
        y = pad + int(70 * u)
        for ln in lines:
            D.draw_runs(d, (pad, y), ln, fq, PT["bubble_text"], PT["hl"])
            y += lh
        if sp:
            d.text((pad, y + int(10 * u)), "— " + sp, font=fs, fill=D.brand().get("teal", (45, 212, 191)) + (255,))
        return D.shadow(im, blur=int(12 * u) or 1, offset=(0, int(8 * u)))[0]


class Callout(ImageLayer):
    anim_default = "slide"

    def prepare_motion(self, src, start, end):
        from vstudio.face_privacy import track_point
        self.path, self.rate = track_point(src, start, end, self.p["arrow_x"], self.p["arrow_y"])

    def image(self):
        return O.callout(str(self.p["text"]), theme=self.p.get("theme"), scale=self.oscale)

    def draw(self, img, t, dur):
        if not hasattr(self, "rgba"):
            self.setup()
        ax, ay = self.p.get("arrow_x"), self.p.get("arrow_y")
        if hasattr(self, "path"):
            ax, ay = self.path[min(len(self.path)-1, max(0, int(t*self.rate+1e-6)))]
        if ax is not None and ay is not None:
            _, op, _ = anim_state("fade", t, dur)
            if op > 0.01:
                self._arrow(img, op, float(ax) * self.W, float(ay) * self.H)
        return super().draw(img, t, dur)

    def _arrow(self, img, op, tx, ty):
        import cv2
        h, w = self.rgba.shape[:2]
        # start on the bubble edge facing the target
        sx = min(max(tx, self.cx - w / 2), self.cx + w / 2)
        sy = min(max(ty, self.cy - h / 2), self.cy + h / 2)
        if abs(sx - tx) + abs(sy - ty) < 8:
            return
        col = tuple(int(c) for c in O.get_theme(self.p.get("theme"))["accent"][::-1])
        th = max(3, int(7 * self.u))
        over = img.copy()
        cv2.arrowedLine(over, (int(sx), int(sy)), (int(tx), int(ty)), col, th, cv2.LINE_AA, tipLength=0.12)
        cv2.addWeighted(over, op, img, 1 - op, 0, dst=img)


class Notes(ImageLayer):
    anim_default = "slide"

    def image(self):
        w = int(self.W * float(self.p.get("width") or 0.8) / self.oscale)
        im = O.notes_panel(str(self.p["title"]), [str(b) for b in (self.p.get("bullets") or [])],
                           theme=self.p.get("theme"), width=max(200, w), scale=self.oscale)
        if TH.is_classic():
            return D.shadow(im, blur=max(1, int(12 * self.u)), offset=(0, int(8 * self.u)))[0]
        return _shadow(im, self.u)


def _panel_box(box):
    """Explicit output-canvas region; never silently clamp over source content."""
    if (not isinstance(box, (list, tuple)) or len(box) != 4
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in box)):
        raise ValueError("explanation-card: panel_box needs four finite numbers")
    x, y, w, h = box
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > 1 or y + h > 1:
        raise ValueError("explanation-card: panel_box is outside the output canvas")
    return x, y, w, h


class ExplanationCard(Layer):
    """A short conceptual cutaway; staggered nodes, explicit links, no stock claims."""

    def setup(self):
        if self.p.get("preserve_source") and self.p.get("panel_box") is None:
            if self.W <= self.H:
                raise ValueError("explanation-card: source-preserving split needs a landscape canvas or a reserved margin")
            x0, y0, x1, y1 = self.safe
            gap = round(self.W * .025)
            band = self.inst.get("_caption_band")
            if band is not None:
                above, below = (y0, min(y1, band[0]-gap)), (max(y0, band[1]+gap), y1)
                y0, y1 = max((above, below), key=lambda region: region[1]-region[0])
                if y1-y0 < 120:
                    raise ValueError("explanation-card: captions leave no room for a source-preserving split")
            source_w = round(min((x1-x0) * .58, (y1-y0)*self.W/self.H))
            source_h = round(source_w*self.H/self.W)
            self.source_rect = (round(x0), round((y0+y1-source_h)/2), source_w, source_h)
            self.panel_rect = (round(x0)+source_w+gap, round(y0), round(x1), round(y1))
            px, py, pr, pb = self.panel_rect
            inst = dict(self.inst, params={k: v for k, v in self.p.items() if k != "preserve_source"})
            self.panel = ExplanationCard(inst, pr-px, pb-py)
            self.panel.readable_short = min(self.W, self.H)
            self.panel.reserved_panel = True
            self.panel.setup()
            return
        if self.p.get("panel_box") is not None:
            aspect = self.p.get("panel_aspect")
            if aspect is not None and (not isinstance(aspect, (int, float)) or
                                       not math.isfinite(aspect) or abs(aspect-self.W/self.H) > .001):
                raise ValueError("explanation-card: output aspect changed; replan the reserved panel")
            x, y, w, h = _panel_box(self.p["panel_box"])
            x0, y0 = round(x*self.W), round(y*self.H)
            x1, y1 = round((x+w)*self.W), round((y+h)*self.H)
            if x1-x0 < 160 or y1-y0 < 120:
                raise ValueError("explanation-card: panel is too small; enlarge it or shorten the layout")
            self.panel_rect = (x0, y0, x1, y1)
            inst = dict(self.inst, params={k: v for k, v in self.p.items() if k not in ("panel_box", "panel_aspect", "preserve_source")})
            self.panel = ExplanationCard(inst, x1-x0, y1-y0)
            # Typography is judged at the final canvas scale, not the smaller panel.
            self.panel.readable_short = min(self.W, self.H)
            self.panel.reserved_panel = True
            self.panel.setup()
            return
        self.background = Image.new("RGB", (self.W, self.H), (244, 241, 233))
        look = TH.resolve("editorial") if TH.is_classic() else TH.current()
        self.accent = TH.rgba(look, "accent")
        x0, y0, x1, y1 = self.safe
        self.left, self.right = int(x0), int(x1)
        self.top = int(y0 + (y1 - y0) * 0.1)
        # A reserved panel is already separated from source/caption regions by
        # its caller. Only full-frame cards need an internal caption allowance.
        self.bottom = int(y1 if getattr(self, "reserved_panel", False) else min(y1, self.H * 0.75))
        self.short = min(self.W, self.H)
        minimum = max(16, round(getattr(self, "readable_short", self.short) * 16 / 360))
        self.heading = D.text_layer(self.p["title"], D.load_font("cjk-bold", max(20, minimum, int(self.short * 0.085))),
                                    fill=(35, 42, 40, 255), max_w=self.right - self.left, align="left",
                                    pad=0, stroke=0, shadow_alpha=0, word_aware=True, keep_words=True)
        self.items = list(self.p.get("items") or [])[:3]
        if not self.items:
            raise ValueError("explanation-card: at least one statement is required")
        horizontal = self.W > self.H and len(self.items) > 1
        self.boxes, self.texts = [], []
        y = max(self.top + self.heading.height + int(self.short * 0.07), int(self.H * 0.34))
        gap = int(self.short * 0.045)
        n = len(self.items)
        if horizontal:
            bw = int((self.right - self.left - gap * (n - 1)) / n)
            bh = self.bottom - y
        else:
            bw = self.right - self.left
            bh = int((self.bottom - y - gap * (n - 1)) / n)
        for i, text in enumerate(self.items):
            bx, by = (self.left + i * (bw + gap), y) if horizontal else (self.left, y + i * (bh + gap))
            pad = int(self.short * 0.025)
            size = max(minimum, int(self.short * (0.1 if n == 1 else 0.07)))
            while True:
                txt = D.text_layer(text, D.load_font("cjk-bold", size), fill=(35, 42, 40, 255),
                                   max_w=max(20, bw - 2 * pad), align="left", pad=0, stroke=0, shadow_alpha=0, word_aware=True, keep_words=True)
                if txt.height <= bh - 2 * pad or size <= minimum:
                    break
                size -= 1
            if txt.height > bh - 2 * pad:
                raise ValueError("explanation-card: text does not fit; shorten the statement")
            self.boxes.append((bx, by, bw, bh))
            self.texts.append(txt)

    def draw(self, img, t, dur):
        if not hasattr(self, "background") and not hasattr(self, "panel"):
            self.setup()
        if hasattr(self, "panel"):
            x0, y0, x1, y1 = self.panel_rect
            if hasattr(self, "source_rect"):
                import cv2
                frame = np.full_like(img, (233, 241, 244))
                self.panel.draw(frame[y0:y1, x0:x1], t, dur)
                progress = ease_in_out(min(1, t / .45, (dur-t) / .45))
                sx, sy, sw, _ = self.source_rect
                # Move one opaque source picture instead of dissolving two
                # scales of its burned text over each other.
                sx, sy = round(sx*progress), round(sy*progress)
                sw = round(self.W + (sw-self.W)*progress)
                sh = round(sw*self.H/self.W)
                frame[sy:sy+sh, sx:sx+sw] = cv2.resize(img, (sw, sh), interpolation=cv2.INTER_AREA)
                img[:] = frame
            else:
                self.panel.draw(img[y0:y1, x0:x1], t, dur)
            return
        frame = self.background.copy()
        dr = ImageDraw.Draw(frame)
        dr.rectangle((self.left, self.top - int(self.short * 0.025), self.left + int(self.short * 0.07), self.top),
                     fill=self.accent)
        frame.paste(self.heading, (self.left, self.top + int(self.short * 0.025)), self.heading)
        for i, ((x, y, w, h), txt) in enumerate(zip(self.boxes, self.texts)):
            q = ease_in_out(min(1, max(0, (t - 0.28 - i * 0.18) / 0.45)))
            lift = int((1 - q) * self.short * 0.025)
            tile = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            td = ImageDraw.Draw(tile)
            td.rounded_rectangle((0, 0, w - 1, h - 1), radius=max(8, int(self.short * 0.02)),
                                 fill=(255, 255, 255, 255), outline=(214, 221, 215, 255), width=max(1, int(self.u)))
            td.rectangle((0, int(h * 0.18), max(3, int(self.short * 0.005)), int(h * 0.82)), fill=self.accent)
            tile.alpha_composite(txt, (int(self.short * 0.025), max(0, (h - txt.height) // 2)))
            tile.putalpha(tile.getchannel("A").point(lambda a: int(a * q)))
            frame.paste(tile, (x, y + lift), tile)
            if i and self.p.get("kind") == "chain" and q > 0:
                px, py, pw, ph = self.boxes[i - 1]
                if x > px:
                    aa, bb = (px + pw, py + ph // 2), (x, y + h // 2)
                else:
                    aa, bb = (px + pw // 2, py + ph), (x + w // 2, y)
                dr.line((aa, bb), fill=self.accent, width=max(2, int(self.short * 0.004)))
                tip = max(3, int(self.short * 0.012))
                if x > px:
                    dr.polygon((bb, (bb[0] - tip, bb[1] - tip // 2), (bb[0] - tip, bb[1] + tip // 2)), fill=self.accent)
                else:
                    dr.polygon((bb, (bb[0] - tip // 2, bb[1] - tip), (bb[0] + tip // 2, bb[1] - tip)), fill=self.accent)
        opacity = ease_in_out(min(1, t / 0.45, (dur - t) / 0.45))
        arr = np.asarray(frame)[:, :, ::-1]
        img[:] = np.clip(img.astype(np.float32) * (1 - opacity) + arr * opacity, 0, 255).astype(np.uint8)


class Sticker(ImageLayer):
    def image(self):
        st = self.p.get("style") or "tag"
        sc = float(self.p.get("scale") or 1.0)
        if self.p.get("image") and (st == "image" or not self.p.get("text")):
            im = Image.open(self.p["image"]).convert("RGBA")
            k = 0.3 * min(self.W, self.H) * sc / max(im.width, im.height)
            im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.LANCZOS)
        elif st == "badge":
            im = O.badge(str(self.p["text"]), scale=self.oscale * sc, color=self.p.get("color"))
        elif st in ("chip", "star"):
            im = O.chip(str(self.p["text"]), style="filled" if st == "chip" else "star", scale=self.oscale * sc,
                        color=self.p.get("color"))
        else:
            im = O.tag(str(self.p["text"]), scale=self.oscale * sc * 0.7, fill=self.p.get("color"))
        ang = float(self.p.get("angle") or 0)
        return im.rotate(ang, expand=True, resample=Image.BICUBIC) if ang else im


class Badge(ImageLayer):
    anim_default = "slide"

    def image(self):
        return O.badge(str(self.p["text"]), scale=self.oscale * float(self.p.get("scale") or 1.0),
                       color=self.p.get("color"))


class RedBox(Layer):
    def draw(self, img, t, dur):
        import cv2
        s, op, _ = anim_state(self.p.get("anim") or ("pop" if TH.is_classic() else "fade"), t, dur)
        if op <= 0.01:
            return img
        cx, cy = float(self.p["x"]) * self.W, float(self.p["y"]) * self.H
        w, h = float(self.p["w"]) * self.W * s, float(self.p["h"]) * self.H * s
        col = D.rgb(self.p.get("color") or D.brand()["accent"])[::-1]
        th = max(2, int(float(self.p.get("width") or 6) * self.W / 1080))
        over = img.copy()
        r = int(min(w, h) * 0.12)
        x0, y0, x1, y1 = int(cx - w / 2), int(cy - h / 2), int(cx + w / 2), int(cy + h / 2)
        for (a, b), (c, d_) in (((x0 + r, y0), (x1 - r, y0)), ((x0 + r, y1), (x1 - r, y1)),
                                ((x0, y0 + r), (x0, y1 - r)), ((x1, y0 + r), (x1, y1 - r))):
            cv2.line(over, (a, b), (c, d_), col, th, cv2.LINE_AA)
        for (ccx, ccy), ang in (((x0 + r, y0 + r), 180), ((x1 - r, y0 + r), 270), ((x1 - r, y1 - r), 0),
                                ((x0 + r, y1 - r), 90)):
            cv2.ellipse(over, (ccx, ccy), (r, r), ang, 0, 90, col, th, cv2.LINE_AA)
        cv2.addWeighted(over, op, img, 1 - op, 0, dst=img)
        return img


class ChapterCard(Layer):
    def draw(self, img, t, dur):
        if not hasattr(self, "card"):
            im = O.chapter_card(int(self.p.get("index") or 1), int(self.p.get("total") or 0), str(self.p["title"]),
                                size=(self.W, self.H), accent=self.p.get("accent"))
            self.card = np.asarray(im.convert("RGB"))[..., ::-1].copy()
        k = 0.25
        op = min(1.0, t / k, max(0.0, (dur - t) / k)) if dur else 1.0
        if op >= 0.999:
            img[:] = self.card
        elif op > 0:
            img[:] = (self.card.astype(np.float32) * op + img.astype(np.float32) * (1 - op) + 0.5).astype(np.uint8)
        return img


class PunchIn(Layer):
    camera = True

    def factor(self, t, dur):
        s = float(self.p.get("scale") or 1.14)
        if self.p.get("hold") == "frame":
            return s
        a, b = float(self.p.get("in_dur") or 0.45), float(self.p.get("out_dur") or 0.5)
        u = ease_in_out(t / a) if a > 0 else 1.0
        if self.p.get("hold") != "stay" and dur:
            u = min(u, ease_in_out((dur - t) / b) if b > 0 else 1.0)
        return 1.0 + (s - 1.0) * max(0.0, u)

    def draw(self, img, t, dur):
        import cv2
        z = self.factor(t, dur)
        if z <= 1.0005:
            return img
        ox, oy = float(self.p.get("x", 0.5)) * self.W, float(self.p.get("y", 0.38)) * self.H
        M = np.float32([[z, 0, ox * (1 - z)], [0, z, oy * (1 - z)]])
        if self.p.get("hold") == "frame":
            M[0, 2], M[1, 2] = self.W / 2 - ox * z, self.H / 2 - oy * z
        # keep the zoomed frame covering the canvas (no border): clamp the translation
        M[0, 2] = min(0.0, max(self.W * (1 - z), M[0, 2]))
        M[1, 2] = min(0.0, max(self.H * (1 - z), M[1, 2]))
        img[:] = cv2.warpAffine(img, M, (self.W, self.H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        return img


def _face_point(value):
    if value == "" or value is None:
        return None
    try:
        point = [float(x) for x in str(value).split(",")]
        if len(point) == 2 and all(0 <= x <= 1 for x in point):
            return point
    except ValueError:
        pass
    raise ValueError("Select a point inside the picture")


class FaceMask(Layer):
    """Analyze the edited source before encoding; mask before camera transforms."""
    camera = True

    def prepare(self, src, start, end):
        from vstudio import face_privacy as FP
        self.start = start
        point = _face_point(self.p.get("point"))
        self.track = FP.analyze(src, start, end, target=self.p.get("target", "center"),
                                **({"point": point} if point is not None else {}))
        boxes = self.track["boxes"]
        if self.track.get("uncertain") or not boxes or any(b is None for b in boxes):
            at = ", ".join(f"{a:g}–{b:g}s" for a, b in self.track.get("uncertain", []))
            raise ValueError("Face tracking needs checking" + (f" at {at}" if at else "") +
                             "; no masked video was exported. Select a clearer continuous interval.")

    def draw(self, img, t, dur):
        from vstudio import face_privacy as FP
        if not hasattr(self, "track"):
            raise ValueError("Analyze the face before applying its mask")
        index = int(math.floor((self.start + t - self.track["start"]) * self.track["fps"] + 1e-6))
        if not 0 <= index < len(self.track["boxes"]):
            raise ValueError("Face track does not cover this frame")
        for box in [self.track["boxes"][index], *self.track.get("secondary", {}).get(str(index), [])]:
            FP.cover(img, box, self.p.get("style", "mosaic"), float(self.p.get("margin", 1.65)))
        return img


class SkinSmooth(Layer):
    """``portrait-retouch``: face-tracked skin smoothing (or beauty) on the source frame, before any canvas work
    (vstudio.retouch.VideoRetoucher: temporally stable masks, texture kept). One tracker per instance; frames
    come in order. No face / no face model on this machine: the frame passes through untouched."""
    camera = True

    def __init__(self, inst, W, H, safe=None):
        super().__init__(inst, W, H, safe)
        self.rt = None

    def draw(self, img, t, dur):
        if self.rt is None:
            from vstudio import retouch as RT
            self.rt = RT.VideoRetoucher(RT.video_knobs(self.p.get("strength") or 0.5, self.p.get("mode") or "skin"))
        img[:] = self.rt(img, t)
        return img

    def close(self):
        if self.rt is not None:
            self.rt.close()


class Progress(Layer):
    """Whole-clip chapter progress bar; ``draw`` gets the edited clock via ``t`` (instance starts at 0)."""

    def __init__(self, inst, W, H, safe=None):
        super().__init__(inst, W, H, safe)
        self.total = None
        self.chapters = inst.get("_chapters_edit") or []
        self._cache = {}

    def draw(self, img, t, dur):
        total = dur or 1.0
        chs = self.chapters or [(0.0, total, "")]
        q = round(t * 10) / 10.0
        if q not in self._cache:
            if len(self._cache) > 64:
                self._cache.clear()
            x0, x1 = int(self.safe[0]), int(self.safe[2])
            try:
                strip = O.progress_bar(chs, q, total, style=self.p.get("style"), width=self.W, x0=x0, x1=x1,
                                       theme=self.p.get("theme"))
            except Exception:  # noqa: BLE001  (labels that do not fit: a plain bar)
                strip = O.progress_bar([(0.0, total, "")], q, total, style="classic", width=self.W, x0=x0, x1=x1)
            self._cache[q] = np.asarray(strip.convert("RGBA"))
        a = self._cache[q]
        y = float(self.p.get("y") or 0.9) * self.H - a.shape[0] / 2
        y = min(max(y, self.safe[1]), self.safe[3] - a.shape[0])
        D.alpha_paste(img, a, (0, y), bgr=True)
        return img


class _Animated(ImageLayer):
    """An ImageLayer whose image changes with time (``frame_image(t)``), cached on a quantised clock."""
    steps = 24

    def frame_image(self, t):
        raise NotImplementedError

    def image(self):
        return self.frame_image(99.0)

    def draw(self, img, t, dur):
        if not hasattr(self, "rgba"):
            self.setup()                              # position from the final (largest) image
            self._frames = {}
        q = min(self.steps, int(t * self.steps / max(0.05, self.span())))
        if q not in self._frames:
            im = self.frame_image(q * self.span() / self.steps)
            mw = self.safe[2] - self.safe[0]
            if im.width > mw:
                k = mw / im.width
                im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.LANCZOS)
            self._frames[q] = np.asarray(im.convert("RGBA"))
        s, op, dy = anim_state(self.anim(), t, dur)
        if op <= 0.01:
            return img
        D.alpha_paste(img, self._frames[q], (self.cx, self.cy + dy * self.H), opacity=op, center=True, bgr=True)
        return img

    def span(self):
        return 1.0


class MarkerSweep(_Animated):
    """A line of text; the marker under the keyword sweeps in after the line has risen in."""

    def span(self):
        return float(self.p.get("sweep") or 0.45) + 0.25

    def frame_image(self, t):
        T = TH.current()
        size = max(14, int(float(self.p.get("size") or 0.06) * min(self.W, self.H)))
        sw = min(1.0, max(0.0, (t - 0.2) / float(self.p.get("sweep") or 0.45)))
        surf = self.p.get("surface") or "auto"
        im = O.marker_line(str(self.p["text"]), size, sweep=TH.ease(T, sw), max_w=int(self.W * 0.84), align="center")
        if surf == "card" or surf == "auto":
            pad = int(size * 0.5)
            card = D.rounded_rect((im.width + 2 * pad, im.height + pad), int(T["radius"] * self.u),
                                  TH.rgb(T, "card") + (int(255 * T["card_alpha"]),))
            card.alpha_composite(im, (pad, pad // 2))
            return _shadow(card, self.u, T)
        return im


class ChapterRule(_Animated):
    def span(self):
        return 0.7

    def frame_image(self, t):
        T = TH.current()
        p = TH.ease(dict(motion=dict(overshoot=False)), t / 0.6)
        idx = self.p.get("index")
        return O.chapter_rule(str(self.p["label"]), str(self.p.get("title") or "") or None,
                              width=int(self.W * float(self.p.get("width") or 0.6)), progress=p, scale=self.u,
                              surface="video", index=None if idx is None else int(idx), theme=T["name"])


class NumberCounter(_Animated):
    steps = 30

    def span(self):
        return float(self.p.get("count") or 0.9)

    def frame_image(self, t):
        size = max(20, int(float(self.p.get("size") or 0.12) * min(self.W, self.H)))
        v = self.p.get("value") or 0
        return O.counter(v, t, label=self.p.get("label") or None, size=size, dur=self.span(),
                         prefix=self.p.get("prefix") or "", suffix=self.p.get("suffix") or "", surface="video")


class LowerThird(ImageLayer):
    anim_default = "slide"

    def image(self):
        im = O.lower_third(str(self.p["name"]), self.p.get("role") or None,
                           scale=self.oscale * 0.7 * float(self.p.get("scale") or 1.0))
        return _shadow(im, self.u)


LAYERS = {"media-insert": MediaInsert, "privacy-sticker": FaceMask, "pop-words": PopWords, "stacking-stamps": Stamp, "quote-card": QuoteCard, "callout-bubble": Callout,
          "notes-panel": Notes, "explanation-card": ExplanationCard, "overlay-images": Sticker, "badge": Badge, "red-box": RedBox,
          "chapter-card": ChapterCard, "punch-in": PunchIn, "progress-bar-pil": Progress,
          "marker-sweep": MarkerSweep, "chapter-rule": ChapterRule, "number-counter": NumberCounter,
          "lower-third": LowerThird, "portrait-retouch": SkinSmooth}


def make_layer(inst, W, H, safe=None):
    cls = LAYERS.get(inst["effect"])
    return cls(inst, W, H, safe) if cls else None


# --------------------------------------------------------------------------- thumbnails
def _sample_bg(W, H):
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    x = np.linspace(0, 1, W, dtype=np.float32)[None, :, None]
    a = np.array([60, 48, 40], np.float32)
    b = np.array([120, 96, 70], np.float32)
    img = a + (b - a) * (0.6 * y + 0.4 * x)
    img = np.broadcast_to(img, (H, W, 3)).copy()
    # a soft "face" disc so camera / box effects read
    yy, xx = np.mgrid[0:H, 0:W]
    m = ((xx - W * 0.5) ** 2 / (W * 0.18) ** 2 + (yy - H * 0.38) ** 2 / (H * 0.12) ** 2) < 1
    img[m] = img[m] * 0.5 + np.array([150, 170, 200], np.float32) * 0.5
    return np.clip(img, 0, 255).astype(np.uint8)


def thumbnail(eid, out, size=(360, 640)):
    """A sample frame (BGR canvas ``size``) with one instance of the effect at the middle of its window ->
    PNG ``out``. Audio / timeline effects get a labelled card. Cached: an existing file is reused."""
    k = resolve(eid)
    if os.path.exists(out) and os.path.getsize(out) > 0:
        return out
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    W, H = size
    s = SPECS[k]
    img = _sample_bg(W, H)
    if k in LAYERS and k != "media-insert" and not (s["kind"] == "look"):          # a look needs a real face: a labelled card
        params, _ = validate(k, dict(s.get("sample") or {}))
        inst = dict(effect=k, params=params, start=0.0, end=4.0)
        if k == "progress-bar-pil":
            inst["_chapters_edit"] = [(c["start"], c["end"], c["label"]) for c in params["chapters"]]
            make_layer(inst, W, H).draw(img, 6.0, 12.0)
        else:
            dur = s["default_dur"] or 2.0
            make_layer(inst, W, H).draw(img, dur * 0.6 if k != "punch-in" else 1.0, dur)
        im = Image.fromarray(img[..., ::-1])
    else:
        im = Image.fromarray(img[..., ::-1]).convert("RGBA")
        f = D.load_font("cjk-bold", int(W * 0.1))
        lab = D.text_layer(s["zh"], f, stroke=3)
        im.alpha_composite(lab, ((W - lab.width) // 2, (H - lab.height) // 2))
        im = im.convert("RGB")
    im.save(out)
    return out
