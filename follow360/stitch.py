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
# Spread the lens calibration over ~42 degrees. Keep depth-dependent
# corrections close to the join so they cannot bend the whole image.
LENS_FADE = 288
LOCAL_FADE = 96
COLOR_HALF = 18  # Stay within the common image area after registration.
COLOR_FADE = 120
COLOR_EDGE_Z = np.sin(COLOR_FADE * np.pi / (2 * R))
EDGE_Z = np.sin(max(COLOR_FADE, LENS_FADE) * np.pi / (2 * R))
PHI = np.arange(SECTORS) * (2 * np.pi / SECTORS)
BASIS = np.column_stack((np.ones(SECTORS), np.sin(PHI), np.cos(PHI)))


class StitchedPair(list):
    """Original pixels plus a per-frame stitch, also usable by cached views."""

    def __init__(self, images, previous=None, *, steady=False):
        super().__init__(images)
        self.seam, self.gains, self.balance = alignment(images, previous, steady=steady)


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


def alignment(images, previous=None, *, steady=False):
    size = images[0].shape[0]
    if size < 384 or any(im.shape != (size, size, 3) for im in images):
        return None, None, None
    strips = [
        cv2.remap(img, *maps, cv2.INTER_LINEAR)
        for img, maps in zip(images, strip_maps(size))
    ]
    a, b = [cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY) for strip in strips]
    shifts = np.zeros((SECTORS, 2))
    quality = np.zeros(SECTORS)
    for i in range(SECTORS):
        y = (i + 1) * STEP
        template = a[y - MAX_Y : y + MAX_Y, MAX_X:-MAX_X]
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
        return None, None, None
    seam = smooth_matches(shifts, quality, previous, steady=steady)
    gains, balance = color_gains(strips, seam)
    return seam, gains, balance


def color_gains(strips, seam):
    """Match overall color, then measure the remaining local exposure and tint."""
    # Sample in camera space so the correction follows the lens, even in a crop.
    samples = []
    y = np.arange(STEP, ROWS + STEP, 3, dtype="f")[:, None]
    x = HALF + np.arange(-COLOR_HALF, COLOR_HALF + 1, dtype="f")
    shifts = cv2.remap(
        seam[:, None, :2],
        np.zeros_like(y),
        (y - STEP) / STEP,
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_WRAP,
    )[:, 0]
    for sign, strip in zip((-0.5, 0.5), strips):
        u = x + sign * shifts[:, 0:1]
        v = np.broadcast_to(y + sign * shifts[:, 1:2], u.shape).astype("f")
        samples.append(cv2.remap(strip, u, v, cv2.INTER_LINEAR).astype("f"))
    a, b = samples
    valid = (
        (np.minimum(a, b).min(axis=2) > 32)
        & (np.maximum(a, b).max(axis=2) < 242)
        & (np.abs(a - b).max(axis=2) < 42)
    )
    if valid.reshape(SECTORS, -1).any(axis=1).sum() < 16:
        return None, None
    midpoint = np.median(np.log(a[valid] / b[valid]), axis=0)
    midpoint = np.clip(midpoint, -0.16, 0.16)
    gain = np.exp(0.5 * midpoint)

    balance = local_balance(a / gain, b * gain, valid)
    return (1 / gain, gain), balance


def _smooth_strip(values, confidence, sigma_x, sigma_y, damping):
    """Weighted blur around the lens. Only the angular axis wraps."""
    pad = 4 * sigma_y
    data = np.dstack((values * confidence[..., None], confidence))
    field = cv2.GaussianBlur(
        np.pad(data, ((pad, pad), (0, 0), (0, 0)), mode="wrap"),
        (0, 0),
        sigmaX=sigma_x,
        sigmaY=sigma_y,
    )[pad:-pad]
    return field[..., :3] / (field[..., 3:] + damping)


def local_balance(a, b, valid):
    """Estimate local log gains on aligned, globally balanced strips."""
    # Avoid carrying misregistered silhouettes into the color field. Normalize
    # by the amount of usable evidence and wrap along the circular join.
    residual = np.log(np.maximum(a, 1) / np.maximum(b, 1))
    confidence = valid / (1 + (np.max(np.abs(residual), axis=2) / 0.1) ** 4)
    local = _smooth_strip(residual, confidence, 6, 4, 0.012)
    local = np.clip(local, -0.16, 0.16)
    # In smooth areas a radial brightness falloff can affect both lenses.
    # Measure the broad shading separately from registration or fine detail.
    mid = a.shape[1] // 2 + 1
    zone = np.hstack((a[:, :mid], b[:, mid:]))
    colors = np.log(np.maximum(zone, 10))
    colors[:, :mid] -= 0.5 * local[:, :mid]
    colors[:, mid:] += 0.5 * local[:, mid:]
    level = np.mean(colors, axis=1, keepdims=True)
    flat = 1 / (1 + (np.max(colors.std(axis=1), axis=1) / 0.055) ** 4)
    flat *= valid.mean(axis=1)
    flat *= np.all((zone > 35) & (zone < 244), axis=(1, 2))
    # Preserve natural gradients seen equally by both lenses.
    mismatch = np.mean(np.abs(residual), axis=(1, 2))
    flat *= np.minimum(1, mismatch / 0.02)
    delta = np.clip(level - colors, -0.08, 0.08)
    slope = _smooth_strip(
        delta, np.broadcast_to(flat[:, None], valid.shape), 2, 8, 0.065
    )
    left = slope - 0.5 * local
    right = slope + 0.5 * local
    return left.astype("f"), right.astype("f")


