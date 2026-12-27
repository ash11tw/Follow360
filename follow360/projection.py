"""Inverse projection from a virtual camera to the two fisheye sensors."""

from dataclasses import dataclass

import cv2
import numpy as np

from .stitch import COLOR_EDGE_Z, EDGE_Z, X3_FOV, aligned_rays, balance_field


@dataclass
class Lens:
    front_roll: float = 0
    back_roll: float = 0
    lens_fov: float = X3_FOV
    radius: float = 1.0

    def __post_init__(self):
        if not (180 <= self.lens_fov <= 230 and 0.7 <= self.radius <= 1.05):
            raise ValueError("Lens FOV must be 180–230 and radius 0.7–1.05")
        if not all(-360 <= r <= 360 for r in (self.front_roll, self.back_roll)):
            raise ValueError("Lens rotations must be within ±360 degrees")


def basis(yaw, pitch):
    cy, sy = np.cos(yaw), np.sin(yaw)
    cp, sp = np.cos(pitch), np.sin(pitch)
    return np.array(
        [[cy, 0, -sy], [-sy * sp, cp, -cy * sp], [sy * cp, sp, cy * cp]], np.float32
    )


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-8)


def angles(v):
    x, y, z = v
    return np.arctan2(x, z), np.arctan2(y, np.hypot(x, z))


