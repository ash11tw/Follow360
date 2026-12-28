"""A Finder-friendly launcher using native macOS dialogs."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2

from .export import export
from .projection import Lens, preview
from .source import Source
from .stabilize import gyro_candidate


def ask(script):
    result = subprocess.run(
        ["osascript", "-e", script], check=False, capture_output=True, text=True
    )
    if result.returncode:
        if "(-128)" in result.stderr:
            raise SystemExit()
        raise RuntimeError(result.stderr)
    return result.stdout.rstrip("\n")


def choose(question, *values):
    items = ", ".join(f'"{value}"' for value in values)
    result = ask(
        f'choose from list {{{items}}} with prompt "{question}" default items {{"{values[0]}"}}'
    )
    if result == "false":
        raise SystemExit()
    return result


def main():
    video = ask(
        'POSIX path of (choose file with prompt "Choose an X3 INSV or a stitched 2:1 MP4")'
    )
    src = Source(video)
    workflow = choose(
        "What would you like to follow?",
        "Select a person or object",
        "Match a reference face",
        "Use reviewed keyframes (JSON)",
    )
    selecting = workflow.startswith("Select")
    reviewed = workflow.startswith("Use reviewed")
    lens = Lens()
    if workflow.startswith("Match") and (
        len(src.tracks) == 2 or src.layout == "packed"
    ):
        _, images = next(src.images(small=True))
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(20):
                path = Path(tmp) / f"Check-stitch-{i}.jpg"
                cv2.imwrite(str(path), preview(images, lens))
                subprocess.run(["open", str(path)], check=True)
                check = choose(
                    "Check the stitch and the horizon in Preview. Is the scene upright?",
                    "Continue",
                    "Change lens rotations",
                )
                if check == "Continue":
                    break
                for field, label in [("front_roll", "00"), ("back_roll", "10")]:
                    degrees = choose(
                        f"Rotate lens {label} clockwise in the output",
                        "0",
                        "90",
                        "180",
                        "270",
                    )
                    setattr(lens, field, -int(degrees))
            else:
                raise SystemExit("Check the source in Insta360 Studio")
    stabilize = False
    if gyro_candidate(src) and not (lens.front_roll or lens.back_roll):
        stabilize = choose(
            "Camera movement", "Stabilize with X3 gyro", "Original movement"
        ).startswith("Stabilize")
    if src.layout != "panorama" and lens == Lens():
        src.steady_seam = choose(
            "Lens alignment during motion",
            "Standard",
            "Steady seam (experimental)",
        ).startswith("Steady")
    mode = choose("Output shape", "Portrait 9:16", "Landscape 16:9").split()[0].lower()
    framing = (
        choose(
            "Framing",
            "Balanced (less zoom and smoother turns)",
            "Original (closer crop)",
        )
        .split()[0]
        .lower()
    )
    if selecting:
        from .picker import select_box
        from .subject import export_subject

        options = select_box(src, stabilize)
    elif reviewed:
        from .review import export_reviewed

        plan = ask('POSIX path of (choose file with prompt "Choose a shots JSON file")')
        shots = json.loads(Path(plan).read_text(encoding="utf-8"))
    else:
        photo = ask(
            'POSIX path of (choose file with prompt "Choose a JPG or PNG with one clear face")'
        )
        search = choose(
            "Search mode",
            "Standard",
            "Fast (X3 with matching LRV, close faces)",
            "Small or distant (slower)",
        )
        gap = float(
            choose(
                "How long should the camera follow through a missed face match?",
                "0.4 seconds",
                "1.2 seconds",
                "0 seconds",
            ).split()[0]
        )
    dest = ask(
        'POSIX path of (choose file name with prompt "Save a new MP4" default name "Follow360.mp4")'
    )
    if not dest.lower().endswith(".mp4"):
        dest += ".mp4"

    def show(stage, n, total):
        if sys.stdout.isatty():
            print(f"\r{stage} {n}/{total or '?'}     ", end="", flush=True)

    if selecting:
        result = export_subject(
            src,
            dest,
            mode=mode,
            stabilize=stabilize,
            framing=framing,
            progress=show,
            **options,
        )
        if result["stopped_early"]:
            print(
                f"\nSelection lost at {result['tracked_until']:.2f} s. Export ends at the last match."
            )
        if result["needs_review"]:
            print(
                "\nCheck these source seconds for missed matches:",
                result["review_seconds"],
            )
        if result.get("recovered_gaps_seconds"):
            print(
                "Estimated camera path during gaps (source seconds):",
                result["recovered_gaps_seconds"],
            )
        if "check_sheet" in result:
            print("\nReview sheet:", result["check_sheet"])
        if "check_warning" in result:
            print("\nCould not save review sheet:", result["check_warning"])
    elif reviewed:
        result = export_reviewed(
            src, dest, shots, mode, show, framing, stabilize=stabilize
        )
    else:
        result = export(
            video,
            photo,
            dest,
            lens,
            mode=mode,
            stabilize=stabilize,
            framing=framing,
            gap=gap,
            distant=search.startswith("Small"),
            fast=search.startswith("Fast"),
            progress=show,
            steady_seam=src.steady_seam,
        )
    print("\nSaved", result["output"])
    if not result["audio"]:
        print("No audio track in source.")
    subprocess.run(["open", "-R", dest], check=True)


if __name__ == "__main__":
    cv2.setNumThreads(4)
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - top level error reporting
        raise SystemExit(str(exc))