def balance_field(phi, theta, weight, table):
    """Apply local gains over a wider band than the high-frequency join."""
    distance = (theta - np.pi / 2) * (2 * R / np.pi)
    x = np.clip(distance + COLOR_HALF, 0, 2 * COLOR_HALF)
    y = phi * (table[0].shape[0] / (2 * np.pi))
    x, y = x.astype("f", copy=False), y.astype("f", copy=False)
    left, right = [
        cv2.remap(field, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
        for field in table
    ]
    local = right + (left - right) * weight[..., None]
    fade = smoothstep((COLOR_FADE - np.abs(distance)) / (COLOR_FADE - COLOR_HALF))
    return np.exp(local * fade[..., None]).astype("f", copy=False)


def subpixel(left, peak, right):
    return 0.5 * (right - left) / max(2 * peak - left - right, 1e-6)


def smooth_matches(shifts, quality, previous=None, *, steady=False):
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
    if previous is None or not steady:
        trend *= strength
        if previous is not None:
            prior = previous[:, 3:5]
            if strength < 0.5 or np.mean((trend - prior) ** 2) < 36:
                trend = prior + (0.05 + 0.15 * strength) * (trend - prior)
    else:
        # Sparse matches are a loss of evidence, not a new lens calibration.
        # Do not contract an established calibration towards zero on every
        # featureless patch. Allow an immediate reset on a strong new fit.
        prior = previous[:, 3:5]
        if strength < 0.5 or np.mean((trend - prior) ** 2) < 36:
            trend = prior + (0.045 * strength) * (trend - prior)
        else:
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
    offset = stabilize_offsets(offset, None if previous is None else previous[:, :2])
    if steady and previous is not None:
        past = previous[:, :2]
        # A sector losing its matches should not snap back to the broad
        # calibration for a frame. Let its local correction decay gently.
        # Dense matches still follow a nearby object immediately.
        trust = smoothstep(support / 0.35)
        carry = trend + 0.84 * (past - previous[:, 3:5])
        offset = offset * trust + carry * (1 - trust)
        offset = np.clip(offset, [-MAX_X, -MAX_Y], [MAX_X, MAX_Y])
    # The full displacement aligns the overlap. Only its low-frequency
    # component should affect rays far inside either lens.
    return np.column_stack((offset, confidence, trend)).astype("f")


def smoothstep(x):
    t = np.clip(x, 0, 1)
    return t * t * (3 - 2 * t)


def geometry_weights(distance):
    """Taper calibration and parallax independently, preserving the overlap."""
    r = np.abs(distance)
    return (
        smoothstep((LENS_FADE - r) / (LENS_FADE - 14)),
        smoothstep((LOCAL_FADE - r) / (LOCAL_FADE - 14)),
    )


def stabilize_offsets(current, previous):
    """Damp small match fluctuations without trailing a fast-moving object.

    Both tables use strip pixels at fixed angles around the camera. The
    history correction peaks at 0.72 pixels and decays for large changes.
    """
    if previous is None:
        return current
    delta = current - previous
    error2 = np.sum(delta * delta, axis=1, keepdims=True)
    return current - delta * (0.72 / (1 + error2 / 4))


def aligned_rays(x, y, theta, table):
    """Return symmetric radial and angular offsets and a confidence-based mask."""
    phi = np.arctan2(-y, x)
    pos = phi * (SECTORS / (2 * np.pi))
    base = np.floor(pos).astype(np.int32)
    frac = (pos - base).astype("f")
    p, q = table[base % SECTORS], table[(base + 1) % SECTORS]
    dx, dy, confidence, tx, ty = cv2.split(p + (q - p) * frac[..., None])
    distance = (theta - np.pi / 2) * (2 * R / np.pi)
    broad, local = geometry_weights(distance)
    dx = tx * broad + (dx - tx) * local
    dy = ty * broad + (dy - ty) * local
    width = 41 - 34 * confidence
    weight = smoothstep(0.5 - distance / width)
    return phi, dx * (np.pi / (4 * R)), dy / (2 * R), weight
