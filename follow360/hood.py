"""Yellow hood reel. Track the hood inside reviewed shots regardless of jacket."""

from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from .export import render
from .projection import Lens, angles, basis, unit
from .source import camera_proxy, preset_source

ORIGINAL_SIZES = {
    "037": (3555573390, 3544186880),
    "038": (2672403100, 2663383040),
    "042": (3261407564, 3250585600),
}

# Source, start and end seconds, horizontal FOV, downward tilt, search area.
SHOTS = [
    ("042", 422.75, 430, 43, 12, "left"),
    ("037", 313, 318.5, 69, 16, "lower"),
    ("038", 287, 294.5, 70, 13, "lower"),
    ("037", 343.3, 349.8, 73, 15, "lower"),
    ("037", 385.5, 391.5, 78, 16, "lower"),
]


def locate(image, area):
    left = area == "left"
    mask = cv2.inRange(
        cv2.cvtColor(image, cv2.COLOR_BGR2HSV),
        (16, 85 if left else 100, 69),
        (35, 255, 255),
    )
    if left:
        mask[:, 245:] = 0
    else:
        mask[:260, :] = 0
        mask[:, :120] = 0
        mask[:, 416:] = 0
    contours, _ = cv2.findContours(
        cv2.dilate(mask, np.ones((10, 10), np.uint8)),
        cv2.RETR_EXTERNAL,
        cv2.CHAIN_APPROX_SIMPLE,
    )
    if not contours:
        return None
    x, y, w, h = cv2.boundingRect(max(contours, key=cv2.contourArea))
    yy, xx = np.nonzero(mask[y : y + h, x : x + w])
    if len(xx) < (50 if left else 130):
        return None
    dx, dy = x + np.mean(xx) - 255.5, 255.5 - y - np.mean(yy)
    r = max(np.hypot(dx, dy), 1e-7)
    theta = r * np.deg2rad(200) / 512
    return [-dx * np.sin(theta) / r, dy * np.sin(theta) / r, -np.cos(theta)]


def camera_path(proxy, start, end, fov, tilt, area):
    hits = []
    for n, images in proxy.images(step=4, start=((start + 3) // 4) * 4, stop=end):
        direction = locate(images[1], area)
        if direction is not None:
            hits.append((n, *direction))
    if len(hits) < 3 or max(np.diff([start] + [h[0] for h in hits] + [end])) > 15:
        raise ValueError(
            "Lost the yellow hood. Check the source and selected time range."
        )
    frames, *vectors = np.array(hits).T
    vec = np.array([np.interp(np.arange(start, end), frames, v) for v in vectors]).T
    smooth = unit(
        cv2.GaussianBlur(
            vec, (1, 31), sigmaX=0, sigmaY=5, borderType=cv2.BORDER_REPLICATE
        )
    )
    offset = basis(0, -np.deg2rad(tilt))
    return np.array(
        [np.r_[(offset @ basis(*angles(v))).flatten(), fov] for v in smooth]
    )


def prepare(folder, progress):
    sources = []
    ranges = []
    for k, (key, a, b, fov, tilt, area) in enumerate(SHOTS):
        progress("track", k, len(SHOTS))
        source = preset_source(folder, key, ORIGINAL_SIZES[key])
        start, end = round(a * source.fps), round(b * source.fps)
        curve = camera_path(camera_proxy(source), start, end, fov, tilt, area)
        sources.append(source)
        ranges.append((start, end, curve))
    return sources, ranges


def reel(folder, output, progress, stabilize=False, framing="balanced"):
    dest = Path(output)
    if dest.exists() or dest.suffix.lower() != ".mp4":
        raise ValueError("Choose a new MP4 name")
    sources, ranges = prepare(folder, progress)
    if stabilize:
        from .stabilize import orientation, smooth_camera

        for index, (src, (a, b, curve)) in enumerate(zip(sources, ranges, strict=True)):
            progress("gyro", index, len(sources))
            ranges[index] = (
                a,
                b,
                smooth_camera(curve, orientation(src)[a:b], "portrait"),
            )
    with TemporaryDirectory(dir=dest.parent) as tmp:
        path = Path(tmp) / "reel.mp4"
        render(
            sources[0],
            Lens(),
            ranges,
            path,
            "portrait",
            progress,
            sources=sources,
            framing=framing,
        )
        if dest.exists():
            raise FileExistsError(str(dest))
        path.rename(dest)
    return {
        "output": str(dest),
        "audio": bool(sources[0].audio),
        "size": (1080, 1920),
        "framing": framing,
        "cuts_seconds": [
            [float(a / s.fps), float(b / s.fps)]
            for s, (a, b, _) in zip(sources, ranges, strict=True)
        ],
    }