class View:
    def __init__(self, images, lens, yaw, pitch, width, height, fov, rotation=None):
        self.rotation = basis(yaw, pitch) if rotation is None else rotation
        self.w, self.h = width, height
        self.f = width / (2 * np.tan(np.deg2rad(fov / 2)))
        # Interpolate smooth lens coordinates on a coarse grid during HD rendering.
        scale = (
            4
            if max(width, height) >= 1280
            and width % 4 == 0
            and height % 4 == 0
            and len(images) == 2
            else 1
        )
        x, y = np.meshgrid(
            np.arange(width // scale, dtype=np.float32),
            np.arange(height // scale, dtype=np.float32),
        )
        rays = self.direction((x + 0.5) * scale - 0.5, (y + 0.5) * scale - 0.5)
        self.maps = projection(images, lens, rays, width, height)
        self.lens = lens
        self.seam = getattr(images, "seam", None)
        # A search view may be reused with a different frame's stitch.
        near_join = len(images) == 2 and np.min(np.abs(rays[..., 2])) < EDGE_Z
        self.motion = getattr(images, "row_motion", None)
        dynamic = near_join or self.motion is not None
        self.rays = rays if dynamic and lens == Lens() else None

    def direction(self, x, y):
        a = (x + 0.5 - self.w / 2) / self.f
        b = (self.h / 2 - y - 0.5) / self.f
        return unit(
            np.stack((a, b, np.ones_like(a)), axis=-1).astype(np.float32)
            @ self.rotation
        )

    def draw(self, images, interpolation=cv2.INTER_LINEAR):
        # Do not retain every search image for the full scan.
        from types import SimpleNamespace

        seam = getattr(images, "seam", None)
        motion = getattr(images, "row_motion", None)
        if self.rays is not None and (
            self.seam is not seam or self.motion is not motion
        ):
            self.maps = projection(images, self.lens, self.rays, self.w, self.h)
            self.seam = seam
            self.motion = motion
        return SimpleNamespace(
            image=draw(images, self.maps, interpolation, self.lens),
            direction=self.direction,
        )


class LensMaps(list):
    """Remap coordinates plus an optional low-resolution exposure field."""

    balance = None


def readout_rays(rays, motion):
    """Project center-time rays into a moving pair of fisheye sensors.

    The lenses mirror horizontally and share the vertical readout direction.
    Use the incident ray to estimate the sensor row, then refine it once.
    A quadratic through the three gyro poses follows changes in turn rate.
    """
    if motion is None or np.max(np.abs(motion)) < 1e-7:
        return rays
    first, last = (cv2.Rodrigues(v)[0] for v in motion)
    linear = cv2.transform(rays, 0.5 * (last - first))
    quadratic = cv2.transform(rays, 0.5 * (first + last) - np.eye(3, dtype="f"))
    result = rays
    for _ in range(2):
        x, y, z = cv2.split(result)
        radius = np.hypot(x, y)
        theta = np.arctan2(radius, np.abs(z))
        row = -y * theta / np.maximum(radius, 1e-7) * (360 / (np.pi * X3_FOV))
        t = row[..., None].astype("f", copy=False)
        result = rays + t * (linear + t * quadratic)
    return unit(result)


def _x3_radius_table():
    """Invert the measured angle response once, in radians.

    A constant pixels-per-degree model changes apparent scale when the
    same feature sweeps past the rim. Sines of even multiples of the
    angle vanish at both optical axes and at the join. The input to the
    sine series is the sensor radius in angular units. Invert it by
    fixed-point iteration, then interpolate the offset during projection.
    Coefficients are for the nominal X3 pair, independent of view or subject.
    """
    coefficients = np.array(
        [-0.020, -0.0093, 0.0032, -0.00195, 0.0012, -0.00073, 0.00041]
    )
    angle = np.linspace(0, np.pi, 8193)
    radius = angle
    harmonics = 2 * np.arange(1, len(coefficients) + 1)
    for _ in range(6):
        radius = angle + np.sin(radius[:, None] * harmonics) @ coefficients
    return (radius - angle).astype(np.float32)


_X3_DELTA = _x3_radius_table()


def x3_sensor_angle(theta):
    """Map a world ray angle to the mirrored pair's radial coordinate."""
    pos = theta * ((len(_X3_DELTA) - 1) / np.pi)
    lower = np.minimum(pos.astype(np.int32), len(_X3_DELTA) - 2)
    delta = _X3_DELTA[lower]
    return (
        theta
        + delta
        + (_X3_DELTA[lower + 1] - delta) * (pos - lower.astype(np.float32))
    )


def projection(images, lens, rays, width, height):
    if len(images) == 2 and lens == Lens():
        rays = readout_rays(rays, getattr(images, "row_motion", None))
    x, y, z = cv2.split(rays)
    h, w = images[0].shape[:2]
    if len(images) == 1:
        u = w * (0.5 + np.arctan2(x, z) / (2 * np.pi)) - 0.5
        v = h * (0.5 - np.arcsin(np.clip(y, -1, 1)) / np.pi) - 0.5
        return [(u, v.clip(0, h - 1))], None

    def full(a):
        if a.shape != (height, width):
            a = cv2.resize(a, (width, height))
        return a.astype(np.float32, copy=False)

    # Each lens looks along its own +Z. Blend across a narrow equatorial overlap.
    theta = np.arccos(np.clip(z, -1, 1))
    if lens == Lens():
        theta = x3_sensor_angle(theta)
    table = getattr(images, "seam", None)
    # The alignment and color tables are indexed in sensor coordinates.
    nearest = (
        np.sin(np.min(np.abs(theta - np.pi / 2)))
        if table is not None and lens == Lens()
        else 1
    )
    aligned = nearest < EDGE_Z
    maps = LensMaps()
    if aligned:
        phi, radial, angular, weight = aligned_rays(x, y, theta, table)
        if images.balance is not None and nearest < COLOR_EDGE_Z:
            maps.balance = balance_field(phi, theta, weight, images.balance)
        weight = full(weight)
    else:
        band = np.deg2rad(min(4, (lens.lens_fov - 180) / 2))
        weight = full(np.clip(0.5 + (np.pi / 2 - theta) / max(2 * band, 1e-7), 0, 1))
        norm = (
            (min(w, h) - 1)
            * lens.radius
            / (np.deg2rad(lens.lens_fov) * np.maximum(np.hypot(x, y), 1e-7))
        )
    for side, roll in enumerate((lens.front_roll, lens.back_roll)):
        if (side == 0 and weight.max() == 0) or (side == 1 and weight.min() == 1):
            maps.append(None)
            continue
        angle = np.pi - theta if side else theta
        if aligned:
            sign = -1 if side else 1
            radius = (angle - radial) * ((w - 1) / np.deg2rad(X3_FOV))
            t = phi - sign * angular
            dx, dy = sign * radius * np.cos(t), radius * np.sin(t)
        else:
            r = angle * norm
            dx, dy = (-x if side else x) * r, -y * r
        c, s = np.cos(np.deg2rad(roll)), np.sin(np.deg2rad(roll))
        maps.append(
            (full((w - 1) / 2 + c * dx - s * dy), full((h - 1) / 2 + s * dx + c * dy))
        )
    return maps, weight


def draw(images, mapping, interpolation=cv2.INTER_LINEAR, lens=None):
    maps, weight = mapping
    gains = getattr(images, "gains", None) if lens is None or lens == Lens() else None
    layers = []
    for side, (image, coords) in enumerate(zip(images, maps)):
        if coords is None:
            continue
        layer = cv2.remap(
            image,
            *coords,
            interpolation,
            borderMode=cv2.BORDER_WRAP if weight is None else cv2.BORDER_CONSTANT,
        )
        if gains is not None:
            layer = cv2.transform(layer, np.diag(gains[side]))
        layers.append(layer)
    result = (
        layers[0] if len(layers) == 1 else cv2.blendLinear(*layers, weight, 1 - weight)
    )
    balance = getattr(maps, "balance", None)
    if balance is not None:
        if balance.shape != result.shape:
            balance = cv2.resize(balance, (result.shape[1], result.shape[0]))
        result = cv2.multiply(result, balance, dtype=cv2.CV_8U)
    return result


def preview(images, lens, width=1600, rotation=None):
    yaw, pitch = np.meshgrid(
        np.linspace(-np.pi, np.pi, width, endpoint=False, dtype=np.float32),
        np.linspace(np.pi / 2, -np.pi / 2, width // 2, dtype=np.float32),
    )
    rays = cv2.merge(
        (np.sin(yaw) * np.cos(pitch), np.sin(pitch), np.cos(yaw) * np.cos(pitch))
    )
    if rotation is not None:
        rays = rays @ np.asarray(rotation, dtype=np.float32)
    return draw(images, projection(images, lens, rays, width, width // 2), lens=lens)


def search_views(images, lens, distant=False):
    # Overlap neighboring views so a face can cross the longitude wrap.
    if distant:
        # ~18 pixels/degree at the center, compared with ~14 in the X3 5.7K original.
        positions = [(i, j) for j in (0, -40, 40) for i in range(0, 360, 40)]
        positions += [(i, j) for j in (-76, 76) for i in (0, 120, 240)]
        return [
            View(images, lens, np.deg2rad(a), np.deg2rad(b), 896, 896, 48)
            for a, b in positions
        ]
    return [
        View(images, lens, np.deg2rad(a), np.deg2rad(b), 640, 640, 104)
        for a, b in [(i, 0) for i in range(0, 360, 60)] + [(0, 90), (0, -90)]
    ]
