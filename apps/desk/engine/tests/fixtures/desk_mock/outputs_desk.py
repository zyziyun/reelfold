"""The test engine's clip editor: the desk's own copy of the output edit model (op vocabulary, step undo / redo,
revert, chat transcript, rule proposals) over a state file in <DESK_DATA_DIR>/outputs. It cannot encode: a render
or an export walks its stages and answers with the clip's own files, and no render is recorded (the clip keeps
playing its original). Tests only (mock mode and the sidecar tests that need an editor without the engine); the
product sidecar edits through the engine (desk_engine.outputs), which this mirrors in shape.
"""
import hashlib
import json
import os
import re
import time

from desk_engine.common import need, read_json, write_json
from desk_engine.outputs import (TURN_RE, EngineMessage, Outputs, _check_context, _clean_turn, _m, _public_turn,
                                 _targets, validate_ops)

# ------------------------------------------------------------------ effects catalogue (desk copy of the engine's)
def _num(default, lo, hi, zh):
    return dict(type="number", default=default, minimum=lo, maximum=hi, **{"x-zh": zh})


def _str(default, zh, enum=None, required=False, fmt=None):
    d = dict(type="string", default=default, **{"x-zh": zh})
    if enum:
        d["enum"] = enum
    if required:
        d["required"] = True
    if fmt:
        d["format"] = fmt
    return d


EFFECTS = [
    dict(id="pop-words", label=dict(en="Pop word", zh="弹出大字"), category="text", stage="frame", default_dur=1.2,
         description=dict(en="Big stroked word with a bounce", zh="一个大字 / 短词带描边弹出（重点词）"),
         params=dict(text=_str("", "文字", required=True), color=_str(None, "颜色", fmt="color"),
                     size=_num(0.11, 0.04, 0.25, "字号"), anim=_str("pop", "动画", ["pop", "slam", "slide", "fade", "none"]))),
    dict(id="stacking-stamps", label=dict(en="Stamp", zh="印章"), category="highlight", stage="frame", default_dur=1.5,
         description=dict(en="A stamp slams in (tested / key point)", zh="白底描边印章砸入（亲测 / 划重点）"),
         params=dict(text=_str("", "文字", required=True), angle=_num(8, -30, 30, "角度"), scale=_num(1.0, 0.4, 3.0, "大小"))),
    dict(id="punch-in", label=dict(en="Punch-in zoom", zh="推镜放大"), category="camera", stage="frame", default_dur=3.0,
         description=dict(en="Scales up for a window, then back", zh="画面缓推放大一段时间再回来（强调一句话）"),
         params=dict(scale=_num(1.14, 1.02, 1.4, "放大倍数"), hold=_str("return", "结束方式", ["return", "stay"]))),
    dict(id="quote-card", label=dict(en="Quote card", zh="金句卡"), category="text", stage="frame", default_dur=3.0,
         description=dict(en="A card with a key sentence", zh="一张金句卡片"),
         params=dict(text=_str("", "文字", required=True), speaker=_str("", "说话人"))),
    dict(id="callout-bubble", label=dict(en="Callout", zh="标注气泡 / 箭头"), category="highlight", stage="frame",
         default_dur=2.5, description=dict(en="A bubble with an arrow", zh="带箭头的标注气泡"),
         params=dict(text=_str("", "文字", required=True))),
    dict(id="chapter-card", label=dict(en="Chapter card", zh="章节卡"), category="structure", stage="frame",
         default_dur=1.5, description=dict(en="A chapter title card", zh="章节标题卡"),
         params=dict(title=_str("", "标题", required=True))),
    dict(id="notes-panel", label=dict(en="Notes panel", zh="记笔记面板"), category="text", stage="frame", default_dur=4.0,
         description=dict(en="Key points on a side card", zh="屏幕一侧出现要点卡片"),
         params=dict(title=_str("", "标题"), bullets=_str("", "要点（一行一条）"))),
    dict(id="overlay-images", label=dict(en="Sticker / tag", zh="贴纸 / 标签"), category="highlight", stage="frame",
         default_dur=2.0, description=dict(en="A sticker, tag or badge", zh="贴纸、标签或角标"),
         params=dict(text=_str("", "文字"), style=_str("tag", "样式", ["tag", "chip", "badge", "star", "image"]))),
    dict(id="badge", label=dict(en="Corner badge", zh="角标"), category="highlight", stage="frame", default_dur=3.0,
         description=dict(en="A small corner label (e.g. picked)", zh="角落里的小标签（如「精选」）"),
         params=dict(text=_str("精选", "文字"))),
    dict(id="red-box", label=dict(en="Highlight box", zh="框选高亮"), category="highlight", stage="frame",
         default_dur=2.0, description=dict(en="A box around the key part", zh="一个框圈出画面里的重点"),
         params=dict(color=_str("#FF3B30", "颜色", fmt="color"))),
    dict(id="progress-bar-pil", label=dict(en="Progress bar", zh="进度条"), category="structure", stage="frame",
         default_dur=0, whole=True, description=dict(en="A progress bar with chapters", zh="底部进度条，可带章节"),
         params=dict(style=_str("line", "样式", ["line", "chapters"]))),
    dict(id="sfx-placement", label=dict(en="Sound effect", zh="音效"), category="audio", stage="audio", default_dur=0.5,
         description=dict(en="A short sound effect", zh="一个短音效"),
         params=dict(name=_str("ding", "音效", ["ding", "whoosh", "pop", "click"]), gain=_num(0.0, -24, 6, "音量"))),
    dict(id="music-bed", label=dict(en="Background music", zh="背景音乐"), category="audio", stage="audio",
         default_dur=0, whole=True, description=dict(en="Music under the voice, ducked", zh="人声下面的背景音乐，自动压低"),
         params=dict(duck_db=_num(-12, -30, 0, "压低"))),
    dict(id="xfade-joins", label=dict(en="Transition", zh="转场"), category="transition", stage="timeline",
         default_dur=0.4, description=dict(en="A transition at a cut", zh="剪切点的转场"),
         params=dict(transition=_str("fade", "转场", ["fade", "flash", "dip", "slide"]))),
    dict(id="end-fade", label=dict(en="End fade", zh="结尾淡出"), category="transition", stage="timeline",
         default_dur=0, whole=True, description=dict(en="Fade out at the end", zh="结尾淡出"),
         params=dict(duration=_num(0.8, 0.2, 3.0, "时长"))),
    dict(id="morph-cuts", label=dict(en="Smooth jump cuts", zh="平滑跳剪"), category="transition", stage="timeline",
         default_dur=0, whole=True,
         description=dict(en="A few interpolated frames where the speaker barely moved across a jump cut; shot changes "
                             "and bigger moves stay clean cuts",
                          zh="口播跳剪处人几乎没动时用几帧补帧平滑过渡；换机位 / 动作大的保持干净硬切"),
         params=dict(max_move=_num(0.06, 0.02, 0.15, "动作幅度上限"))),
    dict(id="vlog-grade", label=dict(en="Colour grade", zh="调色"), category="grade", stage="timeline", default_dur=0,
         whole=True, description=dict(en="Warmer, punchier colour", zh="更暖、更有层次的色调"),
         params=dict(sat=_num(1.1, 0.5, 1.6, "饱和度"), warm=_num(0.1, -0.5, 0.5, "暖色"))),
    dict(id="portrait-retouch", label=dict(en="Skin smoothing", zh="磨皮美颜"), category="grade", stage="frame",
         default_dur=0, whole=True,
         description=dict(en="Face-tracked skin smoothing that keeps texture; beauty adds brighter eyes and light makeup",
                          zh="跟踪人脸磨皮，保留皮肤纹理；美颜模式再加提亮眼睛和淡妆"),
         params=dict(strength=_num(0.5, 0.1, 1.0, "强度"), mode=_str("skin", "模式", ["skin", "beauty"]))),
]
EFFECT_BY_ID = {e["id"]: e for e in EFFECTS}
ALIASES = {"pop-word": "pop-words", "弹字": "pop-words", "弹出大字": "pop-words", "印章": "stacking-stamps",
           "推近": "punch-in", "progress-bar": "progress-bar-pil", "进度条": "progress-bar-pil",
           "磨皮": "portrait-retouch", "美颜": "portrait-retouch", "skin": "portrait-retouch", "beauty": "portrait-retouch",
           "平滑跳剪": "morph-cuts", "跳剪": "morph-cuts", "morph": "morph-cuts", "smooth-cuts": "morph-cuts"}




