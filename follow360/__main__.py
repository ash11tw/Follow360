"""Local commands. Stdout contains results, never per-frame tracing data."""

import argparse
import json
import sys
from pathlib import Path

import cv2

from . import __version__, review, subject
from .export import export
from .projection import Lens, preview
from .source import Source
from .stabilize import gyro_candidate
from .stitch import X3_FOV


def command_line():
    parser = argparse.ArgumentParser(
        prog="python -m follow360",
        description="Follow one subject in 360° footage locally. See GUIDE.md for examples.",
    )
    parser.add_argument("--version", action="version", version=f"Follow360 {__version__}")
    commands = parser.add_subparsers(dest="action", required=True)
    server = commands.add_parser("mcp", help="Serve a local media folder over stdio")
    server.add_argument("folder", type=Path)
    server.add_argument("output_folder", nargs="?", type=Path)
    verify = commands.add_parser("verify", help="Decode and check a completed MP4")
    verify.add_argument("output")
    info = commands.add_parser("inspect", help="Check the layout and source duration")
    seed = commands.add_parser("selection", help="Save a JPG for box selection")
    track = commands.add_parser("track", help="Track a selected person or object")
    strip = commands.add_parser("strip", help="Sample panorama rows for review")
    frame = commands.add_parser("frame", help="Check a panorama or camera angle")
    reviewed = commands.add_parser("reviewed", help="Render camera keyframes from JSON")
    look = commands.add_parser("preview", help="Check camera-space lens alignment")
    run = commands.add_parser("export", help="Find and follow a reference face")

    for sub in (info, seed, track, strip, frame, reviewed, look, run):
        sub.add_argument("video")
        sub.add_argument("--second", help="Optional second lens for a renamed pair")
        if sub in (track, reviewed, run):
            sub.add_argument(
                "--steady-seam",
                action="store_true",
                help="Experimental X3 temporal alignment for continuous frames",
            )
        if sub is run:
            sub.add_argument("photo")
        if sub is reviewed:
            sub.add_argument("shots", type=Path, help="JSON file with a list of shots")
        if sub is not info:
            sub.add_argument("output")
    for sub in (track, reviewed, frame, run):
        sub.add_argument(
            "--mode", choices=("portrait", "landscape"), default="portrait"
        )
        sub.add_argument(
            "--framing", choices=("balanced", "original"), default="balanced"
        )
        if sub is not frame:
            sub.add_argument(
                "--quiet", action="store_true", help="Print only the result"
            )
    for sub in (strip, frame, reviewed):
        sub.add_argument(
            "--stabilize",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="Default to gyro coordinates for paired 29.97 fps X3 inputs only",
        )
    for sub in (seed, track, run):
        sub.add_argument("--stabilize", action="store_true", help="Use X3 gyro data")
    for sub in (track, seed, strip):
        sub.add_argument("--start", type=float, default=0, help="Source seconds")
    for sub in (track, seed):
        sub.add_argument(
            "--shift-seam",
            action="store_true",
            help="Move the left/right preview boundary to the center. Match both commands.",
        )
    track.add_argument(
        "--distant",
        action="store_true",
        help="Use original detail and local motion for small selections (slower)",
    )
    track.add_argument(
        "--reacquire", type=float, default=0, metavar="SECONDS",
        help="Search locally after loss (0–30 s, 0 disables). Enables Distant and keeps gaps.",
    )
    track.add_argument("--end", type=float, help="Exclusive end in source seconds")
    track.add_argument(
        "--box",
        nargs=4,
        type=float,
        metavar=("LEFT", "TOP", "WIDTH", "HEIGHT"),
        required=True,
        help="Fractions of the selection panorama",
    )
    track.add_argument(
        "--min-fov", type=float, default=0, help="Minimum horizontal degrees (0–120)"
    )
    track.add_argument(
        "--check-sheet", action="store_true", help="Save up to six checks as .check.jpg"
    )
    strip.add_argument("--count", type=int, default=8)
    strip.add_argument("--interval", type=float, default=3)
    frame.add_argument("--yaw", type=float)
    frame.add_argument("--pitch", type=float)
    frame.add_argument("--fov", type=float, default=45)
    for sub in (look, frame):
        sub.add_argument("--seconds", type=float, default=0)
    for sub in (run, look):
        sub.add_argument("--front-roll", type=float, default=0)
        sub.add_argument("--back-roll", type=float, default=0)
        sub.add_argument("--lens-fov", type=float, default=X3_FOV)
        sub.add_argument("--radius", type=float, default=1)
    speed = run.add_mutually_exclusive_group()
    speed.add_argument("--fast", action="store_true")
    speed.add_argument("--distant", action="store_true")
    run.add_argument("--scans", type=int, default=5)
    run.add_argument("--gap", type=float, default=0.4)
    run.add_argument("--threshold", type=float, default=0.42)
    return vars(parser.parse_args())


def main():
    args = command_line()
    action = args.pop("action")
    if action == "mcp":
        from .server import serve

        return serve(**args)

    if action == "verify":
        from .checks import verify_export

        print(json.dumps(verify_export(args["output"])))
        return

    quiet = args.pop("quiet", False)

    def progress(stage, n, total):
        if not quiet and sys.stderr.isatty():
            print(
                f"\r{stage} {n}/{total or '?'}     ",
                file=sys.stderr,
                end="",
                flush=True,
            )

    if action in ("preview", "export"):
        lens = Lens(**{key: args.pop(key) for key in Lens.__annotations__})
    if action == "export":
        result = export(**args, lens=lens, progress=progress)
    else:
        src = Source(
            args.pop("video"),
            args.pop("second"),
            steady_seam=args.pop("steady_seam", False),
        )
        if action == "inspect":
            result = {
                "layout": src.layout,
                "streams": [[t.w, t.h] for t in src.tracks],
                "fps": float(src.fps),
                "frames": src.frames,
                "duration": float(src.frames / src.fps),
                "audio": bool(src.audio),
                "gyro_candidate": gyro_candidate(src),
            }
        elif action == "preview":
            n = review.frame_number(src, args["seconds"])
            index, images = next(src.images(start=n), (None, None))
            if index != n:
                raise ValueError("Cannot decode the requested preview frame")
            result = review.save(preview(images, lens), args["output"], allow_png=True)
        elif action == "selection":
            src, rotations = subject.prepare_subject(src, args["stabilize"])
            image = subject.selection_frame(
                src, args["start"], rotations, args["shift_seam"]
            )
            result = review.save(image, args["output"])
            result.update(
                start=args["start"],
                stabilize=args["stabilize"],
                shift_seam=args["shift_seam"],
            )
        elif action == "track":
            result = subject.export_subject(src, progress=progress, **args)
        elif action == "strip":
            result = review.review_strip(src, **args)
        elif action == "frame":
            result = review.review_frame(src, **args)
        else:
            args["shots"] = json.loads(args["shots"].read_text(encoding="utf-8"))
            result = review.export_reviewed(src, progress=progress, **args)
    print(json.dumps(result, indent=None if quiet else 2))


if __name__ == "__main__":
    try:
        cv2.setNumThreads(4)
        main()
    except Exception as error:  # noqa: BLE001 - CLI error reporting
        sys.exit(str(error))
