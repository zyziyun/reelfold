"""Non-destructive Studio suggestions. Only the explicit AI action calls a provider."""
import json
import os
import re
import sys
import unicodedata


def tokens(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    words = set(re.findall(r"[^\W\d_\u3400-\u9fff]{3,}", text))
    for run in re.findall(r"[\u3400-\u9fff]+", text):
        words.update(run[i:i+2] for i in range(len(run)-1))
    return words.difference({"and", "the", "this", "from", "for", "video", "img", "mov", "视频", "图片", "这个", "我们"})


def match(cues, assets, names, duration):
    choices = []
    for asset in assets:
        keys = tokens(names[asset["id"]])
        for cue in cues:
            score = len(keys & tokens(cue["text"])) / max(1, len(keys))
            if score < .5:
                continue
            a = max(.1, cue["start"])
            b = min(duration, a + asset.get("duration", 4), a + 4, max(a + 2, cue["end"]))
            if b-a >= 1.5:
                choices.append((score, a, b, asset))
    result, used = [], set()
    for _, a, b, asset in sorted(choices, key=lambda x: (-x[0], x[1])):
        if asset["id"] in used or any(a < r["end"]+1 and b > r["start"]-1 for r in result):
            continue
        used.add(asset["id"])
        result.append(dict(effect="media-insert", start=a, end=b,
                           params=dict(file=asset["path"], fit="contain", offset=0)))
    return result


def suggest(req, work, complete=None):
    from vstudio import supporting_media, spoken, broll
    files, cues = req["files"], req["cues"]
    text, images, assets = supporting_media.context(files, work) if files else ("", [], [])
    names, counts = {}, {"p": 0, "v": 0}
    for path in files:
        stem, ext = os.path.splitext(os.path.basename(path))
        prefix = "p" if ext.lower() in broll.IMG_EXT else "v"
        counts[prefix] += 1
        names[f"{prefix}{counts[prefix]:04d}"] = stem
    proof = None
    if req["ai"]:
        from vstudio import visual_proof
        cues, proof = visual_proof.check(req.get("audio_source"), cues, complete)
        effects = spoken.plan(cues, req["duration"], complete=complete, materials=assets,
                              images=images, material_context=text)["effects"]
    else:
        effects = match(cues, assets, names, req["duration"])
    return dict(effects=effects, proof=proof, names={a["path"]: names[a["id"]] for a in assets})


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf8") as f:
        request = json.load(f)
    print(json.dumps(suggest(request, os.path.dirname(sys.argv[1]))))
