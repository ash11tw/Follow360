"""Follow a user-selected patch through a 360 video, with no class restrictions."""

from copy import copy

import cv2
import numpy as np

from .checks import TrackCheck
from .export import new_video_path
from .projection import draw, preview, projection
from .recovery import accent_matches, locate
from .review import LENS, camera_ranges, frame_number, render_ranges
from .stabilize import prepare_view

WIDTH, HEIGHT = 1600, 800


def attitudes(source, stabilize):
    return prepare_view(source, stabilize)[1]


def prepare_subject(source, stabilize):
    return prepare_view(source, stabilize)


def selection_frame(source, start, rotations, shift_seam=False):
    n = frame_number(source, start)
    index, images = next(source.images(start=n, small=True), (None, None))
    if index != n:
        raise ValueError("Cannot decode the requested starting frame")
    pano = preview(images, LENS, WIDTH, rotations[n])
    return np.roll(pano, WIDTH // 2, axis=1) if shift_seam else pano


def selection_pixels(box, *, distant=False):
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
    minimum = 4 if distant else 10
    if min(rect[2:]) < minimum:
        raise ValueError(f"Choose at least {minimum} by {minimum} preview pixels")
    return tuple(map(int, rect))


def patch(images, rotation, x, y, w, h, density=1):
    """Project just the search window, wrapping horizontally at the meridian."""
    # Keep the same angular window when sampling the original at finer spacing.
    w, h = w * density, h * density
    xs = x + np.arange(w, dtype="f") / density
    ys = np.minimum(y + np.arange(h, dtype="f") / density, HEIGHT - 1)
    yaw = (xs % WIDTH / WIDTH - 0.5) * (2 * np.pi)
    pitch = (0.5 - ys / (HEIGHT - 1)) * np.pi
    rays = np.empty((h, w, 3), dtype="f")
    rays[:, :, 0] = np.cos(pitch[:, None]) * np.sin(yaw)
    rays[:, :, 1] = np.sin(pitch[:, None])
    rays[:, :, 2] = np.cos(pitch[:, None]) * np.cos(yaw)
    rays = rays @ np.asarray(rotation, dtype="f")
    return draw(images, projection(images, LENS, rays, w, h))


class Subject:
    """Match both a fixed anchor and a slowly updated appearance near the predicted position."""

    def __init__(
        self, images, rotation, box, shift_seam=False, *, distant=False, fps=30
    ):
        x, y, w, h = selection_pixels(box, distant=distant)
        if shift_seam:
            # The preview was rolled by exactly half its width. patch wraps x.
            x = (x + WIDTH // 2) % WIDTH
        self.similarity = 1.0
        self.center = np.array([x + w / 2, y + h / 2])
        self.size = np.array([w, h])
        self.velocity = np.zeros(2)
        self.scale = 1.0
        self.misses = 0
        self.previous = None
        self.weak_pose_frames = 0
        self.motion_limit = max(1, round(float(fps)))
        self.distant = distant
        # Preserve preview units for position, velocity, physical scale and FOV.
        self.density = min(3, max(1, 192 // max(w, h))) if distant else 1
        first = patch(images, rotation, x, y, w, h, self.density)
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
        if self.distant:
            pad = min(pad, max(12, int(max(w, h) * 0.45)) + self.misses * 3)
        left = round(prediction[0] - w / 2) - pad
        top = max(0, min(HEIGHT - h, round(prediction[1] - h / 2)) - pad)
        crop = patch(
            images,
            rotation,
            left,
            top,
            w + pad * 2,
            min(HEIGHT - top, h + pad * 2),
            self.density,
        )
        if self.distant:
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            predicted = prediction - (left, top)
            motion = self._motion(gray, predicted)
            best = self._detail_match(crop, predicted, motion)
            if best is not None:
                quality, score, pos, scale, resized, anchor = best
                # A motion-supported pose change still warrants a review sample.
                self._accept(pos + (left, top), scale, max(0, min(quality, anchor)))
                self.previous = gray, pos
                self.weak_pose_frames = (
                    self.weak_pose_frames + 1 if anchor < 0.25 else 0
                )
                if quality >= 0.59 and score > 0.68:
                    self.recent = cv2.addWeighted(self.recent, 0.8, resized, 0.2, 0)
                return True
            self.misses += 1
            return False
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
            quality, score, center, scale, part = best
            resized = cv2.resize(part, tuple(self.size))
            anchor_score = cv2.matchTemplate(
                resized, self.anchor, cv2.TM_CCOEFF_NORMED
            )[0, 0]
            # A partially obscured target can still match the adaptive patch.
            # Check against the first view before extending the track.
            if anchor_score >= 0.57:
                self._accept(center, scale, min(quality, anchor_score))
                if score > 0.72 and anchor_score > 0.62:
                    self.recent = cv2.addWeighted(self.recent, 0.92, resized, 0.08, 0)
                return True
        self.misses += 1
        return False

    def _accept(self, center, scale, quality):
        self.similarity = float(quality)
        self.velocity = 0.55 * self.velocity + 0.45 * (center - self.center) / (
            1 + self.misses
        )
        self.center, self.scale = center, scale
        self.misses = 0

    def _motion(self, gray, prediction):
        """Check local motion in both directions before trusting a change of pose."""
        if self.previous is None or self.misses:
            return None
        previous, center = self.previous
        d = self.density
        size = self.size * self.scale * d
        # Align the two moving search windows around their respective predictions.
        window = tuple(np.maximum(24, np.rint(size * 1.5)).astype(int))
        before = cv2.getRectSubPix(previous, window, tuple(center * d))
        after = cv2.getRectSubPix(gray, window, tuple(prediction * d))
        middle = (np.array(window) - 1) / 2
        mask = np.zeros_like(before)
        cv2.rectangle(
            mask,
            tuple(np.round(middle - size * 0.4).astype(int)),
            tuple(np.round(middle + size * 0.4).astype(int)),
            255,
            -1,
        )
        points = cv2.goodFeaturesToTrack(before, 20, 0.02, 3, mask=mask)
        if points is None or len(points) < 4:
            return None
        flow = cv2.calcOpticalFlowPyrLK
        moved, ok, err = flow(before, after, points, None, winSize=(11, 11), maxLevel=1)
        back, valid, _ = flow(after, before, moved, None, winSize=(11, 11), maxLevel=1)
        good = (ok & valid).ravel().astype(bool) & (err.ravel() < 22)
        good &= np.linalg.norm((points - back)[:, 0], axis=1) < 1.2
        delta = (moved - points)[good, 0]
        if len(delta) < 4:
            return None
        shift = np.median(delta, axis=0)
        inliers = np.linalg.norm(delta - shift, axis=1) < max(1.5, min(size) * 0.1)
        if inliers.sum() < max(4, len(points) * 0.5):
            return None
        return prediction + shift / d

    def _detail_match(self, crop, prediction, motion):
        """Rank distinct peaks across sizes, then reject uncertain handoffs."""
        d = self.density
        size = self.size * self.scale
        radius = max(3.0, min(size) * 0.45) + 1.5 * self.misses
        expected = prediction if motion is None else motion
        candidates = []
        minimum = min(7, min(self.anchor.shape[:2]))
        for factor in (1.0, 0.92, 1.08):
            scale = self.scale * factor
            w, h = np.rint(self.size * scale * d).astype(int)
            if (
                not 0.2 <= scale <= 3
                or min(w, h) < minimum
                or h > crop.shape[0]
                or w > crop.shape[1]
            ):
                continue
            ref = cv2.resize(self.recent, (w, h))
            scores = cv2.matchTemplate(crop, ref, cv2.TM_CCOEFF_NORMED)
            # Rank by motion before taking peaks so a distant lookalike
            # cannot crowd out a nearby subject that has changed pose.
            yy, xx = np.ogrid[: scores.shape[0], : scores.shape[1]]
            distance = np.hypot(
                (xx + w / 2) / d - expected[0], (yy + h / 2) / d - expected[1]
            )
            rank = scores - 0.14 * (distance / radius) ** 1.5
            for _ in range(2):
                _, peak, _, (i, j) = cv2.minMaxLoc(rank)
                if peak < 0.5:
                    break
                rank[
                    max(0, j - h // 2) : j + h // 2 + 1,
                    max(0, i - w // 2) : i + w // 2 + 1,
                ] = -1
                part = cv2.resize(crop[j : j + h, i : i + w], self.anchor.shape[1::-1])
                anchor = cv2.matchTemplate(part, self.anchor, cv2.TM_CCOEFF_NORMED)[
                    0, 0
                ]
                supported = motion is not None and distance[j, i] < 0.3 * radius
                if not supported and anchor < 0.42:
                    continue
                # Allow a brief turn away from the original pose only if the
                # moving features and recent appearance independently agree.
                if anchor < 0.25 and (
                    self.weak_pose_frames >= self.motion_limit
                    or peak < 0.76
                    or distance[j, i] > 0.15 * radius
                ):
                    continue
                # Correlation alone discards mean color and contrast.
                diff = cv2.absdiff(part, self.anchor).mean()
                if diff > (75 if supported else 55):
                    continue
                if supported:
                    quality = 0.83 * peak + 0.17 * anchor - diff / 950 + 0.035
                else:
                    quality = 0.68 * peak + 0.32 * anchor - diff / 550
                quality -= 0.012 * (factor != 1)
                pos = np.array([i + w / 2, j + h / 2]) / d
                candidates.append((quality, scores[j, i], pos, scale, part, anchor))
        if not candidates:
            return None
        best = max(candidates, key=lambda item: item[0])
        if best[0] < (0.62 if self.misses else 0.55):
            return None
        for quality, _, pos, _, _, _ in candidates:
            if (
                best[0] - quality < 0.055
                and np.max(np.abs(pos - best[2]) / size) > 0.55
            ):
                return None
        return best

    def search(self, images, rotation, elapsed):
        """Propose a new lock without updating the last confirmed appearance."""
        # Search around the last sighting. Extrapolating velocity for several
        # seconds can put the search on the opposite side of the panorama.
        x, y = self.center
        w, h = self.size * self.scale
        radius = min(490, int(46 + elapsed * 46))
        vertical = min(196, radius)
        left = round(x - radius - w)
        top = max(0, round(y - vertical - h))
        bottom = min(HEIGHT, round(y + vertical + h))
        density = 2 if min(w, h) < 9 else 1
        area = patch(
            images, rotation, left, top, round(2 * (radius + w)), bottom - top, density
        )
        candidate = locate(
            area, self.anchor, self.recent, self.size, self.scale, density
        )
        if candidate is None:
            return None
        pos, scale = candidate
        trial = copy(self)
        trial.center, trial.scale = pos + (left, top), scale
        trial.velocity = np.zeros(2)
        trial.previous = None
        trial.misses = 0
        # Validate the proposal against the original at full detail. Only
        # the tentative copy learns this view until the sequence is accepted.
        tw, th = np.rint(self.size * scale).astype(int)
        x, y = np.rint(trial.center - (np.array([tw, th]) / 2)).astype(int)
        if y < 0 or y + th > HEIGHT:
            return None
        view = patch(images, rotation, x, y, tw, th, self.density)
        if not accent_matches(self.anchor, view):
            return None
        trial.recent = cv2.resize(view, self.anchor.shape[1::-1])
        if trial.update(images, rotation) and trial.similarity >= 0.43:
            return trial
        return None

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


def track(
    source,
    box,
    start,
    end,
    mode,
    rotations,
    progress,
    framing="balanced",
    *,
    shift_seam=False,
    check=None,
    min_fov=0,
    distant=False,
    reacquire=0,
):
    if not 0 <= reacquire <= 30:
        raise ValueError("Search after loss must be between 0 and 30 seconds")
    distant = distant or reacquire > 0
    selection_pixels(box, distant=distant)
    if not 0 <= min_fov <= 120:
        raise ValueError("Minimum horizontal view must be between 0 and 120 degrees")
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
    last_match = a
    trial = None
    pending = []
    fps = float(source.fps)
    search_frames = round(reacquire * fps)
    stride = max(1, round(fps / 4))
    confirm = max(3, round(0.2 * fps))
    miss_limit = max(1, round((0.4 if distant else 0.2) * float(source.fps)))
    for n, images in source.images(start=a, stop=b, small=not distant):
        progress("tracking", n - a + 1, b - a)
        if n == a:
            subject = Subject(
                images, rotations[n], box, shift_seam, distant=distant, fps=source.fps
            )
        elif not keys:
            raise ValueError("Starting frame missing")
        elif subject.misses >= miss_limit:
            elapsed = n - last_match
            if elapsed > search_frames:
                break
            if trial is None:
                if (elapsed - miss_limit - 1) % stride:
                    continue
                trial = subject.search(images, rotations[n], elapsed / fps)
                pending = []
            elif not trial.update(images, rotations[n]) or trial.similarity < 0.35:
                trial = None
            if trial is None:
                continue
            pending.append(trial.keyframe(n, source.fps, mode))
            if len(pending) < confirm:
                continue
            subject, trial = trial, None
            keys.extend(pending[:-1])
            if check is not None:
                check.resumed(last_match + 1, n - confirm + 1)
        elif not subject.update(images, rotations[n]):
            if check is not None:
                check.observe(n, -1)
            if subject.misses >= miss_limit and search_frames <= miss_limit:
                break
            continue
        if check is not None:
            check.observe(n, subject.similarity)
        key = subject.keyframe(n, source.fps, mode)
        keys.append(key)
        last_match = n
    if len(keys) < 2:
        raise ValueError(
            "Lost the selection immediately. Try a clearer frame or tighter box."
        )
    for key in keys:
        key[3] = max(key[3], min_fov)
    ranges = camera_ranges(source, [keys], rotations, mode, framing)
    # Turn easing may briefly tighten the crop. Honor the user’s lower bound.
    if min_fov:
        camera = ranges[0][2]
        camera[:, 9] = np.maximum(camera[:, 9], min_fov)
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
    *,
    shift_seam=False,
    min_fov=0,
    check_sheet=False,
    distant=False,
    reacquire=0,
):
    """Track forward from a selection. The end time is exclusive."""
    if not 0 <= reacquire <= 30:
        raise ValueError("Search after loss must be between 0 and 30 seconds")
    distant = distant or reacquire > 0
    selection_pixels(box, distant=distant)
    output = new_video_path(output)
    check_path = output.with_suffix(".check.jpg")
    if check_sheet and (check_path.exists() or check_path.is_symlink()):
        raise ValueError("Check sheet already exists. Choose a new output name.")
    if mode not in ("portrait", "landscape") or framing not in ("balanced", "original"):
        raise ValueError("Invalid output mode or framing")
    progress("preparing", 0, source.frames)
    source, rotations = prepare_subject(source, stabilize)
    check = TrackCheck(source.fps)
    ranges, lost = track(
        source,
        box,
        start,
        end,
        mode,
        rotations,
        progress,
        framing,
        shift_seam=shift_seam,
        check=check,
        min_fov=min_fov,
        distant=distant,
        reacquire=reacquire,
    )
    a, b, _ = ranges[0]
    summary = check.plan(a, b, lost)
    result = render_ranges(
        source,
        output,
        ranges,
        mode,
        progress,
        framing,
        stabilize,
        capture=check.capture if check_sheet else None,
    )
    result.update(summary)
    if check_sheet:
        try:
            result["check_sheet"] = check.save(check_path)
        except (OSError, ValueError, cv2.error) as error:
            # The completed MP4 is usable even if the optional JPEG failed.
            result["check_warning"] = str(error)
    result.update(stopped_early=lost, tracked_until=result["cuts_seconds"][0][1])
    return result
