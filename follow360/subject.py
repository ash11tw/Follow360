"""Follow a user-selected patch through a 360 video, with no class restrictions."""

from pathlib import Path

import cv2
import numpy as np

from .projection import draw, preview, projection
from .review import LENS, camera_ranges, frame_number, render_ranges
from .stabilize import orientation, stabilized_source

WIDTH, HEIGHT = 1600, 800


def attitudes(source, stabilize):
    if stabilize:
        return orientation(source)
    return np.broadcast_to(np.eye(3, dtype="f"), (source.frames, 3, 3))


def prepare_subject(source, stabilize):
    if stabilize:
        return stabilized_source(source)
    return source, attitudes(source, False)


def selection_frame(source, start, rotations):
    n = frame_number(source, start)
    index, images = next(source.images(start=n, small=True), (None, None))
    if index != n:
        raise ValueError("Cannot decode the requested starting frame")
    return preview(images, LENS, WIDTH, rotations[n])


def selection_pixels(box):
    """Normalize input shared across the picker, CLI and MCP."""
    b = np.asarray(box, dtype=float)
    if b.shape != (4,) or not np.isfinite(b).all():
        raise ValueError(
            "Use a box of four finite fractions [left, top, width, height]"
        )
    x, y, w, h = b
    if min(x, y) < 0 or x + w > 1.000001 or y + h > 1.000001 or w > 0.45 or h > 0.8:
        raise ValueError(
            "Choose one subject within the image, up to 45% wide and 80% tall"
        )
    rect = np.rint(b * [WIDTH, HEIGHT, WIDTH, HEIGHT]).astype(int)
    if min(rect[2:]) < 10:
        raise ValueError("Choose a larger patch, at least 10 by 10 preview pixels")
    return tuple(map(int, rect))


def patch(images, rotation, x, y, w, h):
    """Project just the search window, wrapping horizontally at the meridian."""
    yaw = (np.arange(x, x + w, dtype="f") % WIDTH / WIDTH - 0.5) * (2 * np.pi)
    pitch = (0.5 - np.arange(y, y + h, dtype="f") / (HEIGHT - 1)) * np.pi
    rays = np.empty((h, w, 3), dtype="f")
    rays[:, :, 0] = np.cos(pitch[:, None]) * np.sin(yaw)
    rays[:, :, 1] = np.sin(pitch[:, None])
    rays[:, :, 2] = np.cos(pitch[:, None]) * np.cos(yaw)
    rays = rays @ np.asarray(rotation, dtype="f")
    return draw(images, projection(images, LENS, rays, w, h))


