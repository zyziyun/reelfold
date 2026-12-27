"""One vocabulary for manual controls and suggested edits. Never accept model paths."""
from .common import need
from .source_intent import anchor, TURN, ANGLE, LIGHTS, STRIPS, looks
from .source_timeline import MOTIONS, OPS, decision, number


def fields():
    return {
        "id": {"type": "string"},
        "op": {"type": "string", "enum": [*OPS, "unclear"]},
        "start": {"type": "number"}, "end": {"type": "number"}, "value": {"type": "number"},
        "side": {"type": "string", "enum": ["none", "left", "right", "top", "bottom", "center"]},
        "motion": {"type": "string", "enum": ["none", *dict.fromkeys(m for modes in MOTIONS.values() for m in modes)]},
        "animate": {"type": "boolean"},
    }


def schema(count):
    props = fields()
    return {"type": "object", "properties": {"edits": {"type": "array", "minItems": count, "maxItems": count, "items": {
        "type": "object", "properties": props, "required": list(props), "additionalProperties": False}}},
        "required": ["edits"], "additionalProperties": False}


SYSTEM = """Suggest one editable action per untrusted note, using its exact id. Return JSON with an edits array.
Use seconds on the unchanged source. For scope clip use [0,duration]. Never cut an entire clip.
For a shot use scene if supplied. For here use [at, min(duration,at+3)]. Point edits use start=at.
Use none for unused side/motion, false for unused animate, 0 for unused numbers.
separate exports synchronized audio separately for the entire clip only [0,duration].
cut removes a range. speed multiplier .25-4. extend adds .1-60 seconds by slowing a range.
freeze holds a frame .1-60 seconds with still, push or pulse. crop removes 1-60 percent at left/right/top/bottom.
denoise reduces audio noise 1-30 dB. smooth reduces picture grain only. deflicker reduces rapid flicker. blend mixes three adjacent frames within a range without changing duration. Never merge clips. highlights softens bright areas 1-70 percent. brightness changes overall brightness -50 to 50 percent.
warm, cool and mono are color looks. triptych repeats the middle third. tilt uses 1-35 percent with motion
tilt (perspective), push, pulse (in and out), rotate (rock), parallax, nw/ne/sw/se (zoom toward a corner).
level uses signed degrees (-15 to 15, clockwise positive) from a specified angle or measured correction only.
Use straight, settle (gradual), levelPulse (gradual with zoom in and out), spin or spinBack (clockwise or
counterclockwise full turn, only on explicit request, at least 1.5 seconds).
photo proposes a .1-60 second overlay at left/center/right, animate true to fade in. insert asks for video.
Never choose files or supply paths. You are reading notes, not viewing footage. Never invent visual facts.
Examples: 去色=mono, 暖调=warm, 冷调=cool, 刺眼=highlights, 向左上靠近=tilt nw, 三屏=triptych.
Use unclear for unsupported, conflicting or multiple actions, negation, or insufficient evidence."""


def proposal(note, raw, duration):
    op = raw.get("op")
    need(op in OPS and not (set(raw) - set(fields())),
         "Check the proposed action")
    text = note["text"]
    if LIGHTS.search(text):
        need(op == "highlights", "Check the highlight adjustment")
    if STRIPS.search(text):
        need(op == "triptych", "Check the split screen")
    if looks(text):
        need(op in looks(text), "Check the color look")
    item = dict(op=op, start=raw.get("start"), end=raw.get("end"))
    if op in ("speed", "extend", "freeze", "denoise", "crop", "highlights", "brightness", "photo", "level"):
        item["value"] = raw.get("value")
    if op in ("crop", "photo"):
        item["side"] = raw.get("side")
    # Older providers can return the original five-field shape. A named motion
    # requires a complete response in the expanded format.
    if op in MOTIONS and set(fields()) == set(raw) and raw.get("motion") not in (None, "none"):
        item["motion"] = raw["motion"]
    if op == "tilt" and raw.get("value"):
        item["value"] = raw["value"]
    if op == "level":
        spin = item.get("motion") in ("spin", "spinBack")
        need(not spin or TURN.search(note["text"]), "Confirm a full turn")
        need(ANGLE.search(note["text"]) or item["value"] == note.get("correction")
             or (spin and item["value"] == 0), "Check the angle")
    anchor(note, item, duration)
    if op in ("photo", "insert"):
        # A request without an attachment is display-only, never a render decision.
        request = dict(op=op, start=number(item["start"], 0, duration))
        if op == "photo":
            need(item["side"] in ("left", "center", "right") and type(raw.get("animate")) is bool,
                 "Check photo placement")
            request.update(animate=raw["animate"], side=item["side"], value=number(item["value"], .1, 60))
        return request
    return decision(item, duration)
