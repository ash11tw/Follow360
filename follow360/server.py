"""Local stdio only. Keep paths under the folder chosen by the Mac owner."""

from pathlib import Path
from threading import Event, Thread
from typing import Literal
from uuid import uuid4

import cv2
from mcp.server.fastmcp import FastMCP

from . import review
from .export import export
from .projection import Lens, preview
from .source import Source, pair

Framing = Literal["balanced", "original"]


def serve(folder, output_folder=None):
    root = Path(folder).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Choose a media folder")
    destination = Path(output_folder).resolve(strict=True) if output_folder else root
    server = FastMCP(
        "Follow360",
        instructions=(
            "For snowboard edits or the yellow-hood rider, call tracking_guide first. "
            "Use list_recordings for camera order. Replay extended_049 only for its original "
            "recording. For new rides review sparse keyframes and stabilize locally."
        ),
    )

    @server.tool()
    def tracking_guide() -> str:
        """Read the saved rider clues, preferred edit and local tracking procedure."""
        path = (
            Path(__file__).resolve().parents[1]
            / ".agents/skills/follow360-tracking/SKILL.md"
        )
        return path.read_text(encoding="utf-8").split("---", 2)[-1].strip()

    @server.resource("follow360://tracking/guide", mime_type="text/markdown")
    def guide_resource() -> str:
        """The saved Follow360 rider tracking guide."""
        return tracking_guide()

    @server.prompt()
    def track_rider(video: str = "newest") -> str:
        """Apply the saved snowboard workflow to the requested recording."""
        return (
            tracking_guide()
            + f"\n\nMake the preferred edit for this recording: {video!r}."
        )

    @server.tool()
    def list_recordings() -> list[dict]:
        """Return paired X3 names in camera timestamp order, newest first."""
        return review.recordings(root)

    state = {"stage": "idle"}
    cancel = Event()

    def result_path(path):
        resolved = (destination / path).resolve()
        if not resolved.is_relative_to(destination):
            raise ValueError("Choose a name inside the export folder")
        return resolved

    def local(path):
        resolved = (root / path).resolve()
        if not resolved.is_relative_to(root):
            raise ValueError("Choose a file inside the configured media folder")
        return resolved

    def inputs(video, second):
        first = local(video)
        if second:
            return first, local(second)
        mate = pair(first)
        if mate:
            local(mate)
        return first, None

    @server.tool()
    def list_media() -> list[str]:
        """Return local input filenames in the configured folder. No media data."""
        return sorted(
            f.name
            for f in root.iterdir()
            if f.is_file()
            and not f.is_symlink()
            and f.suffix.lower() in (".insv", ".mp4", ".mov", ".jpg", ".jpeg", ".png")
        )

    @server.tool()
    def stitch_preview(
        video: str,
        seconds: float = 0,
        second: str | None = None,
        front_roll: float = 0,
        back_roll: float = 0,
        lens_fov: float = 200,
        radius: float = 1,
    ) -> str:
        """Save a local panorama JPEG for the user to check. Only returns its path."""
        src = Source(*inputs(video, second))
        lens = Lens(front_roll, back_roll, lens_fov, radius)
        start = max(0, round(seconds * src.fps))
        _, images = next(src.images(start=start), (None, None))
        dest = result_path(f"preview-{uuid4().hex[:10]}.jpg")
        if images is None or not cv2.imwrite(str(dest), preview(images, lens)):
            raise ValueError("Check timestamp and folder permissions")
        return str(dest)

    @server.tool()
    def review_strip(
        video: str, start: float = 0, interval: float = 3, count: int = 8
    ) -> dict:
        """Save up to 16 gyro-level X3 panoramas as one local JPEG. Times in seconds."""
        return review.review_strip(
            Source(*inputs(video, None)),
            result_path(f"strip-{uuid4().hex}.jpg"),
            start,
            interval,
            count,
        )

    @server.tool()
    def review_frame(
        video: str,
        seconds: float,
        yaw: float | None = None,
        pitch: float | None = None,
        fov: float = 45,
        framing: Framing = "balanced",
    ) -> dict:
        """Save a level X3 panorama or supply yaw and pitch in degrees for a portrait crop."""
        return review.review_frame(
            Source(*inputs(video, None)),
            result_path(f"review-{uuid4().hex}.jpg"),
            seconds,
            yaw,
            pitch,
            fov,
            framing,
        )

    @server.tool()
    def start_reviewed_export(
        video: str,
        output: str,
        shots: list[list[list[float]]],
        mode: str = "portrait",
        framing: Framing = "balanced",
    ) -> dict:
        """Render reviewed X3 shots locally. Each shot has 2+ [seconds,yaw,pitch,horizontal FOV] keys in level degrees. Read tracking_guide first."""
        src = Source(*inputs(video, None))
        target = result_path(output)
        return launch(
            lambda update: review.export_reviewed(
                src, target, shots, mode, update, framing=framing
            )
        )

    @server.tool()
    def start_export(
        video: str,
        photo: str,
        output: str,
        second: str | None = None,
        mode: str = "portrait",
        fast: bool = False,
        stabilize: bool = False,
        distant: bool = False,
        threshold: float = 0.42,
        scans: int = 5,
        gap: float = 0.4,
        front_roll: float = 0,
        back_roll: float = 0,
        lens_fov: float = 200,
        radius: float = 1,
        framing: Framing = "balanced",
    ) -> dict:
        """Follow one reference face locally. Set stabilize=true for X3 gyro and horizon leveling. Use a new MP4 name. 9:16 portrait or
        16:9 landscape. Set distant for small faces (much slower). scans per second,
        gap in seconds. Fast uses the matching LRV for close faces only. Check export_status for completion. Keep MCP running."""
        nonlocal state
        if state["stage"] not in ("idle", "done", "failed", "cancelled"):
            raise ValueError("An export is running")
        video, second = inputs(video, second)
        photo, output = (
            (
                result_path(photo)
                if (destination / photo).is_file()
                and (destination / photo).resolve().is_relative_to(destination)
                else local(photo)
            ),
            result_path(output),
        )
        lens = Lens(front_roll, back_roll, lens_fov, radius)

        def job(update):
            return export(
                video,
                photo,
                output,
                lens,
                second=second,
                mode=mode,
                threshold=threshold,
                fast=fast,
                stabilize=stabilize,
                scans=scans,
                gap=gap,
                distant=distant,
                progress=update,
                framing=framing,
            )

        return launch(job)

    @server.tool()
    def yellow_hood_reel(
        output: str, stabilize: bool = False, framing: Framing = "balanced"
    ) -> dict:
        """Render the five reviewed yellow-hood snowboard shots from X3 042, 037 and 038 with original sound. Supply a new MP4 filename."""
        from .hood import reel

        target = result_path(output)
        return launch(
            lambda update: reel(
                root, target, update, stabilize=stabilize, framing=framing
            )
        )

    @server.tool()
    def extended_049(output: str, framing: Framing = "balanced") -> dict:
        """Render the stabilized portrait edit with sound. Balanced reduces tight zoom. Original restores the previous crop."""
        from .recording049 import recreate

        target = result_path(output)
        return launch(lambda update: recreate(root, target, update, framing=framing))

    def launch(job):
        nonlocal state
        if state["stage"] not in ("idle", "done", "failed", "cancelled"):
            raise ValueError("An export is running")
        cancel.clear()
        state = {"stage": "starting"}

        def update(stage, n, total):
            nonlocal state
            if cancel.is_set():
                raise InterruptedError
            state = {"stage": stage, "frame": n, "total": total}

        def worker():
            nonlocal state
            try:
                result = job(update)
                cuts = result.pop("cuts_seconds")
                state = dict(
                    stage="done",
                    clips=len(cuts),
                    seconds=round(sum(b - a for a, b in cuts), 3),
                    **result,
                )
            except InterruptedError:
                state = {"stage": "cancelled"}
            except Exception as exc:  # noqa: BLE001 - top level error reporting
                state = {"stage": "failed", "reason": str(exc)}

        Thread(target=worker, daemon=True).start()
        return state

    @server.tool()
    def export_status() -> dict:
        """Return progress or final result of the latest local export."""
        return state

    @server.tool()
    def cancel_export() -> str:
        """Request cancellation at the next progress check."""
        cancel.set()
        return "Cancellation requested"

    server.run(transport="stdio")
