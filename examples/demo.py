"""Make a small, silent panorama for practicing selection without private footage."""

import argparse
from pathlib import Path

import av
import cv2
import numpy as np


def generate(path, gaps=False):
    path = Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    # A high-contrast marker rolls through the left/right boundary at 1.25 s.
    sky = np.zeros((400, 800, 3), np.uint8)
    sky[:] = (102, 65, 34)
    sky[200:] = (68, 47, 29)
    for x in range(0, 800, 50):
        cv2.line(sky, (x, 0), (x, 399), (123, 90, 50))
    for y in range(0, 400, 50):
        cv2.line(sky, (0, y), (799, y), (123, 90, 50))
    mark = np.full((60, 64, 3), (174, 214, 58), np.uint8)
    cv2.circle(mark, (32, 30), 24, (50, 39, 20), -1)
    cv2.fillConvexPoly(mark, np.array([[24, 14], [47, 30], [24, 46]]), (255, 255, 255))
    with path.open("xb") as file, av.open(file, "w", format="mp4") as output:
        stream = output.add_stream("libx264", rate=24)
        stream.width, stream.height, stream.pix_fmt = 800, 400, "yuv420p"
        for n in range(72):
            img = sky.copy()
            if not gaps or (n not in (24, 25) and n < 54):
                img[170:230, (680 + n * 3 + np.arange(64)) % 800] = mark
            output.mux(stream.encode(av.VideoFrame.from_ndarray(img, format="bgr24")))
        output.mux(stream.encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--gaps", action="store_true", help="Hide the marker briefly, then remove it"
    )
    args = parser.parse_args()
    generate(args.output, args.gaps)
    print("Start at 0 seconds with --box 0.85 0.425 0.08 0.15")