def _wants_morph(text):
    """平滑跳剪 / "smooth the jump cuts" / 跳剪太生硬 / "morph cut" (the engine's wants_morph_cuts phrases)."""
    t = text or ""
    return bool(re.search(r"morph[ -]?cuts?", t, re.I) or
                (re.search(r"跳剪|跳切|jump[ -]?cuts?|剪辑点", t, re.I) and
                 re.search(r"平滑|顺滑|丝滑|自然|生硬|突兀|太跳|smooth|morph|jarring|harsh|abrupt|seamless", t, re.I)))


# ------------------------------------------------------------------ the desk implementation (same vocabulary)
def _new_state():
    return dict(trim=[None, None], cuts=[], speed=1.0, captions=dict(enabled=False, style={}, overrides={}, removed=[],
                                                                       added=[], placement=None),
                title=None, effects=[], cover=None, exports=[], seq=0)


def apply_op(state, o, base):
    """One op on the desk state -> (describe, value). Raises EngineMessage like the engine would."""
    op = o["op"]
    if op in ("voiceover", "voiceover_remove"):     # new speech is made by the engine (its TTS and mix)
        raise EngineMessage(_m("voiceover-needs-engine", "a voice-over is made by the engine (it is not running)",
                               "旁白需要引擎来生成（引擎没有运行）"))
    dur = base["duration"] or 1e9
    mode = base["mode"]

    def t_(v, name):
        if v is None:
            return None
        if not (0 <= float(v) <= dur + 0.05):
            raise EngineMessage(_m("bad-time", f"{name} is outside the clip", f"{name} 超出成片长度", field=name))
        return round(float(v), 3)
    if op == "trim":
        a, z = t_(o.get("start"), "start"), t_(o.get("end"), "end")
        if a is not None and z is not None and z - a < 0.5:
            raise EngineMessage(_m("too-short", "the kept part is too short", "保留的部分太短"))
        state["trim"] = [a, z]
        return _m("op-trim", f"trim to {a or 0:g}s - {z if z is not None else dur:g}", "裁剪首尾", start=a, end=z), None
    if op == "cut":
        said = ""
        if o.get("words") is not None or o.get("gap") is not None:
            r = word_cut(base.get("words") or [], o)
            a, z, said = r["start"], r["end"], r["said"]
        else:
            a, z = t_(o.get("start"), "start"), t_(o.get("end"), "end")
        if a is None or z is None or z - a < 0.05:
            raise EngineMessage(_m("bad-time", "end must be after start", "结束要晚于开始"))
        state["cuts"] = sorted(state["cuts"] + [dict(start=a, end=z, why=o.get("why") or "")], key=lambda c: c["start"])
        kept = sum(y - x for x, y in segments(state, dur if dur < 1e8 else z + 1))
        if kept < 1.0:
            raise EngineMessage(_m("too-short", f"only {kept:.2f}s would be left", f"只剩 {kept:.2f} 秒",
                                   kept_s=round(kept, 3), min_s=1.0))
        return _m("op-cut", f"cut {a:g}s - {z:g}s", f"剪掉 {a:g}–{z:g} 秒", start=a, end=z, why=o.get("why") or "",
                  said=said), dict(cut=[a, z], words=said)
    if op == "cut_remove":
        i = o.get("index")
        if not isinstance(i, int) or not 0 <= i < len(state["cuts"]):
            raise EngineMessage(_m("unknown-cut", "no such cut", "没有这处剪切", index=i))
        c = state["cuts"].pop(i)
        return _m("op-cut-remove", f"restore {c['start']:g}s - {c['end']:g}s", "恢复一处剪切", index=i), None
    if op == "speed":
        v = float(o.get("value") or 1.0)
        if not 0.5 <= v <= 2.5:
            raise EngineMessage(_m("bad-param", "speed: 0.5-2.5", "速度：0.5–2.5", field="value"))
        state["speed"] = v
        return _m("op-speed", f"speed {v:g}x", f"速度 {v:g} 倍", value=v), None
    if op in ("caption_text", "captions"):
        if mode != "pipeline":
            raise EngineMessage(_m("captions-not-ours", "burned-in captions cannot be changed",
                                   "字幕已经烧进画面，不能改字"))
        if op == "captions":
            state["captions"]["enabled"] = bool(o.get("enabled"))
            return _m("op-captions", "captions on" if o.get("enabled") else "captions off", "字幕开关"), None
        cue, text = o.get("cue"), (o.get("text") or "").strip()
        if not text:
            raise EngineMessage(_m("empty-text", "the caption is empty", "字幕是空的"))
        if not any(str(c["id"]) == str(cue) for c in base["captions"]):
            raise EngineMessage(_m("unknown-cue", "no such caption", "没有这条字幕", cue=cue))
        state["captions"]["overrides"][str(cue)] = text
        return _m("op-caption-text", "edit a caption", "改字幕", cue=cue), None
    if op == "caption_style":
        st = o.get("style") if isinstance(o.get("style"), dict) else {}
        clean = {}
        for k, v in st.items():
            if k == "size" and isinstance(v, (int, float)):
                clean[k] = min(1.8, max(0.6, float(v)))
            elif k in ("color", "highlight", "stroke_color", "box_color") and isinstance(v, str) and \
                    re.match(r"^#[0-9A-Fa-f]{6}$", v):
                clean[k] = v
            elif k == "position" and v in ("bottom", "middle", "top"):
                clean[k] = v
            elif k == "keywords" and isinstance(v, list):
                clean[k] = [str(x)[:30] for x in v[:20]]
            elif k == "stroke" and isinstance(v, (int, float)) and not isinstance(v, bool):
                clean[k] = min(8.0, max(0.0, float(v)))
            elif k == "box" and isinstance(v, bool):
                clean[k] = v
        state["captions"]["style"].update(clean)
        return _m("op-caption-style", "caption style", "字幕样式"), (dict(warning="style-added-only")
                                                                  if mode != "pipeline" else None)
    if op == "caption_add" and o.get("from_transcript"):
        words = [w for w in base.get("words", []) if o.get("start", 0) <= (w["t"] + w["te"]) / 2 <= o.get("end", float("inf"))]
        if not words:
            raise EngineMessage(_m("no-words", "no speech in that range", "这段没有语音"))
        for w in words:
            result = apply_op(state, dict(op="caption_add", start=w["t"], end=w["te"], text=w["w"]), base)
        return result
    if op == "caption_add":
        a, z = t_(o.get("start"), "start"), t_(o.get("end"), "end")
        text = (o.get("text") or "").strip()
        if not text or a is None or z is None:
            raise EngineMessage(_m("empty-text", "the caption is empty", "字幕是空的"))
        cid = o.get("id") if isinstance(o.get("id"), str) and re.match(r"^a\d{1,4}$", o["id"]) else \
            f"a{max([0] + [int(x['id'][1:]) for x in state['captions']['added'] if x['id'][1:].isdigit()]) + 1}"
        state["captions"]["added"].append(dict(id=cid, start=a, end=z, text=text[:200]))
        return _m("op-caption-add", f"add a caption at {a:g}s", f"在 {a:g} 秒加字幕", start=a, end=z), dict(id=cid)
    if op == "caption_remove":
        cue = str(o.get("cue"))
        before = len(state["captions"]["added"])
        state["captions"]["added"] = [c for c in state["captions"]["added"] if c["id"] != cue]
        if len(state["captions"]["added"]) == before:
            if mode != "pipeline":
                raise EngineMessage(_m("captions-not-ours", "burned-in captions cannot be removed", "烧进画面的字幕不能删"))
            state["captions"]["removed"].append(cue)
        return _m("op-caption-remove", "remove a caption", "删一条字幕", cue=cue), None
    if op == "caption_placement":
        if mode == "pipeline":
            raise EngineMessage(_m("placement-pipeline", "placement is for finished files only", "只有成片才需要设置字幕位置"))
        state["captions"]["placement"] = dict(mode=o.get("mode") or "mask")
        return _m("op-caption-placement", "caption placement", "字幕位置"), None
    if op == "title":
        txt = (o.get("text") or "").strip()
        state["title"] = dict(text=txt[:60], sub=(o.get("sub") or "")[:60]) if txt else None
        return _m("op-title", "title band" if txt else "remove the title band", "标题条" if txt else "去掉标题条",
                  text=txt), None
    if op == "theme":                                 # the design theme (engine vstudio.theme); the desk only records it
        name = o.get("theme") if isinstance(o.get("theme"), str) else None
        if name and not re.match(r"^[\w-]{1,24}$", name):
            raise EngineMessage(_m("unknown-theme", f"unknown theme {name}", f"未知的配色主题 {name}", theme=name))
        state["theme"] = name
        return _m("op-theme", f"theme {name or 'default'}", f"配色主题：{name or '默认'}", theme=name), None
    if op == "effect_add":
        eid = ALIASES.get(o["effect"], o["effect"])
        fx = EFFECT_BY_ID.get(eid)
        if not fx:
            raise EngineMessage(_m("unknown-effect", f"unknown effect {o['effect']}", f"没有这个效果：{o['effect']}",
                                   effect=o["effect"]))
        a = t_(o.get("start") or 0, "start")
        z = o.get("end")
        z = t_(min(float(z), dur), "end") if z is not None else \
            round(min(dur, a + float(o.get("duration") or fx["default_dur"] or 0)), 3)
        params = {}
        for k, sch in fx["params"].items():
            v = (o.get("params") or {}).get(k, sch.get("default"))
            if sch.get("type") == "number" and v is not None:
                v = min(sch["maximum"], max(sch["minimum"], float(v)))
            if sch.get("enum") and v not in sch["enum"]:
                v = sch.get("default")
            params[k] = v
        missing = [k for k, sch in fx["params"].items() if sch.get("required") and not params.get(k)]
        if missing:
            raise EngineMessage(_m("bad-param", f"{missing[0]} is required",
                                   f"需要填写{fx['params'][missing[0]]['x-zh']}", field=missing[0]))
        state["seq"] += 1
        fid = o.get("id") or f"fx{state['seq']}"
        if any(e["id"] == fid for e in state["effects"]):
            raise EngineMessage(_m("duplicate-effect", "duplicate effect id", "效果编号重复", id=fid))
        state["effects"].append(dict(id=fid, effect=eid, start=a, end=max(a, z), params=params))
        return _m("op-effect-add", f"add {fx['label']['en']} at {a:g}s", f"在 {a:g} 秒加{fx['label']['zh']}",
                  effect=eid, start=a, end=z), dict(id=fid)
    if op in ("effect_update", "effect_remove"):
        e = next((x for x in state["effects"] if x["id"] == o.get("id")), None)
        if not e:
            raise EngineMessage(_m("unknown-effect-instance", "no such effect", "没有这个效果", id=o.get("id")))
        if op == "effect_remove":
            state["effects"] = [x for x in state["effects"] if x is not e]
            return _m("op-effect-remove", "remove an effect", "删掉一个效果", id=e["id"], effect=e["effect"]), None
        if o.get("shift") is not None:
            sh = float(o["shift"])
            e["start"], e["end"] = round(e["start"] + sh, 3), round(e["end"] + sh, 3)
        if o.get("start") is not None:
            e["start"] = t_(o["start"], "start")
        if o.get("end") is not None:
            e["end"] = t_(o["end"], "end")
        if isinstance(o.get("params"), dict):
            e["params"] = dict(e["params"], **{k: v for k, v in o["params"].items() if k in e["params"]})
        return _m("op-effect-update", "change an effect", "调整效果", id=e["id"], effect=e["effect"]), None
    if op == "cover":
        if o.get("clear"):
            state["cover"] = None
        else:
            state["cover"] = dict(t=t_(o.get("t") or 0, "t"), text=(o.get("text") or "")[:60], style=o.get("style") or "card")
        return _m("op-cover", "new cover", "换封面", t=(state["cover"] or {}).get("t")), None
    if op in ("export_add", "export_remove"):
        tg = o["target"]
        state["exports"] = [x for x in state["exports"] if x["target"] != tg]
        if op == "export_add":
            state["exports"].append(dict(target=tg, layout=o.get("layout") or "auto"))
        return _m(f"op-{op.replace('_', '-')}", f"{'add' if op == 'export_add' else 'remove'} {tg}",
                  f"{'加' if op == 'export_add' else '去掉'} {tg} 版本", target=tg), None
    if op == "loudness":
        return _m("op-loudness", "loudness", "响度", lufs=o.get("lufs")), None
    if op == "reset":
        state.clear()
        state.update(_new_state())
        return _m("op-reset", "back to the original", "恢复原片"), None
    raise EngineMessage(_m("unknown-op", f"unknown op {op}", f"不认识的操作 {op}", op=op))


