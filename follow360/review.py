"""Review and render keyframes in a consistent panorama or gyro-level view."""

import re
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from .export import SIZES, new_video_path, publish_video, render
from .projection import Lens, View, basis, preview
from .source import camera_proxy, pair
from .stabilize import gyro_candidate, prepare_view
from .turns import ease_turns, framed_fov

LENS = Lens()


def recordings(root):
    items = []
    for front in Path(root).iterdir():
        match = re.fullmatch(
            r"VID_(\d{8}_\d{6})_00_(\d+)\.insv", front.name, re.IGNORECASE
        )
        if not match or front.is_symlink() or not front.is_file():
            continue
        rear = pair(front)
        if not rear or rear.is_symlink():
            continue
        proxy = front.with_name(f"LRV_{match[1]}_11_{match[2]}.lrv")
        items.append(
            {
                "video": front.name,
                "second": rear.name,
                "camera_time": match[1],
                "proxy_present": proxy.is_file() and not proxy.is_symlink(),
            }
        )
    return sorted(
        items, key=lambda item: (item["camera_time"], item["video"]), reverse=True
    )


def frame_number(source, seconds):
    if not 0 <= seconds < float(source.frames / source.fps):
        raise ValueError("Time outside the recording")
    return min(source.frames - 1, round(seconds * float(source.fps)))


def save(image, output, *, allow_png=False):
    path = Path(output).expanduser()
    ext = path.suffix.lower()
    if ext != ".jpg" and not (allow_png and ext == ".png"):
        raise ValueError(
            "Choose a new .jpg" + (" or .png" if allow_png else "") + " filename"
        )
    ok, data = cv2.imencode(
        ext, image, [cv2.IMWRITE_JPEG_QUALITY, 95] if ext == ".jpg" else []
    )
    if not ok:
        raise ValueError("Cannot encode preview")
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("xb") as dest:
        dest.write(data.tobytes())
    return {"path": str(path), "width": image.shape[1], "height": image.shape[0]}


def review_view(source, stabilize):
    # Preserve level coordinates for existing X3 paths. Missing gyro metadata
    # must never silently reinterpret a path in moving camera coordinates.
    if stabilize is None:
        stabilize = gyro_candidate(source)
    reader, rotations = prepare_view(source, stabilize)
    return reader, rotations, stabilize


def review_frame(
    source,
    output,
    seconds,
    yaw=None,
    pitch=None,
    fov=45,
    framing="balanced",
    *,
    mode="portrait",
    stabilize=None,
):
    """Export a panorama or a targeted crop from the originals."""
    if mode not in SIZES or framing not in ("balanced", "original"):
        raise ValueError("Invalid output mode or framing")
    n = frame_number(source, seconds)
    if (yaw is None) != (pitch is None):
        raise ValueError("Provide both yaw and pitch or neither")
    if yaw is not None and not (
        -360 <= yaw <= 360 and -90 <= pitch <= 90 and 5 <= fov <= 130
    ):
        raise ValueError("Invalid yaw, pitch or horizontal FOV")
    source, rotations, stabilized = review_view(source, stabilize)
    rotation = rotations[n]
    index, images = next(source.images(start=n), (None, None))
    if n != index:
        raise ValueError("Could not read the selected frame")
    if yaw is None:
        image = preview(images, LENS, 3200, rotation)
    else:
        fov = framed_fov(fov, mode, framing)
        width, height = (720, 1280) if mode == "portrait" else (1280, 720)
        matrix = basis(*np.deg2rad([yaw, pitch])) @ rotation
        image = (
            View(images, LENS, 0, 0, width, height, fov, rotation=matrix.astype("f"))
            .draw(
                images, cv2.INTER_CUBIC if framing == "balanced" else cv2.INTER_LINEAR
            )
            .image
        )
    return dict(
        **save(image, output),
        seconds=float(n / source.fps),
        stabilized=stabilized,
        horizontal_fov=360 if yaw is None else fov,
    )


