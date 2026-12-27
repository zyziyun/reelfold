"""Clip-local filter chains for review edits. All assets stay on this machine."""
import math
import os

from .common import need
from .source_timeline import image


def motion(kind, value, w, h, count, fps, begin=0, finish=1, repeat=1):
    """Progress follows source position even across an overlapping speed change."""
    amount = value / 100
    def progress(frame):
        return f"({begin}+({finish-begin})*{frame}/{max(count-1, 1)})"
    if kind == "tilt":
        return [f"v360=input=flat:output=flat:ih_fov=90:iv_fov=75:h_fov=64:v_fov=52:yaw={value*.33}:w={w}:h={h}"]
    if kind == "rotate":
        # Overscan keeps all four corners covered even on a portrait shot.
        pad = 1 + max(w/h, h/w) * amount * .45
        return [f"scale={int(w*pad)//2*2}:{int(h*pad)//2*2}",
                f"rotate='{amount*.4}*sin(PI*{progress('n')})'", f"crop={w}:{h}", "setsar=1"]
    if kind == "parallax":
        # Perspective sweep. Update absolute camera angle, never accumulate rotation.
        steps = min(count, 90)
        commands = ";".join(f"{i*count/fps/steps:.6f} v360 yaw "
                            f"{(2*(begin+(finish-begin)*i/max(steps-1, 1))-1)*amount*30:.4f}"
                            for i in range(steps))
        return [f"sendcmd=c='{commands}'",
                f"v360=input=flat:output=flat:reset_rot=1:ih_fov=90:iv_fov=75:h_fov=64:v_fov=52:w={w}:h={h}"]
    corners = {"nw": (0, 0), "ne": (1, 0), "sw": (0, 1), "se": (1, 1)}
    if kind in ("pulse", "push") or kind in corners:
        x, y = corners.get(kind, (.5, .5))
        p = progress("on")
        ease = f"(1-cos({2 if kind == 'pulse' else 1}*PI*{p}))/2"
        return [f"zoompan=z='1+{amount}*{ease}':x='{x}*(iw-iw/zoom)':y='{y}*(ih-ih/zoom)':d={repeat}:s={w}x{h}:fps={fps:.8f}"]
    return []


def straighten(e, a, b, w, h, count, fps):
    """Use one source clock for leveling and the optional turn, even across splits."""
    kind = e["motion"]
    angle = math.radians(e["value"])
    start = (a-e["start"])/(e["end"]-e["start"])
    span = (b-a)/(e["end"]-e["start"])
    p = f"({start}+{span}*n/{max(1,count-1)})"
    spin = kind in ("spin", "spinBack")
    if kind == "straight":
        radians = str(angle)
    elif spin:
        # Ease to level first. A full spin is always explicit, never a scan default.
        turn = f"((1-cos(PI*max(0,({p}-.3)/.7)))/2)"
        radians = f"{angle}*(1-cos(PI*min(1,{p}/.3)))/2+{2 if kind=='spin' else -2}*PI*{turn}"
    else:
        radians = f"{angle}*(1-cos(PI*{p}))/2"
    # Inscribe the viewport in the rotated source. A single smooth zoom envelope
    # covers the complete turn without pumping four times or allocating a huge pad.
    ratio = max(w/h, h/w)
    pad = 1+6/min(w,h)
    base = pad*(math.cos(angle)+ratio*abs(math.sin(angle)))
    zoom = str(base)
    if spin:
        peak = pad*math.hypot(1, ratio)
        ramp = f"min(1,10*min({turn},1-{turn}))"
        zoom = f"{base}+{peak-base}*(1-pow(1-{ramp},2))"
    if kind == "levelPulse":
        zoom += f"+.14*(1-cos(2*PI*{p}))/2"
    if kind == "straight":
        cw, ch = int(w/base)//2*2, int(h/base)//2*2
        crop = [f"crop={cw}:{ch}", f"scale={w}:{h}", "setsar=1"]
    else:
        # zoompan's output index starts at zero like rotate's input index.
        zoom = zoom.replace("*n/", "*on/")
        crop = [f"zoompan=z='{zoom}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=1:s={w}x{h}:fps={fps:.8f}"]
    return [f"rotate='{radians}'", *crop]


