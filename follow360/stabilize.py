"""Level X3 views and smooth the follow trajectory in a gravity-aligned frame."""

import struct
from copy import copy

import cv2
import numpy as np

from .projection import angles, basis, unit
from .turns import ease_turns

# Measured on the X3 29.97 fps pair. Offset is relative to the first regular
# exposure sample, not relative to the isolated pre-record sample.
SYNC_US = 166200  # Approximate center of readout for a 29.97 fps pair.
READOUT_US = 15500
GYRO_SCALE = 1.065264e-6


def motion_blocks(path):
    blocks = {}
    with path.open("rb") as f:
        f.seek(-72, 2)
        pos = f.tell()
        footer = f.read(72)
        if not footer.endswith(b"8db42d694ccc418790edff439fe026bf"):
            raise ValueError("Missing X3 motion metadata")
        start = pos + 72 - int.from_bytes(footer[32:36], "little")
        if not 0 <= start < pos:
            raise ValueError("Invalid X3 trailer length")
        for _ in range(32):
            if pos - 6 < start:
                break
            f.seek(pos - 6)
            kind, size = struct.unpack("<HI", f.read(6))
            pos -= size + 6
            if pos < start:
                break
            if kind in (0x300, 0x400):
                if size > 128 * 1024 * 1024:
                    raise ValueError("Unexpected motion block size")
                f.seek(pos)
                blocks[kind] = f.read(size)
            if len(blocks) == 2:
                break
    if len(blocks) != 2:
        raise ValueError("Missing X3 gyro or exposure data")
    raw = np.frombuffer(blocks[0x300], dtype=[("t", "<i8"), ("v", "<u2", 6)])
    ex = np.frombuffer(blocks[0x400], dtype=[("t", "<i8"), ("v", "<f8")])
    return raw, ex


def _integral_at(times, cumulative, query):
    """Sample integrated motion at exposure times between IMU ticks."""
    right = np.searchsorted(times, query)
    if np.any(right < 1) or np.any(right >= len(times)):
        raise ValueError("Motion data does not span the exposure")
    left = right - 1
    frac = (query - times[left]) / (times[right] - times[left])
    return cumulative[left] + frac[..., None] * (cumulative[right] - cumulative[left])


