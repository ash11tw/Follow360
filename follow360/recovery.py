"""Propose a local return after an obstruction. No subject-specific colors."""

import cv2
import numpy as np


def _hue(image):
    h, s, v = cv2.split(cv2.cvtColor(image, cv2.COLOR_BGR2HSV))
    vivid = (s >= 90) & (v >= 65)
    if vivid.sum() < max(8, s.size * 0.005):
        return None
    # A single saturated accent can survive a change of pose and scale.
    counts = np.bincount(h[vivid], minlength=180)
    hist = sum(np.roll(counts, i) for i in range(-5, 6))
    if hist.max() < 0.55 * vivid.sum():
        return None
    return int(hist.argmax())


def _accent(image, hue):
    h, s, v = cv2.split(cv2.cvtColor(image, cv2.COLOR_BGR2HSV))
    delta = np.abs((h.astype("f") - hue + 90) % 180 - 90)
    return (
        np.clip((s.astype("f") - 64) / 80, 0, 1)
        * np.minimum(v.astype("f") / 92, 1)
        * np.maximum(0, 1 - delta / 12)
    )


def accent_matches(anchor, view):
    """Verify the accent's position and strength on the full-detail proposal."""
    hue = _hue(anchor)
    if hue is None:
        return True
    tip = _accent(anchor, hue)
    signal = cv2.resize(
        _accent(view, hue), tip.shape[::-1], interpolation=cv2.INTER_AREA
    )
    # Normalized correlation alone can turn a faint background tint into
    # a strong match. Require actual color energy in the same region.
    overlap = float(np.minimum(signal, tip).sum())
    return overlap >= 0.4 * float(tip.sum()) and signal.max() >= 0.5 * tip.max()


def _response(area, ref, shape, method=cv2.TM_CCOEFF_NORMED):
    resized = cv2.resize(ref, shape, interpolation=cv2.INTER_AREA)
    return cv2.matchTemplate(area, resized, method)


def locate(area, anchor, recent, size, scale, density):
    """Return only a unique proposal. The caller must verify it over time."""
    hue = _hue(anchor)
    if hue is not None:
        signal, tip = _accent(area, hue), _accent(anchor, hue)
    options = []
    for factor in (1.0, 0.78, 1.33, 0.57, 1.8, 2.35, 2.9):
        candidate_scale = scale * factor
        w, h = np.rint(size * candidate_scale * density).astype(int)
        if (
            not 0.2 <= candidate_scale <= 3
            or min(w, h) < 7
            or h > area.shape[0]
            or w > area.shape[1]
        ):
            continue
        first = _response(area, anchor, (w, h))
        last = _response(area, recent, (w, h))
        ranks = first * 0.7 + last * 0.3
        if hue is not None:
            color = _response(signal, tip, (w, h), cv2.TM_CCORR_NORMED)
            ranks = ranks * 0.55 + color * 0.45
        for _ in range(3):
            _, score, _, (i, j) = cv2.minMaxLoc(ranks)
            if score < 0.5:
                break
            ranks[
                max(0, j - h // 2) : j + h // 2 + 1, max(0, i - w // 2) : i + w // 2 + 1
            ] = -1
            if hue is not None:
                if color[j, i] < 0.48 or first[j, i] < 0.35 or last[j, i] < 0.22:
                    continue
            elif first[j, i] < 0.56 or last[j, i] < 0.42:
                continue
            part = cv2.resize(area[j : j + h, i : i + w], anchor.shape[1::-1])
            diff = cv2.absdiff(part, anchor).mean()
            if diff > 48:
                continue
            center = np.array([i + w / 2, j + h / 2]) / density
            options.append((score - diff / 750, center, candidate_scale))
    if not options:
        return None
    best, pos, scale = max(options, key=lambda q: q[0])
    if best < (0.5 if hue is not None else 0.56) or any(
        best - score < 0.05 and np.max(np.abs(other - pos) / (size * scale)) > 0.6
        for score, other, _ in options
    ):
        return None
    return pos, scale