# ------------------------------------------------------------------ transcript editing (cut by words, marks, EDL)
FILLERS = {"嗯", "呃", "啊", "额", "那个", "就是", "对吧", "怎么说", "um", "uh", "erm", "uhm", "euh", "bah"}
PUNCT = "，。、！？,.!?;；:：「」“”\"'（）()…—- "


def words_sig(words):
    """Signature of a word list (the engine's ``words_sig``): a cut by word index is refused when it changed."""
    rows = [[w["w"], round(float(w["t"]), 3), round(float(w["te"]), 3)] for w in words or []]
    return hashlib.sha1(json.dumps(rows, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:10]


def _join(ws):
    """Words as one line, spaced like the engine's transcript ("posts. Hi", "basically, the"; Chinese runs together)."""
    from vstudio.cleanup import join_words
    return join_words(ws)


def word_cut(W, o):
    """``cut`` by word indices (``words: [i0, i1]``) or a pause (``gap: i`` keeps ``keep`` s of the silence after word i)
    -> {start, end, said}. Edges sit between words (never inside the next / previous kept word)."""
    if o.get("sig") and o["sig"] != words_sig(W):
        raise EngineMessage(_m("stale-words", "the transcript changed since you selected these words; select again",
                               "文字稿已更新，请重新选择", expected=o["sig"], got=words_sig(W)))
    if o.get("gap") is not None:
        i = o["gap"]
        if not 0 <= i < len(W) - 1:
            raise EngineMessage(_m("bad-param", "gap: no such pause", "没有这个停顿", name="gap"))
        keep = float(o.get("keep") if o.get("keep") is not None else 0.25)
        a, z = W[i]["te"] + keep / 2, W[i + 1]["t"] - keep / 2
        if z - a < 0.05:
            raise EngineMessage(_m("bad-param", "that pause is already short", "这个停顿已经很短了", name="gap"))
        return dict(start=round(a, 3), end=round(z, 3), said="")
    i0, i1 = o["words"]
    if not (0 <= i0 <= i1 < len(W)):
        raise EngineMessage(_m("bad-param", "words: outside the transcript", "选中的词超出了文字稿", name="words"))
    lo = W[i0 - 1]["te"] + 0.01 if i0 > 0 else 0.0
    hi = W[i1 + 1]["t"] - 0.01 if i1 + 1 < len(W) else W[i1]["te"] + 0.3
    a = max(lo, W[i0]["t"] - 0.03)
    z = min(hi, W[i1]["te"] + 0.03)
    if z - a < 0.03:
        raise EngineMessage(_m("cut-no-word", "there is no whole word in that selection", "这个区间里没有完整的词"))
    return dict(start=round(a, 3), end=round(z, 3), said=_join(W[i0:i1 + 1]))


def segments(state, dur):
    """Kept source ranges: trim minus cuts (the engine's ``segments``: pieces under 40 ms dropped)."""
    tr = state.get("trim") or [None, None]
    segs = [[float(tr[0] if tr[0] is not None else 0.0), float(tr[1] if tr[1] is not None else dur)]]
    for c in state.get("cuts") or []:
        ca, cb = float(c["start"]), float(c["end"])
        nxt = []
        for x, y in segs:
            if cb <= x or ca >= y:
                nxt.append([x, y])
                continue
            if ca > x:
                nxt.append([x, ca])
            if cb < y:
                nxt.append([cb, y])
        segs = nxt
    return [[round(x, 3), round(y, 3)] for x, y in segs if y - x > 0.04]


def kept_len(segs, a, b):
    return sum(max(0.0, min(y, b) - max(x, a)) for x, y in segs)


def marks(W):
    """Fillers (嗯 / 那个 / um ...), pauses over 0.6 s and low-confidence words of a transcript, for the transcript's
    filter chips: [{kind, i0, i1, text, save_s, group}]."""
    out = []
    for i, w in enumerate(W or []):
        tok = (w.get("w") or "").strip(PUNCT).lower()
        if tok in FILLERS:
            out.append(dict(kind="filler", i0=i, i1=i, text=w["w"].strip(PUNCT), save_s=round(max(0.1, w["te"] - w["t"]), 1),
                            group=tok))
        if w.get("p") is not None and float(w["p"]) < 0.5:
            out.append(dict(kind="lowconf", i0=i, i1=i, text=w["w"], save_s=0, group="lowconf"))
        if i + 1 < len(W):
            gap = W[i + 1]["t"] - w["te"]
            if gap > 0.6:
                out.append(dict(kind="pause", i0=i, i1=i + 1, text=f"{gap:.1f}s", save_s=round(gap - 0.25, 1),
                                group="pause"))
        if len(out) >= 500:
            break
    return out


def retime(state, base, cut_ops):
    """What a transcript cut does to the rest of the clip (desk implementation of the engine's re-timing): effects
    fully cut / left under 0.4 s are removed (ops), partly cut ones shortened; captions of a pipeline clip that are
    fully cut are removed, partly cut ones shortened. -> (extra ops, retimed summary)."""
    dur = base["duration"] or 0
    segs = segments(state, dur)
    cuts = [(c["start"], c["end"]) for c in cut_ops]
    first = min((a for a, _ in cuts), default=None)
    extra, removed, trimmed, sfx = [], [], [], 0
    by = {x["id"]: x for x in EFFECTS}
    for e in state["effects"]:
        if e["effect"] in ("music-bed", "end-fade", "vlog-grade", "progress-bar-pil", "xfade-joins", "portrait-retouch",
                           "morph-cuts"):
            continue
        lab = (by.get(e["effect"]) or {}).get("label") or dict(en=e["effect"], zh=e["effect"])
        before = max(0.0, e["end"] - e["start"])
        kept = kept_len(segs, e["start"], e["end"])
        hit = any(a < e["end"] and b > e["start"] for a, b in cuts)
        if not hit:
            continue
        if e["effect"] == "sfx-placement" and any(a <= e["start"] <= b for a, b in cuts):
            extra.append(dict(op="effect_remove", id=e["id"]))
            sfx += 1
        elif kept < 0.4:
            extra.append(dict(op="effect_remove", id=e["id"]))
            removed.append(dict(id=e["id"], effect=e["effect"], label=lab))
        elif kept < before - 0.05:
            trimmed.append(dict(id=e["id"], effect=e["effect"], label=lab, from_s=round(before, 1), to_s=round(kept, 1)))
    caps = dict(retimed=0, shortened=0, removed=0)
    if base["mode"] == "pipeline":
        gone = set(state["captions"]["removed"])
        for c in base["captions"]:
            if c["id"] in gone:
                continue
            s, z = float(c["start"]), float(c["end"])
            kept = kept_len(segs, s, z)
            if first is not None and z > first:
                caps["retimed"] += 1
            if kept < 0.05:
                extra.append(dict(op="caption_remove", cue=c["id"]))
                caps["removed"] += 1
            elif kept < (z - s) - 0.05:
                caps["shortened"] += 1
    targets = ["primary"] + [x["target"] for x in state.get("exports") or []]
    return extra, dict(captions=caps, effects=dict(trimmed=trimmed, removed=removed), sfx_removed=sfx, targets=targets)


def _desk_turn_add(st, clean):
    chat = st.setdefault("chat", [])
    t = dict(clean, id=f"t{len(chat) + 1}-{hashlib.sha1(f'{time.time()}{len(chat)}'.encode()).hexdigest()[:4]}",
             at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    t.setdefault("role", "user")
    t.setdefault("status", "note")
    chat.append(t)
    del chat[:-500]
    return t


def _patch_turn(st, turn_id, patch):
    for t in st.get("chat") or []:
        if t.get("id") == turn_id:
            t.update(patch)
            return t
    raise EngineMessage(_m("unknown-turn", "no such chat turn", "没有这条对话", turn=turn_id))


def _reverted_ids(steps):
    dead = set()
    for s_ in reversed(steps):
        if s_["id"] not in dead and s_.get("revert_of"):
            dead.add(s_["revert_of"])
    return dead


def _replay(st, base):
    """The state from the first step's starting point through every active step (reverted ones skipped); ids
    recorded with the ops, so later steps still find their effects / captions."""
    steps = st["steps"]
    work = json.loads(json.dumps(steps[0]["before"])) if steps and steps[0].get("before") else _new_state()
    seq = max([st["state"].get("seq", 0)] + [x.get("before", {}).get("seq", 0) for x in steps])
    dead = _reverted_ids(steps)
    for x in steps:
        if x["id"] in dead or x.get("revert_of"):
            continue
        for o in x["ops"]:
            apply_op(work, o, base)
    work["seq"] = max(work.get("seq", 0), seq)
    return work


# ------------------------------------------------------------------ rule-based proposals (no model)
def _find_word(words, needle):
    """Where the transcript (joined) contains ``needle`` -> (start, end) seconds. Words are joined without spaces,
    so the needle is too ("So basically" finds the words So / basically,)."""
    needle = re.sub(r"\s+", "", needle or "")
    if not needle:
        return None
    joined, idx = "", []
    for i, w in enumerate(words):
        for _ch in w["w"]:
            idx.append(i)
        joined += w["w"]
    k = joined.find(needle)
    if k < 0:
        k = joined.find(needle[: max(2, len(needle) // 2)])
        if k < 0:
            return None
        needle = needle[: max(2, len(needle) // 2)]
    a, z = idx[k], idx[min(len(idx) - 1, k + len(needle) - 1)]
    return words[a]["t"], words[z]["te"]


def propose(doc, prompt, context=None):
    """Natural language -> {summary, proposals [{id, op, describe, why}], warnings} over the clip's transcript. The
    engine's model (``output ai``) replaces this; these rules cover the common asks when no model answers."""
    p = prompt.strip()
    words = doc.get("words") or []
    dur = doc.get("duration") or (words[-1]["te"] if words else 0)
    props, warnings = [], []
    quoted = re.findall(r"[「“\"『']([^」”\"』']{1,40})[」”\"』']", p)

    def add(op, d, why):
        props.append(dict(id=f"p{len(props) + 1}", op=op, describe=d, why=why))

    ctx = context or {}
    rng = ctx.get("range")
    fx = next((x for x in doc.get("effects") or [] if x.get("id") == ctx.get("effect")), None)
    if fx:                                                 # an effect card is open: change only that one
        params, start, end = {}, fx["start"], fx["end"]
        if re.search(r"大一点|大些|bigger|larger", p, re.I):
            params["size"] = round(min(0.25, float((fx.get("params") or {}).get("size") or 0.11) * 1.25), 3)
        if re.search(r"小一点|smaller", p, re.I):
            params["size"] = round(max(0.05, float((fx.get("params") or {}).get("size") or 0.11) * 0.8), 3)
        if re.search(r"晚一点|往后|later", p, re.I):
            start, end = round(start + 0.3, 3), round(min(dur or end + 0.3, end + 0.3), 3)
        if re.search(r"早一点|往前|earlier", p, re.I):
            start, end = round(max(0, start - 0.3), 3), round(max(0.1, end - 0.3), 3)
        if params or start != fx["start"]:
            op = dict(op="effect_update", id=fx["id"], start=start, end=end)
            if params:
                op["params"] = params
            add(op, _m("op-effect-update", "change the effect", "调整这个效果", id=fx["id"], effect=fx.get("effect")),
                _m("why-focus", "as asked, this effect only", "按你说的，只改这一个"))
            return dict(summary=None, proposals=props, dropped=[], warnings=warnings, engine="desk")
    if rng:
        a, z = rng
        if re.search(r"剪掉|删掉|去掉|cut|remove|delete", p, re.I):
            add(dict(op="cut", start=a, end=z), _m("op-cut", f"cut {a:g}-{z:g}s", f"剪掉 {a:g}-{z:g} 秒", start=a, end=z),
                _m("why-selection", "the part you selected", "你选中的这一段"))
        elif re.search(r"弹|pop", p, re.I):
            said = ""
            for k, w in enumerate(x for x in words if x["t"] >= a - 0.01 and x["te"] <= z + 0.01):
                nxt = _join([dict(w=said), w]) if said else w["w"]
                if k and len(nxt) > 12:          # a short pop word, cut between words
                    break
                said = nxt
            if said:
                add(dict(op="effect_add", effect="pop-words", start=a, end=round(min(z, a + 1.8), 3), params=dict(text=said)),
                    _m("op-effect-add", f"add Pop word at {a:.1f}s", f"在 {a:.1f} 秒加弹出大字「{said}」",
                       effect="pop-words", start=a, end=round(min(z, a + 1.8), 3)),
                    _m("why-selection", "the part you selected", "你选中的这一段"))
        elif re.search(r"推近|放大|zoom", p, re.I):
            add(dict(op="effect_add", effect="punch-in", start=a, end=z),
                _m("op-effect-add", f"add Punch-in zoom at {a:.1f}s", f"在 {a:.1f} 秒加推镜放大", effect="punch-in",
                   start=a, end=z), _m("why-selection", "the part you selected", "你选中的这一段"))
        if props:
            return dict(summary=None, proposals=props, dropped=[], warnings=warnings, engine="desk")

    if re.search(r"开头|开始|从|start", p, re.I) and (quoted or re.search(r"太慢|拖|啰嗦|快一点|slow", p, re.I)):
        hit = _find_word(words, quoted[0]) if quoted else None
        start = hit[0] if hit else min(2.0, dur / 4 if dur else 2.0)
        end = (doc.get("trim") or {}).get("end") or dur
        add(dict(op="trim", start=round(start, 3), end=round(end, 3)),
            _m("op-trim", f"start at {start:.1f}s", f"开头前移 {start:.1f} 秒", start=round(start, 3), end=round(end, 3)),
            _m("why-start-at", "start right at the quoted line" if hit else "skip the slow opening",
               f"从「{quoted[0]}」直接开始" if hit else "去掉开头没进入正题的部分", quote=quoted[0] if hit else ""))
    if re.search(r"紧凑|停顿|气口|节奏快|tight|pause", p, re.I) and words:
        gaps = [(a["te"] + 0.08, b["t"] - 0.08) for a, b in zip(words, words[1:]) if b["t"] - a["te"] > 0.6]
        for a, z in gaps[:12]:
            add(dict(op="cut", start=round(a, 3), end=round(z, 3)),
                _m("op-cut", f"cut a pause at {a:.1f}s", f"去掉 {a:.1f} 秒处的停顿", start=round(a, 3), end=round(z, 3)),
                _m("why-pause", "a pause longer than 0.6 s", "超过 0.6 秒的停顿"))
        if not gaps:
            warnings.append(_m("no-pauses", "no long pauses found", "没有找到明显的停顿"))
    if re.search(r"弹|强调|突出|pop", p, re.I):
        m = re.search(r"[「“\"『']([^」”\"』']{1,20})[」”\"』']\s*(?:弹|强调|突出)", p) or \
            re.search(r"(?:弹字|弹出|强调|突出|pop)\s*[：:]?\s*[「“\"『']?([^」”\"』'，,。\s]{1,20})", p, re.I)
        word = (m.group(1) if m else "").strip()
        hit = _find_word(words, word) if word else None
        if hit:
            add(dict(op="effect_add", effect="pop-words", start=hit[0], end=round(hit[0] + 1.2, 3),
                     params=dict(text=word)),
                _m("op-effect-add", f"add Pop word at {hit[0]:.1f}s", f"在 {hit[0]:.1f} 秒加弹出大字「{word}」",
                   effect="pop-words", start=hit[0], end=round(hit[0] + 1.2, 3)),
                _m("why-pop", "pops when the word is said", "说到这个词时弹出来", word=word))
        elif word:
            warnings.append(_m("word-not-found", f"“{word}” is not in the transcript", f"逐字稿里没有找到「{word}」",
                               word=word))
    if re.search(r"字幕.*(大|小|颜色|黄|白)|caption.*(bigger|smaller|colou?r)", p, re.I):
        if (doc.get("caps") or {}).get("captions_ours"):
            size = 1.2 if re.search(r"大|bigger", p) else 0.85
            add(dict(op="caption_style", style=dict(size=size)), _m("op-caption-style", "caption style", "字幕样式"),
                _m("why-style", "as asked", "按你说的调整"))
        else:
            warnings.append(_m("captions-add-only", "burned-in captions cannot be restyled",
                               "字幕已经烧进画面，不能改样式"))
    if re.search(r"封面|cover", p, re.I):
        t = round(min(dur * 0.3, 8.0), 2) if dur else 0
        add(dict(op="cover", t=t, text=(doc.get("post") or {}).get("title") or doc.get("title") or ""),
            _m("op-cover", "new cover", "换封面", t=t), _m("why-cover", "a clearer frame", "换一帧更清楚的"))
    # a vertical version: in the named platform's own profile (TikTok, Shorts, Reels), else the plain 9:16
    vert = [tg for rx, tg in ((r"\btik\s?tok\b", "tiktok:vertical"), (r"\bshorts\b", "youtube-shorts:vertical"),
                              (r"\breels?\b|instagram", "instagram:reels")) if re.search(rx, p, re.I)]
    if not vert and re.search(r"抖音|9[:：比]16|竖屏|douyin", p, re.I):
        vert = ["9:16"]
    for tg in vert:
        add(dict(op="export_add", target=tg), _m("op-export-add", "add 9:16", "加 9:16 版本", target=tg),
            _m("why-douyin", "Shorts, TikTok and Reels use 9:16", "抖音 / 视频号用 9:16"))
    if re.search(r"推近|放大|zoom", p, re.I):
        hit = _find_word(words, quoted[0]) if quoted else None
        t = hit[0] if hit else (dur / 2 if dur else 0)
        add(dict(op="effect_add", effect="punch-in", start=round(t, 3), end=round(min(dur or t + 3, t + 3), 3)),
            _m("op-effect-add", f"add Punch-in zoom at {t:.1f}s", f"在 {t:.1f} 秒加推镜放大", effect="punch-in",
               start=round(t, 3), end=round(t + 3, 3)), _m("why-zoom", "stress this line", "强调这句话"))
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:倍速?|x\b|×)", p, re.I)               # the engine's literal phrases
    if m and 0.5 <= float(m.group(1)) <= 2.5:
        v = float(m.group(1))
        add(dict(op="speed", value=v), _m("op-speed", f"speed {v:g}x", f"{v:g} 倍速", value=v),
            _m("why-style", "as asked", "按你说的调整"))
    m = re.search(r"(?:去掉|剪掉|删掉|cut)\s*(?:开头|前|the first)\s*(\d+(?:\.\d+)?)\s*(?:秒|s)", p, re.I)
    if m and dur and float(m.group(1)) < dur - 1:
        a = float(m.group(1))
        add(dict(op="trim", start=a, end=round(dur, 3)), _m("op-trim", f"start at {a:g}s", f"去掉开头 {a:g} 秒",
                                                              start=a, end=round(dur, 3)),
            _m("why-style", "as asked", "按你说的调整"))
    if re.search(r"磨.?皮|美颜|美肤|skin|beauty|retouch", p, re.I):                  # the engine's literal phrases
        lv = 0.8 if re.search(r"强|多一点|明显|strong|more", p, re.I) else \
            (0.3 if re.search(r"轻|一点点|稍微|light|subtle|a bit", p, re.I) else 0.5)
        mode = "beauty" if re.search(r"美颜|瘦脸|化妆|妆|beauty|makeup|slim", p, re.I) else "skin"
        add(dict(op="effect_add", effect="portrait-retouch", start=0, end=round(dur, 3),
                 params=dict(strength=lv, mode=mode)),
            _m("op-effect-add", "add Skin smoothing to the whole clip", "整条加磨皮美颜", effect="portrait-retouch",
               start=0, end=round(dur, 3)), _m("why-style", "as asked", "按你说的调整"))
    if _wants_morph(p):                                                          # 平滑跳剪 / smooth the jump cuts
        add(dict(op="effect_add", effect="morph-cuts", start=0, end=round(dur, 3)),
            _m("op-effect-add", "smooth the jump cuts", "平滑跳剪", effect="morph-cuts", start=0, end=round(dur, 3)),
            _m("why-style", "as asked", "按你说的调整"))
    if re.search(r"进度条|progress bar", p, re.I):
        add(dict(op="effect_add", effect="progress-bar-pil", start=0, end=round(dur, 3)),
            _m("op-effect-add", "add a progress bar", "加进度条", effect="progress-bar-pil", start=0, end=round(dur, 3)),
            _m("why-style", "as asked", "按你说的调整"))
    if re.search(r"淡出|fade out", p, re.I):
        add(dict(op="effect_add", effect="end-fade", start=max(0, round(dur - 1.5, 3)), end=round(dur, 3)),
            _m("op-effect-add", "fade out at the end", "结尾淡出", effect="end-fade", start=max(0, round(dur - 1.5, 3)),
               end=round(dur, 3)), _m("why-style", "as asked", "按你说的调整"))
    m = re.search(r"(-\d+(?:\.\d+)?)\s*LUFS", p, re.I)
    if m:
        add(dict(op="loudness", lufs=float(m.group(1))), _m("op-loudness", "louder", "调整响度", lufs=float(m.group(1))),
            _m("why-style", "as asked", "按你说的调整"))
    if not props and not warnings:
        warnings.append(_m("not-understood", "try: start at “…”, tighter, pop “…”, new cover, TikTok version",
                           "这句我还没看懂。可以试试：从「…」开始 / 再紧凑一点 / 把「…」弹出来 / 换个封面 / 出抖音版"))
    return dict(summary=None, proposals=props, dropped=[], warnings=warnings, engine="desk")


# ------------------------------------------------------------------ the editor over the desk state
class DeskOutputs(Outputs):
    """Outputs whose every clip is edited here (no engine): what mock mode and editor tests run."""

    def real(self):
        return False

    def _engine_list(self, e):
        return None

    def _state_path(self, e, clip_id):
        key = hashlib.sha1(f"{os.path.realpath(e['dir'])}\0{clip_id}".encode()).hexdigest()[:16]
        return os.path.join(self.dir, f"{key}.json")

    def _desk(self, e, clip_id):
        st = read_json(self._state_path(e, clip_id), None)
        return st if isinstance(st, dict) and "state" in st else dict(state=_new_state(), steps=[], redo=[], renders=[])

    def _save(self, e, clip_id, st):
        write_json(self._state_path(e, clip_id), st)

    @staticmethod
    def _caps(mode, has_file, has_words):
        pipe = mode == "pipeline"
        caps = dict(mode=mode, trim=has_file, cut=has_file and has_words, cut_snap="words" if has_words else None,
                    speed=has_file, loudness=has_file, effects=has_file, title_band=has_file, cover=has_file,
                    export=has_file, undo=True, ai=True, captions_ours=pipe, caption_text=pipe, caption_style=True,
                    caption_restyle_burned=False, caption_toggle=pipe, caption_add=has_file,
                    caption_placements=[] if pipe else ["band", "mask"], relayout="reframe-file", audio=has_file)
        notes = [] if pipe else [_m("flattened", "edits are applied on top of the finished file (no clean master)",
                                    "在成片上叠加编辑（没有干净母版）"),
                                 _m("captions-add-only", "captions can only be added, in a band layout or over a "
                                    "mask; burned-in text cannot be restyled",
                                    "字幕只能新增（字幕条布局或遮罩上），已烧录的文字不能改样式")]
        return caps, notes

    def _unowned_doc(self, e, c, base, item_id, clip_id):
        st = self._desk(e, clip_id)
        caps, notes = self._caps(base["mode"], bool(base["file"]), bool(base["words"]))
        sc = st["state"]["captions"]
        capdocs = [dict(c_, added=False, removed=c_["id"] in sc["removed"], text=sc["overrides"].get(c_["id"], c_["text"]))
                   for c_ in base["captions"]] + [dict(c_, added=True, removed=False) for c_ in sc["added"]]
        dead = _reverted_ids(st["steps"])
        eng = dict(output=dict(mode=base["mode"], duration=base["duration"], fps=base["fps"]), state=st["state"],
                   captions=capdocs, effects=None, caps=caps, caps_notes=notes,
                   history=dict(steps=[dict(s_, reverted=s_["id"] in dead) for s_ in st["steps"]],
                                undo=len(st["steps"]), redo=len(st["redo"])), chat=st.get("chat") or [], renders=[],
                   words_sig=words_sig(base["words"]) if base["words"] else None, marks=marks(base["words"]))
        doc = self._normalise(base, eng, item_id)
        doc.update(engine="desk", output_id=None)
        return doc

    def edit(self, item_id, clip_id, ops, by="user", turn=None, note=None):
        e, c = self._clip(item_id, clip_id)
        ops = validate_ops(ops)
        need(by in ("user", "you", "ai"), "by: user | you | ai")
        need(note is None or (isinstance(note, str) and len(note) <= 200), "note: text")
        need(turn is None or (isinstance(turn, str) and TURN_RE.match(turn)), "turn: a chat turn id")
        self._adopt_on_first_edit(e)
        base = self._base(e, c)
        with self._lock:
            st = self._desk(e, clip_id)
            work = json.loads(json.dumps(st["state"]))
            describe, values, warnings = [], [], []
            for o in ops:                                    # all or nothing
                d, v = apply_op(work, o, base)
                if o["op"] in ("effect_add", "caption_add") and isinstance(v, dict) and v.get("id"):
                    o["id"] = v["id"]                        # recorded with its id: a replay (revert) keeps it
                if o["op"] == "cut" and (o.get("words") is not None or o.get("gap") is not None):
                    o.update(start=d["params"]["start"], end=d["params"]["end"])   # replayable without the words
                    o.pop("words", None)
                    o.pop("gap", None)
                    o.pop("sig", None)
                describe.append(d)
                values.append(v)
                if isinstance(v, dict) and v.get("warning"):
                    warnings.append(_m(v["warning"], "style applies to added captions only", "样式只作用于新增的字幕"))
            retimed = None
            text_cuts = [d_["params"] for o, d_ in zip(ops, describe) if o["op"] == "cut" and
                         (o.get("why") in ("transcript", "filler", "pause"))]
            if text_cuts:
                extra, retimed = retime(work, base, text_cuts)
                for o in extra:
                    describe.append(apply_op(work, o, base)[0])
                ops = ops + extra
            step = dict(id=f"s{len(st['steps']) + 1}-{hashlib.sha1(json.dumps(ops).encode()).hexdigest()[:6]}",
                        at=time.strftime("%Y-%m-%dT%H:%M:%S"), by=by, note=note, ops=ops, describe=describe,
                        before=st["state"])
            if retimed:
                step["retimed"] = retimed
            st["state"] = work
            st["steps"].append(step)
            st["redo"] = []
            if turn:
                _patch_turn(st, turn, dict(status="applied", applied_step=step["id"], applied_ops=len(ops)))
            self._save(e, clip_id, st)
        self._publish(item_id, clip_id)
        return dict(ok=True, step={k: v for k, v in step.items() if k != "before"}, values=values, warnings=warnings)

    def _export_run(self, job, e, c, item_id, clip_id, targets, stop, watermark=None):
        def emit(ev):
            if self.bus:
                self.bus.publish("output-render", item=item_id, clip=clip_id, job=job, **ev)
        lk = self._render_lock(item_id, clip_id)
        lk.acquire()                                       # renders of one clip take turns, as in the product
        try:
            step = float(os.environ.get("DESK_EXPORT_STEP") or 0.5)
            for tg in targets:
                emit(dict(event="target-start", target=tg))
                for k, stage in enumerate(("canvas", "timeline", "audio", "final")):
                    for _ in range(max(1, int(step / 0.05))):
                        if stop.is_set():
                            emit(dict(event="stopped"))
                            return
                        time.sleep(min(step, 0.05))
                    emit(dict(event="stage-done", target=tg, stage=stage, progress=round((k + 1) / 4, 2)))
                f = c["files"][0]["path"] if c["files"] else None
                emit(dict(event="target-done", target=tg, file=f))
            emit(dict(event="render-done"))
            self._publish(item_id, clip_id)
        finally:
            lk.release()
            self._jobs.pop(job, None)

    def revert(self, item_id, clip_id, step_id):
        need(isinstance(step_id, str) and re.match(r"^[\w.:-]{1,80}$", step_id), "step: a history step id")
        e, c = self._clip(item_id, clip_id)
        base = self._base(e, c)
        with self._lock:
            st = self._desk(e, clip_id)
            steps = st["steps"]
            k = next((i for i, x in enumerate(steps) if x["id"] == step_id), None)
            if k is None:
                raise EngineMessage(_m("unknown-step", "no such step in the history", "历史里没有这一步", step=step_id))
            dead = _reverted_ids(steps)
            if step_id in dead:
                raise EngineMessage(_m("already-reverted", "that step is already reverted", "这一步已经撤销过了",
                                       step=step_id))
            target = steps[k]
            made = {o.get("id") for o in target["ops"] if o["op"] in ("effect_add", "caption_add") and o.get("id")}
            cuts = any(o["op"] in ("cut", "cut_remove") for o in target["ops"])
            blockers = []
            for x in steps[k + 1:]:
                if x["id"] in dead or x.get("revert_of"):
                    continue
                for o in x["ops"]:
                    used = o.get("id") if o["op"] in ("effect_update", "effect_remove") else \
                        str(o.get("cue")) if o["op"] in ("caption_text", "caption_remove") else None
                    if (used and used in made) or (cuts and o["op"] == "cut_remove") or o["op"] == "reset":
                        blockers.append(x["id"])
                        break
            if blockers:
                raise EngineMessage(_m("revert-conflict", "later steps build on this one: undo back to it instead",
                                       f"后面有 {len(blockers)} 步依赖这一步，只能「回到这一步」", step=step_id,
                                       steps=blockers, n=len(blockers)))
            what = [d_.get("message") for d_ in target.get("describe") or []][:3]
            rv = dict(id=f"s{len(steps) + 1}-{hashlib.sha1(step_id.encode()).hexdigest()[:6]}",
                      at=time.strftime("%Y-%m-%dT%H:%M:%S"), by="user", note=None,
                      ops=[dict(op="revert", step=step_id)],
                      describe=[_m("op-revert", "revert one step", "撤销了其中一步", step=step_id, what=what)],
                      revert_of=step_id, before=st["state"])
            steps.append(rv)
            st["redo"] = []
            st["state"] = _replay(st, base)
            for t in st.get("chat") or []:
                if t.get("applied_step") == step_id:
                    t.update(status="reverted", reverted_by=rv["id"])
            self._save(e, clip_id, st)
        self._publish(item_id, clip_id)
        return dict(ok=True, step={k_: v for k_, v in rv.items() if k_ != "before"}, reverted=step_id)

    def chat_add(self, item_id, clip_id, turn):
        need(isinstance(turn, dict), "add: a turn object")
        e, _c = self._clip(item_id, clip_id)
        clean = _clean_turn(turn)
        with self._lock:
            st = self._desk(e, clip_id)
            t = _desk_turn_add(st, clean)
            self._save(e, clip_id, st)
        return dict(ok=True, turn=_public_turn(t))

    def chat_update(self, item_id, clip_id, turn_id, patch):
        need(isinstance(turn_id, str) and TURN_RE.match(turn_id), "turn: a chat turn id")
        need(isinstance(patch, dict), "set: an object")
        e, _c = self._clip(item_id, clip_id)
        clean = _clean_turn(patch)
        with self._lock:
            st = self._desk(e, clip_id)
            t = _patch_turn(st, turn_id, clean)
            self._save(e, clip_id, st)
        return dict(ok=True, turn=_public_turn(t))

    def undo(self, item_id, clip_id, steps=1, redo=False):
        e, c = self._clip(item_id, clip_id)
        need(isinstance(steps, int) and not isinstance(steps, bool) and 0 < steps <= 200, "steps: 1-200")
        base = self._base(e, c)
        with self._lock:
            st = self._desk(e, clip_id)
            for _ in range(steps):
                if redo:
                    if not st["redo"]:
                        raise EngineMessage(_m("nothing-to-redo", "nothing to redo", "没有可以重做的"))
                    s_ = st["redo"].pop()
                    s_["before"] = st["state"]
                    if s_.get("revert_of"):
                        st["steps"].append(s_)
                        st["state"] = _replay(st, base)
                        continue
                    work = json.loads(json.dumps(st["state"]))
                    for o in s_["ops"]:
                        apply_op(work, o, base)
                    st["state"] = work
                    st["steps"].append(s_)
                else:
                    if not st["steps"]:
                        raise EngineMessage(_m("nothing-to-undo", "nothing to undo", "没有可以撤销的"))
                    s_ = st["steps"].pop()
                    st["state"] = s_["before"]
                    st["redo"].append(s_)
            self._save(e, clip_id, st)
        self._publish(item_id, clip_id)
        return dict(ok=True)

    def render(self, item_id, clip_id, quality="preview", targets="primary", with_ops=None):
        e, c = self._clip(item_id, clip_id)
        need(quality in ("preview", "final"), "quality: preview | final")
        need(isinstance(targets, str) and re.match(r"^[a-z0-9:,_-]{1,200}$", targets), "targets: primary | all | list")
        if with_ops is not None:                         # validated like edit; nothing is written
            base = self._base(e, c)
            work = json.loads(json.dumps(self._desk(e, clip_id)["state"]))
            for o in validate_ops(with_ops):
                apply_op(work, o, base)
            need(quality == "preview", "with_ops: preview only")
            return dict(ok=True, targets=[dict(target=c["files"][0]["aspect"], file=c["files"][0]["path"])]
                        if c["files"] else [], compare=True)
        files = [dict(target=f["aspect"], file=f["path"], cover=c.get("cover"), cached=False)
                 for f in c["files"][: (None if targets == "all" else 1)]]
        self._publish(item_id, clip_id)
        return dict(ok=True, targets=files)

    def preview_edl(self, item_id, clip_id, ops):
        ops = validate_ops(ops) if ops else []
        e, c = self._clip(item_id, clip_id)
        base = self._base(e, c)
        work = json.loads(json.dumps(self._desk(e, clip_id)["state"]))
        dropped = []
        for i, o in enumerate(ops):
            if o["op"] not in ("cut", "cut_remove", "trim"):
                continue
            try:
                trial = json.loads(json.dumps(work))
                apply_op(trial, o, base)
                work = trial
            except EngineMessage as m:
                dropped.append(dict(index=i, error=m.doc))
        dur = base["duration"] or 0
        keep = segments(work, dur)
        return dict(ok=True, keep=keep, cuts=[[x["start"], x["end"]] for x in work["cuts"]],
                    duration=round(sum(b - a for a, b in keep) / float(work.get("speed") or 1.0), 3),
                    source_duration=dur, dropped=dropped, engine="desk")

    def _ask(self, item_id, clip_id, prompt, context, path, track):
        need(isinstance(prompt, str) and 0 < len(prompt.strip()) <= 500, "prompt: 1-500 chars")
        context = _check_context(context)
        e, c = self._clip(item_id, clip_id)
        t0 = time.time()
        said = self._remake_asked(item_id, clip_id, e, prompt)
        if said:
            r = dict(summary=None, proposals=[], dropped=[], warnings=said, engine="desk", provider=None,
                     context=context, cost_usd=0.0, seconds=round(time.time() - t0, 2), remake=True)
            r["turn"] = self._record_ask(e, clip_id, prompt, context, r)
            return r
        r = self._propose_desk(item_id, clip_id, prompt, context, path)
        r.setdefault("provider", "rules")
        if not r.get("proposals"):
            r["warnings"] = [_m("no-model", "no AI model is connected: only simple requests are understood",
                                "没有连上 AI 模型，只听得懂简单的说法")] + r.get("warnings", [])
        r.update(context=context, cost_usd=0.0, seconds=round(time.time() - t0, 2))
        r["turn"] = self._record_ask(e, clip_id, prompt, context, r)
        return r

    def _propose_desk(self, item_id, clip_id, prompt, context, path):
        return propose(self.show(item_id, clip_id), prompt, context)

    def _record_ask(self, e, clip_id, prompt, context, r, oid=None):
        turn = dict(role="ai", text=prompt, context=context, summary=r.get("summary"),
                    proposed=r.get("proposals") or [], dropped=r.get("dropped") or [],
                    warnings=r.get("warnings") or [], provider=r.get("provider"),
                    model=r.get("model"), cost_usd=r.get("cost_usd"), seconds=r.get("seconds"),
                    status="draft" if r.get("proposals") else "note",
                    **({"fallback": r["fallback"]} if isinstance(r.get("fallback"), dict) else {}))
        with self._lock:
            st = self._desk(e, clip_id)
            t = _desk_turn_add(st, turn)
            self._save(e, clip_id, st)
        return t["id"]

    def effects(self):
        return dict(effects=EFFECTS, engine="desk")


__all__ = ["ALIASES", "DeskOutputs", "EFFECTS", "EFFECT_BY_ID", "apply_op", "marks", "propose", "segments", "word_cut",
           "words_sig", "_targets"]