def _row_motion(times, cumulative, centers, center_values):
    """Rotations from the middle of a frame to its first and last rows."""
    endpoints = centers[:, None] + np.array([-READOUT_US // 2, READOUT_US // 2])
    valid = (endpoints[:, 0] > times[0]) & (endpoints[:, 1] <= times[-1])
    turns = np.zeros((len(centers), 2, 3), dtype="f")
    samples = _integral_at(times, cumulative, endpoints[valid])
    delta = samples - center_values[valid, None]
    turns[valid] = -delta[..., [5, 3, 4]] * GYRO_SCALE
    return turns


def stabilized_source(source):
    """Keep row timing on a private reader so other exports stay independent."""
    reader = copy(source)
    rotations, reader.row_motion = _motion(source)
    return reader, rotations


def orientation(source):
    """Level camera rotations at the center of each frame."""
    return _motion(source)[0]


def gyro_candidate(source):
    """A compatible container and rate do not guarantee usable gyro samples."""
    return (
        source.layout == "pair"
        and abs(float(source.fps) - 30000 / 1001) <= 0.001
        and source.tracks[0].path.suffix.lower() == ".insv"
    )


def prepare_view(source, stabilize):
    if stabilize:
        return stabilized_source(source)
    return source, np.broadcast_to(np.eye(3, dtype="f"), (source.frames, 3, 3))


def _motion(source):
    if not gyro_candidate(source):
        raise ValueError("Gyro stabilization needs a paired 29.97 fps X3 recording")
    raw, ex = motion_blocks(source.tracks[0].path)
    count = source.frames
    if (
        count < 3
        or len(ex) <= count
        or len(raw) < 100
        or np.any(np.diff(raw["t"]) <= 0)
    ):
        raise ValueError("Incomplete X3 motion timestamps")
    time = ex["t"][1 : count + 1] + SYNC_US
    indices = np.searchsorted(raw["t"], time)
    if (
        indices[0] < 1
        or indices[-1] >= len(raw)
        or np.any((np.diff(indices) < 18) | (np.diff(indices) > 50))
    ):
        raise ValueError("Motion data does not span this chapter continuously")
    # Sum IMU samples at exposure boundaries. Each sensor axis maps to one
    # camera axis. The inverse camera motion moves a fixed world direction.
    data = raw["v"].astype(np.int64) - 32768
    np.cumsum(data, axis=0, out=data)
    centers = _integral_at(raw["t"], data, time)
    turns = _row_motion(raw["t"], data, time, centers)
    changes = np.diff(centers, axis=0)
    del data
    delta = -changes[:, [5, 3, 4]] * GYRO_SCALE
    rotations = np.empty((count, 3, 3))
    rotations[0] = np.eye(3)
    for i, d in enumerate(delta):
        rotations[i + 1] = cv2.Rodrigues(d)[0] @ rotations[i]
    ticks = np.interp(time, raw["t"], np.arange(len(raw)))
    force = -changes[:, [2, 0, 1]] / np.diff(ticks)[:, None]
    gravity = np.einsum("nji,nj->ni", (rotations[1:] + rotations[:-1]) * 0.5, force)
    smooth = cv2.GaussianBlur(
        gravity, (1, 181), sigmaX=0, sigmaY=34, borderType=cv2.BORDER_REPLICATE
    )
    if np.median(np.linalg.norm(smooth, axis=1)) < 500:
        raise ValueError("Cannot estimate gravity")
    up = unit(np.vstack([smooth, smooth[-1]]))
    # Select a reference far from the gravity axis to avoid heading flips.
    ref = np.eye(3)[np.argmin(np.abs(up).max(axis=0))]
    if np.max(np.abs(up[:, 2])) < 0.95:
        ref = np.array([0.0, 0.0, 1.0])
    right = unit(np.cross(up, ref))
    level = np.stack([right, up, np.cross(right, up)], axis=1)
    return level @ rotations.transpose(0, 2, 1), turns


def smooth_camera(curve, attitude, mode, fps=30, framing="balanced"):
    """Convert a level-frame face direction or camera matrix into lens coordinates."""
    if len(curve) != len(attitude):
        raise ValueError("Stabilization length mismatch")
    if curve.shape[1] == 4:
        zoom = curve[:, 3]
        tilt = np.deg2rad(13 if mode == "portrait" else 7) / np.maximum(zoom, 1)
        fov = np.minimum((53 if mode == "portrait" else 88) / zoom, 106)
        directions = curve[:, :3]
    else:
        directions = np.einsum("nij,nj->ni", attitude, curve[:, 6:9])
        tilt = np.zeros(len(curve))
        fov = curve[:, 9]
    directions = unit(
        cv2.GaussianBlur(
            directions.astype(float),
            (1, 25),
            sigmaX=0,
            sigmaY=4,
            borderType=cv2.BORDER_REPLICATE,
        )
    )
    # Keep the face headroom offset separate from pitch so the original
    # matrix product is unchanged on slow shots and in Original mode.
    yaw, pitch = np.array([angles(d) for d in directions]).T
    path = np.column_stack((yaw, pitch - tilt, fov))
    planned = ease_turns(path, fps, mode, framing)
    tilt = tilt - (planned[:, 1] - path[:, 1])
    camera = np.stack(
        [
            basis(0, -down) @ basis(y, p)
            for y, p, down in zip(planned[:, 0], pitch, tilt, strict=True)
        ]
    )
    return np.column_stack([(camera @ attitude).reshape(-1, 9), planned[:, 2]])
