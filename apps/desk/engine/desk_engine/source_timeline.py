"""Build a single source-clock edit list, with independent effects and timed inserts."""
import math
import os

from .common import need


def number(x, low, high):
    need(type(x) in (float, int) and math.isfinite(x) and low <= x <= high,
         f"Choose a value between {low:g} and {high:g}")
    return x


def image(path):
    need(isinstance(path, str) and os.path.isabs(path) and os.path.isfile(path)
         and os.path.splitext(path)[1].lower() in (".png", ".jpg", ".jpeg", ".heic", ".heif", ".webp"),
         "Choose a JPG, PNG, HEIC or WebP photo")
    st = os.stat(path)
    return dict(path=path, stamp=f"{st.st_size}/{st.st_mtime_ns}")


def decision(n, duration):
    op = n.get("op")
    need(op in ("cut", "speed", "extend", "tilt", "insert", "freeze", "photo", "crop", "denoise", "deflicker"),
         "Choose an edit for each note")
    start = number(n.get("start"), 0, duration)
    item = dict(op=op, start=start)
    if op == "insert":
        clip = n.get("clip")
        need(clip, "Choose a clip to insert")
        a = number(n.get("trimIn", 0), 0, clip["duration"])
        b = number(n.get("trimOut", clip["duration"]), a + .1 - 1e-8, clip["duration"])
        return dict(item, clip=clip, trimIn=a, trimOut=b)
    if op in ("freeze", "photo"):
        item["value"] = number(n.get("value", 3), .1, 60)
        if op == "freeze":
            item["motion"] = n.get("motion", "still")
            need(item["motion"] in ("still", "pulse", "push"), "Choose a hold motion")
        else:
            photos = n.get("photos")
            need(isinstance(photos, list) and 1 <= len(photos) <= 6, "Choose one to six photos")
            item.update(photos=photos, side=n.get("side", "center"), animate=n.get("animate", True))
            need(item["side"] in ("left", "center", "right") and type(item["animate"]) is bool, "Check placement")
        return item
    end = number(n.get("end"), 0, duration)
    need(end - start >= .1 - 1e-8, "Select at least 0.1 seconds")
    item["end"] = end
    if op == "speed":
        item["value"] = number(n.get("value"), .25, 4)
    if op == "extend":
        item["value"] = number(n.get("value"), .1, 60)
    if op == "crop":
        item.update(side=n.get("side"), value=number(n.get("value"), 1, 60))
        need(item["side"] in ("left", "right", "top", "bottom"), "Choose a crop edge")
    if op == "denoise":
        item["value"] = number(n.get("value", 12), 1, 30)
    if op == "tilt":
        item.update(motion=n.get("motion", "tilt"), value=number(n.get("value", 12), 1, 35))
        need(item["motion"] in ("tilt", "push", "rotate", "parallax", "pulse"), "Choose a motion")
    return item


def timeline(source, edits):
    duration = source["duration"]
    spans = [e for e in edits if "end" in e]
    points = [e for e in edits if "end" not in e]
    marks = sorted({0, duration, *(e["start"] for e in edits), *(e["end"] for e in spans)})
    parts = []
    for i, a in enumerate(marks):
        active = [e for e in spans if e["start"] <= a < e["end"]]
        for point in (e for e in points if e["start"] == a):
            need(not any(e["op"] == "cut" and e["start"] < a for e in active), "Insert lies inside a cut")
            if point["op"] == "insert":
                parts.append((point["clip"], point["trimIn"], point["trimOut"], 1, [], None))
            else:
                parts.append((source, a, a, 0, [e for e in active if e["op"] == "crop"], point))
        if a == duration:
            break
        timing = [e for e in active if e["op"] in ("speed", "extend", "cut")]
        need(len(timing) <= 1, "Overlapping timing edits. Adjust the ranges.")
        if timing and timing[0]["op"] == "cut":
            continue
        rate = 1
        if timing:
            edit = timing[0]
            length = edit["end"] - edit["start"]
            rate = length / (length + edit["value"]) if edit["op"] == "extend" else edit["value"]
        fx = [e for e in active if e not in timing]
        need(len({e["op"] for e in fx}) == len(fx), "Check duplicate effects at the same time")
        parts.append((source, a, marks[i+1], rate, fx, None))
    need(parts, "Keep at least one shot")
    for e in spans:
        if e["op"] != "cut":
            need(any(e in p[4] for p in parts) or e["op"] in ("speed", "extend"), "Effect is entirely inside a cut")
    return parts
