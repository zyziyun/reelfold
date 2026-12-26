"""Conservative, local-only checks on the already oriented review thumbnails."""
import math
from statistics import median


def correction(gray):
    """Estimate roll from parallel lines, resisting perspective and isolated edges."""
    import cv2
    h, w = gray.shape
    if min(h, w) < 80:
        return None
    lines = cv2.HoughLinesP(cv2.Canny(gray, 55, 150), 1, math.pi/360, 40,
                            minLineLength=.32*min(h, w), maxLineGap=5)
    if lines is None:
        return None
    votes = []
    # OpenCV returns segments as either (N, 1, 4) or (N, 4), depending on the binding.
    for x, y, x1, y1 in lines.reshape(-1, 4):
        dx, dy = x1-x, y1-y
        angle = math.degrees(math.atan2(dy, dx))
        horizontal = abs(dx) > abs(dy)
        slope = (angle+45) % 90 - 45
        position = (y+y1)/(2*h) if horizontal else (x+x1)/(2*w)
        if (abs(slope) < 9 and .08 < position < .92
                and (abs(dx)/w if horizontal else abs(dy)/h) > .4):
            votes.append((slope, horizontal, position))
    if len(votes) < 2:
        return None
    roll = median(v[0] for v in votes)
    aligned = [v for v in votes if abs(v[0]-roll) <= .65]
    if not 1.2 <= abs(roll) <= 6 or len(aligned) < .8*len(votes):
        return None
    # Two sides of the same line are not independent evidence.
    if len({v[1] for v in aligned}) == 1 and max(v[2] for v in aligned)-min(v[2] for v in aligned) < .22:
        return None
    return -roll


def hot(gray):
    """Look for textured bright areas, not blown whites, light bulbs or a blank slide."""
    import numpy as np
    bright = gray >= 225
    if not .13 < bright.mean() < .75 or (gray >= 251).mean() > bright.mean() * .18:
        return False
    return float(np.std(gray[bright])) > 4 and (gray < 160).mean() > .15


def inspect_samples(samples, interval, duration, add):
    import cv2
    if len(samples) < 2 or interval > 3 or duration < 1:
        return
    frames = [cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY) for _, frame in samples]
    if len(frames) >= 3 and samples[-1][0] + interval >= duration:
        angles = [correction(frame) for frame in frames]
        if None not in angles and max(angles)-min(angles) <= .8:
            add(samples[len(samples)//2][0], "horizon", op="level", start=0, end=duration,
                motion="straight", value=round(median(angles), 1))
    # Limit a local suggestion to the longest sustained run.
    start = end = run = 0
    for i, frame in enumerate(frames):
        if not hot(frame):
            run = i+1
        elif i+1-run > end-start:
            start, end = run, i+1
    if end-start >= 2:
        a, b = samples[start][0], samples[end-1][0]
        add((a+b)/2, "lights", op="highlights", value=30,
            start=0 if not start else max(0, a-interval/2),
            end=duration if b+interval >= duration else min(duration, b+interval/2))
