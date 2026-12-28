"""Read synchronized, constant-rate lens streams or a stitched panorama."""

import re
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import av

from .stitch import StitchedPair


@dataclass(frozen=True)
class Track:
    path: Path
    index: int
    w: int
    h: int
    fps: Fraction
    start: float
    frames: int


def streams(path):
    with av.open(str(path)) as file:
        videos = []
        for s in file.streams.video:
            if not s.average_rate or not s.width or not s.height:
                continue
            videos.append(
                Track(
                    path,
                    s.index,
                    s.width,
                    s.height,
                    s.average_rate,
                    float((s.start_time or 0) * s.time_base),
                    s.frames or round((s.duration or 0) * s.time_base * s.average_rate),
                )
            )
        if not videos:
            raise ValueError(f"No video stream in {path.name}")
        return sorted(videos, key=lambda t: -t.w * t.h), bool(file.streams.audio)


LENS_NAME = re.compile(r"(.+_)(00|10)(_\d+\.insv)", re.IGNORECASE)


def pair(path):
    m = LENS_NAME.fullmatch(path.name)
    if not m:
        return None
    name = m[1] + ("10" if m[2] == "00" else "00") + m[3]
    other = path.with_name(name)
    return other if other.is_file() else None


class Source:
    row_motion = None
    steady_seam = False

    def __init__(self, video, second=None, *, steady_seam=False):
        video = Path(video).expanduser().resolve(strict=True)
        second = (
            Path(second).expanduser().resolve(strict=True) if second else pair(video)
        )
        if second:
            # Canonical lens order also selects the correct gyro and audio source.
            left = LENS_NAME.fullmatch(video.name)
            right = LENS_NAME.fullmatch(second.name)
            if left and right:
                if (left[1].lower(), left[3].lower()) != (
                    right[1].lower(),
                    right[3].lower(),
                ) or left[2] == right[2]:
                    raise ValueError(
                        "Choose 00 and 10 lenses from the same recording and chapter"
                    )
                if left[2] == "10":
                    video, second = second, video
        tracks, sound = streams(video)
        a = tracks[0]
        self.audio = video if sound else None
        self.tracks = [a]
        if second:
            if second.resolve() == video:
                raise ValueError("Select two different lens files")
            others, sound = streams(second)
            self.tracks.append(others[0])
            if sound and not self.audio:
                self.audio = second
        elif (
            len(tracks) > 1 and (tracks[1].w, tracks[1].h) == (a.w, a.h) and a.w == a.h
        ):
            self.tracks.append(tracks[1])
        if len(self.tracks) == 2:
            b = self.tracks[1]
            if (
                (a.w, a.h) != (b.w, b.h)
                or abs(a.w / a.h - 1) > 0.05
                or abs(a.fps - b.fps) > 0.01
            ):
                raise ValueError(
                    "Expected matching square X3 lenses with the same frame rate"
                )
            if a.frames and b.frames and abs(a.frames - b.frames) > 2:
                raise ValueError(
                    "Lens lengths differ. Check the recording and chapter numbers."
                )
            self.layout = "pair"
        elif abs(a.w / a.h - 2) < 0.02:
            self.layout = "packed" if video.suffix.lower() == ".insv" else "panorama"
        elif video.suffix.lower() == ".insv" or abs(a.w / a.h - 1) <= 0.05:
            raise ValueError(
                "Missing second lens. Keep the original 00 and 10 INSV files together."
            )
        else:
            raise ValueError(
                f"Found {a.w}x{a.h}. Choose a stitched 2:1 equirectangular video "
                "or an X3 lens pair. A flat camera export has no 360° view."
            )
        if steady_seam and self.layout == "panorama":
            raise ValueError("Steady seam requires original lens images")
        self.steady_seam = steady_seam
        self.fps = a.fps.limit_denominator(100000)
        self.frames = min(t.frames for t in self.tracks)
        if self.frames <= 0:
            raise ValueError(
                "Unknown video length. Export a constant-rate 2:1 MP4 first."
            )
        self.start = a.start

    def images(self, step=1, small=False, start=0, stop=None):
        readers = [read(t, start, step, small) for t in self.tracks]
        # Each decode range owns its history. A seek, sparse scan or
        # textureless frame must not import an unrelated alignment.
        previous = None
        try:
            for group in zip(*readers):
                n = group[0][0]
                if stop is not None and n >= stop:
                    break
                if any(i != n for i, _ in group):
                    raise ValueError("Lens timing mismatch")
                images = [img for _, img in group]
                if self.layout == "packed":
                    im = images[0]
                    mid = im.shape[1] // 2
                    images = [im[:, :mid], im[:, mid:]]
                if len(images) == 2:
                    images = StitchedPair(images, previous, steady=self.steady_seam)
                    if self.row_motion is not None:
                        images.row_motion = self.row_motion[n]
                    if step == 1:
                        previous = images.seam
                yield n, images
        finally:
            for reader in readers:
                reader.close()


def read(t, start, step, small):
    with av.open(str(t.path)) as container:
        s = container.streams[t.index]
        s.thread_count = 3
        if start:
            container.seek(
                int((t.start + start / float(t.fps)) / s.time_base), stream=s
            )
        previous = None
        for f in container.decode(s):
            n = round((f.time - t.start) * float(t.fps))
            if n < start:
                continue
            if previous is not None and n != previous + 1:
                raise ValueError(
                    "Discontinuous video timestamps. Export constant frame rate in Insta360 Studio."
                )
            previous = n
            if (n - start) % step:
                continue
            if small and t.h > 1440:
                f = f.reformat(
                    width=round(t.w * 1440 / t.h), height=1440, format="bgr24"
                )
            yield n, f.to_ndarray(format="bgr24")


def camera_proxy(source):
    """Use a matching 512px-per-lens X3 proxy for optional fast searches."""
    if source.layout != "pair":
        raise ValueError("Fast search requires an X3 pair and a matching .lrv")
    front = source.tracks[0].path
    m = re.fullmatch(r"VID_(\d{8}_\d{6})_00_(\d+)\.insv", front.name, re.IGNORECASE)
    if not m:
        raise ValueError("Fast search requires the original X3 filename")
    path = front.with_name(f"LRV_{m[1]}_11_{m[2]}.lrv")
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing camera proxy. Select Standard instead.")
    proxy = Source(path)
    t = proxy.tracks[0]
    if (
        (t.w, t.h) != (1024, 512)
        or proxy.frames != source.frames
        or proxy.fps != source.fps
        or abs(proxy.start - source.start) > 0.001
    ):
        raise ValueError(
            "The proxy does not match both lenses. Select Standard instead."
        )
    proxy.layout = "packed"
    proxy.row_motion = source.row_motion
    proxy.steady_seam = source.steady_seam
    return proxy


def preset_source(folder, chapter, sizes):
    """Disambiguate repeated chapter numbers without publishing camera timestamps."""
    matches = []
    for front in Path(folder).glob(f"VID_*_00_{chapter}.insv"):
        if front.is_symlink() or not front.is_file():
            continue
        rear = pair(front)
        if not rear or rear.is_symlink():
            continue
        if (front.stat().st_size, rear.stat().st_size) == sizes:
            matches.append(front)
    if len(matches) != 1:
        raise ValueError(f"Expected one original {chapter} lens pair for this preset")
    return Source(matches[0])