class Subject:
    """Match both a fixed anchor and a slowly updated appearance near the predicted position."""

    def __init__(self, images, rotation, box):
        x, y, w, h = selection_pixels(box)
        self.center = np.array([x + w / 2, y + h / 2])
        self.size = np.array([w, h])
        self.velocity = np.zeros(2)
        self.scale = 1.0
        self.misses = 0
        first = patch(images, rotation, x, y, w, h)
        if np.max(first.std(axis=(0, 1))) < 6:
            raise ValueError(
                "Select a distinctive area with texture or contrasting edges"
            )
        self.anchor = first
        self.recent = first

    def update(self, images, rotation):
        prediction = self.center + self.velocity * (1 + self.misses)
        w, h = np.rint(self.size * self.scale).astype(int)
        pad = min(170, max(32, int(0.55 * max(w, h))) + self.misses * 12)
        left = round(prediction[0] - w / 2) - pad
        top = max(0, min(HEIGHT - h, round(prediction[1] - h / 2)) - pad)
        crop = patch(
            images, rotation, left, top, w + pad * 2, min(HEIGHT - top, h + pad * 2)
        )
        best = None
        for factor in (1.0, 0.96, 1.04):
            scale = self.scale * factor
            tw, th = np.rint(self.size * scale).astype(int)
            if (
                not 0.45 <= scale <= 2.5
                or min(tw, th) < 8
                or tw > crop.shape[1]
                or th > crop.shape[0]
            ):
                continue
            template = cv2.resize(self.recent, (tw, th))
            scores = cv2.matchTemplate(crop, template, cv2.TM_CCOEFF_NORMED)
            _, score, _, (i, j) = cv2.minMaxLoc(scores)
            pos = np.array([left + i + tw / 2, top + j + th / 2])
            quality = (
                score
                - 0.06 * np.linalg.norm(pos - prediction) / pad
                - 0.007 * (factor != 1)
            )
            if best is None or quality > best[0]:
                best = (quality, score, pos, scale, crop[j : j + th, i : i + tw])
        if best is not None and best[0] >= 0.55:
            _, score, center, scale, part = best
            resized = cv2.resize(part, tuple(self.size))
            anchor_score = cv2.matchTemplate(
                resized, self.anchor, cv2.TM_CCOEFF_NORMED
            )[0, 0]
            # A partially obscured target can still match the adaptive patch.
            # Check against the first view before extending the track.
            if anchor_score >= 0.57:
                self.velocity = 0.55 * self.velocity + 0.45 * (center - self.center) / (
                    1 + self.misses
                )
                self.center, self.scale = center, scale
                self.misses = 0
                if score > 0.72 and anchor_score > 0.62:
                    self.recent = cv2.addWeighted(self.recent, 0.92, resized, 0.08, 0)
                return True
        self.misses += 1
        return False

    def keyframe(self, n, fps, mode):
        x, y = self.center
        w, h = self.size * self.scale
        pitch = (0.5 - y / (HEIGHT - 1)) * 180
        width = w * 360 / WIDTH * max(0.15, np.cos(np.deg2rad(pitch)))
        height = h * 180 / HEIGHT
        # Leave room for motion on the narrow side of either output shape.
        if mode == "portrait":
            fov = np.clip(max(width * 1.85, height * 1.15), 17, 82)
        else:
            fov = np.clip(max(width * 1.65, height * 2.65), 32, 106)
        return [float(n / fps), (x % WIDTH / WIDTH - 0.5) * 360, pitch, float(fov)]


def track(source, box, start, end, mode, rotations, progress, framing="balanced"):
    selection_pixels(box)
    a = frame_number(source, start)
    duration = float(source.frames / source.fps)
    if end is None:
        end = duration
    if not start < end <= duration + 0.000001:
        raise ValueError("End must follow the start and stay within the recording")
    b = min(source.frames, round(end * float(source.fps)))
    if b - a < 2:
        raise ValueError("Choose at least two frames")
    keys = []
    for n, images in source.images(start=a, stop=b, small=True):
        progress("tracking", n - a + 1, b - a)
        if n == a:
            subject = Subject(images, rotations[n], box)
        elif not keys:
            raise ValueError("Starting frame missing")
        elif not subject.update(images, rotations[n]):
            if subject.misses >= max(1, round(0.2 * float(source.fps))):
                break
            continue
        keys.append(subject.keyframe(n, source.fps, mode))
    if len(keys) < 2:
        raise ValueError(
            "Lost the selection immediately. Try a clearer frame or tighter box."
        )
    ranges = camera_ranges(source, [keys], rotations, mode, framing)
    return ranges, ranges[0][1] < b


def export_subject(
    source,
    output,
    box,
    start=0,
    end=None,
    mode="portrait",
    stabilize=False,
    framing="balanced",
    progress=print,
):
    """Track forward from a selection. The end time is exclusive."""
    selection_pixels(box)
    if Path(output).exists() or Path(output).suffix.lower() != ".mp4":
        raise ValueError("Choose a new MP4 filename")
    if mode not in ("portrait", "landscape") or framing not in ("balanced", "original"):
        raise ValueError("Invalid output mode or framing")
    progress("preparing", 0, source.frames)
    source, rotations = prepare_subject(source, stabilize)
    ranges, lost = track(source, box, start, end, mode, rotations, progress, framing)
    result = render_ranges(source, output, ranges, mode, progress, framing, stabilize)
    result.update(stopped_early=lost, tracked_until=result["cuts_seconds"][0][1])
    return result
