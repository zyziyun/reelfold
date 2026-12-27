"""Build a single source-clock edit list, with independent effects and timed inserts."""
import math
import os

from .common import BadRequest, need


def number(x, low, high):
    need(type(x) in (float, int) and math.isfinite(x) and low <= x <= high,
         f"Choose a value between {low:g} and {high:g}")
    return x


MOTIONS = {
    "freeze": ("still", "pulse", "push"),
    "tilt": ("tilt", "push", "rotate", "parallax", "pulse", "nw", "ne", "sw", "se"),
    "level": ("straight", "settle", "levelPulse", "spin", "spinBack"),
}
LOOKS = ("warm", "cool", "mono")
OPS = ("separate", "cut", "speed", "extend", "insert", "photo", "crop", "smooth", "denoise", "deflicker", "blend",
       "triptych", "highlights", "brightness", *LOOKS, *MOTIONS)

IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".heic", ".heif", ".webp")


def image(path):
    need(isinstance(path, str) and os.path.isabs(path) and os.path.isfile(path)
         and os.path.splitext(path)[1].lower() in IMAGE_TYPES,
         "Choose a JPG, PNG, HEIC or WebP photo")
    st = os.stat(path)
    return dict(path=path, stamp=f"{st.st_size}/{st.st_mtime_ns}")


def decision(n, duration):
    op = n.get("op")
    need(op in OPS,
         "Choose an edit for each note")
    start = number(n.get("start"), 0, duration)
    item = dict(op=op, start=start)
    if op == "insert":
        clip = n.get("clip")
        need(clip, "Choose a clip to insert")
        a = number(n.get("trimIn", 0), 0, clip["duration"])
        b = number(n.get("trimOut", clip["duration"]), a + .1 - 1e-8, clip["duration"])
        if n.get("side") in ("left", "center", "right"):
            item["side"] = n["side"]
        return dict(item, clip=clip, trimIn=a, trimOut=b)
    if op in ("freeze", "photo"):
        item["value"] = number(n.get("value", 3), .1, 60)
        if op == "freeze":
            item["motion"] = n.get("motion", "still")
            need(item["motion"] in MOTIONS[op], "Choose a hold motion")
        else:
            photos = n.get("photos")
            need(isinstance(photos, list) and photos, "Choose photos")
            item.update(photos=photos, side=n.get("side", "center"), animate=n.get("animate", True))
            need(item["side"] in ("left", "center", "right") and type(item["animate"]) is bool, "Check placement")
        return item
    end = number(n.get("end"), 0, duration)
    if op in ("cut", "smooth", "brightness", "crop", "highlights"):
        need(end > start, "Choose a non-empty cut")
    else:
        need(end - start >= .1 - 1e-8, "Select at least 0.1 seconds")
    item["end"] = end
    if op == "separate":
        need(start == 0 and end == duration, "Separate audio for the entire clip")
    if op == "speed":
        item["value"] = number(n.get("value"), .25, 4)
    if op == "extend":
        item["value"] = number(n.get("value"), .1, 60)
    if op == "crop":
        item.update(side=n.get("side"), value=number(n.get("value"), 1, 60))
        need(item["side"] in ("left", "right", "top", "bottom"), "Choose a crop edge")
    if op == "denoise":
        item["value"] = number(n.get("value", 12), 1, 30)
    if op == "brightness":
        item["value"] = number(n.get("value"), -50, 50)
        need(item["value"] != 0, "Choose a nonzero brightness")
    if op == "highlights":
        item["value"] = number(n.get("value", 30), 1, 70)
    if op == "level":
        item.update(motion=n.get("motion", "straight"), value=number(n.get("value"), -15, 15))
        need(item["motion"] in MOTIONS[op], "Choose a rotation")
        spin = item["motion"] in ("spin", "spinBack")
        need(spin or item["value"] != 0, "Set a correction angle")
        need(not spin or end-start >= 1.5, "Select at least 1.5 seconds for a turn")
    if op == "tilt":
        item.update(motion=n.get("motion", "tilt"), value=number(n.get("value", 12), 1, 35))
        need(item["motion"] in MOTIONS[op], "Choose a motion")
    return item


class EditConflict(BadRequest):
    def __init__(self, message, edits, involved):
        super().__init__(message)
        self.indices = [i for i, edit in enumerate(edits) if any(edit is other for other in involved)]


def timeline(source, edits):
    duration = source["duration"]
    # Global retiming supplies a default, not a second timing edit on every shot.
    speeds = [e for e in edits if e["op"] == "speed" and e["start"] == 0 and e["end"] == duration]
    splits = [e for e in edits if e["op"] == "separate"]
    for group in (speeds, splits):
        if len(group) > 1:
            raise EditConflict("Choose one setting for the whole clip", edits, group)
    default_rate = speeds[0]["value"] if speeds else 1
    spans = [e for e in edits if "end" in e and e not in speeds and e not in splits]
    points = [e for e in edits if "end" not in e]
    marks = sorted({0, duration, *(e["start"] for e in edits), *(e["end"] for e in spans)})
    parts = []
    for i, a in enumerate(marks):
        active = [e for e in spans if e["start"] <= a < e["end"]]
        for point in (e for e in points if e["start"] == a):
            removed = [e for e in active if e["op"] == "cut" and e["start"] < a]
            if removed:
                raise EditConflict("Insert lies inside a cut", edits, [point, *removed])
            if point["op"] == "insert":
                parts.append((point["clip"], point["trimIn"], point["trimOut"], 1, [], None))
            else:
                parts.append((source, a, a, 0, [e for e in active if e["op"] in ("crop", "level", "highlights", "brightness", *LOOKS)], point))
        if a == duration:
            break
        timing = [e for e in active if e["op"] in ("speed", "extend", "cut")]
        if len(timing) > 1:
            raise EditConflict("Overlapping timing edits. Adjust the ranges.", edits, timing)
        if timing and timing[0]["op"] == "cut":
            continue
        rate = default_rate
        if timing:
            edit = timing[0]
            length = edit["end"] - edit["start"]
            rate = length / (length + edit["value"]) if edit["op"] == "extend" else edit["value"]
        fx = [e for e in active if e not in timing]
        looks = [e for e in fx if e["op"] in LOOKS]
        if len(looks) > 1:
            raise EditConflict("Choose one color look at a time", edits, looks)
        if len({e["op"] for e in fx}) != len(fx):
            repeated = [e for e in fx if sum(o["op"] == e["op"] for o in fx) > 1]
            raise EditConflict("Check duplicate effects at the same time", edits, repeated)
        parts.append((source, a, marks[i+1], rate, fx, None))
    if not parts:
        raise EditConflict("Keep at least one shot", edits, [e for e in spans if e["op"] == "cut"])
    for e in spans:
        if e["op"] not in ("cut", "speed", "extend") and not any(e in p[4] for p in parts):
            cuts = [c for c in spans if c["op"] == "cut" and c["start"] < e["end"] and c["end"] > e["start"]]
            raise EditConflict("Effect is entirely inside a cut", edits, [e, *cuts])
    return parts
