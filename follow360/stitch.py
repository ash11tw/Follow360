"""Prepare the join between two X3 lenses in camera coordinates.

Each pair carries a small circular table of displacements, independent of the
view or tracking target. Sample both original images only at the final rays.
"""

from functools import lru_cache

import cv2
import numpy as np

X3_FOV = 191
SECTORS = 160
STEP = 24
ROWS = SECTORS * STEP
# One radial pixel corresponds to 1/R radians around the overlap circle.
R = ROWS / (2 * np.pi)
HALF = 36
MAX_X = 26
MAX_Y = STEP // 2
# Correct up to 84 strip pixels into each lens, then use the nominal geometry.
FADE = 84
EDGE_Z = np.sin(FADE * np.pi / (2 * R))
PHI = np.arange(SECTORS) * (2 * np.pi / SECTORS)
BASIS = np.column_stack((np.ones(SECTORS), np.sin(PHI), np.cos(PHI)))


class StitchedPair(list):
    """Original pixels plus a per-frame stitch, also usable by cached views."""

    def __init__(self, images):
        super().__init__(images)
        self.seam, self.gains = alignment(images)


@lru_cache(maxsize=3)
def strip_maps(size):
    # Repeat the first and last 24 rows across the angular wrap.
    phi = np.arange(-STEP, ROWS + STEP, dtype="f")[:, None] / R
    t = np.arange(-HALF, HALF + 1, dtype="f") / R
    center = (size - 1) * 0.5
    radius = (size - 1) * 90 / X3_FOV
    return tuple(
        cv2.convertMaps(
            center + sign * np.cos(phi) * radius * (1 + sign * t),
            center + np.sin(phi) * radius * (1 + sign * t),
            cv2.CV_16SC2,
        )
        for sign in (1, -1)
    )


def alignment(images):
    size = images[0].shape[0]
    if size < 384 or any(im.shape != (size, size, 3) for im in images):
        return None, None
    strips = [
        cv2.remap(img, *maps, cv2.INTER_LINEAR)
        for img, maps in zip(images, strip_maps(size))
    ]
    a, b = [cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY) for strip in strips]
    shifts = np.zeros((SECTORS, 2))
    quality = np.zeros(SECTORS)
    for i in range(SECTORS):
        y = (i + 1) * STEP
        template = a[y - MAX_Y : y + MAX_Y, MAX_X : -MAX_X]
        if cv2.meanStdDev(template)[1][0, 0] < 5:
            continue
        scores = cv2.matchTemplate(
            b[y - STEP : y + STEP], template, cv2.TM_CCOEFF_NORMED
        )
        _, peak, _, (x, v) = cv2.minMaxLoc(scores)
        if peak < 0.67 or not (0 < x < 2 * MAX_X and 0 < v < 2 * MAX_Y):
            continue
        dx = subpixel(*scores[v, x - 1 : x + 2])
        dy = subpixel(*scores[v - 1 : v + 2, x])
        # Ignore repeated patterns with another equally plausible match.
        scores[max(0, v - 3) : v + 4, max(0, x - 3) : x + 4] = -1
        margin = peak - cv2.minMaxLoc(scores)[1]
        if margin < 0.025:
            continue
        shifts[i] = x + dx - MAX_X, v + dy - MAX_Y
        quality[i] = min(1, margin * 8) * min(1, 4 * (peak - 0.67))
    if not quality.any():
        return None, None
    seam = smooth_matches(shifts, quality)
    return seam, color_gains(strips, seam)


def color_gains(strips, seam):
    """Compare corresponding pixels after alignment, ignoring clipped areas."""
    samples = []
    y = (np.arange(SECTORS)[:, None] + 1) * STEP
    x = HALF + np.arange(-8, 9, 2, dtype="f")
    for sign, strip in zip((-0.5, 0.5), strips):
        u = x + sign * seam[:, 0:1]
        v = np.broadcast_to(y + sign * seam[:, 1:2], u.shape).astype("f")
        samples.append(cv2.remap(strip, u, v, cv2.INTER_LINEAR).astype("f"))
    a, b = samples
    valid = (
        (np.minimum(a, b).min(axis=2) > 32)
        & (np.maximum(a, b).max(axis=2) < 242)
        & (np.abs(a - b).max(axis=2) < 42)
    )
    if valid.any(axis=1).sum() < 16:
        return None
    ratio = np.median(np.log(a[valid] / b[valid]), axis=0)
    # Move both lenses toward a shared midpoint. Cap the effect of bad matches.
    gain = np.exp(np.clip(0.5 * ratio, -0.08, 0.08))
    return 1 / gain, gain


def subpixel(left, peak, right):
    return 0.5 * (right - left) / max(2 * peak - left - right, 1e-6)


def smooth_matches(shifts, quality):
    """Separate broad lens misalignment from local parallax around the ring."""
    trend = np.zeros_like(shifts)
    strength = 0.0
    if np.count_nonzero(quality > 0.25) >= 12:
        weights = quality.copy()
        for _ in range(4):
            design = BASIS * weights[:, None]
            if np.linalg.cond(design) > 5:
                break
            fit = np.linalg.lstsq(design, shifts * weights[:, None], rcond=None)[0]
            trend = BASIS @ fit
            error = np.linalg.norm(shifts - trend, axis=1)
            weights = quality / np.maximum(1, error / 2)
            strength = min(1, np.sum(weights**2) / 18)
    trend *= strength
    residual = shifts - trend
    confidence = quality**2
    if strength > 0.5:
        confidence /= np.maximum(1, np.linalg.norm(residual, axis=1) / 8) ** 2
    data = np.column_stack((residual * confidence[:, None], confidence))
    local = cv2.GaussianBlur(
        np.pad(data, ((3, 3), (0, 0)), mode="wrap"), (1, 7), 0, sigmaY=0.95
    )[3:-3]
    support = local[:, 2:]
    offset = trend + local[:, :2] / (support + 0.04)
    offset = np.clip(offset, [-MAX_X, -MAX_Y], [MAX_X, MAX_Y])
    confidence = np.clip(support * 4 + strength * 0.45, 0, 1)
    return np.column_stack((offset, confidence)).astype("f")


def smoothstep(x):
    t = np.clip(x, 0, 1)
    return t * t * (3 - 2 * t)


def aligned_rays(x, y, theta, table):
    """Return symmetric radial and angular offsets and a confidence-based mask."""
    phi = np.arctan2(-y, x)
    pos = phi * (SECTORS / (2 * np.pi))
    base = np.floor(pos).astype(np.int32)
    frac = (pos - base).astype("f")
    p, q = table[base % SECTORS], table[(base + 1) % SECTORS]
    dx, dy, confidence = cv2.split(p + (q - p) * frac[..., None])
    distance = (theta - np.pi / 2) * (2 * R / np.pi)
    # Fade the geometric correction out before entering the lens interior.
    fade = smoothstep((FADE - np.abs(distance)) / 70)
    width = 41 - 34 * confidence
    weight = smoothstep(0.5 - distance / width)
    return phi, dx * fade * (np.pi / (4 * R)), dy * fade / (2 * R), weight