def review_strip(source, output, start=0, interval=3, count=8, *, stabilize=None):
    """Sample one panorama per row. Use the matching LRV if available."""
    if not 1 <= count <= 16 or not 1 / float(source.fps) <= interval <= 120:
        raise ValueError("Use 1–16 rows separated by one frame to 120 seconds")
    first = frame_number(source, start)
    step = round(interval * float(source.fps))
    stop = min(source.frames, first + step * count)
    source, rotations, stabilized = review_view(source, stabilize)
    try:
        reader = camera_proxy(source)
    except ValueError:
        reader = source
    rows = []
    times = []
    for n, images in reader.images(start=first, stop=stop, step=step, small=True):
        img = preview(images, LENS, 960, rotations[n])
        t = round(float(n / source.fps), 3)
        cv2.putText(img, f"{t:.3f}s", (8, 22), 0, 0.6, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.putText(img, f"{t:.3f}s", (8, 22), 0, 0.6, (0, 235, 255), 1, cv2.LINE_AA)
        rows.append(img)
        times.append(t)
    if not rows:
        raise ValueError("No frames decoded")
    return dict(
        **save(np.vstack(rows), output),
        row_seconds=times,
        row_height=480,
        stabilized=stabilized,
        proxy=reader is not source,
        duration=float(source.frames / source.fps),
    )


def camera_ranges(source, shots, rotations, mode="portrait", framing="balanced"):
    """Level angles to per-frame lens matrices. Never smooth across cuts."""
    if not shots:
        raise ValueError("Supply at least one reviewed shot")
    ranges = []
    for shot in shots:
        points = np.asarray(shot, dtype=float)
        if (
            points.ndim != 2
            or points.shape[1] != 4
            or len(points) < 2
            or not np.isfinite(points).all()
        ):
            raise ValueError(
                "Each shot needs at least two [seconds, yaw, pitch, fov] rows"
            )
        times, yaw, pitch, fov = points.T
        if np.any((abs(yaw) > 360) | (abs(pitch) > 90) | (fov < 5) | (fov > 130)):
            raise ValueError("Use yaw ±360, pitch ±90, horizontal FOV 5–130 degrees")
        frames = np.array([frame_number(source, t) for t in times])
        a, b = int(frames[0]), int(frames[-1]) + 1
        if np.any(np.diff(frames) <= 0) or (ranges and a < ranges[-1][1]):
            raise ValueError(
                "Choose distinct increasing frames and nonoverlapping shots"
            )
        ids = np.arange(a, b)
        angles = [np.unwrap(np.deg2rad(yaw)), np.deg2rad(pitch), fov]
        cam = np.column_stack([np.interp(ids, frames, x) for x in angles])
        cam = cv2.GaussianBlur(
            cam, (1, 35), sigmaX=0, sigmaY=5.2, borderType=cv2.BORDER_REPLICATE
        )
        cam = ease_turns(cam, source.fps, mode, framing)
        mat = np.stack([basis(y, p) for y, p, _ in cam]) @ rotations[a:b]
        ranges.append((a, b, np.column_stack([mat.reshape(-1, 9), cam[:, 2]])))
    return ranges


def export_reviewed(
    source,
    output,
    shots,
    mode="portrait",
    progress=print,
    framing="balanced",
    *,
    stabilize=None,
):
    dest = new_video_path(output)
    if mode not in SIZES or framing not in ("balanced", "original"):
        raise ValueError("Invalid output mode or framing")
    progress("preparing", 0, source.frames)
    source, rotations, stabilized = review_view(source, stabilize)
    ranges = camera_ranges(source, shots, rotations, mode, framing)
    return render_ranges(source, dest, ranges, mode, progress, framing, stabilized)


def render_ranges(
    source, output, ranges, mode, progress, framing, stabilized, capture=None
):
    dest = new_video_path(output)
    dest.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        path = Path(tmp) / "render.mp4"
        render(
            source,
            LENS,
            ranges,
            path,
            mode,
            progress,
            sources=[source] * len(ranges),
            capture=capture,
            framing=framing,
        )
        progress("finishing", 1, 1)
        publish_video(path, dest)
    return {
        "output": str(dest),
        "audio": bool(source.audio),
        "size": SIZES[mode],
        "stabilized": stabilized,
        "steady_seam": source.steady_seam,
        "framing": framing,
        "cuts_seconds": [
            [float(a / source.fps), float(b / source.fps)] for a, b, _ in ranges
        ],
    }
