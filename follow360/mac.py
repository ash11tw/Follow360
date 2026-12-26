"""A Finder-friendly launcher using native macOS dialogs."""

import subprocess
import tempfile
from pathlib import Path

import cv2

from .export import export
from .projection import Lens, preview
from .source import Source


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
    selecting = choose(
        "What would you like to follow?",
        "Select a person or object",
        "Match a reference face",
    ).startswith("Select")
    lens = Lens()
    if not selecting and (len(src.tracks) == 2 or src.layout == "packed"):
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
    if (
        src.layout == "pair"
        and not (lens.front_roll or lens.back_roll)
        and abs(float(src.fps) - 29.97) < 0.01
    ):
        stabilize = choose(
            "Camera movement", "Stabilize with X3 gyro", "Original movement"
        ).startswith("Stabilize")
    mode = choose("Output shape", "Portrait 9:16", "Landscape 16:9").split()[0].lower()
    framing = (
        choose(
            "Framing",
            "Balanced (less zoom on distant subjects)",
            "Original (closer crop)",
        )
        .split()[0]
        .lower()
    )
    if selecting:
        from .picker import select_box
        from .subject import export_subject

        box, start, end = select_box(src, stabilize)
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
        print(f"\r{stage} {n}/{total or '?'}     ", end="", flush=True)

    if selecting:
        result = export_subject(
            src, dest, box, start, end, mode, stabilize, framing, show
        )
        if result["stopped_early"]:
            print(
                f"\nSelection lost at {result['tracked_until']:.2f} s. Export ends at the last match."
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