def effects(video, fx, hold, a, b, w, h, count, fps):
    for e in fx:
        if e["op"] == "crop":
            side = e["side"]
            frac = 1 - e["value"]/100
            cw, ch = int(w*frac)//2*2, int(h*frac)//2*2
            x = {"left": w-cw, "right": 0}.get(side, (w-cw)//2)
            y = {"top": h-ch, "bottom": 0}.get(side, (h-ch)//2)
            video.extend([f"crop={cw}:{ch}:{x}:{y}", f"scale={w}:{h}", "setsar=1"])
        # Blend neighbours before retiming. Each timeline part has its own
        # input, so no frame leaks across a cut or into an adjacent range.
        if e["op"] == "blend" and not hold:
            video.append("tmix=frames=3:weights='1 2 1'")
        if e["op"] == "deflicker" and count >= 5:
            video.append("deflicker=size=5:mode=am")
    video.append(f"fps={fps:.8f}")
    if hold:
        video.append("trim=end_frame=1")
    video.extend(["tpad=stop_mode=clone:stop=-1", f"trim=end_frame={count}", "setpts=PTS-STARTPTS"])
    for e in fx:
        if e["op"] == "level":
            video.extend(straighten(e, a, b, w, h, count, fps))
        if e["op"] == "smooth":
            # Spatial denoising only. Never sample frames outside this selection.
            from vstudio.ffmpeg_filters import denoise
            video.append(denoise())
        if e["op"] == "brightness":
            video.append(f"lutyuv=y='clip((val-16)*{1+e['value']/100}+16,16,235)'")
        if e["op"] == "highlights":
            # Limited-range luma. Smooth shoulder above 150 with a positive
            # slope even at full strength. Clipped detail cannot be recovered.
            video.append(f"lutyuv=y='val-{e['value']/200}*pow(max(val-150,0),2)/85'")
    for e in fx:
        if e["op"] == "tilt":
            length = e["end"] - e["start"]
            video.extend(motion(e["motion"], e["value"], w, h, count, fps,
                                (a-e["start"])/length, (b-e["start"])/length))
    for e in fx:
        if e["op"] == "warm":
            video.extend(["colorbalance=rm=.045:bm=-.035:pl=1", "format=yuv420p"])
        if e["op"] == "cool":
            video.extend(["colorbalance=rm=-.035:bm=.045:pl=1", "format=yuv420p"])
        if e["op"] == "mono":
            video.append("lutyuv=u=128:v=128")
        if e["op"] == "triptych":
            # Repeat the middle third. Round up to chroma alignment, then trim
            # the outer edges so even non-divisible sizes keep their exact SAR.
            if w >= h:
                video.extend([f"crop={2*((w+5)//6)}:{h}", "split=3,hstack=inputs=3"])
            else:
                video.extend([f"crop={w}:{2*((h+5)//6)}", "split=3,vstack=inputs=3"])
            video.extend([f"crop={w}:{h}", "setsar=1"])
    if hold and hold["op"] == "freeze":
        video.extend(motion(hold["motion"], 18, w, h, count, fps))


def overlays(folder, cmd, graph, hold, i, index, w, h, length, fps):
    from PIL import Image, ImageOps
    from vstudio.project.adapters.photo_inputs import _readable
    photos = hold["photos"]
    # Keep the original stagger for small sets. A large grid enters as one layer so the
    # last photo is visible even on short holds and FFmpeg doesn't open a file per tile.
    grid = len(photos) > 6
    cols = math.ceil(math.sqrt(len(photos))) if grid else min(len(photos), 3)
    rows = math.ceil(len(photos) / cols)
    side = hold["side"]
    width = .44 if side != "center" else (.54 if cols == 1 else .82)
    cx = {"left": .26, "center": .5, "right": .74}[side]
    canvas = Image.new("RGBA", (w, h)) if grid else None
    label = f"bg{i}"
    for j, photo in enumerate(photos):
        need(image(photo["path"]) == photo, "Photo changed. Select it again.")
        key = f"still{i}_{j}"
        with Image.open(_readable(photo["path"], folder, key)) as source:
            img = ImageOps.exif_transpose(source).convert("RGBA")
            img.thumbnail((max(1, int(w*width/cols*.96)), max(1, int(h*.72/rows))), Image.Resampling.LANCZOS)
        x = w * (cx + ((j % cols) - (min(cols, len(photos)-j//cols*cols)-1)/2)*width/cols)
        y = h * (.5 + (j//cols - (rows-1)/2)*.77/rows)
        if canvas is not None:
            canvas.alpha_composite(img, (round(x-img.width/2), round(y-img.height/2)))
            if j < len(photos)-1:
                continue
            img, x, y = canvas, w/2, h/2
        path = os.path.join(folder, key + ".png")
        img.save(path)
        cmd.extend(["-i", path])
        offset = ""
        filters = f"format=rgba,tpad=stop_mode=clone:stop_duration={length+.2},fps={fps:.8f}"
        if hold["animate"]:
            delay = 0 if grid else min(.11, length*.06)*j
            duration = min(.32, length*.28)
            filters += f",fade=t=in:st={delay}:d={duration}:alpha=1"
            offset = f"+{h*.08}*pow(1-clip((t-{delay})/{duration},0,1),3)"
        graph.append(f"[{index}:v]{filters}[{key}]")
        target = f"v{i}" if j == len(photos)-1 else f"layer{i}_{j}"
        graph.append(f"[{label}][{key}]overlay=x='{x}-w/2':y='{y}-h/2{offset}':shortest=1,trim=end_frame={round(length*fps)},setpts=N/({fps:.8f}*TB)[{target}]")
        label = target
        index += 1
    return index
