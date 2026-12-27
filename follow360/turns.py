"""Plan the virtual camera in shot coordinates, before applying the gyro."""

import cv2
import numpy as np


def framed_fov(fov, mode, framing):
    """Ease out of tight crops without changing the aim or any wide shot."""
    if framing == "original":
        return fov
    if framing != "balanced":
        raise ValueError("Choose balanced or original framing")
    # A quadratic taper joins the original angle with a continuous slope.
    # Keep 30% of the requested zoom response even on the tightest shots.
    wide = 53.0 if mode == "portrait" else 88.0
    return fov + 0.70 * np.maximum(0.0, wide - fov) ** 2 / (2 * wide)


def _smooth(values, seconds, fps):
    sigma = seconds * fps
    radius = min(len(values) - 1, int(np.ceil(3 * sigma)))
    return cv2.GaussianBlur(
        values,
        (1, 2 * radius + 1),
        sigmaX=0,
        sigmaY=sigma,
        borderType=cv2.BORDER_REPLICATE,
    ).reshape(values.shape)


def _bounded(delta, limit):
    # A hard clip can introduce a visible jerk as the camera catches up.
    return delta / (1 + (delta / limit) ** 6) ** (1 / 6)


def ease_turns(camera, fps, mode, framing):
    """Ease one shot of [yaw radians, pitch radians, requested horizontal degrees].

    Only the virtual heading, tilt and focal length change. No local image
    warp or history from another cut is involved. Keep the original aim in
    the central region even if a turn very near a pole cannot be leveled.
    """
    if framing != "balanced" or len(camera) < 3:
        return camera
    fps = float(fps)
    yaw, pitch, fov = camera.astype(float, copy=False).T
    heading = np.unwrap(yaw)
    speed = np.degrees(abs(np.gradient(heading))) * fps
    # Ramp from a brisk pan to a fast pass. Lead the turn and ease out so
    # that the maximum change in tilt doesn't coincide with maximum speed.
    strength = np.clip((_smooth(speed, 0.06, fps) - 55) / 90, 0, 1)
    if not strength.any():
        return camera
    radius = min(len(speed) - 1, round(0.42 * fps))
    peak = cv2.dilate(strength, np.ones((2 * radius + 1, 1), np.uint8))
    blend = _smooth(peak.ravel(), 0.2, fps)
    blend = blend * blend * (3 - 2 * blend)

    # Smooth zoom in log focal length. Bound the extra magnification on
    # close passes. The usual Balanced crop is still applied once at render.
    tangent = np.tan(np.radians(fov / 2))
    log_width = np.log(tangent)
    change = _bounded(_smooth(log_width, 0.30, fps) - log_width, 0.17)
    width = tangent * np.exp(blend * change)
    horizontal = np.degrees(2 * np.arctan(width))
    width = np.tan(np.radians(framed_fov(horizontal, mode, framing) / 2))
    aspect = 16 / 9 if mode == "portrait" else 9 / 16
    vertical = width * aspect

    # A rectilinear view that reaches past straight up or down makes the
    # far edge sweep backwards. Reserve five degrees at either pole.
    limit = np.radians(85) - np.arctan(vertical)
    soft = np.radians(3)
    aim = _smooth(pitch, 0.21, fps)
    aim -= soft * np.logaddexp(0, (aim - limit) / soft)
    aim += soft * np.logaddexp(0, (-aim - limit) / soft)
    aim = _smooth(aim, 0.14, fps)
    tilt = np.arctan(0.34 * vertical)
    adjusted = pitch + blend * _bounded(aim - pitch, tilt)

    # Bound the lateral lag as a fraction of the image, especially on
    # telephoto shots. Unwrap first so crossing +/-180 is a short pan.
    drift = _smooth(heading, 0.32, fps) - heading
    pan = np.arctan(0.38 * width)
    adjusted_yaw = yaw + blend * _bounded(drift, pan)
    result = np.column_stack((adjusted_yaw, adjusted, horizontal))
    result[blend == 0] = camera[blend == 0]
    return result
