"""Replay the gyro-stabilized edit. No network, face model or prompts."""

from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .export import render
from .projection import Lens
from .source import preset_source


def load_edit(folder):
    source = preset_source(folder, "049", (4901482172, 4886364160))
    if source.frames != 19625 or abs(float(source.fps) - 29.97) > 0.001:
        raise ValueError("Expected the original 049 recording")
    ranges = []
    with np.load(Path(__file__).with_name("track049.npz"), allow_pickle=False) as data:
        poses = data["poses"]
        pos = 0
        for a, b in data["bounds"].tolist():
            ranges.append((a, b, poses[pos : pos + b - a]))
            pos += b - a
    return source, ranges


def recreate(folder, output, progress, framing="balanced"):
    dest = Path(output)
    if dest.exists() or dest.suffix.lower() != ".mp4":
        raise ValueError("Choose a new MP4 filename")
    source, ranges = load_edit(folder)
    # Mild contrast adjustment for snowy conditions.
    lut = np.interp(
        np.arange(256), [0, 35, 85, 165, 215, 255], [0, 24, 86, 185, 235, 255]
    ).astype(np.uint8)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        path = Path(tmp) / "render.mp4"
        render(
            source,
            Lens(lens_fov=191),
            ranges,
            path,
            "portrait",
            progress,
            sources=[source] * len(ranges),
            lut=lut,
            framing=framing,
        )
        if dest.exists():
            raise FileExistsError(str(dest))
        path.rename(dest)
    return {
        "output": str(dest),
        "audio": bool(source.audio),
        "size": (1080, 1920),
        "stabilized": True,
        "framing": framing,
        "cuts_seconds": [
            [float(a / source.fps), float(b / source.fps)] for a, b, _ in ranges
        ],
    }
