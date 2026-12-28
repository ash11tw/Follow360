"""Render frame-accurate cuts with one continuous AAC encoder."""

import itertools
import shutil
import tempfile
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np

from .faces import Matcher
from .projection import Lens, View, angles, search_views, unit
from .source import Source, camera_proxy
from .turns import ease_turns, framed_fov

SIZES = {"portrait": (1080, 1920), "landscape": (1920, 1080)}
RATE = 48000


def timeline(hits, step, fps, length, gap, refine=None, attitude=None):
    # Split on long misses. Work in unit vectors to avoid spinning at ±180°.
    groups = []
    for n, direction, score, size in hits:
        if not groups or n - groups[-1][-1][0] > step + round(gap * fps):
            groups.append([])
        groups[-1].append((n, direction, score, size))
    for group in groups:
        frames, dirs, _, sizes = zip(*group)
        start = max(0, frames[0] - step // 2)
        end = min(length, frames[-1] + (step + 1) // 2)
        if refine:
            start, end = refine(group, length)
        dirs = np.stack(dirs)
        if attitude is not None:
            # Match and refine in raw lens space, then interpolate in stabilized space.
            dirs = np.einsum("nij,nj->ni", attitude[list(frames)], dirs)
        smoothed = dirs.copy()
        if len(group) > 2:
            smoothed[1:-1] = unit(0.2 * dirs[:-2] + 0.6 * dirs[1:-1] + 0.2 * dirs[2:])
        indices = np.arange(start, end)
        curve = unit(
            np.stack([np.interp(indices, frames, col) for col in smoothed.T], axis=1)
        )
        # Limit zoom to 2x. Smooth it over about one second to avoid pumping.
        zoom = np.clip(0.075 / np.maximum(sizes, 0.001), 1, 2)
        # Leave room above the head for close subjects.
        zoom *= np.clip(0.24 / np.maximum(sizes, 0.001), 0.71, 1.0)
        z = np.interp(indices, frames, zoom)
        pad = round(fps / 2)
        z = np.convolve(
            np.pad(z, pad, mode="edge"), np.ones(2 * pad + 1) / (2 * pad + 1), "valid"
        )
        yield start, end, np.column_stack((curve, z))


def refine_bounds(source, lens, matcher, threshold, step, group, length, distant):
    # Recheck the unsampled frames at each cut from the closest known angle.
    first, last = group[0][0], group[-1][0]
    start, end = first, last + 1
    for before, (frame, direction, _, _) in [(True, group[0]), (False, group[-1])]:
        lo, hi = (
            (max(0, first - step + 1), first)
            if before
            else (last + 1, min(last + step, length))
        )
        if lo >= hi:
            continue
        view = None
        for n, images in source.images(small=not distant, start=lo, stop=hi):
            if view is None:
                side, fov = (896, 48) if distant else (640, 84)
                view = View(images, lens, *angles(direction), side, side, fov)
            if matcher.best([view.draw(images)], threshold):
                if before:
                    start = n
                    break
                end = n + 1
            elif not before:
                break
    return start, end


def pcm(source, ranges, written=0):
    """Yield stereo float samples at exact cumulative frame boundaries."""

    def sample(n):
        return round(n * RATE / source.fps)

    with av.open(str(source.audio)) as container:
        stream = container.streams.audio[0]
        if ranges[0][0] > source.fps * 3:
            container.seek(
                int(
                    (source.start + float(ranges[0][0] / source.fps) - 2)
                    / stream.time_base
                ),
                stream=stream,
            )
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
        decoded = itertools.chain(container.decode(stream), [None])
        blocks = (f for raw in decoded for f in resampler.resample(raw))
        offset = 0

        def next_block():
            nonlocal offset
            f = next(blocks, None)
            if f is None:
                return None
            pos = round((f.time - source.start) * RATE) if f.pts is not None else offset
            offset = pos + f.samples
            return pos, f.to_ndarray()

        current = next_block()
        for start, end, _ in ranges:
            cursor = sample(start)
            limit = cursor + sample(written + end - start) - sample(written)
            while cursor < limit:
                if current is None or current[0] > cursor:
                    count = min(
                        limit - cursor, current[0] - cursor if current else 4096, 4096
                    )
                    yield np.zeros((2, count), np.float32)
                    cursor += count
                    continue
                pos, data = current
                if cursor >= pos + data.shape[1]:
                    current = next_block()
                    continue
                chunk = data[:, cursor - pos : limit - pos]
                yield np.ascontiguousarray(chunk)
                cursor += chunk.shape[1]
            written += end - start


def reel_audio(sources, ranges):
    written = 0
    for src, segment in zip(sources, ranges, strict=True):
        yield from pcm(src, [segment], written)
        written += segment[1] - segment[0]


def face_path(curve, fps, mode, framing):
    """Plan an unstabilized face track with room for the head and torso."""
    zoom = curve[:, 3]
    yaw, pitch = np.array([angles(d) for d in curve[:, :3]]).T
    tilt = np.deg2rad(13 if mode == "portrait" else 7) / np.maximum(1, zoom)
    fov = np.minimum((53 if mode == "portrait" else 88) / zoom, 106)
    camera = np.column_stack((yaw, np.clip(pitch - tilt, -1.55, 1.55), fov))
    return ease_turns(camera, fps, mode, framing)


def render(
    source,
    lens,
    ranges,
    path,
    mode,
    progress,
    sources=None,
    lut=None,
    framing="balanced",
    capture=None,
):
    if sources is not None and any(
        src.fps != source.fps or bool(src.audio) != bool(source.audio)
        for src in sources
    ):
        raise ValueError(
            "Reel inputs must have matching frame rates and audio availability"
        )

    width, height = SIZES[mode]
    total = sum(b - a for a, b, _ in ranges)
    with av.open(
        str(path), "w", format="mp4", options={"movflags": "+faststart"}
    ) as out:
        video = out.add_stream("libx264", rate=source.fps)
        video.width, video.height, video.pix_fmt = width, height, "yuv420p"
        video.options = {"crf": "18", "preset": "veryfast"}
        if source.audio:
            audio = out.add_stream("aac", rate=RATE)
            audio.layout = "stereo"
            audio.bit_rate = 192000
            samples = (
                pcm(source, ranges) if sources is None else reel_audio(sources, ranges)
            )
        count = sound_count = 0
        for index, (a, b, curve) in enumerate(ranges):
            current = source if sources is None else sources[index]
            if curve.shape[1] == 4:
                curve = face_path(curve, current.fps, mode, framing)
            for n, images in current.images(start=a, stop=b):
                if curve.shape[1] == 10:
                    row = curve[n - a]
                    view = View(
                        images,
                        lens,
                        0,
                        0,
                        width,
                        height,
                        framed_fov(row[9], mode, framing),
                        rotation=row[:9].reshape(3, 3).astype(np.float32),
                    )
                else:
                    yaw, pitch, fov = curve[n - a]
                    view = View(
                        images,
                        lens,
                        yaw,
                        pitch,
                        width,
                        height,
                        framed_fov(fov, mode, framing),
                    )
                image = view.draw(
                    images,
                    cv2.INTER_CUBIC if framing == "balanced" else cv2.INTER_LINEAR,
                ).image
                if lut is not None:
                    image = cv2.LUT(image, lut)
                if capture is not None:
                    capture(n, image)
                frame = av.VideoFrame.from_ndarray(image, format="bgr24")
                frame.pts, frame.time_base = count, 1 / source.fps
                out.mux(video.encode(frame))
                count += 1
                if source.audio:
                    while sound_count < round(count * RATE / source.fps):
                        block = next(samples)
                        sound = av.AudioFrame.from_ndarray(
                            block, format="fltp", layout="stereo"
                        )
                        sound.sample_rate = RATE
                        sound.pts, sound.time_base = sound_count, Fraction(1, RATE)
                        out.mux(audio.encode(sound))
                        sound_count += sound.samples
                if count % 15 == 1:
                    progress("render", count, total)
        if count != total:
            raise ValueError("Incomplete video after seeking. Check the lens files.")
        out.mux(video.encode())
        if source.audio:
            out.mux(audio.encode())


def new_video_path(output):
    dest = Path(output).expanduser()
    if dest.suffix.lower() != ".mp4" or dest.is_symlink() or dest.exists():
        raise ValueError("Choose a new .mp4 output path")
    return dest


def publish_video(path, dest):
    """Install a completed export without replacing a file created during rendering."""
    try:
        dest.hardlink_to(path)
    except FileExistsError:
        raise
    except OSError:
        # Some external drives (e.g. exFAT) cannot create hard links.
        with path.open("rb") as src, dest.open("xb") as out:
            try:
                shutil.copyfileobj(src, out)
                out.flush()
            except OSError:
                dest.unlink(missing_ok=True)
                raise


def export(
    video,
    photo,
    output,
    lens,
    second=None,
    mode="portrait",
    threshold=0.42,
    scans=5,
    gap=0.4,
    distant=False,
    fast=False,
    progress=lambda *args: None,
    stabilize=False,
    framing="balanced",
    *,
    steady_seam=False,
):
    dest = new_video_path(output)
    if mode not in SIZES or not (
        0.2 <= threshold <= 1 and 1 <= scans <= 30 and 0 <= gap <= 5
    ):
        raise ValueError(
            "Use portrait or landscape, threshold 0.2–1, scans 1–30, gap 0–5"
        )
    if framing not in ("balanced", "original"):
        raise ValueError("Choose balanced or original framing")
    if steady_seam and lens != Lens():
        raise ValueError("Steady seam requires default lens geometry")
    source = Source(video, second, steady_seam=steady_seam)
    if fast and distant:
        raise ValueError("Select fast or distant, not both")
    attitude = None
    if stabilize:
        from .stabilize import smooth_camera, stabilized_source

        if lens.front_roll or lens.back_roll:
            raise ValueError("Use the original lens rotations for X3 stabilization")
        progress("gyro", 0, source.frames)
        source, attitude = stabilized_source(source)
    scan_source = camera_proxy(source) if fast else source
    matcher = Matcher(photo)
    step = max(1, round(float(source.fps) / scans))
    views = None
    preferred = None
    hits = []
    last = -1
    progress("scan", 0, source.frames)
    for n, images in scan_source.images(step, small=not distant):
        if views is None:
            views = search_views(images, lens, distant)
        # Try the most recently successful direction before searching the sphere.
        hit = matcher.best([preferred.draw(images)], threshold) if preferred else None
        if not hit:
            hit = matcher.best(
                (v.draw(images) for v in views if v is not preferred), threshold
            )
        preferred = None
        if hit:
            preferred = max(views, key=lambda v: v.rotation[2] @ hit[0])
        if hit:
            hits.append((n, *hit))
        last = n
        progress("scan", n + 1, source.frames)
    length = min(source.frames or last + 1, last + step)
    del views, preferred
    progress("refine", 0, 0)

    def refine(group, length):
        return refine_bounds(
            source, lens, matcher, threshold, step, group, length, distant
        )

    ranges = list(
        timeline(hits, step, float(source.fps), length, gap, refine, attitude)
    )
    if stabilize:
        ranges = [
            (a, b, smooth_camera(curve, attitude[a:b], mode, source.fps, framing))
            for a, b, curve in ranges
        ]
    if not ranges:
        raise ValueError(
            "No matches. Check stitch orientation and try a sharper reference. No video written."
        )
    dest.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        path = Path(tmp) / "cut.mp4"
        render(source, lens, ranges, path, mode, progress, framing=framing)
        progress("finishing", 1, 1)
        publish_video(path, dest)
    return {
        "output": str(dest),
        "audio": bool(source.audio),
        "size": SIZES[mode],
        "matches": len(hits),
        "steady_seam": steady_seam,
        "stabilized": stabilize,
        "framing": framing,
        "cuts_seconds": [
            [round(float(n / source.fps), 4) for n in (a, b)] for a, b, _ in ranges
        ],
    }
