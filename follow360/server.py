"""Local stdio only. Keep paths under the folder chosen by the Mac owner."""

import asyncio
from pathlib import Path
from threading import Event, Thread
from typing import Literal
from uuid import uuid4

from mcp.server.fastmcp import FastMCP

from . import review, subject
from .export import export
from .projection import Lens, preview
from .source import Source, pair
from .stitch import X3_FOV

Framing = Literal["balanced", "original"]


def serve(folder, output_folder=None):
    root = Path(folder).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Choose a media folder")
    destination = (
        Path(output_folder).expanduser().resolve(strict=True) if output_folder else root
    )
    if not destination.is_dir():
        raise ValueError("Choose an existing output folder")
    server = FastMCP(
        "Follow360",
        instructions=(
            "Ask what to follow if unspecified. Read tracking_guide. Use subject_preview "
            "and start_subject_export for a selected person or object, start_export for "
            "a reference face or start_reviewed_export for checked camera angles."
        ),
    )

    @server.tool()
    def tracking_guide(use_local_profile: bool = False) -> str:
        """Read the workflow. Include subject.local.md only when the user requests their saved subject."""
        path = (
            Path(__file__).resolve().parents[1]
            / ".agents/skills/follow360-tracking/SKILL.md"
        )
        guide = path.read_text(encoding="utf-8").split("---", 2)[-1].strip()
        if use_local_profile:
            profile = Path(__file__).resolve().parents[1] / "subject.local.md"
            if profile.is_symlink() or not profile.is_file():
                raise ValueError(
                    "No local subject profile. Ask the user which subject to follow."
                )
            guide += (
                "\n\n## Local subject notes\n"
                + profile.read_text(encoding="utf-8")[:4000]
            )
        return guide

    @server.resource("follow360://tracking/guide", mime_type="text/markdown")
    def guide_resource() -> str:
        """Follow360 subject tracking guide."""
        return tracking_guide()

    @server.prompt()
    def track_subject(target: str, video: str = "newest") -> str:
        """Plan an edit around the subject specified by the user."""
        return (
            tracking_guide()
            + f"\n\nFollow {target!r} in {video!r}. Confirm the selection if ambiguous."
        )

    @server.tool()
    def list_recordings() -> list[dict]:
        """Return paired X3 names in camera timestamp order, newest first."""
        return review.recordings(root)

    state = {"stage": "idle"}
    cancel = Event()
    finished = Event()
    finished.set()

    def result_path(path):
        candidate = destination / path
        if candidate.is_symlink():
            raise ValueError("Choose a regular file in the export folder")
        resolved = candidate.resolve()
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
        lens_fov: float = X3_FOV,
        radius: float = 1,
    ) -> str:
        """Preview the X3 join before tracking. Custom lens geometry uses manual projection."""
        src = Source(*inputs(video, second))
        lens = Lens(front_roll, back_roll, lens_fov, radius)
        start = review.frame_number(src, seconds)
        index, images = next(src.images(start=start), (None, None))
        dest = result_path(f"preview-{uuid4().hex[:10]}.jpg")
        if index != start:
            raise ValueError("Cannot decode the requested preview frame")
        return review.save(preview(images, lens), dest)["path"]

    @server.tool()
    def review_strip(
        video: str,
        start: float = 0,
        interval: float = 3,
        count: int = 8,
        stabilize: bool | None = None,
        second: str | None = None,
    ) -> dict:
        """Sample panorama rows. Keep stabilize consistent for strip, frame and reviewed export."""
        return review.review_strip(
            Source(*inputs(video, second)),
            result_path(f"strip-{uuid4().hex}.jpg"),
            start,
            interval,
            count,
            stabilize=stabilize,
        )

    @server.tool()
    def review_frame(
        video: str,
        seconds: float,
        yaw: float | None = None,
        pitch: float | None = None,
        fov: float = 45,
        framing: Framing = "balanced",
        mode: Literal["portrait", "landscape"] = "portrait",
        stabilize: bool | None = None,
        second: str | None = None,
    ) -> dict:
        """Save a panorama or check an angle in portrait or landscape."""
        return review.review_frame(
            Source(*inputs(video, second)),
            result_path(f"review-{uuid4().hex}.jpg"),
            seconds,
            yaw,
            pitch,
            fov,
            framing,
            mode=mode,
            stabilize=stabilize,
        )

    @server.tool()
    def start_reviewed_export(
        video: str,
        output: str,
        shots: list[list[list[float]]],
        mode: str = "portrait",
        framing: Framing = "balanced",
        stabilize: bool | None = None,
        second: str | None = None,
        steady_seam: bool = False,
    ) -> dict:
        """Render shots with 2+ [seconds,yaw,pitch,horizontal FOV] keys in review coordinates.
        Balanced eases tight crops and fast pans. Original bypasses both adjustments.
        """
        src = Source(*inputs(video, second), steady_seam=steady_seam)
        target = result_path(output)
        return launch(
            lambda update: review.export_reviewed(
                src, target, shots, mode, update, framing=framing, stabilize=stabilize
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
        lens_fov: float = X3_FOV,
        radius: float = 1,
        framing: Framing = "balanced",
        steady_seam: bool = False,
    ) -> dict:
        """Follow one reference face locally. Set stabilize=true for X3 gyro and horizon leveling. Use a new MP4 name. 9:16 portrait or
        16:9 landscape. Set distant for small faces (much slower). scans per second,
        gap in seconds. Fast uses the matching LRV for close faces only. Check export_status for completion. Keep MCP running.
        Balanced eases tight crops and fast pans. Original bypasses both adjustments.
        """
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
                steady_seam=steady_seam,
            )

        return launch(job)

    @server.tool()
    def subject_preview(
        video: str,
        start: float = 0,
        stabilize: bool = False,
        shift_seam: bool = False,
        second: str | None = None,
    ) -> dict:
        """Save one selection panorama. Match start, stabilize and shift_seam on export."""
        src = Source(*inputs(video, second))
        src, rotations = subject.prepare_subject(src, stabilize)
        image = subject.selection_frame(src, start, rotations, shift_seam)
        saved = review.save(image, result_path(f"selection-{uuid4().hex}.jpg"))
        return {
            **saved,
            "start": start,
            "duration": float(src.frames / src.fps),
            "stabilize": stabilize,
            "shift_seam": shift_seam,
        }

    @server.tool()
    def start_subject_export(
        video: str,
        output: str,
        box: list[float],
        start: float = 0,
        end: float | None = None,
        mode: Literal["portrait", "landscape"] = "portrait",
        stabilize: bool = False,
        framing: Framing = "balanced",
        shift_seam: bool = False,
        min_fov: float = 0,
        check_sheet: bool = False,
        second: str | None = None,
        steady_seam: bool = False,
        distant: bool = False,
        reacquire: float = 0,
    ) -> dict:
        """Track forward from [left, top, width, height] fractions of subject_preview. No reference photo. End is exclusive. Check stopped_early in export_status.
        Use check_sheet for one local JPEG. Check needs_review and review_seconds before opening it.
        min_fov sets a minimum horizontal field of view in degrees.
        distant uses the original detail and local motion for small boxes (slower).
        reacquire sets search time after loss (0–30 seconds, 0 disables). Enables distant.
        Check recovered_gaps_seconds for estimated framing between confirmed matches.
        """
        if not 0 <= reacquire <= 30:
            raise ValueError("Search after loss must be between 0 and 30 seconds")
        subject.selection_pixels(box, distant=distant or reacquire > 0)
        src = Source(*inputs(video, second), steady_seam=steady_seam)
        target = result_path(output)
        return launch(
            lambda update: subject.export_subject(
                src,
                target,
                box,
                start,
                end,
                mode,
                stabilize,
                framing,
                update,
                shift_seam=shift_seam,
                min_fov=min_fov,
                check_sheet=check_sheet,
                distant=distant,
                reacquire=reacquire,
            )
        )

    def launch(job):
        nonlocal state
        if state["stage"] not in ("idle", "done", "failed", "cancelled"):
            raise ValueError("An export is running")
        cancel.clear()
        finished.clear()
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
            finally:
                finished.set()

        Thread(target=worker, daemon=True).start()
        return state

    @server.tool()
    async def export_status(wait_seconds: float = 0) -> dict:
        """Wait up to 60 seconds for completion or return the current stage. No images."""
        if not 0 <= wait_seconds <= 60:
            raise ValueError("Choose a wait from 0 to 60 seconds")
        if wait_seconds and not finished.is_set():
            await asyncio.to_thread(finished.wait, wait_seconds)
        return state

    @server.tool()
    def verify_export(output: str) -> dict:
        """Decode a completed local MP4. Return frame count, duration, size and audio presence."""
        from .checks import verify_export as verify

        return verify(result_path(output))

    @server.tool()
    def cancel_export() -> str:
        """Request cancellation at the next progress check."""
        cancel.set()
        return "Cancellation requested"

    server.run(transport="stdio")
