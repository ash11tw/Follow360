import argparse
import json
import sys
from pathlib import Path

import cv2

from .export import export
from .projection import Lens, preview
from .source import Source
from .stitch import X3_FOV


def main():
    parser = argparse.ArgumentParser(
        description="Track a selected subject or reference face in 360 footage locally"
    )
    commands = parser.add_subparsers(dest="action", required=True)
    server = commands.add_parser("mcp")
    server.add_argument("folder", type=Path)
    track = commands.add_parser("track", help="Track a selected person or object")
    seed = commands.add_parser("selection", help="Save a panorama for box selection")
    for sub in (track, seed):
        sub.add_argument("video")
        sub.add_argument("output")
        sub.add_argument("--start", type=float, default=0)
        sub.add_argument("--stabilize", action="store_true")
    track.add_argument("--end", type=float)
    track.add_argument(
        "--box",
        nargs=4,
        type=float,
        metavar=("LEFT", "TOP", "WIDTH", "HEIGHT"),
        required=True,
        help="Fractions of the selection panorama",
    )
    track.add_argument("--mode", choices=("portrait", "landscape"), default="portrait")
    framing_help = "Ease tight crops and fast pans, or retain the original framing"
    track.add_argument(
        "--framing",
        choices=("balanced", "original"),
        default="balanced",
        help=framing_help,
    )
    run = commands.add_parser("export")
    look = commands.add_parser("preview")
    for command in (run, look):
        command.add_argument("video")
        command.add_argument("--second")
        command.add_argument("--front-roll", type=float, default=0)
        command.add_argument("--back-roll", type=float, default=0)
        command.add_argument("--lens-fov", type=float, default=X3_FOV)
        command.add_argument("--radius", type=float, default=1)
    look.add_argument("output")
    look.add_argument("--seconds", type=float, default=0)
    run.add_argument("photo")
    run.add_argument("output")
    run.add_argument("--mode", choices=["portrait", "landscape"], default="portrait")
    run.add_argument(
        "--stabilize",
        action="store_true",
        help="Level horizon and damp shake using X3 motion data",
    )
    run.add_argument(
        "--framing",
        choices=("balanced", "original"),
        default="balanced",
        help=framing_help,
    )
    run.add_argument("--fast", action="store_true")
    run.add_argument("--distant", action="store_true")
    run.add_argument("--scans", type=int, default=5)
    run.add_argument("--gap", type=float, default=0.4)
    run.add_argument("--threshold", type=float, default=0.42)
    args = vars(parser.parse_args())
    action = args.pop("action")
    if action == "mcp":
        from .server import serve

        return serve(args["folder"])

    def progress(stage, n, total):
        print(f"\r{stage} {n}/{total or '?'}     ", file=sys.stderr, end="", flush=True)

    if action in ("selection", "track"):
        from .review import save
        from .subject import export_subject, prepare_subject, selection_frame

        source = Source(args.pop("video"))
        if action == "selection":
            source, rotations = prepare_subject(source, args["stabilize"])
            image = selection_frame(source, args["start"], rotations)
            result = save(image, args["output"])
        else:
            result = export_subject(source, progress=progress, **args)
        print(json.dumps(result, indent=2))
        return
    lens = Lens(**{key: args.pop(key) for key in Lens.__annotations__})
    if action == "preview":
        path = Path(args["output"])
        if path.exists() or path.suffix.lower() not in (".jpg", ".png"):
            raise ValueError("Choose a new JPG or PNG file")
        src = Source(args["video"], args["second"])
        start = max(0, round(src.fps * args["seconds"]))
        _, images = next(src.images(start=start), (None, None))
        if not images or not cv2.imwrite(str(path), preview(images, lens)):
            raise ValueError("Check timestamp and output folder")
        return

    print(json.dumps(export(**args, lens=lens, progress=progress), indent=2))


if __name__ == "__main__":
    try:
        cv2.setNumThreads(4)
        main()
    except Exception as error:  # noqa: BLE001 - CLI error reporting
        sys.exit(str(error))
