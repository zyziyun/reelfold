"""Read-only still sources. Cache a small oriented poster, encode only on submission."""
import os
import tempfile
from pathlib import Path

from .common import need, sha1_json
from .source_timeline import image


def read_photo(source, folder):
    from PIL import Image, ImageOps
    from vstudio.project.adapters.photo_inputs import _readable
    need(image(source["path"]) == {k: source[k] for k in ("path", "stamp")}, "Photo changed. Import it again.")
    with Image.open(_readable(source["path"], folder, "source")) as im:
        photo = ImageOps.exif_transpose(im).convert("RGB")
        photo.info.clear()
        return photo


def inspect_photo(path, cache):
    from PIL import Image
    source = image(path)
    cache.mkdir(parents=True, exist_ok=True)
    poster = cache / (sha1_json(source) + ".jpg")
    if poster.exists():
        with Image.open(poster) as im:
            w, h = im.size
    else:
        with tempfile.TemporaryDirectory(dir=cache) as folder:
            photo = read_photo(source, folder)
            photo.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
            w, h = photo.size
            need(min(w, h) >= 2, "Photo is too small")
            temp = Path(folder) / "poster.jpg"
            photo.save(temp, quality=90)
            os.replace(temp, poster)
    return dict(source, kind="photo", poster=str(poster), width=w, height=h, fps=30, duration=3, motion="push")


def render_photo(source, output, folder, edits=()):
    from PIL import Image
    from vstudio import media
    from .source_effects import motion, effects
    photo = read_photo(source, folder)
    if source.get("turns"):
        photo = photo.transpose([None, Image.Transpose.ROTATE_270, Image.Transpose.ROTATE_180,
                                 Image.Transpose.ROTATE_90][source["turns"]])
    photo.thumbnail((3840, 3840), Image.Resampling.LANCZOS)
    w, h = (n // 2 * 2 for n in photo.size)
    photo = photo.crop((0, 0, w, h))
    path = str(Path(folder) / "oriented.png")
    photo.save(path, compress_level=1)
    count = round(source["duration"] * 30)
    move = motion(source["motion"], 18, w, h, count, 30, repeat=count)
    filters = ["format=yuv444p", *(move or [f"tpad=stop_mode=clone:stop={count-1}"]), "setsar=1"]
    layers = [e for e in edits if e["op"] == "insert"]
    fx = [e for e in edits if e["op"] != "insert"]
    if fx:
        effects(filters, fx, None, 0, source["duration"], w, h, count, 30)
    cmd = ["ffmpeg", "-filter_threads", "2", "-framerate", "30", "-i", path]
    if layers:
        from .source_edits import inspect
        layer, = layers
        clip = layer["clip"]
        need(inspect(clip["path"])["stamp"] == clip["stamp"], "Video changed. Select it again.")
        meta = media.probe(clip["path"])
        hdr = media.hdr_to_sdr_args(transfer=meta["transfer"])
        x = {"left": "W*.05", "center": "(W-w)/2", "right": "W*.95-w"}[layer.get("side", "right")]
        pip = ["setpts=PTS-STARTPTS", hdr, "fps=30",
               f"scale={max(2, int(w*.42)//2*2)}:{max(2, int(h*.72)//2*2)}:force_original_aspect_ratio=decrease:force_divisible_by=2",
               "setsar=1", "format=yuv420p"]
        span = min(source["duration"], layer["trimOut"] - layer["trimIn"])
        graph = (f"[0:v]{','.join(filters)}[base];[1:v]{','.join(filter(None,pip))}[pip];"
                 f"[base][pip]overlay=x='{x}':y=(H-h)/2:eof_action=pass:repeatlast=0[out]")
        cmd += ["-ss", str(layer["trimIn"]), "-t", str(span), "-i", clip["path"],
                "-filter_complex", graph, "-map", "[out]"]
    else:
        cmd += ["-vf", ",".join(filters)]
    media.run([*cmd, "-frames:v", str(count), *media.delivery_args(crf=16, preset="veryfast", audio=False), "-threads", "4", output])
    result = media.probe(output)
    need(abs(result["duration"] - count/30) < .05, "Could not verify the photo duration")
    return [dict(offset=0, start=0, rate=1, inserted=False)], result
